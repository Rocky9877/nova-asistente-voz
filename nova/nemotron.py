"""Selección, límites y lectura de respuestas para NVIDIA Nemotron."""

import http.client
import json
import re
import threading
import time
import urllib.error
from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from unicodedata import combining, normalize

URL = "https://integrate.api.nvidia.com/v1/chat/completions"
SUPER = "nvidia/nemotron-3.5-super-vl-120b-a12b"
ULTRA = "nvidia/nemotron-3-ultra-550b-a55b"
LIGHTNING = "nvidia/nemotron-3.5-lightning-30b-a3b"
ESPERA_LIGHTNING = 8
MODOS = ("Rápido", "Automático", "Profundo")
LIMITE_POR_MINUTO = 35
ESPERA_SUPER = 12
ESPERA_ULTRA = 120
ESPERA_ULTRA_AUTO = 22
PAUSA_ULTRA_TRAS_TIMEOUT = 120
TOKENS_ULTRA = 4096
PRESUPUESTO_ULTRA = 1024

_TAREA_COMPLEJA = re.compile(
    r"\b(?:programar|programame|programe|programeme|implement[ae](?:r|me)?|depur[ae](?:r|me)?|"
    r"refactori[zc][ae](?:r|me)?|planifi(?:ca|que)(?:r|me)?|razon[ae](?:r|me)?|resuelv[ae](?:me)?|resolver)\s+\w|"
    r"(?:^|\b(?:favor|puede|puedes|necesito que|quiero que))\W*programa\s+\w|"
    r"\b(?:disen[ae]\w*|arm[ae]\w*|elabor[ae]\w*|prepar[ae]\w*|haz\w*|mont[ae]\w*|traz[ae]\w*)\s+"
    r"(?:[\w-]+\s+){0,3}(?:plan|estrategia|algoritmo|script|codigo|programa|funcion de python|funcion en)\b|"
    r"\b(?:anali[zc][ae]\w*|compar[ae]\w*|expli(?:ca|que)\w*|desarroll[ae]\w*|hazlo|hagalo)\b.{0,75}\b"
    r"(?:a fondo|en profundidad|paso a paso|con detalle|ventajas y desventajas|pros y contras)\b|"
    r"\b(?:escrib[ae]\w*|gener[ae]\w*|cre[ae]\w*)\s+(?:[\w-]+\s+){0,3}"
    r"(?:script|algoritmo|funcion|programa|codigo en|consulta sql)\b"
)


def profundo(modo, texto="", pedido=False):
    """El modo manual tiene prioridad. En automático se mira solo el encargo."""
    if modo == "Profundo":
        return True
    if modo == "Rápido":
        return False
    texto = "".join(c for c in normalize("NFD", texto.casefold()) if not combining(c))
    if re.match(r"^\W*(?:(?:oye|nova|por favor)\W+)*(?:que (?:es|significa)|como se dice|"
                r"no (?:quiero|hagas|hace falta|necesito|prepares|programes)|"
                r"programa\w*\s+(?:[\w-]+\s+){0,2}(?:alarma|temporizador|recordatorio))\b", texto):
        return False
    return pedido or bool(_TAREA_COMPLEJA.search(texto))


def espera_super(tokens):
    return min(30, ESPERA_SUPER + max(0, tokens - 300) / 45)


def ajuste_ultra(modo):
    manual = modo == "Profundo"
    return {
        "reasoning_effort": "medium",
        "reasoning_budget": 4096 if manual else PRESUPUESTO_ULTRA,
        "max_tokens": 8192 if manual else TOKENS_ULTRA,
        "chat_template_kwargs": {"enable_thinking": True, "force_nonempty_content": True},
    }


class Fallo(Exception):
    def __init__(self, mensaje, pausa=0, general=False):
        super().__init__(mensaje)
        self.pausa = pausa
        self.general = general


class Cancelado(Exception):
    pass


def _espera_pedida(cabeceras):
    valor = (cabeceras or {}).get("Retry-After")
    if valor is None:
        return None
    try:
        return max(0, int(valor))
    except ValueError:
        try:
            fecha = parsedate_to_datetime(valor)
            if fecha.tzinfo is None:
                fecha = fecha.replace(tzinfo=timezone.utc)
            return max(0, (fecha - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return None


class Control:
    """Cuenta envíos y aísla los fallos por modelo, salvo los de cuenta o cuota."""

    def __init__(self):
        self._cerrojo = threading.Lock()
        self._envios = deque()
        self._pausas = {}
        self._sin_stream = set()

    def disponible(self, modelo=None):
        with self._cerrojo:
            ahora = time.monotonic()
            return ahora >= max(self._pausas.get(None, 0), self._pausas.get(modelo, 0))

    def _reservar(self, modelo, pausa_por_tiempo, comprobar):
        with self._cerrojo:
            ahora = time.monotonic()
            pausa_general = ahora < self._pausas.get(None, 0)
            pausa_modelo = max(self._pausas.get(modelo, 0), self._pausas.get(pausa_por_tiempo, 0))
            if comprobar and (pausa_general or ahora < pausa_modelo):
                raise Fallo("NVIDIA está temporalmente en pausa.", general=pausa_general)
            while self._envios and ahora - self._envios[0] >= 60:
                self._envios.popleft()
            if len(self._envios) >= LIMITE_POR_MINUTO:
                raise Fallo("Nova ha alcanzado su límite de peticiones a NVIDIA.", general=True)
            self._envios.append(ahora)

    def _pausar(self, modelo, fallo):
        if fallo.pausa:
            with self._cerrojo:
                clave = None if fallo.general else modelo
                self._pausas[clave] = max(self._pausas.get(clave, 0), time.monotonic() + fallo.pausa)

    def ejecutar(self, modelo, espera, enviar, streaming=False, publicar=None, cancelar=None,
                 verificar=False):
        """En 429/5xx prueba una vez si la espera cabe. Después del primer texto no repite."""
        limite = time.monotonic() + espera
        # Un plazo corto agotado en Automático permite que el usuario vuelva a pedirlo en Profundo.
        pausa_por_tiempo = (modelo, "Automático") if modelo == ULTRA and espera == ESPERA_ULTRA_AUTO else modelo
        with self._cerrojo:
            stream = streaming and modelo not in self._sin_stream
        repetido = visible = False

        def fragmento(texto):
            nonlocal visible
            visible = visible or bool(texto.strip())
            if publicar is not None:
                publicar(texto)

        while True:
            if cancelar is not None and cancelar.is_set():
                raise Cancelado
            restante = limite - time.monotonic()
            if restante <= 0:
                raise Fallo("NVIDIA tardó demasiado en responder.", 30)
            self._reservar(modelo, pausa_por_tiempo, comprobar=not verificar)
            try:
                respuesta = enviar(stream, restante, fragmento)
                if cancelar is not None and cancelar.is_set():
                    raise Cancelado
                if verificar:
                    with self._cerrojo:
                        self._pausas.pop(None, None)
                        self._pausas.pop(modelo, None)
                return respuesta
            except urllib.error.HTTPError as error:
                try:
                    codigo = error.code
                    demora = _espera_pedida(error.headers)
                    detalle = (error.read(2048).decode("utf-8", "replace").casefold()
                               if codigo in (400, 403, 422) else "")
                except (OSError, http.client.HTTPException):
                    detalle = ""
                finally:
                    error.close()
                if stream and not visible and re.search(
                    r"(?:stream\w*.{0,80}(?:unsupported|not supported|not permitted|must be false)|"
                    r"(?:unsupported|not supported|unknown field|unexpected field).{0,80}\bstream\b)", detalle
                ):
                    with self._cerrojo:
                        self._sin_stream.add(modelo)
                    stream = False
                    continue
                if codigo == 429 or codigo >= 500:
                    pausa = demora if demora is not None else (30 if codigo == 429 else 1)
                    if not visible and not repetido and pausa <= 2 and time.monotonic() + pausa + 1 < limite:
                        repetido = True
                        if codigo == 429:
                            self._pausar(modelo, Fallo("", pausa, general=True))
                        if cancelar is None:
                            time.sleep(pausa)
                        elif cancelar.wait(pausa):
                            raise Cancelado
                        continue
                    mensaje = ("NVIDIA ha alcanzado el límite de peticiones." if codigo == 429
                               else f"NVIDIA está saturada ({codigo}).")
                    fallo = Fallo(mensaje, max(5, demora) if demora is not None else 30, general=codigo == 429)
                elif codigo in (401, 402) or (codigo == 403 and re.search(
                    r"\b(?:authorization failed|authentication failed|invalid (?:api key|token|jwt))\b", detalle
                )):
                    mensaje = "NVIDIA indica que no queda saldo." if codigo == 402 else "NVIDIA rechazó la clave."
                    fallo = Fallo(mensaje, 3600, general=True)
                elif codigo in (403, 404):
                    fallo = Fallo("NVIDIA no permite usar este modelo.", 3600)
                else:
                    fallo = Fallo(f"NVIDIA devolvió un error ({codigo}).", 30)
            except (TimeoutError, urllib.error.URLError, OSError, http.client.HTTPException) as error:
                causa = getattr(error, "reason", error)
                timeout = isinstance(causa, TimeoutError)
                mensaje = ("NVIDIA tardó demasiado en responder." if timeout
                           else "No se pudo completar la conexión con NVIDIA.")
                fallo = Fallo(mensaje, PAUSA_ULTRA_TRAS_TIMEOUT if timeout and modelo == ULTRA else 30)
                self._pausar(pausa_por_tiempo if timeout else modelo, fallo)
                raise fallo from None
            except (ValueError, TypeError, AttributeError):
                fallo = Fallo("NVIDIA devolvió una respuesta inválida.", 15)
            except Fallo as error:
                fallo = error
            self._pausar(modelo, fallo)
            raise fallo from None


CONTROL = Control()


def contenido_json(datos):
    try:
        opcion = datos["choices"][0]
        texto = opcion["message"]["content"]
    except (KeyError, IndexError, TypeError):
        texto = None
    if not isinstance(texto, str) or not texto.strip():
        raise Fallo("NVIDIA devolvió una respuesta vacía.", 15)
    if opcion.get("finish_reason") not in (None, "stop"):
        raise Fallo("NVIDIA terminó antes de completar la respuesta.")
    return texto


def fragmentos(flujo, limite, cancelar):
    """Lee SSE de NVIDIA y también JSON cuando el servidor responde de una vez."""
    cabeceras = getattr(flujo, "headers", {})
    if "application/json" in cabeceras.get("Content-Type", "").lower():
        yield contenido_json(json.load(flujo))
        return
    for linea in flujo:
        if cancelar is not None and cancelar.is_set():
            raise Cancelado
        if time.monotonic() > limite:
            raise TimeoutError
        if not linea.startswith(b"data:"):
            continue
        trama = linea[5:].strip()
        if trama == b"[DONE]":
            return
        dato = json.loads(trama)
        if "error" in dato:
            raise Fallo("NVIDIA no pudo completar la respuesta.", 15)
        opciones = dato.get("choices") or ()
        if not opciones:
            continue
        opcion = opciones[0]
        texto = (opcion.get("delta") or {}).get("content")
        if isinstance(texto, str) and texto:
            yield texto
        fin = opcion.get("finish_reason")
        if fin:
            if fin != "stop":
                raise Fallo("NVIDIA terminó antes de completar la respuesta.")
            return
    raise Fallo("NVIDIA cerró la conexión antes de completar la respuesta.", 15)

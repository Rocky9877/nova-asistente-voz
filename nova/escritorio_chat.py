"""Streaming y selección de motor para el chat, sin depender de Tk ni del disco."""

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

import nemotron
from motor_local import MODELO, URL

MODOS = nemotron.MODOS
LIMITE_MENSAJE = 4500
CONTEXTO_CARACTERES = 7000
PERSONALIDAD = (
    "Eres Nova, asistente de escritorio. Trata siempre de usted a la persona. "
    "Responde con claridad y en el idioma de la conversación. Puedes conversar, redactar y razonar. "
    "Interpreta el habla informal y las referencias usando los turnos recientes. Respeta las negaciones "
    "y los límites expresados. Si faltan datos decisivos, haga una sola pregunta concreta. "
    "En este chat careces de herramientas para manejar el equipo, ver la pantalla o consultar archivos. "
    "Nunca afirmes haber realizado una acción externa."
)


@dataclass(frozen=True)
class Motor:
    nombre: str
    modelo: str
    esfuerzo: str
    tokens: int
    espera: float
    url: str
    nvidia: bool = False


RAPIDO_NVIDIA = Motor("Nemotron Super", nemotron.SUPER, "none", 750, nemotron.espera_super(750), nemotron.URL, True)
RESERVA_NVIDIA = Motor("Nemotron Super", nemotron.SUPER, "low", 1518, nemotron.espera_super(1518), nemotron.URL, True)
LIGHTNING = Motor("Nemotron Lightning", nemotron.LIGHTNING, "none", 750, nemotron.ESPERA_LIGHTNING, nemotron.URL, True)
ULTRA = Motor("Nemotron Ultra", nemotron.ULTRA, "medium", nemotron.TOKENS_ULTRA,
              nemotron.ESPERA_ULTRA, nemotron.URL, True)
RAPIDO_LOCAL = Motor("Ollama", MODELO, "none", 500, 35, URL + "/api/chat")
PROFUNDO_LOCAL = Motor("Ollama · razonamiento", MODELO, "medium", 2450, 65, URL + "/api/chat")


class ErrorChat(Exception):
    pass


class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _abrir(peticion, espera):
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _SinRedireccion()).open(
        peticion, timeout=espera
    )


def construir_mensajes(pregunta, turnos):
    mensajes = [{"role": "user", "content": pregunta}]
    espacio = CONTEXTO_CARACTERES - len(pregunta)
    for turno in reversed(turnos):
        if turno["estado"] != "completo":
            continue
        coste = len(turno["pregunta"]) + len(turno["respuesta"])
        if coste > espacio:
            break
        espacio -= coste
        mensajes[:0] = [{"role": "user", "content": turno["pregunta"]},
                        {"role": "assistant", "content": turno["respuesta"]}]
    return [{"role": "system", "content": PERSONALIDAD}, *mensajes]


def _motores(modo, texto, clave, lightning=False):
    profundo = nemotron.profundo(modo, texto)
    local = PROFUNDO_LOCAL if profundo else RAPIDO_LOCAL
    if not clave:
        return (local,)
    if lightning and not profundo:
        return (LIGHTNING, RAPIDO_NVIDIA, local)
    return (ULTRA, RESERVA_NVIDIA, local) if profundo else (RAPIDO_NVIDIA, local)


def _peticion(motor, mensajes, clave, streaming=True, modo="Automático"):
    cuerpo = {"model": motor.modelo, "messages": mensajes, "stream": streaming}
    cabeceras = {"Content-Type": "application/json"}
    if motor.nvidia:
        cuerpo.update(max_tokens=motor.tokens, reasoning_effort=motor.esfuerzo,
                      temperature=0.6 if motor is ULTRA else 0.3)
        if motor is ULTRA:
            cuerpo.update(nemotron.ajuste_ultra(modo))
        if streaming:
            cabeceras["Accept"] = "text/event-stream"
        cabeceras["Authorization"] = f"Bearer {clave}"
    else:
        cuerpo.update(think=motor.esfuerzo != "none", keep_alive="90s",
                      options={"num_ctx": 4096, "num_predict": motor.tokens})
    return urllib.request.Request(motor.url, data=json.dumps(cuerpo).encode(), headers=cabeceras)


def _leer_ollama(flujo, cancelar, limite):
    for linea in flujo:
        if cancelar.is_set():
            return
        if time.monotonic() > limite:
            raise TimeoutError
        linea = linea.strip()
        if not linea:
            continue
        dato = json.loads(linea)
        if "error" in dato:
            raise ErrorChat("El motor no pudo completar la respuesta.")
        contenido = dato.get("message", {}).get("content")
        fin = (dato.get("done_reason") or "stop") if dato.get("done") else None
        if isinstance(contenido, str) and contenido:
            yield contenido
        if fin:
            if fin != "stop":
                raise ErrorChat("El motor terminó antes de completar la respuesta.")
            return
    if not cancelar.is_set():
        raise ErrorChat("La conexión se cerró antes de completar la respuesta.")


def _explicar(motor, error):
    nombre = motor.nombre
    if isinstance(error, urllib.error.HTTPError):
        if not motor.nvidia and error.code == 404:
            return f"Falta {MODELO} en Ollama. Ejecute ollama pull {MODELO}."
        return f"{nombre} devolvió un error ({error.code})."
    if isinstance(error, (ErrorChat, nemotron.Fallo)):
        return str(error)
    if isinstance(error, TimeoutError):
        return f"{nombre} tardó demasiado en responder."
    if not motor.nvidia:
        return "Ollama no está disponible. Abra Ollama y vuelva a intentarlo."
    return "No se pudo completar la conexión con NVIDIA."


class Chat:
    def __init__(self, abrir=_abrir):
        self.abrir = abrir
        self._clave_nvidia = None
        self._nvidia = nemotron.Control()

    def responder(self, mensajes, modo, clave, cancelar, evento, verificar=False, lightning=False):
        """Publica motor, texto y avisos en el orden en que llegan."""
        ruta = (RAPIDO_NVIDIA,) if verificar else _motores(modo, mensajes[-1]["content"], clave, lightning)
        if clave != self._clave_nvidia:
            self._clave_nvidia = clave
            self._nvidia = nemotron.Control()
        fallos = []
        saltar_nvidia = False
        for motor in ruta:
            if motor.nvidia and saltar_nvidia:
                continue
            if cancelar.is_set():
                return
            evento("motor", motor.nombre)
            if cancelar.is_set():
                return
            hubo_texto = False
            espacios = ""

            def mostrar(texto):
                nonlocal hubo_texto, espacios
                if not hubo_texto:
                    if not texto.strip():
                        espacios += texto
                        return
                    hubo_texto = True
                    texto = espacios + texto
                evento("texto", texto)

            def enviar(stream, restante, publicar):
                limite = time.monotonic() + restante
                with self.abrir(_peticion(motor, mensajes, clave, stream, modo), restante) as flujo:
                    partes = (nemotron.fragmentos(flujo, limite, cancelar) if stream
                              else (nemotron.contenido_json(json.load(flujo)),))
                    for texto in partes:
                        if cancelar.is_set():
                            raise nemotron.Cancelado
                        publicar(texto)
                if not hubo_texto:
                    raise nemotron.Fallo("NVIDIA devolvió una respuesta vacía.", 15)

            try:
                if motor.nvidia:
                    espera = (nemotron.ESPERA_ULTRA_AUTO if motor is ULTRA and modo != "Profundo"
                              else motor.espera)
                    self._nvidia.ejecutar(motor.modelo, espera, enviar, streaming=True,
                                          publicar=mostrar, cancelar=cancelar, verificar=verificar)
                else:
                    with self.abrir(_peticion(motor, mensajes, clave), motor.espera) as flujo:
                        for texto in _leer_ollama(flujo, cancelar, time.monotonic() + 180):
                            mostrar(texto)
                if hubo_texto or cancelar.is_set():
                    return
                raise ErrorChat(f"{motor.nombre} devolvió una respuesta vacía.")
            except nemotron.Cancelado:
                return
            except (OSError, ValueError, TypeError, AttributeError, ErrorChat, nemotron.Fallo) as error:
                if cancelar.is_set():
                    return
                fallo = _explicar(motor, error)
                if isinstance(error, urllib.error.HTTPError):
                    error.close()
                if hubo_texto:
                    raise ErrorChat(fallo) from None
                saltar_nvidia = motor.nvidia and isinstance(error, nemotron.Fallo) and error.general
                fallos.append(fallo)
                if len(fallos) < len(ruta):
                    evento("aviso", fallo)
        raise ErrorChat(" ".join(dict.fromkeys(fallos))) from None

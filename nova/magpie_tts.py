"""Voz opcional de NVIDIA Magpie TTS Multilingual en build.nvidia.com."""

import http.client
import io
import json
import threading
import time
import urllib.error
import urllib.request
import uuid
import wave
from queue import Empty, Queue

from nube import clave_de

_BASE = "https://877104f7-e885-42b9-8de8-f6e4c6303969.invocation.api.nvcf.nvidia.com/v1/audio"
_URL_VOCES = _BASE + "/list_voices"
_URL_SINTESIS = _BASE + "/synthesize"
VOZ_POR_DEFECTO = "Magpie-Multilingual.ES-US.Diego.Calm"
IDIOMA_POR_DEFECTO = "es-US"
TASA_POR_DEFECTO = 22050
# El límite de NVIDIA es posterior a normalizar el texto. Se deja margen para las cifras.
MAX_CARACTERES = 350
_MAX_RESPUESTA = 4 * 1024 * 1024
_ESPERA = 3.0
_PETICION_ACTIVA = threading.Lock()


class MagpieError(Exception):
    """Fallo de Magpie con un mensaje que se puede mostrar sin exponer datos."""


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_ABRIDOR = urllib.request.build_opener(_SinRedirecciones())


def disponible():
    """Comprueba si hay clave de NVIDIA sin iniciar una petición."""
    return bool(clave_de("nvidia"))


def _peticion(url, aceptar, timeout, parar=None, datos=None, contenido=None):
    clave = clave_de("nvidia")
    if not clave:
        raise MagpieError("Falta NVIDIA_API_KEY.")
    if parar is not None and parar.is_set():
        return None
    if not _PETICION_ACTIVA.acquire(blocking=False):
        raise MagpieError("Hay otra petición de Magpie en curso.")
    hasta = time.monotonic() + timeout
    resultado = Queue(maxsize=1)

    def enviar():
        cuerpo = None
        try:
            if parar is not None and parar.is_set():
                return
            cabeceras = {"Authorization": "Bearer " + clave, "Accept": aceptar}
            if contenido:
                cabeceras["Content-Type"] = contenido
            peticion = urllib.request.Request(url, data=datos, headers=cabeceras)
            with _ABRIDOR.open(peticion, timeout=timeout) as respuesta:
                cuerpo = respuesta.read(_MAX_RESPUESTA + 1)
            if len(cuerpo) > _MAX_RESPUESTA:
                cuerpo = MagpieError("La respuesta de Magpie supera el tamaño permitido.")
        except urllib.error.HTTPError as error:
            cuerpo = MagpieError(f"Magpie respondió con HTTP {error.code}.")
            try:
                error.close()
            except OSError:
                pass
        except (OSError, ValueError, http.client.HTTPException):
            cuerpo = MagpieError("No se pudo conectar con Magpie.")
        finally:
            _PETICION_ACTIVA.release()
            resultado.put(cuerpo)

    try:
        threading.Thread(target=enviar, name="petición de Magpie", daemon=True).start()
    except RuntimeError:
        _PETICION_ACTIVA.release()
        raise MagpieError("No se pudo iniciar la petición de Magpie.") from None
    # La espera de Nova tiene un tope incluso si DNS o una descarga siguen bloqueados.
    while parar is None or not parar.is_set():
        restante = hasta - time.monotonic()
        if restante <= 0:
            raise MagpieError("Magpie agotó el tiempo de espera.")
        try:
            valor = resultado.get(timeout=min(restante, 0.05))
        except Empty:
            continue
        if isinstance(valor, MagpieError):
            raise valor
        return valor
    return None


def listar_voces(timeout=_ESPERA):
    """Devuelve el catálogo de voces, agrupado como lo devuelve NVIDIA."""
    try:
        catalogo = json.loads(_peticion(_URL_VOCES, "application/json", timeout))
    except (ValueError, TypeError):
        raise MagpieError("Magpie devolvió un catálogo de voces ilegible.") from None
    if not isinstance(catalogo, dict) or not any(
        isinstance(grupo, dict) and isinstance(grupo.get("voices"), list)
        for grupo in catalogo.values()
    ):
        raise MagpieError("Magpie devolvió un catálogo de voces ilegible.")
    return catalogo


def prueba_conexion():
    """Devuelve (True, "") si la voz elegida aparece en el catálogo de esta clave."""
    try:
        catalogo = listar_voces()
        if any(VOZ_POR_DEFECTO in grupo.get("voices", ()) for grupo in catalogo.values()
               if isinstance(grupo, dict) and isinstance(grupo.get("voices"), list)):
            return True, ""
        return False, "La voz elegida no figura en el catálogo de Magpie."
    except MagpieError as error:
        return False, str(error)


def _multipart(campos):
    limite = uuid.uuid4().hex
    cuerpo = "".join(
        f'--{limite}\r\nContent-Disposition: form-data; name="{nombre}"\r\n\r\n{valor}\r\n'
        for nombre, valor in campos.items()
    )
    return (cuerpo + f"--{limite}--\r\n").encode("utf-8"), f"multipart/form-data; boundary={limite}"


def _leer_pcm(datos_wav):
    try:
        if len(datos_wav) < 12 or int.from_bytes(datos_wav[4:8], "little") + 8 > len(datos_wav):
            raise MagpieError("Magpie devolvió audio incompleto.")
        with wave.open(io.BytesIO(datos_wav), "rb") as wav:
            fotogramas = wav.getnframes()
            if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (TASA_POR_DEFECTO, 1, 2):
                raise MagpieError("Magpie devolvió un formato de audio inesperado.")
            pcm = wav.readframes(fotogramas)
            if fotogramas <= 0 or len(pcm) != 2 * fotogramas:
                raise MagpieError("Magpie devolvió audio vacío o incompleto.")
            return pcm
    except (wave.Error, EOFError):
        raise MagpieError("Magpie devolvió un WAV ilegible.") from None


def _sintesis(texto, timeout, parar):
    if not texto.strip() or len(texto) > MAX_CARACTERES:
        raise MagpieError("El texto excede el tamaño de un fragmento de Magpie o está vacío.")
    datos, contenido = _multipart({
        "text": texto, "language": IDIOMA_POR_DEFECTO, "voice": VOZ_POR_DEFECTO,
        "encoding": "LINEAR_PCM", "sample_rate_hz": TASA_POR_DEFECTO,
    })
    return _peticion(_URL_SINTESIS, "audio/wav", timeout, parar, datos, contenido)


def sintetizar(texto, timeout=_ESPERA):
    """Devuelve un WAV mono a 22 050 Hz que se ha comprobado antes de entregarlo."""
    datos_wav = _sintesis(texto, timeout, None)
    _leer_pcm(datos_wav)
    return datos_wav


def muestras(texto, parar=None):
    """Devuelve el audio de un fragmento; si se cancela, devuelve None."""
    import numpy as np

    datos_wav = _sintesis(texto, _ESPERA, parar)
    if datos_wav is None or (parar is not None and parar.is_set()):
        return None
    pcm = _leer_pcm(datos_wav)
    return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0

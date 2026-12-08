"""Dictado en español para la ventana de Nova, con audio solo en memoria."""

import os
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from threading import Event


SEGUNDOS_MAXIMOS = 30
TASA_WHISPER = 16000
MODELOS = ("faster-whisper-base", "faster-whisper-small")
ARCHIVOS_MODELO = ("model.bin", "config.json", "tokenizer.json")


class ErrorDictado(RuntimeError):
    """Mensaje que la ventana puede mostrar cuando falla el dictado."""


def _buscar_modelo():
    carpetas = [Path(__file__).resolve().parent / "modelos"]
    if local := os.environ.get("LOCALAPPDATA"):
        carpetas.insert(0, Path(local) / "Nova" / "modelos")
    for carpeta in carpetas:
        for nombre in MODELOS:
            ruta = carpeta / nombre
            if all((ruta / archivo).is_file() for archivo in ARCHIVOS_MODELO):
                return ruta
    raise ErrorDictado("Falta el modelo de dictado de Nova. Instale el modelo de voz para poder usar el micrófono.")


def _capturar(detener, cancelar, estado):
    try:
        import sounddevice as sd
    except (ImportError, OSError):
        raise ErrorDictado("Falta el componente de audio de Nova. Vuelva a instalar la aplicación.") from None

    audio = bytearray()
    ultimo_audio = time.monotonic()

    def recibir(datos, _muestras, _tiempo, _estado):
        nonlocal ultimo_audio
        if not (detener.is_set() or cancelar.is_set()):
            restantes = limite - len(audio)
            audio.extend(bytes(datos)[:restantes])
            ultimo_audio = time.monotonic()

    try:
        entrada = sd.query_devices(kind="input")
        tasa = TASA_WHISPER
        try:
            sd.check_input_settings(samplerate=tasa, channels=1, dtype="int16")
        except sd.PortAudioError:
            tasa = int(entrada["default_samplerate"])

        limite = tasa * SEGUNDOS_MAXIMOS * 2  # Dos bytes por muestra int16 mono.
        if detener.is_set() or cancelar.is_set():
            return b"", tasa
        with closing(sd.RawInputStream(samplerate=tasa, blocksize=tasa // 20, channels=1,
                                       dtype="int16", callback=recibir)) as flujo:
            if detener.is_set() or cancelar.is_set():
                return b"", tasa
            flujo.start()
            inicio = time.monotonic()
            estado("Escuchando")
            while not (detener.is_set() or cancelar.wait(0.05)):
                ahora = time.monotonic()
                if len(audio) >= limite or ahora - inicio >= SEGUNDOS_MAXIMOS:
                    break
                if not flujo.active or ahora - max(inicio, ultimo_audio) > 2:
                    raise ErrorDictado("El micrófono dejó de responder. Revise la entrada de sonido de Windows.")
    except (sd.PortAudioError, ValueError, OSError):
        raise ErrorDictado("No he podido abrir el micrófono. Revise la entrada y los permisos de sonido de Windows.") from None

    return bytes(audio), tasa


class Dictado:
    def __init__(self):
        self._transcriptor = None

    def grabar(self, detener: Event, cancelar: Event, estado: Callable[[str], None]) -> str:
        """Graba y transcribe en el hilo de trabajo. Cancelar descarta el resultado."""
        if detener.is_set() or cancelar.is_set():
            return ""
        try:
            modelo = _buscar_modelo() if self._transcriptor is None else None
            audio, tasa = _capturar(detener, cancelar, estado)
            if cancelar.is_set():
                return ""
            estado("Transcribiendo")
            if not audio or cancelar.is_set():
                return ""
            return self._transcribir(modelo, audio, tasa, cancelar)
        except ErrorDictado:
            if cancelar.is_set():
                return ""
            raise

    def _transcribir(self, modelo, audio, tasa, cancelar):
        try:
            if self._transcriptor is None:
                from transcriptor import Transcriptor

                self._transcriptor = Transcriptor(modelo, hilos=4, idiomas=("es",), pista=lambda: "")
            if cancelar.is_set():
                return ""
            texto = self._transcriptor.transcribir(audio, tasa)
        except Exception:
            raise ErrorDictado("No he podido transcribir la grabación. Compruebe que el modelo de dictado esté instalado correctamente.") from None
        return "" if cancelar.is_set() else texto

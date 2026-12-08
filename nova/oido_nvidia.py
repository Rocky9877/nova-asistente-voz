"""El oído de NVIDIA (Parakeet TDT 0.6B multilingüe): pasa a texto una frase grabada en español de España.

Es opcional y va APAGADO de fábrica. Se enciende en config.json con "oido_de_nvidia": true y necesita, además,
el paquete nvidia-riva-client y la clave de NVIDIA de cada persona en la variable de entorno NVIDIA_API_KEY
(la misma que la de Nemotron). La clave nunca va dentro de Nova.

Al micrófono lo sigue vigilando Vosk, dentro del ordenador. A NVIDIA solo se manda el audio de las frases que
Nova repasaría con Whisper (las que parecen ir para ella). Si falla o tarda, Nova usa Whisper como siempre.

Se pide español de España (es-ES) y se favorece únicamente el nombre «Nova» con el refuerzo de 1,5 que se probó.
Si el servicio detecta otro idioma o escribe con otro alfabeto, se le deja a Whisper.

Las condiciones del uso gratis de NVIDIA son para desarrollar y probar, no para un producto que se venda.
"""

import re
import threading
import time

SERVIDOR = "grpc.nvcf.nvidia.com:443"
# https://build.nvidia.com/nvidia/parakeet-tdt-0_6b/api
MODELO = "Parakeet TDT 0.6B"
FUNCION = "2b940e91-a70e-4483-a958-d50408b96589"
IDIOMA = "es-ES"
ESPERA = 2.5                 # segundos, como mucho; si se pasa, lo hace Whisper
PAUSA_TRAS_FALLO = 60        # sin volver a probar (sin internet, saturado...)
PAUSA_SIN_PERMISO = 3600     # la clave no vale
OTRO_ALFABETO = re.compile(r"[^\W\d_a-zA-ZÀ-ÿ]")
SIGNO_DESPUES = re.compile(r"(?<![\w¿¡])(\w+)(?:(¿) (?=[^¿?]*\?)|(¡) (?=[^¡!]*!))")
ESPACIO_TRAS_APERTURA = re.compile(r"(?<!\w)([¿¡]) +")
ESPACIO_ANTES_DE_SIGNO = re.compile(r" +([?!,.;:])")


def puntuar(texto):
    """Ordena los signos que entregó Parakeet y conserva todas las palabras."""
    texto = " ".join((texto or "").split())
    # «Me¿ escuchas?» pasa a «¿Me escuchas?» si hay un cierre correspondiente.
    texto = SIGNO_DESPUES.sub(r"\2\3\1 ", texto)
    texto = ESPACIO_TRAS_APERTURA.sub(r"\1", texto)
    return ESPACIO_ANTES_DE_SIGNO.sub(r"\1", texto)


class OidoNvidia:
    def __init__(self, clave, idioma=IDIOMA, espera=ESPERA, reconocer=None, *, funcion=FUNCION):
        """clave: la de NVIDIA. reconocer: para las pruebas, una función (audio, tasa) -> (texto, idiomas que
        detecta) que hace de NVIDIA."""
        self._clave = clave
        self._funcion = funcion
        self.idioma = idioma
        self.espera = espera
        self._reconocer = reconocer or self._pedir
        self._pausa_hasta = 0.0
        self._cerrojo = threading.Lock()
        self._servicio = None
        self.ultimo_fallo = ""

    def activo(self):
        return bool(self._clave) and time.monotonic() >= self._pausa_hasta

    def _conectar(self):
        """La conexión se abre una vez y se reutiliza: abrirla cada vez añade unas décimas."""
        with self._cerrojo:
            if self._servicio is None:
                import grpc
                from riva.client.proto import riva_asr_pb2_grpc

                canal = grpc.secure_channel(SERVIDOR, grpc.ssl_channel_credentials())
                self._servicio = riva_asr_pb2_grpc.RivaSpeechRecognitionStub(canal)
            return self._servicio

    def _pedir(self, audio, tasa):
        from riva.client.proto import riva_asr_pb2, riva_audio_pb2

        ajustes = riva_asr_pb2.RecognitionConfig(
            encoding=riva_audio_pb2.AudioEncoding.LINEAR_PCM, sample_rate_hertz=tasa, audio_channel_count=1,
            language_code=self.idioma, enable_automatic_punctuation=True, max_alternatives=1)
        ajustes.speech_contexts.add(phrases=["Nova", "nova"], boost=1.5)
        respuesta = self._conectar().Recognize(
            riva_asr_pb2.RecognizeRequest(config=ajustes, audio=audio), timeout=self.espera,
            metadata=(("function-id", self._funcion), ("authorization", f"Bearer {self._clave}")))
        mejores = [r.alternatives[0] for r in respuesta.results if r.alternatives]
        return (" ".join(m.transcript.strip() for m in mejores),
                [codigo for m in mejores for codigo in m.language_code])

    def transcribir(self, audio, tasa=16000):
        """audio: bytes int16 mono. El texto en español, o None si no está activo, ha fallado, no ha oído nada o
        hablan en otro idioma (en todos los casos le toca a Whisper)."""
        if not self.activo() or len(audio) < int(0.3 * tasa) * 2:
            return None
        try:
            texto, detectados = self._reconocer(audio, tasa)
        except Exception as error:      # sin internet, sin el paquete, clave mala, saturado...
            self._fallo(error)
            return None
        texto = puntuar(texto)
        if OTRO_ALFABETO.search(texto) or (detectados and not any(c.startswith("es") for c in detectados)):
            return None
        return texto or None

    def _fallo(self, error):
        codigo = getattr(error, "code", None)
        codigo = codigo().name if callable(codigo) else type(error).__name__
        sin_permiso = codigo in ("UNAUTHENTICATED", "PERMISSION_DENIED", "NOT_FOUND", "ModuleNotFoundError",
                                 "ImportError")
        pausa = PAUSA_SIN_PERMISO if sin_permiso else PAUSA_TRAS_FALLO
        self._pausa_hasta = time.monotonic() + pausa
        self.ultimo_fallo = codigo
        print(f"\r  (El oído de NVIDIA no responde: {codigo}. Uso Whisper un rato.)", flush=True)

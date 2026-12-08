"""El oído de Nova: escucha el micrófono y lo convierte en texto, sin internet.

Vosk escucha todo el rato (es ligero) y separa las frases. De cada frase
guarda también el audio, para que el transcriptor preciso pueda repasarla.

Para contestar antes: si lo que lleva oído ya es una orden completa y se ha
hecho un silencio corto, da la frase por terminada sin esperar al silencio
largo que Vosk pide normalmente.
"""

import collections
import json
import queue
import time
from dataclasses import dataclass, field

import numpy as np
import sounddevice as sd
from vosk import KaldiRecognizer, Model, SetLogLevel

MARGEN = 0.35        # segundos de audio que se guardan antes y después de cada frase
MEMORIA = 30         # segundos de audio que se recuerdan como máximo
BLOQUE = 0.1         # segundos de audio en cada trozo que llega del micrófono
REVISAR_MICROFONO = 2.0   # segundos sin recibir audio antes de intentar abrirlo de nuevo
SILENCIO_CORTO = 3   # trozos seguidos en silencio para dar por terminada una orden completa
# Un trozo con más de esta parte del volumen más alto de la frase cuenta como voz (ver Oido.voz).
# Se usa también para esperar el final: una última palabra floja interrumpe el silencio.
VOZ = 0.1


def nivel(bloque):
    """Volumen medio (RMS) de un trozo de audio int16."""
    x = np.frombuffer(bloque, dtype=np.int16).astype(np.float32)
    return float(np.sqrt(np.mean(x * x))) if len(x) else 0.0


@dataclass
class Frase:
    texto: str   # lo que ha entendido Vosk
    audio: bytes # la frase grabada (int16 mono a la tasa del micrófono)
    confianzas: list = field(default_factory=list)  # lo seguro que está Vosk de cada palabra (0 a 1)
    habla: int = 0   # el valor de Oido.habla al terminar la frase (ver allí)
    voz: int = 0     # el valor de Oido.voz al terminar la frase (ver allí)


class Oido:
    def __init__(self, ruta_modelo, microfono=None):
        SetLogLevel(-1)
        self.modelo = Model(str(ruta_modelo))
        self._cola = queue.Queue(maxsize=int(MEMORIA / BLOQUE))
        self._devuelto = None
        self._microfono = microfono
        self._ultimo_bloque = self._proxima_revision = time.monotonic()
        self._activo = True
        self.nivel = 0.0    # 0 a 1: lo fuerte que llega el micrófono (para la esfera)
        # Si se le da una función, la usa para saber si una frase a medias ya es una orden completa.
        self.basta_con = None

        info = sd.query_devices(microfono, "input")
        self.nombre_microfono = info["name"]
        self.tasa = 16000
        try:
            sd.check_input_settings(device=microfono, samplerate=self.tasa, channels=1, dtype="int16")
        except Exception:
            self.tasa = int(info["default_samplerate"])

        self._reconocedor = KaldiRecognizer(self.modelo, self.tasa)
        self._reconocedor.SetWords(True)
        self._bloques = collections.deque()  # (muestra en la que empieza, audio)
        # Muestras entregadas a Vosk desde el principio. No se pone a cero al
        # reanudar porque Vosk tampoco reinicia su reloj con Reset().
        self._muestras = 0
        # Cuenta los trozos de audio en los que se está hablando (o Vosk aún cambia lo que ha entendido).
        # Si no ha cambiado entre dos momentos, en medio solo hubo silencio. Nunca vuelve a cero.
        self._habla = 0
        # Como _habla, pero solo cuenta sonido de verdad, no que Vosk retoque el texto: Vosk va con retraso
        # y a menudo escribe la última palabra ya en silencio, cuando su audio ya se había grabado.
        self._voz = 0
        self._olvidar_frase()

        self._flujo = self._abrir_microfono()

    def _abrir_microfono(self):
        return sd.RawInputStream(
            samplerate=self.tasa,
            blocksize=int(self.tasa * BLOQUE),
            device=self._microfono,
            dtype="int16",
            channels=1,
            callback=self._al_recibir,
        )

    def _al_recibir(self, datos, fotogramas, tiempo, estado):
        self._ultimo_bloque = time.monotonic()
        datos = bytes(datos)
        objetivo = min(nivel(datos) / 3000.0, 1.0)
        self.nivel = objetivo if objetivo > self.nivel else self.nivel * 0.7 + objetivo * 0.3
        if self._activo:
            if self._cola.full():
                try:
                    self._cola.get_nowait()  # se conserva el audio más reciente
                except queue.Empty:
                    pass
            self._cola.put_nowait(datos)

    def iniciar(self):
        self._ultimo_bloque = time.monotonic()
        self._flujo.start()

    def detener(self):
        flujo, self._flujo = self._flujo, None
        if flujo is not None:
            try:
                flujo.close()
            except sd.PortAudioError:
                pass  # al desconectarlo, el dispositivo puede haber desaparecido

    def _revisar_microfono(self):
        ahora = time.monotonic()
        if ahora < self._proxima_revision or ahora - self._ultimo_bloque < REVISAR_MICROFONO:
            return
        self._proxima_revision = ahora + REVISAR_MICROFONO
        self.detener()
        try:
            self._flujo = self._abrir_microfono()
            self.iniciar()
        except (sd.PortAudioError, OSError):
            self.detener()
        else:
            self.reanudar()

    def pausar(self):
        """Deja de escuchar."""
        self._activo = False

    def reanudar(self):
        """Vuelve a escuchar desde cero, olvidando lo que llegó mientras tanto
        (por ejemplo, la propia voz de Nova)."""
        self._devuelto = None
        while not self._cola.empty():
            self._cola.get_nowait()
        self._reconocedor.Reset()
        self._bloques.clear()
        self._olvidar_frase()
        self._activo = True

    @property
    def habla(self):
        """Ver __init__: si no cambia de un momento a otro, entre medias no se ha dicho nada."""
        return self._habla

    @property
    def voz(self):
        """Si no cambia de un momento a otro, entre medias no ha sonado nada (aunque Vosk retocara el texto).
        Sirve para saber si un repaso con Whisper empezado en una pausa ya tiene toda la frase."""
        return self._voz

    @property
    def pausada(self):
        """True si lleva un silencio corto en el audio: puede seguir
        hablando, pero ya se puede adelantar trabajo (como repasarla con Whisper)."""
        return self._quietos >= SILENCIO_CORTO

    def audio_parcial(self):
        """El audio de la frase que se está oyendo ahora mismo, desde que empezó
        (aproximado: a diferencia de una frase ya terminada, no se recorta por palabra)."""
        if not self._bloques:
            return b""
        base = self._bloques[0][0]
        inicio = max(self._inicio_frase, base) - base
        audio = b"".join(bloque for _, bloque in self._bloques)
        return audio[inicio * 2:]

    def devolver_bloque(self, datos):
        """Conserva el último bloque leído para procesarlo antes de los nuevos."""
        self._devuelto = datos

    def bloque(self, espera=0.1):
        """Devuelve el siguiente trozo de audio tal cual, sin pasarlo a texto (o None)."""
        self._revisar_microfono()
        if self._devuelto is not None:
            datos, self._devuelto = self._devuelto, None
            return datos
        try:
            return self._cola.get(timeout=espera)
        except queue.Empty:
            return None

    def escuchar(self, espera=0.1):
        """Procesa el audio pendiente.

        Devuelve ("final", Frase) al terminar una frase, ("parcial", texto)
        mientras se está hablando, o None si no ha llegado audio nuevo.
        """
        datos = self.bloque(espera)
        return None if datos is None else self.procesar(datos)

    def procesar(self, datos):
        self._bloques.append((self._muestras, datos))
        self._muestras += len(datos) // 2
        while self._bloques and self._muestras - self._bloques[0][0] > MEMORIA * self.tasa:
            self._bloques.popleft()

        if self._reconocedor.AcceptWaveform(datos):
            volumen = nivel(datos)
            if volumen > 0 and volumen >= 0.25 * self._pico:
                self._habla += 1          # el trozo que cierra la frase también puede traer voz
            if volumen > VOZ * self._pico:
                self._voz += 1
            return self._final(self._reconocedor.Result())
        parcial = json.loads(self._reconocedor.PartialResult())["partial"]
        if self._orden_completa(parcial, nivel(datos)):
            return self._final(self._reconocedor.FinalResult())
        return ("parcial", parcial)

    # --- Por dentro -------------------------------------------------------

    def _olvidar_frase(self):
        self._parcial = ""
        self._pico = 0.0
        self._quietos = 0
        self._inicio_frase = self._muestras

    def _orden_completa(self, parcial, volumen):
        """True si lo oído ya es una orden completa seguida de un silencio corto."""
        self._pico = max(self._pico, volumen)
        hay_voz = volumen > VOZ * self._pico
        cambio = parcial != self._parcial
        if hay_voz:
            self._voz += 1
        if cambio or (volumen > 0 and volumen >= 0.25 * self._pico):
            self._habla += 1           # se está hablando (o Vosk ha entendido algo más)
        self._quietos = 0 if hay_voz or not parcial else self._quietos + 1
        self._parcial = parcial
        if cambio or self._quietos < SILENCIO_CORTO or self.basta_con is None:
            return False
        basta = self.basta_con(parcial)
        # basta_con puede pedir más silencio (un número de trozos) si la orden aún puede seguir:
        # "baja el volumen..." "...al 30"
        return basta is True or (bool(basta) and self._quietos >= basta)

    def _final(self, crudo):
        resultado = json.loads(crudo)
        palabras = resultado.get("result", [])
        self._olvidar_frase()
        return ("final", Frase(resultado.get("text", ""), self._recortar(palabras),
                               [p.get("conf", 0.0) for p in palabras], self._habla, self._voz))

    def _recortar(self, palabras):
        """Devuelve solo el trozo de audio donde se ha hablado."""
        if not self._bloques:
            return b""
        base = self._bloques[0][0]
        if palabras:
            inicio = int((palabras[0]["start"] - MARGEN) * self.tasa)
            fin = int((palabras[-1]["end"] + MARGEN) * self.tasa)
        else:
            inicio, fin = base, self._muestras
        inicio = max(inicio, base) - base
        fin = min(fin, self._muestras) - base
        audio = b"".join(bloque for _, bloque in self._bloques)
        return audio[inicio * 2:max(inicio, fin) * 2]

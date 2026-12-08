"""El altavoz de Nova: reproduce su voz y sus sonidos sin quedarse bloqueado.

Así Nova puede seguir escuchando mientras habla (para que se le pueda cortar)
y la esfera puede latir al ritmo de lo que dice.
"""

import collections
import io
import threading
import time
import wave

import numpy as np
import sounddevice as sd

TASA = 22050          # la de las voces de Piper y los sonidos
FUNDIDO = 0.03        # segundos para bajar el volumen al cortarla (sin chasquido)
SILENCIO = 0.005      # por debajo de esto (de 0 a 1), la voz está callada


def a_tasa(x, tasa):
    """Cambia unas muestras float32 de su tasa a la del altavoz."""
    x = np.asarray(x, dtype=np.float32)
    if tasa == TASA or not len(x):
        return x
    return np.interp(np.arange(0, len(x), tasa / TASA), np.arange(len(x)), x).astype(np.float32)


class Remuestreo:
    """Como a_tasa, pero para un sonido que llega a trozos (la voz según se va creando): recuerda dónde
    se quedó, para que no haya saltos entre un trozo y el siguiente."""

    def __init__(self, tasa):
        self._paso = tasa / TASA
        self._resto = np.zeros(0, dtype=np.float32)   # lo último del trozo anterior, aún por usar
        self._t = 0.0                                 # dónde cae la próxima muestra, dentro de _resto

    def __call__(self, x):
        x = np.asarray(x, dtype=np.float32)
        if self._paso == 1.0:
            return x
        x = np.concatenate([self._resto, x])
        if len(x) < 2:
            self._resto = x
            return np.zeros(0, dtype=np.float32)
        posiciones = np.arange(self._t, len(x) - 1, self._paso)
        y = np.interp(posiciones, np.arange(len(x)), x).astype(np.float32)
        siguiente = self._t + len(posiciones) * self._paso
        corte = min(int(siguiente), len(x) - 1)
        self._resto, self._t = x[corte:], siguiente - corte
        return y


def wav_a_muestras(datos):
    """WAV en memoria -> muestras float32 mono a TASA."""
    with wave.open(io.BytesIO(datos)) as w:
        tasa, canales, ancho = w.getframerate(), w.getnchannels(), w.getsampwidth()
        crudo = w.readframes(w.getnframes())
    if ancho != 2:
        raise ValueError("Solo se admiten WAV de 16 bits")
    x = np.frombuffer(crudo, dtype=np.int16).astype(np.float32) / 32768.0
    if canales > 1:
        x = x.reshape(-1, canales).mean(axis=1)
    return a_tasa(x, tasa)


class _Pista:
    def __init__(self, muestras, es_voz, abierta=False):
        self.muestras = muestras
        self.posicion = 0
        self.es_voz = es_voz
        self.cortar = False
        # Abierta: le van a llegar más muestras (la voz según se va creando). Si se queda sin ellas,
        # suena silencio hasta que lleguen; no termina hasta que se cierra y suena todo.
        self.abierta = abierta
        # Muestras de silencio que ha tenido que poner mientras esperaba (pista abierta sin nada que sonar)
        self.deuda = 0
        self.terminada = threading.Event()


class Altavoz:
    def __init__(self, dispositivo=None):
        self._pistas = []
        self._cerrojo = threading.Lock()
        # (instante, volumen) de la voz que va saliendo, para saber cuánto eco esperar
        self._historial = collections.deque(maxlen=400)
        self.nivel = 0.0   # 0 a 1: lo fuerte que habla Nova ahora mismo (para la esfera)
        self._flujo = sd.OutputStream(samplerate=TASA, channels=1, dtype="float32",
                                      device=dispositivo, latency="low", callback=self._rellenar)
        self._flujo.start()

    # --- Lo que se llama desde fuera ---------------------------------------

    def reproducir(self, muestras, es_voz=False, abierta=False):
        """Empieza a sonar y vuelve enseguida. Devuelve la pista (para esperar o cortar).
        abierta=True: se le irán añadiendo más muestras con alargar(), y termina al cerrar_pista()."""
        pista = _Pista(np.asarray(muestras, dtype=np.float32), es_voz, abierta)
        with self._cerrojo:
            self._pistas.append(pista)
        return pista

    def alargar(self, pista, muestras):
        """Añade muestras al final de una pista abierta (si no la han cortado ya).

        Si mientras esperaba ya ha sonado silencio y lo que llega empieza callado (una pausa entre palabras),
        se quita de ahí ese mismo silencio: si no, con el ordenador ocupado la pausa sonaría dos veces."""
        muestras = np.asarray(muestras, dtype=np.float32)
        with self._cerrojo:
            if not pista.abierta or not len(muestras):
                return
            if pista.deuda:
                fuerte = np.flatnonzero(np.abs(muestras) > SILENCIO)
                # Se deja un poquito antes de la voz, que empiece suave
                callado = max(fuerte[0] - int(0.03 * TASA), 0) if len(fuerte) else len(muestras)
                muestras = muestras[min(pista.deuda, callado):]
                pista.deuda = 0
            # Lo que ya ha sonado se suelta: así añadir no cuesta más cuanto más larga es la pista
            pista.muestras = np.concatenate([pista.muestras[pista.posicion:], muestras])
            pista.posicion = 0

    def cerrar_pista(self, pista):
        """Ya no le llegarán más muestras: termina en cuanto suene lo que tiene."""
        with self._cerrojo:
            pista.abierta = False

    def cortar_voz(self):
        with self._cerrojo:
            for pista in self._pistas:
                if pista.es_voz:
                    pista.cortar = True

    def nivel_reciente(self, segundos=0.4):
        """Lo más fuerte que ha sonado la voz en el último momento (escala de 16 bits)."""
        limite = time.monotonic() - segundos
        return max((v for t, v in list(self._historial) if t >= limite), default=0.0)

    def cerrar(self):
        self._flujo.stop()
        self._flujo.close()

    # --- Lo que hace la tarjeta de sonido ----------------------------------

    def _rellenar(self, salida, fotogramas, tiempo, estado):
        mezcla = np.zeros(fotogramas, dtype=np.float32)
        voz = np.zeros(fotogramas, dtype=np.float32)
        with self._cerrojo:
            for pista in self._pistas:
                trozo = pista.muestras[pista.posicion:pista.posicion + fotogramas].copy()
                if pista.cortar:
                    largo = min(len(trozo), int(TASA * FUNDIDO))
                    trozo = trozo[:largo] * np.linspace(1.0, 0.0, largo, dtype=np.float32)
                    pista.posicion = len(pista.muestras)
                    pista.abierta = False
                else:
                    pista.posicion += len(trozo)
                    if pista.abierta and pista.es_voz:
                        pista.deuda += fotogramas - len(trozo)
                mezcla[:len(trozo)] += trozo
                if pista.es_voz:
                    voz[:len(trozo)] += trozo
                if pista.posicion >= len(pista.muestras) and not pista.abierta:
                    pista.terminada.set()
            self._pistas = [p for p in self._pistas if not p.terminada.is_set()]
        salida[:, 0] = np.clip(mezcla, -1.0, 1.0)

        volumen = float(np.sqrt(np.mean(voz * voz)))
        self._historial.append((time.monotonic(), volumen * 32768.0))
        # Sube rápido y baja despacio, para que la esfera no parpadee.
        objetivo = min(volumen / 0.12, 1.0)
        self.nivel = objetivo if objetivo > self.nivel else self.nivel * 0.85 + objetivo * 0.15

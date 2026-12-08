"""Voz clonada con Pocket TTS (Kyutai; pesos con licencia CC BY 4.0), sin internet.

A diferencia del imitador (que cambia el timbre de otra voz), Pocket TTS dice
cada frase directamente con la voz de una grabación: copia el timbre, la
entonación y el ritmo. Para que hable algo más ligera que la grabación, se le
da la grabación acelerada (sin cambiar el tono) y copia ese ritmo.

Cada idioma tiene su modelo y su tokenizer en modelos/pocket.
"""

import re
import threading
import time
from pathlib import Path

import numpy as np

CARPETA = Path(__file__).resolve().parent
CARPETA_MODELOS = CARPETA / "modelos" / "pocket"
IDIOMAS_POCKET = {
    "es": ("spanish", "Buenas tardes, soy Nova."),
    "en": ("english", "Good afternoon, I'm Nova."),
    "fr": ("french", "Bonjour, je suis Nova."),
    "de": ("german", "Guten Tag, ich bin Nova."),
    "it": ("italian", "Buongiorno, sono Nova."),
    "pt": ("portuguese", "Boa tarde, sou a Nova."),
    "nl": ("dutch", "Goedemiddag, ik ben Nova."),
}
CARPETA_HUELLAS = CARPETA / "voces" / "huellas"
HILOS = 4  # en este ordenador va más rápido con 4 núcleos que con 8
# Por debajo de esto (en el audio tal como sale del modelo), es silencio: se quita al principio y al final de
# cada frase. Al decirla a trozos aún no se sabe lo fuerte que será la frase entera, así que es un mínimo fijo.
SILENCIO_MINIMO = 0.0025
ANTES_DE_HABLAR = 0.03   # segundos de silencio que se dejan delante de cada frase
DESPUES_DE_HABLAR = 0.08  # y detrás


def acelerar(x, factor, tasa, trozo_ms=30, margen_ms=10):
    """Habla más rápido (factor > 1) o más despacio (< 1) sin cambiar el tono (método WSOLA)."""
    x = np.asarray(x, dtype=np.float32)
    if abs(factor - 1.0) < 1e-3 or len(x) == 0:
        return x
    N = int(tasa * trozo_ms / 1000) // 2 * 2   # largo de cada trozo
    H = N // 2                                 # cada cuánto se pega uno
    m = int(tasa * margen_ms / 1000)           # cuánto se puede mover para encajar bien
    ventana = np.hanning(N).astype(np.float32)
    xp = np.pad(x, (m, N + m + H))
    largo = int(len(x) / factor) + N
    y = np.zeros(largo + N, dtype=np.float32)
    pesos = np.zeros(largo + N, dtype=np.float32)
    anterior = None
    k, lectura = 0, 0.0
    while True:
        pos = int(round(lectura)) + m
        if pos + N + m > len(xp) or k * H + N > len(y):
            break
        if anterior is None:
            p = pos
        else:
            # Busca, cerca de donde toca leer, el trozo que mejor sigue al anterior.
            natural = xp[anterior + H: anterior + H + N]
            parecido = np.correlate(xp[pos - m: pos + m + N], natural, mode="valid")
            p = pos - m + int(np.argmax(parecido))
        y[k * H: k * H + N] += xp[p: p + N] * ventana
        pesos[k * H: k * H + N] += ventana
        anterior = p
        k += 1
        lectura += H * factor
    y = y / np.maximum(pesos, 1e-3)
    return y[:max(largo - N + H, 1)]


def _config_local(idioma="es"):
    """Usa los ajustes de ese idioma con los pesos y el tokenizer descargados."""
    import pocket_tts

    nombre, _ = IDIOMAS_POCKET[idioma]
    carpeta = CARPETA_MODELOS / nombre
    modelo = carpeta / "model.safetensors"
    tokenizer = carpeta / "tokenizer.json"
    for archivo in (modelo, tokenizer):
        if not archivo.is_file():
            raise FileNotFoundError(f"Falta {archivo}")
    original = Path(pocket_tts.__file__).parent / "config" / f"{nombre}.yaml"
    texto = original.read_text(encoding="utf-8")
    texto = re.sub(r"(?m)^weights_path_without_voice_cloning:.*\n", "", texto)
    texto = re.sub(r"(?m)^weights_path:.*$", f"weights_path: {modelo.as_posix()}", texto)
    texto = re.sub(r"(?m)^(\s*)tokenizer_path:.*$",
                   lambda c: f"{c.group(1)}tokenizer_path: {tokenizer.as_posix()}", texto)
    destino = carpeta / "config.yaml"
    if not destino.exists() or destino.read_text(encoding="utf-8") != texto:
        destino.write_text(texto, encoding="utf-8")
    return destino


class VozClonada:
    def __init__(self, ruta_grabacion, ritmo=1.2, idioma="es"):
        import torch
        from imitador import leer_audio, volumen_hablado
        from pocket_tts import TTSModel, export_model_state

        torch.set_num_threads(HILOS)
        self._torch = torch
        self._modelo = TTSModel.load_model(config=str(_config_local(idioma)))
        self.tasa = self._modelo.sample_rate
        self._cerrojo = threading.Lock()   # el modelo no puede decir dos frases a la vez

        grabacion = Path(ruta_grabacion)
        if not grabacion.is_absolute():
            grabacion = CARPETA / grabacion
        info = grabacion.stat()
        original = leer_audio(grabacion, self.tasa)
        self._nivel = volumen_hablado(original)   # habla igual de fuerte que la grabación

        # La voz aprendida se guarda para no tener que sacarla cada vez que arranca.
        huellas = CARPETA_HUELLAS if idioma == "es" else CARPETA_HUELLAS / idioma
        huellas.mkdir(parents=True, exist_ok=True)
        guardada = huellas / (
            f"pocket-{grabacion.stem}-{info.st_size}-{int(info.st_mtime)}-x{ritmo}".replace(" ", "_")
            + ".safetensors")
        if guardada.exists():
            self._estado = self._modelo.get_state_for_audio_prompt(guardada)
        else:
            rapida = acelerar(original, ritmo, self.tasa)
            self._estado = self._modelo.get_state_for_audio_prompt(torch.from_numpy(rapida).unsqueeze(0))
            export_model_state(self._estado, guardada)

        self.nombre = f"{grabacion.stem} (clonada con Pocket TTS)"
        self.firma = f"pocket-{grabacion.stem}-x{ritmo}"
        # Cuánto hay que subir el volumen para que hable como la grabación. Cada frase sale algo distinta (entre
        # 1,3 y 1,9): dicha entera se ajusta a ella; a trozos se usa la media de las últimas. Esta primera frase,
        # además, deja el modelo "en marcha": la primera que dice siempre tarda más.
        self._ganancia = 1.0
        saludo = IDIOMAS_POCKET[idioma][1]
        self._ganancia = self._ganancia_de(self._modelo.generate_audio(self._estado, saludo)
                                           .numpy().astype(np.float32).reshape(-1))

    def _recortar(self, y):
        """Cada frase trae medio segundo de silencio al final: se recorta para que no haya
        pausas largas entre frases (la pausa la pone quien junta las frases)."""
        sonido = np.where(np.abs(y) > 0.01 * np.abs(y).max())[0] if len(y) else []
        if len(sonido):
            y = y[max(sonido[0] - int(ANTES_DE_HABLAR * self.tasa), 0): sonido[-1] + int(DESPUES_DE_HABLAR * self.tasa)]
        return y

    def _ganancia_de(self, crudo):
        from imitador import volumen_hablado

        volumen = volumen_hablado(self._recortar(crudo)) if len(crudo) else 0.0
        return self._nivel / volumen if volumen > 0 else self._ganancia

    def _pulir(self, crudo):
        """Audio tal como sale del modelo -> la frase lista: sin silencios a los lados y con su volumen."""
        return np.clip(self._recortar(crudo) * self._ganancia_de(crudo), -0.99, 0.99).astype(np.float32)

    def mantener(self):
        """Crea el primer trozo de una frase corta y lo tira (unas 0,14 s), sin que suene ni se guarde nada: pasa
        por todo el modelo, y así Windows no lo saca de la RAM (ver Transcriptor.mantener). Si la voz está
        ocupada hablando, no hace nada: ya se está usando."""
        if not self._cerrojo.acquire(blocking=False):
            return
        try:
            alto = threading.Event()
            flujo = self._modelo.generate_audio_stream(self._estado, "Sí.", stop=alto)
            try:
                next(iter(flujo), None)
            finally:
                alto.set()
                for _ in flujo:      # que el modelo pare del todo antes de soltarlo
                    pass
        finally:
            self._cerrojo.release()

    def frase(self, texto):
        """Dice una frase. Devuelve float32 mono a self.tasa."""
        with self._cerrojo:
            y = self._modelo.generate_audio(self._estado, texto)
        return self._pulir(y.numpy().astype(np.float32).reshape(-1))

    def trozos(self, texto, parar=None):
        """Dice una frase a trozos, según se va creando: el primero sale en unos 0,2 s, mientras que la frase
        entera tarda de 1 a 4 s. Va dando float32 mono a self.tasa, sin el silencio de los lados (como frase()).

        Al terminar devuelve (return) la frase entera tal como la daría frase(), para guardarla; o None si se
        cortó a medias (parar: un threading.Event que, al ponerse, deja de crearla)."""
        antes = int(ANTES_DE_HABLAR * self.tasa)
        alto = threading.Event()
        with self._cerrojo:
            if parar is not None and parar.is_set():
                return None          # la cortaron mientras esperaba a que acabara la anterior: ni empezarla
            ganancia = self._ganancia
            flujo = self._modelo.generate_audio_stream(self._estado, texto, stop=alto)
            crudo = []           # todo lo creado, para la frase entera
            callado = np.zeros(0, dtype=np.float32)   # silencio aún sin dar: puede que sea el del final
            maximo = 0.0
            empezada = False
            try:
                for trozo in flujo:
                    if parar is not None and parar.is_set():
                        alto.set()
                        break
                    y = trozo.numpy().astype(np.float32).reshape(-1)
                    crudo.append(y)
                    maximo = max(maximo, float(np.abs(y).max())) if len(y) else maximo
                    umbral = max(0.01 * maximo, SILENCIO_MINIMO)
                    y = np.concatenate([callado, y])
                    fuerte = np.flatnonzero(np.abs(y) > umbral)
                    if not len(fuerte):
                        callado = y if empezada else y[-antes:]
                        continue
                    inicio = 0 if empezada else max(fuerte[0] - antes, 0)
                    empezada = True
                    callado = y[fuerte[-1] + 1:]
                    yield np.clip(y[inicio:fuerte[-1] + 1] * ganancia, -0.99, 0.99)
                else:
                    if empezada:
                        yield np.clip(callado[:int(DESPUES_DE_HABLAR * self.tasa)] * ganancia, -0.99, 0.99)
                    if crudo:
                        entera = np.concatenate(crudo)
                        self._ganancia = 0.7 * self._ganancia + 0.3 * self._ganancia_de(entera)
                        return self._pulir(entera)
                return None
            except Exception:
                # Si Pocket TTS falla a medias, su hilo de crear voz puede dar aún un paso (unos 60 ms) antes de
                # ver que tiene que parar: se le da tiempo, para que no coincida con la frase siguiente.
                alto.set()
                time.sleep(0.25)
                raise
            finally:
                # Si la cortan (o la dejan a medias), que el modelo pare del todo antes de soltarlo:
                # no puede crear dos frases a la vez.
                alto.set()
                try:
                    for _ in flujo:
                        pass
                except Exception:
                    time.sleep(0.25)

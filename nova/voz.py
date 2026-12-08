"""La voz de Nova: convierte texto en habla.

Puede usar dos tipos de voces, según lo que diga "voz" en config.json:
- Voces de Piper (más naturales, sin internet): "davefx", "sharvard hombre",
  "sharvard mujer", "ald" o "claude". Están en modelos/piper.
- Voces de Windows: "Pablo", "Laura" o "Helena".

Si "imitar_voz" apunta a una grabación (por ejemplo "voces/Voz 3.mp3"), la voz
elegida se convierte para sonar con el timbre de esa grabación (ver imitador.py).

Con "voz": "magpie", la lectura autorizada puede usar Magpie por internet.
El resto de las respuestas y el respaldo usan la voz del ordenador.

Con "voz": "pocket", Nova habla directamente con la voz de la grabación de
"imitar_voz" (Pocket TTS, ver clonador.py). Es la que más se parece. En ese caso
"velocidad" acelera la grabación que copia (1.2 = un poco más ligera). Si falla,
usa la voz de reserva: davefx imitando la misma grabación.
"""

import asyncio
import gc
import hashlib
import io
import os
import queue
import re
import threading
import tempfile
import wave
import winsound
from collections import OrderedDict
from pathlib import Path

from cifras import en_palabras   # la voz clonada no sabe leer cifras: "63 %" -> "sesenta y tres por ciento"
from clonador import HILOS, IDIOMAS_POCKET

CARPETA_PIPER = Path(__file__).resolve().parent / "modelos" / "piper"

# nombre en config.json -> (archivo del modelo, número de hablante, cómo se presenta)
VOCES_PIPER = {
    "davefx": ("es_ES-davefx-medium", None, "davefx (Piper, España)"),
    "sharvard hombre": ("es_ES-sharvard-medium", 0, "sharvard hombre (Piper, España)"),
    "sharvard mujer": ("es_ES-sharvard-medium", 1, "sharvard mujer (Piper, España)"),
    "ald": ("es_MX-ald-medium", None, "ald (Piper, México)"),
    "claude": ("es_MX-claude-high", None, "claude (Piper, México)"),
}
PIPER_POR_IDIOMA = {
    "ru": ("ru_RU-irina-medium", None, "Irina (Piper, ruso)"),
    "hi": ("hi_IN-priyamvada-medium", None, "Priyamvada (Piper, hindi)"),
}
IDIOMAS_ADICIONALES = (IDIOMAS_POCKET.keys() | PIPER_POR_IDIOMA.keys()) - {"es"}

# Más variación en la entonación y el ritmo que los ajustes de fábrica: suena menos robótica.
ENTONACION = {"noise_scale": 0.667, "noise_w_scale": 0.8}
PAUSA_ENTRE_FRASES = 0.25  # segundos


def _buscar_modelo_piper(archivo):
    encontrados = list(CARPETA_PIPER.rglob(f"{archivo}.onnx")) if CARPETA_PIPER.exists() else []
    return encontrados[0] if encontrados else None


class _VozPiper:
    def __init__(self, nombre_voz, velocidad, idioma="es"):
        from piper_tts import PiperVoice, SynthesisConfig

        self._idioma = idioma
        if idioma == "es":
            archivo, hablante, self.nombre = VOCES_PIPER[nombre_voz]
        else:
            archivo, hablante, self.nombre = PIPER_POR_IDIOMA[idioma]
        modelo = _buscar_modelo_piper(archivo)
        if modelo is None:
            raise FileNotFoundError(f"No está descargada la voz {nombre_voz}")
        self._voz = PiperVoice.load(modelo)
        self.ritmo = 1.0 / max(velocidad, 0.1)   # más de 1: más despacio
        comunes = dict(speaker_id=hablante, sentence_silence=PAUSA_ENTRE_FRASES, **ENTONACION)
        self._ajustes = SynthesisConfig(length_scale=self.ritmo, **comunes)
        self._ajustes_normales = SynthesisConfig(**comunes)
        # Lo que cambia el timbre (para no reutilizar huellas sacadas con otros ajustes)
        self.firma = "{}-n{noise_scale}-w{noise_w_scale}".format(nombre_voz, **ENTONACION)

    def a_audio(self, texto, ritmo_normal=False):
        # Piper lee la v de "Nova" tan suave que suena "Nuova": se le dan los sonidos con una b clara.
        # (La puntuación de detrás va dentro de los corchetes; si no, Piper se la come.)
        if self._idioma == "es":
            texto = re.sub(r"\bNova\b([,;:.!?]*)", r"[[ nˈoba\1 ]]", texto, flags=re.IGNORECASE)
        memoria = io.BytesIO()
        with wave.open(memoria, "wb") as wav:
            self._voz.synthesize_wav(texto, wav, syn_config=self._ajustes_normales if ritmo_normal else self._ajustes)
        return memoria.getvalue()


class _VozWindows:
    def __init__(self, nombre_voz, velocidad, tono):
        from winrt.windows.media.speechsynthesis import SpeechSynthesizer

        self._sintetizador = SpeechSynthesizer()
        voces = list(SpeechSynthesizer.all_voices)
        elegida = next((v for v in voces if nombre_voz.lower() in v.display_name.lower()), None)
        if elegida is None:
            # Si no está la voz pedida, usa la primera en español que haya.
            elegida = next((v for v in voces if v.language.lower().startswith("es")), None)
        if elegida is not None:
            self._sintetizador.voice = elegida
        self.nombre = self._sintetizador.voice.display_name
        self.ritmo = 1.0 / max(velocidad, 0.1)
        self.firma = f"{nombre_voz}-t{tono}"
        try:
            self._sintetizador.options.speaking_rate = velocidad
            self._sintetizador.options.audio_pitch = tono
        except Exception:
            pass  # Versiones antiguas de Windows no permiten cambiarlo.

    async def _a_audio(self, texto):
        from winrt.windows.storage.streams import DataReader

        flujo = await self._sintetizador.synthesize_text_to_stream_async(texto)
        lector = DataReader(flujo.get_input_stream_at(0))
        await lector.load_async(flujo.size)
        return bytes(lector.read_buffer(flujo.size))

    def a_audio(self, texto, ritmo_normal=False):
        return asyncio.run(self._a_audio(texto))


CARPETA = Path(__file__).resolve().parent
CARPETA_OPENVOICE = CARPETA / "modelos" / "openvoice" / "converter"
CARPETA_HUELLAS = CARPETA / "voces" / "huellas"
CARPETA_CACHE = CARPETA / "voces" / "frases"

# Frases que dice la voz base para sacar la huella de su timbre
FRASES_MUESTRA = [
    "Buenas tardes. Soy Nova, su asistente personal.",
    "Abriendo Spotify. Aquí tiene sus descargas.",
    "Son las seis y media de la tarde. ¿En qué puedo ayudarle?",
    "Disculpe, todavía no sé hacer eso, pero pronto aprenderé.",
    "Hoy es viernes, cuatro de diciembre de dos mil veintiséis.",
    "Por supuesto. Prepararé sus apuntes y pondré algo de música.",
    "Le contaría un chiste sobre la memoria, pero lo he olvidado.",
    "Buscando recetas de pasta en YouTube. Un momento, por favor.",
    "Funcionando a la perfección, gracias por preguntar.",
    "Muy bien. Llámeme cuando me necesite. Que tenga un buen día.",
]
MUESTRAS_POR_IDIOMA = {
    "es": FRASES_MUESTRA,
    "ru": (
        "Добрый вечер.", "Чем я могу вам помочь?", "Сейчас посмотрю.",
        "Ваши заметки готовы.", "Сегодня хорошая погода.",
        "Я включу музыку.", "Желаю вам приятного дня.",
    ),
    "hi": (
        "नमस्कार।", "मैं आपकी क्या मदद कर सकती हूँ?", "कृपया थोड़ा इंतज़ार कीजिए।",
        "आपके नोट्स तैयार हैं।", "आज मौसम अच्छा है।", "मैं संगीत चला रही हूँ।",
        "आपका दिन शुभ हो।",
    ),
}

# Quien llama a frase() ya pone 0,15 s entre frases; con esto quedan las de PAUSA_ENTRE_FRASES.
PAUSA_YA_PUESTA = 0.15


# Si la voz clonada (Pocket TTS) no carga: (voz de Piper, velocidad) para imitar la misma grabación.
VOZ_DE_RESERVA = ("davefx", 0.76)


def _archivo_de(carpeta, texto):
    return carpeta / (hashlib.sha1(texto.encode("utf-8")).hexdigest()[:16] + ".wav")


def _carpeta_frases(idioma, firma):
    # Las frases españolas ya guardadas siguen en su carpeta original.
    raiz = CARPETA_CACHE if idioma == "es" else CARPETA_CACHE / idioma
    carpeta = raiz / firma.replace(" ", "_")
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def _guardar(archivo, y, tasa):
    """Se escribe aparte y luego se cambia el nombre: si se apaga a medias, no queda una frase rota guardada."""
    from imitador import float_a_wav

    temporal = None
    try:
        with tempfile.NamedTemporaryFile(dir=archivo.parent, suffix=".tmp", delete=False) as salida:
            temporal = Path(salida.name)
            salida.write(float_a_wav(y, tasa))
        os.replace(temporal, archivo)
    except OSError:
        if temporal is not None:
            temporal.unlink(missing_ok=True)


def _leer_guardada(archivo, tasa):
    """La frase guardada, o None si no está (o está rota: entonces se borra y se vuelve a crear)."""
    from imitador import wav_a_float

    if not archivo.exists():
        return None
    try:
        y = wav_a_float(archivo.read_bytes(), tasa)
        if len(y):
            return y
    except (OSError, EOFError, wave.Error, ValueError):
        pass
    archivo.unlink(missing_ok=True)
    return None


def _guardada_o_nueva(carpeta, texto, tasa, crear):
    """Las frases ya dichas se guardan en `carpeta`: la segunda vez salen al instante."""
    archivo = _archivo_de(carpeta, texto)
    y = _leer_guardada(archivo, tasa)
    if y is not None:
        return y
    y = crear(texto)
    _guardar(archivo, y, tasa)
    return y


class _Clonacion:
    """Voz clonada con Pocket TTS (ver clonador.py)."""

    def __init__(self, ruta_grabacion, ritmo, idioma="es"):
        import numpy as np
        from clonador import VozClonada

        self._np = np
        self._voz = VozClonada(ruta_grabacion, ritmo, idioma)
        self.tasa = self._voz.tasa
        self.nombre = self._voz.nombre
        self._pausa = np.zeros(int(self.tasa * max(PAUSA_ENTRE_FRASES - PAUSA_YA_PUESTA, 0)), dtype=np.float32)
        self._cache = _carpeta_frases(idioma, self._voz.firma)

    def frase(self, texto):
        """Dice una frase con la voz clonada. Devuelve float32 a self.tasa, con la pausa de después."""
        y = _guardada_o_nueva(self._cache, texto, self.tasa, self._voz.frase)
        return self._np.concatenate([y, self._pausa])

    def trozos(self, texto, parar=None):
        """Como frase(), pero a trozos según se va creando (el primero sale en unos 0,2 s). Si ya estaba
        guardada, sale de una vez. Al terminar la guarda para la próxima vez (si no la han cortado)."""
        archivo = _archivo_de(self._cache, texto)
        guardada = _leer_guardada(archivo, self.tasa)
        if guardada is not None:
            yield self._np.concatenate([guardada, self._pausa])
            return
        entera = yield from self._voz.trozos(texto, parar)
        if entera is None:
            return                        # cortada a medias: ni pausa ni se guarda
        _guardar(archivo, entera, self.tasa)
        yield self._pausa

    def mantener(self):
        self._voz.mantener()


class _Imitacion:
    """Hace que la voz base suene con el timbre de una grabación."""

    def __init__(self, ruta_grabacion, motor, idioma="es"):
        import numpy as np
        import torch
        from imitador import Imitador, leer_audio, volumen_hablado, wav_a_float

        self._np, self._torch = np, torch
        self._imitador = (Imitador(CARPETA_OPENVOICE) if idioma == "es"
                          else Imitador(CARPETA_OPENVOICE, hilos=HILOS))
        tasa = self._imitador.tasa
        grabacion = Path(ruta_grabacion)
        if not grabacion.is_absolute():
            grabacion = CARPETA / grabacion
        info = grabacion.stat()
        CARPETA_HUELLAS.mkdir(parents=True, exist_ok=True)

        # Las huellas se guardan para no calcularlas cada vez que arranca.
        de_la_grabacion = f"{grabacion.stem}-{info.st_size}-{int(info.st_mtime)}"
        self._destino = torch.from_numpy(self._guardado(
            f"destino-{de_la_grabacion}",
            lambda: self._imitador.huella(leer_audio(grabacion, tasa)).numpy()))
        frases = MUESTRAS_POR_IDIOMA[idioma]
        self._origen = torch.from_numpy(self._guardado(
            f"origen-{motor.firma}-{len(frases)}frases",
            lambda: self._imitador.huella(
                [wav_a_float(motor.a_audio(f, ritmo_normal=True), tasa) for f in frases]).numpy()))
        # Lo fuerte que habla la grabación: la voz imitada sale con el mismo volumen.
        self._nivel = float(self._guardado(
            f"nivel-{de_la_grabacion}",
            lambda: np.array(volumen_hablado(leer_audio(grabacion, tasa)))))
        self.nombre = grabacion.stem
        self.tasa = tasa
        self._motor = motor
        self._pausa = np.zeros(int(tasa * max(PAUSA_ENTRE_FRASES - PAUSA_YA_PUESTA, 0)), dtype=np.float32)
        # Frases ya imitadas: la segunda vez salen al instante.
        self._cache = _carpeta_frases(idioma, f"{motor.firma}-r{motor.ritmo:.2f}-{grabacion.stem}")

    def _guardado(self, nombre, calcular):
        archivo = CARPETA_HUELLAS / (nombre.replace(" ", "_") + ".npy")
        if archivo.exists():
            return self._np.load(archivo)
        valor = self._np.asarray(calcular())
        self._np.save(archivo, valor)
        return valor

    def _convertir(self, x):
        from imitador import volumen_hablado

        np = self._np
        y = self._imitador.convertir(x, self._origen, self._destino)
        y = y * (self._nivel / volumen_hablado(y))
        return np.clip(y, -0.99, 0.99).astype(np.float32)

    def frase(self, texto):
        """Dice una frase con la voz imitada. Devuelve float32 a self.tasa, con la pausa de después."""
        from imitador import wav_a_float

        y = _guardada_o_nueva(self._cache, texto, self.tasa,
                              lambda t: self._convertir(wav_a_float(self._motor.a_audio(t), self.tasa)))
        return self._np.concatenate([y, self._pausa])

    def aplicar(self, datos_wav):
        from imitador import float_a_wav, wav_a_float

        return float_a_wav(self._convertir(wav_a_float(datos_wav, self.tasa)), self.tasa)


def partir_en_frases(texto):
    """'Abriendo Spotify. ¿Algo más?' -> ['Abriendo Spotify.', '¿Algo más?']"""
    return [p for p in re.split(r"(?<=[.!?;:])\s+", texto.strip()) if p]


def _fragmentos_magpie(texto, limite):
    for frase in partir_en_frases(en_palabras(texto)):
        palabras, longitud = [], 0
        for palabra in frase.split():
            if palabras and longitud + 1 + len(palabra) > limite:
                yield " ".join(palabras)
                palabras, longitud = [], 0
            longitud += len(palabra) + bool(palabras)
            palabras.append(palabra)
        if palabras:
            yield " ".join(palabras)


# Además del español, como mucho estos idiomas a la vez en memoria (cada voz de Pocket TTS ocupa unos cientos
# de MB y la IA gratis ya ocupa 3 GB): al cargar otro, se suelta el que lleve más tiempo sin usarse.
MAX_IDIOMAS_CARGADOS = 2
# Los que van primero (el usuario pidió dar prioridad al español y al inglés): no cuentan para ese máximo y no se
# sueltan nunca.
IDIOMAS_SIEMPRE_CARGADOS = ("en",)


class Voz:
    def __init__(self, nombre_voz="Pablo", velocidad=1.0, tono=1.0, imitar=None):
        clave = " ".join(nombre_voz.lower().split())
        self._magpie = None
        if clave == "magpie":
            import magpie_tts

            if magpie_tts.disponible():
                self._magpie = magpie_tts
            else:
                print("\n  (Falta NVIDIA_API_KEY para Magpie. Uso la voz del ordenador.)")
            clave = nombre_voz = "pocket" if imitar else VOZ_DE_RESERVA[0]
        self._motor = None
        self._imitacion = None   # la voz que suena como la grabación (clonada o imitada)
        # Los otros idiomas: se cargan la primera vez que se piden (ver preparar_idioma), con la misma grabación.
        self._imitar, self._velocidad = imitar, velocidad
        self._otros = OrderedDict()   # idioma -> voz cargada, la usada hace más tiempo primero
        self._cargando = {}           # idioma -> threading.Event que se pone al acabar de cargar
        self._fallidos = set()        # idiomas que no se han podido cargar: van con la voz española
        self._cerrojo_idiomas = threading.Lock()
        if clave == "pocket":
            try:
                if not imitar:
                    raise ValueError('falta "imitar_voz" en config.json')
                self._imitacion = _Clonacion(imitar, velocidad)
                self.nombre = self._nombre_con_respaldo(self._imitacion.nombre)
                return
            except Exception as error:
                clave, velocidad = VOZ_DE_RESERVA
                print(f"\n  (No he podido cargar la voz clonada: {error}. Uso la de reserva, {clave} imitada.)")
        if clave in VOCES_PIPER:
            try:
                self._motor = _VozPiper(clave, velocidad)
            except Exception as error:
                print(f"\n  (No he podido cargar la voz {nombre_voz}: {error}. Uso una de Windows.)")
        if self._motor is None:
            clave = "Pablo" if clave in VOCES_PIPER else nombre_voz
            self._motor = _VozWindows(clave, velocidad, tono)
        self.nombre = self._motor.nombre

        if imitar:
            try:
                self._imitacion = _Imitacion(imitar, self._motor)
                self.nombre = f"{self._imitacion.nombre} (imitada sobre {self._motor.nombre})"
            except Exception as error:
                print(f"\n  (No he podido imitar la voz de {imitar}: {error}. Uso {self._motor.nombre}.)")
        self.nombre = self._nombre_con_respaldo(self.nombre)

    def _nombre_con_respaldo(self, nombre_local):
        if self._magpie is None:
            return nombre_local
        return f"{nombre_local} (Magpie disponible para lecturas autorizadas)"

    def a_audio(self, texto):
        """Devuelve el habla como un archivo WAV en memoria."""
        texto = en_palabras(texto)
        if self._motor is None:   # voz clonada
            from imitador import float_a_wav

            return float_a_wav(self._imitacion.frase(texto), self._imitacion.tasa)
        datos = self._motor.a_audio(texto)
        if self._imitacion is not None:
            datos = self._imitacion.aplicar(datos)
        return datos

    def mantener(self):
        """Usa un momento las voces clonadas cargadas (la española y las de otros idiomas), sin que suene nada,
        para que Windows no las saque de la RAM (ver VozClonada.mantener). Las demás voces no lo necesitan."""
        with self._cerrojo_idiomas:
            voces = [self._imitacion, *self._otros.values()]
        for voz in voces:
            if isinstance(voz, _Clonacion):
                voz.mantener()

    # --- Otros idiomas -------------------------------------------------------------------------

    def preparar_idioma(self, idioma):
        """Empieza a cargar la voz de ese idioma en segundo plano (unos segundos) y vuelve enseguida."""
        if idioma == "es" or idioma not in IDIOMAS_ADICIONALES or not self._imitar:
            return
        with self._cerrojo_idiomas:
            if idioma in self._otros or idioma in self._cargando or idioma in self._fallidos:
                return
            self._cargando[idioma] = threading.Event()
        threading.Thread(target=self._cargar_idioma, args=(idioma,), name=f"voz {idioma}", daemon=True).start()

    def idioma_listo(self, idioma):
        """True si ya puede hablar en ese idioma sin esperar (el español siempre lo está)."""
        return idioma == "es" or idioma not in IDIOMAS_ADICIONALES or idioma in self._otros or idioma in self._fallidos

    def _cargar_idioma(self, idioma):
        try:
            if idioma in IDIOMAS_POCKET:
                voz = _Clonacion(self._imitar, self._velocidad, idioma)
            else:   # ruso e hindi: Piper con el timbre de la grabación (OpenVoice)
                voz = _Imitacion(self._imitar, _VozPiper(idioma, 1.0, idioma), idioma)
            with self._cerrojo_idiomas:
                self._otros[idioma] = voz
                sueltos = [i for i in self._otros if i not in IDIOMAS_SIEMPRE_CARGADOS]   # el más viejo primero
                for viejo in sueltos[:max(0, len(sueltos) - MAX_IDIOMAS_CARGADOS)]:
                    del self._otros[viejo]
                    print(f"\r  (Suelto la voz en «{viejo}» para ahorrar memoria)", flush=True)
            gc.collect()
        except Exception as error:
            print(f"\r  (No he podido cargar la voz en «{idioma}»: {error}. Hablaré con la española.)", flush=True)
            with self._cerrojo_idiomas:
                self._fallidos.add(idioma)
        finally:
            with self._cerrojo_idiomas:
                self._cargando.pop(idioma).set()

    def _voz_de(self, idioma):
        """La voz cargada de ese idioma (espera si se está cargando), o None para usar la española."""
        if idioma == "es" or idioma not in IDIOMAS_ADICIONALES or not self._imitar:
            return None
        self.preparar_idioma(idioma)
        evento = self._cargando.get(idioma)
        if evento is not None:
            evento.wait()
        with self._cerrojo_idiomas:
            voz = self._otros.get(idioma)
            if voz is not None:
                self._otros.move_to_end(idioma)   # usada ahora: la última en soltarse
            return voz

    # --- Hablar ---------------------------------------------------------------------------------

    def trozos_respuesta(self, texto, parar=None, idioma="es", *, permitir_nube=False):
        """Una respuesta completa a la tasa del altavoz, con pausas entre frases.

        Magpie se usa solo para lecturas en español que el usuario haya autorizado.
        Si falla, la frase pendiente y las siguientes se leen con la voz local.
        """
        import numpy as np
        from altavoz import Remuestreo, TASA, a_tasa

        magpie = self._magpie if permitir_nube and idioma == "es" else None
        fragmentos = _fragmentos_magpie(texto, magpie.MAX_CARACTERES) if magpie else partir_en_frases(texto)
        pausa = np.zeros(int(PAUSA_YA_PUESTA * TASA), dtype=np.float32)
        for indice, fragmento in enumerate(fragmentos):
            if parar is not None and parar.is_set():
                return
            if indice:
                yield pausa, TASA
            if magpie is not None:
                try:
                    muestras = magpie.muestras(fragmento, parar)
                except magpie.MagpieError as error:
                    if parar is not None and parar.is_set():
                        return
                    print(f"\r  ({error} Uso la voz del ordenador para el resto.)", flush=True)
                    magpie = None
                else:
                    if muestras is None or (parar is not None and parar.is_set()):
                        return
                    yield a_tasa(muestras, magpie.TASA_POR_DEFECTO), TASA
                    continue
            if parar is not None and parar.is_set():
                return
            remuestreo = None
            for muestras, tasa in self.trozos(fragmento, parar, idioma):
                if parar is not None and parar.is_set():
                    return
                remuestreo = remuestreo or Remuestreo(tasa)
                yield remuestreo(muestras), TASA

    def trozos(self, frase, parar=None, idioma="es"):
        """Una frase a trozos, cada uno como (muestras float32 mono, tasa), según se va creando: con la voz
        clonada el primero sale enseguida, en vez de esperar a tener la frase entera (1 a 4 s). Con las
        demás voces sale de una vez. Trae la pausa de después incluida, como muestras().
        parar: un threading.Event; si se pone, deja de crearla.
        idioma: "es", "en", "fr", "de", "it", "pt", "nl", "ru" o "hi". Fuera del español, la frase ya debe
        traer los números en palabras."""
        otra = self._voz_de(idioma)
        if isinstance(otra, _Clonacion):
            for y in otra.trozos(frase, parar):
                yield y, otra.tasa
            return
        if otra is not None:
            yield otra.frase(frase), otra.tasa
            return
        if isinstance(self._imitacion, _Clonacion):
            tasa = self._imitacion.tasa
            for y in self._imitacion.trozos(en_palabras(frase), parar):
                yield y, tasa
            return
        yield self.muestras(frase)

    def muestras(self, frase, idioma="es"):
        """Una frase como (muestras float32 mono, tasa), sea cual sea la voz.
        Con voz imitada usa las frases ya guardadas y trae la pausa de después incluida."""
        otra = self._voz_de(idioma)
        if otra is not None:
            return otra.frase(frase), otra.tasa
        frase = en_palabras(frase)
        if self._imitacion is not None:
            return self._imitacion.frase(frase), self._imitacion.tasa
        import numpy as np

        with wave.open(io.BytesIO(self._motor.a_audio(frase))) as w:
            tasa, canales = w.getframerate(), w.getnchannels()
            x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        if canales > 1:
            x = x.reshape(-1, canales).mean(axis=1)
        return x, tasa

    def decir(self, texto):
        """Habla y espera a terminar."""
        if self._imitacion is None:
            winsound.PlaySound(self.a_audio(texto), winsound.SND_MEMORY)
            return
        self._decir_por_frases(texto)

    def _decir_por_frases(self, texto):
        """Con voz imitada o clonada: mientras suena una frase, prepara la siguiente."""
        import numpy as np
        import sounddevice as sd

        frases = partir_en_frases(en_palabras(texto))
        listas = queue.Queue()

        def preparar():
            for f in frases:
                try:
                    listas.put(self._imitacion.frase(f))
                except Exception:
                    listas.put(None)
            listas.put(StopIteration)

        threading.Thread(target=preparar, daemon=True).start()
        pausa = np.zeros(int(self._imitacion.tasa * PAUSA_YA_PUESTA), dtype=np.float32)
        while True:
            audio = listas.get()
            if audio is StopIteration:
                break
            if audio is None:
                continue
            sd.play(np.concatenate([audio, pausa]), self._imitacion.tasa)
            sd.wait()

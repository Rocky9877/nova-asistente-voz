"""Transcriptor preciso: pasa a texto una frase ya grabada con Whisper (sin internet)."""

import hashlib
import math
import re
import threading
from difflib import SequenceMatcher
from functools import lru_cache

import faster_whisper.transcribe as _whisper_por_dentro
import numpy as np
from faster_whisper import WhisperModel

from comun import normalizar

# Frases que Whisper a veces "se inventa" cuando solo hay ruido.
ALUCINACIONES = ("amara org", "subtitulos", "suscribete", "gracias por ver", "gracias por su atencion")
# Solo palabras. Las frases de ejemplo reaparecían enteras cuando Whisper oía ruido.
PALABRAS_FIJAS = ("Nova", "Classroom", "Chrome", "insti", "Física", "Historia", "Bachillerato",
                 "Segundo", "YouTube", "Spotify", "Google", "WhatsApp",
                 "Discord", "Telegram", "Instagram", "TikTok", "ChatGPT", "GitHub",
                 "Netflix", "Twitch", "Canva", "Duolingo", "Outlook", "Wallapop", "Excel", "PowerPoint")
IGNORAR_EN_PISTA = {"abre", "abrir", "busca", "escribe", "para", "aplicacion", "windows", "microsoft",
                   "configuracion", "centro", "explorador", "archivos", "ayuda", "traductor"}
PISTA = ", ".join(PALABRAS_FIJAS) + "."


@lru_cache(maxsize=8)
def crear_pista(apps=(), webs=(), aprendidas=()):
    """El glosario fijo y hasta tres palabras de cada fuente, sin repetirlas."""
    palabras = {normalizar(p): p for p in PALABRAS_FIJAS}
    nombres_aprendidos = [m[1] for orden in aprendidas if (m := re.fullmatch(r"abre (.{4,36})", orden, re.I))]
    for nombres in (nombres_aprendidos, webs, apps):
        limite = len(palabras) + 3
        for nombre in nombres:
            for palabra in re.findall(r"[^\W\d_]{4,20}", nombre):
                clave = normalizar(palabra)
                if clave and clave not in IGNORAR_EN_PISTA:
                    palabras.setdefault(clave, palabra)
                if len(palabras) >= limite:
                    break
            if len(palabras) >= limite:
                break
    return ", ".join(palabras.values()) + "."

# Whisper siempre analiza 30 segundos de audio, aunque la frase dure 2: rellena el resto con silencio.
# Analizando 10 s (o lo que dure la frase, si es más larga) el modelo "small" tarda 0,8 s en vez de 3,
# y acierta igual. Con menos de 10 s tarda aún menos, pero se equivoca más.
VENTANA_MINIMA = 10   # segundos
# Con la ventana corta, a veces repite la frase sin parar: se le pone un tope según lo que dura el audio.
PIEZAS_POR_SEGUNDO = 8
SILENCIO = 200 / 32768   # por debajo de este pico, no hay voz
_rellenar_hasta_30_s = _whisper_por_dentro.pad_or_trim
_ventana = threading.local()


def _rellenar_justo(array, length=3000, *, axis=-1):
    return _rellenar_hasta_30_s(array, getattr(_ventana, "fotogramas", length), axis=axis)


_whisper_por_dentro.pad_or_trim = _rellenar_justo


PISTA_OTROS_IDIOMAS = "Nova, YouTube, Spotify, Google, WhatsApp."
# En ruso e hindi cada palabra ocupa muchas más piezas que en español: sin esto, la frase salía cortada
PIEZAS_POR_LETRA = {"ru": 3, "hi": 5}
# Cómo elige el idioma (2026-12-06; el usuario pidió dar prioridad al español y al inglés):
# - Lo que cree Whisper de cada idioma se multiplica por su peso: español 3, inglés 2, los demás 1, y el idioma en
#   que ya se está hablando con Nova, el doble.
# - Otro idioma que no sea español solo si así pasa del 60 %, o si casi seguro que no es español (menos del 10 %).
# Probado con 98 frases españolas reales y 45 en otros idiomas dichas con la voz de Nova (como un hispanohablante
# que habla inglés): ninguna española se toma por otro idioma (con la regla de antes, 4), el inglés se acierta a la
# primera en 16 de 18 (los fallos: "No." suelto y una pregunta dudosa) y en 18 de 18 si ya se habla en inglés. A
# cambio, en francés, italiano u holandés, si Whisper duda, entiende español (18 de 27 bien).
SEGURO_DE_OTRO_IDIOMA = 0.6
POCO_ESPANOL = 0.1
PESOS = {"es": 3.0, "en": 2.0}
PESO_CONVERSACION = 2.0
INDICIOS_ES = {
    "abre", "abuela", "ahora", "claro", "como", "correo", "cual", "cuenta", "de", "dime", "donde", "el", "en",
    "duerme", "entra", "entran", "es", "escucha", "escribe", "espero", "esta", "estan", "estoy", "fisica", "gracias",
    "hace", "huele", "ingles", "la", "las", "llama", "los", "nombre", "ordenador", "pantalla", "pescado", "poder",
    "pon", "puedes", "que",
    "quiero", "segundo", "tareas", "tengo", "una", "vale", "vamos",
}
PALABRAS_COMPARTIDAS = {"de", "el", "en", "es", "la", "que", "una"}
MARCA_CORREO = {"arroba", "aroba", "arrova"}
FRASES_ES_CORTAS = re.compile(r"(?:si si(?: si)?|(?:nova|nueva|no va) (?:duerme|apagate|callate|escucha|despierta)|"
                             r"(?:abre|abreme|entran?) (?:en )?(?:whatsapp|classroom|chrome|spotify|youtube)|"
                             r"(?:espero|quiero|puedo) poder(?: \w+)?)")
PALABRAS_INGLESAS = {"and", "are", "called", "do", "english", "enter", "is", "it", "listen", "look", "of",
                    "the", "this", "understand", "what", "you"}


def _indicios_espanol(vosk, confianzas):
    palabras = normalizar(vosk).split()
    indicios = INDICIOS_ES.intersection(palabras)
    firmes = {p for p, confianza in zip(palabras, confianzas) if p in indicios and confianza >= 0.75}
    return indicios, firmes


def _testigo_espanol(vosk, indicios, firmes):
    propias = indicios - PALABRAS_COMPARTIDAS
    if propias and (len(firmes) >= 2 or (firmes and len(indicios) >= 3) or "pescado" in firmes):
        return True
    return bool(FRASES_ES_CORTAS.fullmatch(normalizar(vosk)))


def revisar_idioma(texto, idioma, actual, vosk, confianzas=(), probables=None):
    """Vosk sirve de segunda opinión cuando la conversación estaba en español."""
    if actual != "es" or idioma == "es" or not vosk:
        return False
    indicios, firmes = _indicios_espanol(vosk, confianzas)
    if _testigo_espanol(vosk, indicios, firmes):
        return True
    palabras = _palabras_sin_nombre(texto, idioma)
    corto = sum(len(p) >= 2 for p in palabras) < 5
    limite = 0.97 if indicios else 0.90
    if idioma == "en" and (re.search(r"\b(?:pescao|pescado|español)\b", texto, flags=re.I)
                           or (corto and (probables or {}).get("en", 0) < limite)):
        return True
    return False


def ajustar_espanol(texto, vosk="", confianzas=()):
    """Corrige nombres propios y rescata una cola de Vosk que encaje con lo ya escrito."""
    if not texto:
        return texto
    dicho = normalizar(texto)
    rapido = normalizar(vosk)
    if dicho == "yes" and rapido in {"si", "y es"}:
        return "Sí."
    if re.fullmatch(r"va[bv]ri chrome", dicho) and rapido.endswith((" crown", " chrome", " cromo")):
        return "Abre Chrome."

    palabras = dicho.split()
    testigo = rapido.split()
    if len(testigo) > len(palabras) and len(confianzas) == len(testigo):
        # La coincidencia tiene que llegar al final de Whisper. Así no se pega una cola de otra frase.
        bloque = next((b for b in reversed(SequenceMatcher(None, palabras, testigo, autojunk=False).get_matching_blocks())
                       if b.size >= 2 and b.a + b.size == len(palabras)), None)
        if bloque:
            corte = bloque.b + bloque.size
            cola = testigo[corte:]
            faltan = set(cola) - set(palabras)
            correo = MARCA_CORREO.intersection(cola) and "@" not in texto and not MARCA_CORREO.intersection(palabras)
            if (len(faltan) >= 3 or correo) and sum(confianzas[corte:]) / len(cola) >= 0.76:
                texto = texto.rstrip(" .!?…") + " " + " ".join(cola) + "."
    texto = re.sub(r"\bclafrum\b", "Classroom", texto, flags=re.I)
    if re.search(r"\b(?:abre|abrir|ábreme|entra|accede|cierra|navegador|perfil|cuenta)\b", texto, flags=re.I):
        texto = re.sub(r"\bcromo\b|(?<!the )\bcrown\b", "Chrome", texto, flags=re.I)
    return texto


def _limpio(texto, idioma):
    """Para comparar: sin tildes ni signos. En ruso o hindi (otro alfabeto) normalizar() lo borraría todo."""
    if idioma in ("ru", "hi"):
        return " ".join(re.findall(r"\w+", texto.lower()))
    return normalizar(texto)


def _palabras_sin_nombre(texto, idioma):
    return [p for p in _limpio(texto, idioma).split() if p not in ("nova", "нова", "नोवा")]


def quitar_repeticiones(texto):
    """'¿Qué hora es? ¿Qué hora es?' -> '¿Qué hora es?'. Whisper a veces repite una frase
    cuando no entiende bien el audio."""
    frases = re.split(r"(?<=[.!?])\s+", texto.strip())
    quedan = []
    for frase in frases:
        # (en ruso o hindi normalizar() lo deja todo vacío: entonces se comparan las palabras tal cual)
        if not quedan or (normalizar(frase) or frase.lower()) != (normalizar(quedan[-1]) or quedan[-1].lower()):
            quedan.append(frase)
    return " ".join(quedan)


class Transcriptor:
    def __init__(self, ruta_modelo, hilos=0, alternativas=1, ventana_justa=True, idiomas=("es",), pista=None):
        """alternativas: cuántas versiones de la frase compara Whisper antes de quedarse con una.
        Más acierta más pero tarda algo más (con el modelo "base", 5 apenas se nota).
        ventana_justa: analizar solo lo que dura la frase en vez de 30 s (mucho más rápido).
        idiomas: los que puede oír ("es", "en"...). Con más de uno, mira primero en cuál le hablan."""
        self._modelo = WhisperModel(str(ruta_modelo), device="cpu", compute_type="int8", cpu_threads=hilos)
        self._alternativas = alternativas
        self._ventana_justa = ventana_justa
        self.idiomas = tuple(idiomas) or ("es",)
        self._pista = pista
        # Mirar el idioma y escribir la frase necesitan el mismo cálculo del audio (lo que más tarda): se guarda
        # el último para no hacerlo dos veces.
        original = self._modelo.encode

        def calcular_una_vez(features):
            clave = (features.shape, hashlib.blake2b(np.ascontiguousarray(features).tobytes(),
                                                     digest_size=16).digest())
            guardado = getattr(_ventana, "calculado", None)
            if guardado is not None and guardado[0] == clave:
                return guardado[1]
            resultado = original(features)
            if hasattr(_ventana, "fotogramas"):     # solo dentro de transcribir()
                _ventana.calculado = (clave, resultado)
            return resultado
        self._modelo.encode = calcular_una_vez

    def segmentos_de_video(self, ruta):
        """Lee el audio del archivo local y conserva el segundo de cada frase."""
        import av

        with av.open(str(ruta)) as video:
            if not video.streams.audio:
                return
            conversor = av.AudioResampler(format="fltp", layout="mono", rate=16000)
            muestras = [trozo.to_ndarray().ravel() for cuadro in video.decode(audio=0)
                        for trozo in conversor.resample(cuadro)]
            muestras.extend(trozo.to_ndarray().ravel() for trozo in conversor.resample(None))
        if not muestras:
            return
        segmentos, _ = self._modelo.transcribe(np.concatenate(muestras), beam_size=1, vad_filter=True,
                                               word_timestamps=True)
        for segmento in segmentos:
            for palabra in segmento.words or ():
                yield palabra.start, palabra.end, palabra.word.strip()

    def mantener(self):
        """Usa un momento todo el modelo con 1 s de silencio, sin escribir nada (unas 0,25 s de cálculo).

        Windows saca de la RAM lo que un programa lleva rato sin usar cuando le falta memoria: en este ordenador,
        tras un rato sin llamar a Nova, solo el 6 % de su programa y el 41 % de sus datos seguían en la RAM, y la
        primera frase tenía que esperar a que volviera del disco. Usándolo cada poco, Windows lo ve en uso y lo deja.
        Mirar el idioma pasa por todas las capas del oído de Whisper y por todas las de escribir (un paso)."""
        x = np.zeros(16000, dtype=np.float32)
        _ventana.fotogramas = 100           # 1 s, no los 30 s de siempre: así cuesta poco
        try:
            features = self._modelo.feature_extractor(x, chunk_length=1)
            self._modelo.detect_language(features=features[..., :features.shape[-1] - 1])
        finally:
            del _ventana.fotogramas
            _ventana.__dict__.pop("calculado", None)

    def transcribir(self, audio, tasa=16000):
        """audio: bytes int16 mono. Devuelve el texto, o "" si no hay nada claro."""
        return self.transcribir_con_idioma(audio, tasa)[0]

    def _probabilidades(self, x, segundos):
        """Lo que cree Whisper de cada idioma de los que oye Nova (suman 1). Vacío si solo oye uno."""
        if len(self.idiomas) < 2:
            return {}
        features = self._modelo.feature_extractor(x, chunk_length=segundos)
        # Sin el último trozo, como hace Whisper al escribir la frase: así el cálculo es idéntico y se aprovecha
        _, _, todos = self._modelo.detect_language(features=features[..., :features.shape[-1] - 1])
        probables = {idioma: p for idioma, p in todos if idioma in self.idiomas}
        total = sum(probables.values())
        return {idioma: p / total for idioma, p in probables.items()} if total else {}

    def _idioma_de(self, probables, actual):
        """El idioma en que hablan. Van primero el español y el inglés (el usuario lo pidió) y el de la conversación;
        ante la duda, español."""
        if not probables:
            return self.idiomas[0]
        pesos = {idioma: PESOS.get(idioma, 1.0) * (PESO_CONVERSACION if idioma == actual else 1.0)
                 for idioma in probables}
        total = sum(probables[i] * pesos[i] for i in probables)
        q = {i: probables[i] * pesos[i] / total for i in probables}
        mejor = max(q, key=q.get)
        if mejor != "es" and q[mejor] < SEGURO_DE_OTRO_IDIOMA and q.get("es", 0) >= POCO_ESPANOL:
            return "es" if "es" in self.idiomas else mejor
        return mejor

    def _escribir(self, x, idioma, segundos):
        """La frase en ese idioma, o "" si no hay nada claro."""
        pista = (self._pista() if self._pista else PISTA) if idioma == "es" else PISTA_OTROS_IDIOMAS
        segmentos, _ = self._modelo.transcribe(
            x,
            language=idioma,
            beam_size=self._alternativas,
            # La pista española, en otro idioma, le empujaría a traducir lo oído al español
            initial_prompt=pista,
            chunk_length=segundos,
            condition_on_previous_text=False,
            vad_filter=False,
            without_timestamps=True,
            max_new_tokens=int(10 + PIEZAS_POR_SEGUNDO * PIEZAS_POR_LETRA.get(idioma, 1) * len(x) / 16000),
            # Si no le sale claro, lo reintenta "más suelto" solo una vez (por defecto, hasta 5 más:
            # con audio confuso llegaba a tardar 5 s)
            temperature=(0.0, 0.4),
        )
        partes = [s.text.strip() for s in segmentos            # Whisper trabaja aquí, al recorrerlos
                  if not (s.no_speech_prob > 0.6 and s.avg_logprob < -1.0)]
        texto = quitar_repeticiones(" ".join(partes))
        limpio = _limpio(texto, idioma)
        if not limpio or limpio == normalizar(pista) or any(a in limpio for a in ALUCINACIONES):
            return ""
        # Con un trozo de audio muy corto, el turbo a veces repite una palabra de la pista sin parar
        # ("Google, Google, Google, ..."): eso no lo ha dicho nadie.
        if re.search(r"\b(\w+)(?: \1\b){3,}", limpio):
            return ""
        return texto

    def transcribir_con_idioma(self, audio, tasa=16000, actual="es", vosk="", confianzas=()):
        """Como transcribir(), pero devuelve (texto, idioma): ("¿Qué hora es?", "es"), ("What time is it?", "en").
        actual: el idioma en que se está hablando con Nova (pesa un poco más). Si no hay nada claro, ("", "es")."""
        x = np.frombuffer(audio, dtype=np.int16).astype(np.float32) / 32768.0
        if tasa != 16000 and len(x):
            x = np.interp(np.arange(0, len(x), tasa / 16000), np.arange(len(x)), x).astype(np.float32)
        if len(x) < 16000 * 0.3:
            return "", "es"
        # Silencio (su micrófono da 0 cuando nadie habla): el turbo se inventaba "¡Gracias!".
        # La voz más baja grabada llega a ~0,02; el silencio no pasa de 0,003.
        if np.abs(x).max() < SILENCIO:
            return "", "es"
        segundos = 30
        if self._ventana_justa:
            segundos = min(30, max(VENTANA_MINIMA, math.ceil(len(x) / 16000 + 1)))
        _ventana.fotogramas = segundos * 100
        try:
            probables = self._probabilidades(x, segundos)
            idioma = self._idioma_de(probables, actual)
            dudaba = idioma != "es" and actual == "es" and "es" in self.idiomas
            indicios, firmes = _indicios_espanol(vosk, confianzas) if dudaba else (set(), set())
            if dudaba and _testigo_espanol(vosk, indicios, firmes):
                idioma = "es"
            texto = self._escribir(x, idioma, segundos)
            # "Nova." a secas o una sola palabra no dicen en qué idioma hablan (con "Nova" a veces salía inglés):
            # se queda el de la conversación si se parece más que el español ("yes" hablando en inglés), si no,
            # español. Se vuelve a escribir en ese idioma (rápido: el cálculo del audio ya está hecho).
            if texto and probables and len(_palabras_sin_nombre(texto, idioma)) < 2:
                corto = actual if probables.get(actual, 0) >= probables.get("es", 0) else "es"
                if corto != idioma:
                    idioma, texto = corto, self._escribir(x, corto, segundos)
            if "es" in self.idiomas and revisar_idioma(texto, idioma, actual, vosk, confianzas, probables):
                idioma, texto = "es", self._escribir(x, "es", segundos) or vosk
            if dudaba and idioma == "es" and indicios:
                palabras = normalizar(texto).split()
                inglesas = PALABRAS_INGLESAS.intersection(palabras)
                if (len(inglesas) >= max(2, len(palabras) / 2)
                        or ("english" in inglesas and "ingles" in indicios and len(palabras) <= 3)):
                    texto = vosk
        finally:
            del _ventana.fotogramas
            _ventana.__dict__.pop("calculado", None)
        if idioma == "es":
            texto = ajustar_espanol(texto, vosk, confianzas)
        return (texto, idioma) if texto else ("", "es")

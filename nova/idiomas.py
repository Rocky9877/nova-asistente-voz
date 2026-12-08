"""Hablar con Nova en otros idiomas.

Nova piensa siempre en español: todas sus órdenes, la libreta y la memoria están en español. Si le hablan en
otro idioma, la frase se traduce al español con la IA (la de pago si está encendida, si no la gratis), Nova la
entiende como siempre, y lo que contesta se traduce al idioma de quien habla antes de decirlo con su voz en
ese idioma. En español no se traduce nada: va igual de rápido que antes.

Las traducciones de lo que dice Nova se guardan en traducciones.json: la segunda vez salen al momento.
"""

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import nube
from agente import MODELO, URL
from comun import normalizar

# Idiomas que entiende y habla Nova (código de Whisper -> cómo se llama)
IDIOMAS = {
    "es": "español", "en": "inglés", "fr": "francés", "de": "alemán", "it": "italiano",
    "pt": "portugués", "nl": "holandés", "ru": "ruso", "hi": "hindi",
}
# En inglés para la IA: así lo entiende mejor
EN_INGLES = {
    "es": "Spanish (Spain)", "en": "English", "fr": "French", "de": "German", "it": "Italian",
    "pt": "Portuguese", "nl": "Dutch", "ru": "Russian", "hi": "Hindi",
}
# Cómo se trata de usted en cada idioma: Nova es elegante también fuera del español
FORMAL = {
    "en": "polite and elegant", "fr": "use « vous »", "de": "use « Sie »", "it": "use « Lei »",
    "pt": "use « o senhor / a senhora » or « você » formally", "nl": "use « u »", "ru": "use « вы »",
    "hi": "use « आप »",
}
# Lo que más dice Nova, ya traducido: "Un momento." suena mientras la IA piensa, y si hubiera que traducirlo con
# la IA esperaría a que terminase de pensar.
HECHAS = {
    "Un momento.": {"en": "One moment, please.", "fr": "Un instant, je vous prie.", "de": "Einen Moment, bitte.",
                    "it": "Un momento, prego.", "pt": "Um momento, por favor.", "nl": "Een ogenblik, alstublieft.",
                    "ru": "Одну минуту.", "hi": "एक क्षण।"},
    "Dígame.": {"en": "Yes?", "fr": "Je vous écoute.", "de": "Ja, bitte?", "it": "Mi dica.", "pt": "Diga.",
                "nl": "Zegt u het maar.", "ru": "Слушаю вас.", "hi": "जी, कहिए।"},
    "A su servicio.": {"en": "At your service.", "fr": "À votre service.", "de": "Zu Ihren Diensten.",
                       "it": "Al suo servizio.", "pt": "Ao seu dispor.", "nl": "Tot uw dienst.",
                       "ru": "К вашим услугам.", "hi": "आपकी सेवा में।"},
    "¿En qué puedo ayudarle?": {"en": "How may I help you?", "fr": "Comment puis-je vous aider ?",
                                "de": "Wie kann ich Ihnen helfen?", "it": "Come posso aiutarla?",
                                "pt": "Em que posso ajudar?", "nl": "Waarmee kan ik u helpen?",
                                "ru": "Чем могу помочь?", "hi": "मैं आपकी क्या मदद कर सकती हूँ?"},
}
ESPERA = 20          # segundos, como mucho, para una traducción
MAX_GUARDADAS = 2000

A_ESPANOL = (
    "You translate what a person says to their voice assistant, called Nova, into Spanish from Spain. "
    "Keep the name Nova as «Nova» even if it is written in another alphabet (Нова, नोवा). "
    "Keep names of programs, websites, songs and people as they are. "
    "Translate the request, but if the person asks to write, type, dictate, search for or send a text, keep that "
    "text exactly as said, in its original language (\"Nova, write hello world\" -> \"Nova, escribe hello world\"; "
    "\"search for cheap flights to London\" -> \"busca cheap flights to London\"). "
    "If it is already Spanish, write it unchanged. "
    "Write only the translation: no quotes, no notes."
)
DESDE_ESPANOL = (
    "You translate what Nova, an elegant voice assistant, says to the person she serves, from Spanish into "
    "{idioma}. Keep her polite, refined tone ({formal}). {numeros} "
    "Keep names of programs, websites, songs and people as they are. "
    "Write only the translation: no quotes, no notes."
)
# La voz clonada (Pocket TTS) no sabe leer cifras; las de ruso e hindi (Piper) sí, y la IA pequeña se equivocaba
# al pasar números a palabras en hindi ("18 grados" -> "cincuenta").
NUMEROS_EN_PALABRAS = "Write every number, time and date in words, as it should be spoken aloud."
NUMEROS_EN_CIFRAS = "Keep every number exactly as it is, in digits."
CIFRAS_LEIDAS_POR_LA_VOZ = ("ru", "hi")
# El nombre de Nova en los alfabetos que escribe Whisper
NOMBRES_DE_NOVA = ("nova", "нова", "नोवा")


class Traductor:
    def __init__(self, archivo=None, modelo=MODELO, contexto=4096, traducir_con=None):
        """archivo: dónde se guardan las traducciones de lo que dice Nova (None: solo en memoria).
        contexto: el mismo que usa la IA para entender frases; si fuera otro, Ollama la volvería a cargar.
        traducir_con: para las pruebas, una función (instrucciones, texto) -> traducción que hace de IA."""
        self.archivo = Path(archivo) if archivo else None
        self.modelo = modelo
        self.contexto = contexto
        self._traducir_con = traducir_con
        self._cerrojo = threading.Lock()
        self._guardadas = {}
        if self.archivo and self.archivo.exists():
            try:
                self._guardadas = json.loads(self.archivo.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._guardadas = {}

    def a_espanol(self, texto, idioma):
        """Lo que dijo la persona, en español. Si no se puede traducir, None."""
        if idioma == "es" or not texto.strip():
            return texto
        traducida = self._traducir(A_ESPANOL, texto)
        # Si la llamaron por su nombre, el nombre tiene que seguir ahí: es lo que dice si le hablan a ella
        # (la IA a veces se lo come: "Nova, what time is it?" -> "¿Qué hora es?")
        if (traducida and any(nombre in texto.lower() for nombre in NOMBRES_DE_NOVA)
                and "nova" not in normalizar(traducida)):
            traducida = f"Nova, {traducida}"
        return traducida

    def desde_espanol(self, texto, idioma):
        """Lo que va a decir Nova, en `idioma`. Si no se puede traducir, None (mejor decirlo en español que
        callarse)."""
        if idioma == "es" or idioma not in IDIOMAS or not texto.strip():
            return texto
        if idioma in HECHAS.get(texto, {}):
            return HECHAS[texto][idioma]
        clave = f"{idioma}|{texto}"
        with self._cerrojo:
            if clave in self._guardadas:
                return self._guardadas[clave]
        numeros = NUMEROS_EN_CIFRAS if idioma in CIFRAS_LEIDAS_POR_LA_VOZ else NUMEROS_EN_PALABRAS
        instrucciones = DESDE_ESPANOL.format(idioma=EN_INGLES[idioma], formal=FORMAL[idioma], numeros=numeros)
        traducida = self._traducir(instrucciones, texto)
        if traducida:
            self._guardar(clave, traducida)
        return traducida

    def _guardar(self, clave, traducida):
        with self._cerrojo:
            self._guardadas[clave] = traducida
            while len(self._guardadas) > MAX_GUARDADAS:
                del self._guardadas[next(iter(self._guardadas))]   # la más antigua
            if self.archivo is None:
                return
            try:
                temporal = self.archivo.with_suffix(".tmp")
                temporal.write_text(json.dumps(self._guardadas, ensure_ascii=False, indent=0), encoding="utf-8")
                temporal.replace(self.archivo)
            except OSError:
                pass

    def _traducir(self, instrucciones, texto):
        if self._traducir_con is not None:
            return _limpiar(self._traducir_con(instrucciones, texto))
        mensajes = [{"role": "system", "content": instrucciones}, {"role": "user", "content": texto}]
        traducida = nube.intentar(mensajes, maximo=300, temperatura=0, espera=ESPERA)   # None si está apagada
        if traducida is None:
            traducida = self._con_ollama(mensajes)
        return _limpiar(traducida)

    def _con_ollama(self, mensajes):
        cuerpo = {
            "model": self.modelo, "messages": mensajes, "stream": False,
            "think": False, "keep_alive": -1,
            "options": {"temperature": 0, "num_ctx": self.contexto, "num_predict": 300},
        }
        peticion = urllib.request.Request(URL + "/api/chat", data=json.dumps(cuerpo).encode("utf-8"),
                                          headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(peticion, timeout=ESPERA) as respuesta:
                return json.load(respuesta)["message"]["content"]
        except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError):
            return None


def _limpiar(texto):
    """Sin comillas alrededor ni líneas de más: la IA a veces las pone aunque se le pida que no."""
    if not texto:
        return None
    texto = texto.strip().split("\n\n")[0].strip()
    if len(texto) >= 2 and texto[0] in "\"'«“" and texto[-1] in "\"'»”":
        texto = texto[1:-1].strip()
    return texto or None

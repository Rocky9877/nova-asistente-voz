"""La memoria de Nova: lo que la persona le cuenta para que lo sepa otro día («recuerda que mi hermano se
llama Adam»). Se guarda en este ordenador (memoria.json), nunca en internet, y se borra con «olvida que...».

Sin IA, para contestar «¿cómo se llama mi hermano?» busca el recuerdo que comparte las palabras importantes
con la pregunta. Con la IA gratis, además, la IA los tiene presentes al charlar y al hacer tareas.
"""

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from comun import normalizar

MAX_RECUERDOS = 200
OLVIDAR_LO_ULTIMO = timedelta(minutes=10)   # «olvida eso» vale para lo apuntado hace menos de esto

# Palabras que no dicen de qué va un recuerdo
VACIAS = set("""a al algo ante bien con contra de del desde donde cual cuales cuando como cuanto cuanta cuantos
cuantas dime dije dicho el ella ellos en entre era es esa ese eso esta estan este esto estas estos fue ha has
hay he la las le les lo los me mi mis muy nada ni no nos nova o otra otro para pero por porque que quien
quienes recuerdas acuerdas sabes se ser si sin sobre son su sus te tu tus tiene tienes tengo un una unos
unas y ya yo conte contado deje puse guarde mio mia mios mias soy estoy""".split())
# Si la pregunta es sobre la propia persona («mi hermano», «dónde dejé...»), basta con una palabra en común
PERSONALES = {"mi", "mis", "me", "yo", "conmigo", "mio", "mia", "mios", "mias", "tengo", "soy", "estoy",
              "deje", "puse", "guarde", "nos", "nuestro", "nuestra", "nuestros", "nuestras"}
# Preguntas que pueden ir a la memoria («¿cómo se llama mi hermano?», «¿sabes dónde dejé las llaves?»)
PREGUNTA = re.compile(r"^(y )?(que|quien|quienes|como|cuando|donde|cuanto|cuanta|cuantos|cuantas|cual|cuales|"
                      r"sabes|recuerdas|te acuerdas|dime|me dices)\b")

# De lo que dijo la persona a cómo lo dice Nova («mi hermano» -> «su hermano»). Los verbos van antes que «mi»,
# para que «mi trabajo» no se convierta en «su trabaja».
_SIN_DETERMINANTE = r"(?<!\bmi )(?<!\bsu )(?<!\bel )(?<!\bun )(?<!\btu )"
A_USTED = [
    (r"\bme llamo\b", "se llama"), (r"\bme llaman\b", "le llaman"),
    (r"\bsoy\b", "es"), (r"\bestoy\b", "está"), (r"\btengo\b", "tiene"), (r"\bvoy\b", "va"),
    (r"\bprefiero\b", "prefiere"), (r"\bquiero\b", "quiere"), (r"\bnecesito\b", "necesita"),
    (r"\bpuedo\b", "puede"), (r"\bsé\b", "sabe"), (r"\bnací\b", "nació"), (r"\bodio\b", "odia"),
    (r"\bvivo\b(?= en\b)", "vive"), (_SIN_DETERMINANTE + r"\btrabajo\b(?= (en|de|como|para)\b)", "trabaja"),
    (_SIN_DETERMINANTE + r"\bestudio\b(?= (en|el|la|los|las|un|una)\b)", "estudia"),
    (r"\bdejé\b", "dejó"), (r"\bpuse\b", "puso"), (r"\bguardé\b", "guardó"),
    (r"\bhe\b(?= \w*(ado|ido|ído|to|cho|so)\b)", "ha"),
    (r"\bconmigo\b", "con usted"), (r"\byo\b", "usted"),
    (r"\bmío\b", "suyo"), (r"\bmía\b", "suya"), (r"\bmíos\b", "suyos"), (r"\bmías\b", "suyas"),
    (r"\bmi\b", "su"), (r"\bmis\b", "sus"), (r"\bme\b", "le"),
]


def a_usted(texto):
    """«Mi hermano se llama Adam» -> «su hermano se llama Adam» (para decirlo Nova)."""
    if not texto:
        return texto
    antes = texto.split(" ", 1)[0]
    for patron, cambio in A_USTED:
        texto = re.sub(patron, lambda m: cambio.capitalize() if m.group(0)[0].isupper() else cambio,
                       texto, flags=re.IGNORECASE)
    # Va detrás de «Me dijo que...»: la mayúscula del principio sobra, salvo en un nombre («Adam es...»)
    if normalizar(antes) in VACIAS or texto.split(" ", 1)[0] != antes:
        texto = texto[0].lower() + texto[1:]
    return texto


def _raiz(palabra):
    return palabra[:-1] if len(palabra) > 3 and palabra.endswith("s") else palabra


def palabras_clave(texto):
    """Las palabras que dicen de qué va una frase, sin plurales: «mis llaves están en el cajón» -> {llave, cajon}."""
    return {_raiz(p) for p in normalizar(texto).split() if p not in VACIAS and len(p) > 1}


def _parecidos(a, b):
    """True si dos recuerdos hablan de lo mismo y solo cambia un dato («mi hermano se llama Adam» y «mi hermano
    se llama Pedro»): el nuevo sustituye al viejo."""
    pa, pb = palabras_clave(a), palabras_clave(b)
    return len(pa & pb) >= 2 and len(pa - pb) <= 1 and len(pb - pa) <= 1


class Memoria:
    def __init__(self, archivo=None):
        """archivo: dónde se guarda (None: solo mientras Nova está abierta, como en las pruebas)."""
        self.archivo = Path(archivo) if archivo else None
        self._recuerdos = []       # [{"texto": ..., "fecha": "2026-12-05"}], el más viejo primero
        self._ultimo = None        # (texto, cuándo): lo último apuntado, para «olvida eso»
        if self.archivo and self.archivo.exists():
            try:
                datos = json.loads(self.archivo.read_text(encoding="utf-8"))
                self._recuerdos = [r for r in datos if isinstance(r, dict) and isinstance(r.get("texto"), str)
                                   and r["texto"].strip()][-MAX_RECUERDOS:]
            except (OSError, ValueError, TypeError):
                self._recuerdos = []

    def __len__(self):
        return len(self._recuerdos)

    def textos(self, maximo=None):
        """Lo que recuerda, lo más reciente al final."""
        textos = [r["texto"] for r in self._recuerdos]
        return textos[-maximo:] if maximo else textos

    def guardar(self, texto, ahora=None):
        """Apunta algo. Devuelve el recuerdo viejo al que sustituye (o None)."""
        ahora = ahora or datetime.now()
        texto = " ".join(texto.split()).strip(" .,;:")
        if not texto:
            return None
        texto = texto[0].upper() + texto[1:]
        nuevo = normalizar(texto)
        sustituido = next((r["texto"] for r in reversed(self._recuerdos)
                           if normalizar(r["texto"]) == nuevo or _parecidos(r["texto"], texto)), None)
        self._recuerdos = [r for r in self._recuerdos if r["texto"] != sustituido]
        self._recuerdos.append({"texto": texto, "fecha": ahora.strftime("%Y-%m-%d")})
        del self._recuerdos[:-MAX_RECUERDOS]
        self._ultimo = (texto, ahora)
        self._escribir()
        return sustituido if sustituido and normalizar(sustituido) != nuevo else None

    def buscar(self, pregunta):
        """El recuerdo que contesta a la pregunta («¿cómo se llama mi hermano?»), o None si no hay ninguno claro."""
        if not PREGUNTA.match(normalizar(pregunta)):
            return None
        buscadas = palabras_clave(pregunta)
        personal = bool(PERSONALES & set(normalizar(pregunta).split()))
        mejor, nota_mejor = None, (0, 0.0)
        for i, recuerdo in enumerate(self._recuerdos):
            comunes = buscadas & palabras_clave(recuerdo["texto"])
            # Dos palabras en común, o todas las de la pregunta si es sobre la propia persona
            if len(comunes) >= 2 or (comunes and comunes == buscadas and personal):
                nota = (len(comunes), len(comunes) / len(buscadas), i)     # a igualdad, el más reciente
                if nota > nota_mejor:
                    mejor, nota_mejor = recuerdo["texto"], nota
        return mejor

    def parecido(self, texto):
        """El recuerdo que más se parece a lo que se dice («olvida que mi hermano se llama Adam»), o None."""
        buscadas = palabras_clave(texto)
        notas = [(len(buscadas & palabras_clave(r["texto"])), i) for i, r in enumerate(self._recuerdos)]
        nota, i = max(notas, default=(0, 0))
        return self._recuerdos[i]["texto"] if nota else None

    def ultimo_reciente(self, ahora=None):
        """Lo apuntado hace un momento (para «olvida eso»), o None."""
        ahora = ahora or datetime.now()
        if self._ultimo and ahora - self._ultimo[1] < OLVIDAR_LO_ULTIMO and self._ultimo[0] in self.textos():
            return self._ultimo[0]
        return None

    def olvidar(self, texto):
        self._recuerdos = [r for r in self._recuerdos if r["texto"] != texto]
        self._escribir()

    def olvidar_todo(self):
        self._recuerdos = []
        self._ultimo = None
        self._escribir()

    def _escribir(self):
        if not self.archivo:
            return
        try:
            self.archivo.write_text(json.dumps(self._recuerdos, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

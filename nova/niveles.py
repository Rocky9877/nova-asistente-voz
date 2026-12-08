"""Entender cómo se pide el volumen o el brillo.

"baja el volumen", "bájamelo al 30", "baja también el volumen a un treinta por ciento",
"sube un poco el brillo", "ponlo a tope", "más alto", "pon la música más baja", "no se oye",
"a cuánto está el volumen", y después "más", "otro poco" o "un poco menos".

Aquí solo se entiende la frase; lo que se hace está en control.py.
"""

import re
from dataclasses import dataclass
from typing import Optional

from comun import NUMEROS, numero_de

SUBIR = ("sube|subir|suba|subas|subeme|subelo|subela|subemelo|subemela|subele|aumenta|aumentar|aumente|aumentes|"
         "aumentame|aumentalo|aumentala|aumentamelo|aumentamela|eleva|elevame|elevalo|elevala|incrementa|incrementalo")
BAJAR = ("baja|bajar|baje|bajes|bajame|bajalo|bajala|bajamelo|bajamela|bajale|disminuye|disminuir|disminuya|"
         "disminuyelo|disminuyela|disminuyeme|reduce|reducir|reduzca|reducelo|reducela|reduceme|rebaja|rebajalo|rebajala")
PONER = ("pon|ponme|ponlo|ponla|ponmelo|ponmela|poner|ponga|pongas|cambia|cambiame|cambialo|cambiala|deja|dejame|"
         "dejalo|dejala|dejamelo|dejamela|ajusta|ajustame|ajustalo|ajustala|fija|fijalo|fijala|establece|regula|"
         "regulalo|regulala|configura")
ACLARAR = "aclara|aclarame|aclarala|ilumina"                       # solo para el brillo
OSCURECER = "oscurece|oscureceme|oscurecela|oscurecelo"
VERBO = re.compile(rf"^(?:(?P<subir>{SUBIR})|(?P<bajar>{BAJAR})|(?P<poner>{PONER})|(?P<aclarar>{ACLARAR})|"
                   rf"(?P<oscurecer>{OSCURECER}))\b ?")
DIRECCION = {"subir": 1, "bajar": -1, "poner": 0, "aclarar": 1, "oscurecer": -1}

# Qué se ajusta. Los "débiles" solo cuentan si está claro que es subir o bajar:
# "pon música" es poner una canción y "pon pantalla completa" es otra cosa.
OBJETO = re.compile(r"\b(?:(?:el|la|al|a la|del|de la|de el)\s+)?"
                    r"(?P<objeto>volumen|sonido|audio|musica|video|altavoz|altavoces|brillo|pantalla|"
                    r"cancion|pelicula|peli|serie|radio|tele)\b")
FUERTES = {"volumen", "sonido", "audio", "brillo"}
DE_BRILLO = {"brillo", "pantalla"}

_PALABRAS = "|".join(sorted((p for p in NUMEROS if p not in ("un", "una")), key=len, reverse=True))
NUM = rf"(?:\d{{1,3}}|(?:{_PALABRAS})(?: y (?:{_PALABRAS}))?)"
UNIDAD = r"(?P<unidad>\s*(?:por ?ciento|por cien|puntos?))?"
NOMBRADOS = {"maximo": 100, "tope": 100, "todo": 100, "full": 100, "minimo": 0, "cero": 0, "mitad": 50, "medio": 50}
A_NOMBRADO = re.compile(r"\b(?:al|a|hasta(?: el| la)?|en(?: el| la)?)\s+(?:el\s+|la\s+)?"
                        rf"(?P<n>{'|'.join(NOMBRADOS)})\b")
A_NUMERO = re.compile(rf"\b(?P<prep>al|a|hasta(?: el| un| una)?|en)\s+(?:el\s+|un\s+|una\s+)?(?P<n>{NUM}){UNIDAD}\b")
NUMERO_SUELTO = re.compile(rf"\b(?P<un>(?:un|unos)\s+)?(?P<n>{NUM}){UNIDAD}\b")
CANTIDADES = [
    (r"\b(?:un|otro) poquito\b|\bun pelin\b|\bun pelito\b|\buna pizca\b|\bligeramente\b|\bpoquito\b", 3),
    (r"\b(?:un|otro) poco\b|\bpoco\b|\balgo\b", 5),
    (r"\bmuchisimo\b", 30),
    (r"\bmucho\b|\bbastante\b|\bun monton\b", 20),
]
# Frases que ya dicen hacia dónde y qué: "más alto", "más bajito", "no se oye", "está muy oscura"...
# (patrón, dirección, qué, indirecta). Indirecta: cuenta lo que pasa en vez de pedirlo ("la pantalla me deja
# ciego"); solo se hace si la llaman por su nombre (en una conversación, sin "Nova", se lo dirán a otro).
SENTIDOS = [
    (r"\bmas (?:alt[oa]|fuerte)\b|\b(?:mas|subir el) (?:volumen|sonido)\b|"
     r"\b(?:muy|demasiado|super) (?:baj[oa]|bajito|flojo|floja)\b|\bno se (?:oye|escucha)(?: nada| bien| casi)?\b|"
     r"\bno (?:te |lo |la )?(?:oigo|escucho)(?: nada| bien)?\b|\bapenas se (?:oye|escucha)\b|"
     r"\bse oye (?:muy )?(?:poco|mal|bajo|bajito|flojo)\b|\bhabla mas alto\b", 1, "volumen", False),
    (r"\bmas (?:baj[oa]|bajito|bajita|flojo|floja|flojito|suave|suavecito)\b|\bmenos (?:volumen|sonido)\b|"
     r"\b(?:muy|demasiado|super) (?:alt[oa]|fuerte)\b|\bse oye (?:muy|demasiado) (?:alto|fuerte)\b", -1, "volumen", False),
    (r"\bmas (?:clar[oa]|luminos[oa]|brillante)\b|\bmas (?:brillo|luz)\b|\b(?:muy|demasiado) oscur[oa]\b", 1, "brillo",
     False),
    (r"\bmas oscur[oa]\b|\bmenos (?:brillo|luz)\b|\bme deslumbra\b|\bhay (?:mucho|demasiado) brillo\b|"
     r"\b(?:muy|demasiado) brillante\b", -1, "brillo", False),
    # Contando lo que pasa
    (r"\b(?:no|casi no|apenas) (?:se )?ve(?:o)? (?:nada|bien|casi nada|apenas)\b|\b(?:muy|demasiado) apagad[oa]\b|"
     r"\bno se ve\b", 1, "brillo", True),
    (r"\bme (?:esta |estas |vas a |va a )?(?:dejando|deja|dejar|dejas) ciego\b|\bme (?:esta |estas )?(?:cegando|ciega)\b|"
     r"\bbrilla (?:mucho|demasiado|un monton)\b|\bme molesta (?:el brillo|la luz)\b|\bme duelen los ojos\b",
     -1, "brillo", True),
    (r"\bsuena (?:muy |demasiado |super |tan )?(?:baj[oa]|bajito|flojo|poco)\b|\bno (?:se )?(?:oye|oigo) casi nada\b",
     1, "volumen", True),
    (r"\bsuena (?:muy |demasiado |super |tan )?(?:alt[oa]|fuerte)\b|\bque escandalo\b|\bme (?:esta |estas )?(?:dejando|deja) sordo\b",
     -1, "volumen", True),
]
INDIRECTAS = re.compile("|".join(f"(?:{patron})" for patron, _, _, cuenta in SENTIDOS if cuenta))
VERTICAL = re.compile(r"\b(?:hacia |para )?(?P<lado>arriba|abajo)\b")
# Seguir con lo de antes: "más", "un poco menos", "otro poco", "sigue subiendo", "otra vez"
SEGUIR = re.compile(r"\b(?P<menos>menos)\b|\bsigue(?: (?P<sentido>subiendo|bajando))?\b|\b(?:mas|otra vez|de nuevo)\b")
CONSULTA = re.compile(r"^(?:a |en )?(?:cuanto|cuanta|que nivel|que|como|cual|dime|di|sabes)\b")
CONSULTA_SIN_OBJETO = re.compile(r"^(?:a|en) (?:cuanto|que nivel) (?:esta|lo tengo|lo tienes|tengo|tienes|"
                                 r"lo has puesto|lo pusiste)(?: puesto)?$")
SUBE_O_BAJA = re.compile(rf"\b(?:{SUBIR}|{BAJAR}|{PONER})\b")
# Para saber si una frase podría ir de esto (sin entenderla del todo todavía)
PARECE = re.compile(rf"^(?:{SUBIR}|{BAJAR}|{PONER}|{ACLARAR}|{OSCURECER})\b|"
                    r"\b(?:volumen|sonido|audio|brillo|musica|video|pantalla)\b|"
                    r"^(?:(?:un |otro )?(?:poco|poquito|pelin) |mucho |aun |todavia )?(?:mas|menos)\b|"
                    r"\b(?:muy|demasiado|super) (?:alt|fuert|baj|floj|oscur|brillant)|"
                    r"\bno (?:se |te |lo |la )?(?:oye|oigo|escucha|escucho)\b|\bapenas se\b|\bse oye\b|"
                    r"^(?:sigue|otra vez|de nuevo|otro poco|otro poquito|un poco|un poquito|al|a|hasta)\b|"
                    r"\bme deslumbra\b|\bhay (?:mucho|demasiado) brillo\b|\bhabla mas alto\b|" + INDIRECTAS.pattern)
# "pon el volumen al tururú": quería un nivel, pero no se ha entendido cuál
NIVEL_RARO = re.compile(r"\b(?:al|a|hasta)\s+(?:el\s+|la\s+|un\s+|una\s+)?(?P<palabra>\w+)")
RELLENO = {"el", "la", "lo", "los", "las", "al", "a", "del", "de", "en", "hasta", "me", "te", "le", "nos", "tambien",
           "ya", "ahora", "por", "favor", "porfa", "otra", "vez", "nuevo", "todavia", "aun", "mas", "un", "una",
           "y", "mi", "tu", "su", "este", "esta", "ese", "esa", "ordenador", "equipo", "pc", "portatil", "sistema",
           "windows", "general", "computadora", "computador", "nivel", "que", "poquito", "poco", "vale", "venga",
           "anda", "oye", "bueno", "pues", "ahi",
           # "esto suena demasiado fuerte", "baja eso", "casi no oigo la canción", "la pantalla está muy apagada"
           "esto", "eso", "suena", "sonando", "casi", "aqui", "va"}


@dataclass
class Ajuste:
    que: Optional[str]     # "volumen", "brillo" o None (lo último que se ajustó; si no, el volumen)
    # "poner" (al valor), "cambiar" (valor puntos, con signo), "hasta" (número sin "a": "súbelo 80"),
    # "seguir" (más de lo mismo), "preguntar" (¿a cuánto?), "consultar" (¿a cuánto está?),
    # "no_entendido" (quería un nivel pero no se ha entendido cuál)
    modo: str
    valor: int = 0
    direccion: int = 0     # +1 subir, -1 bajar, 0 no se sabe (en "seguir": como la última vez)
    # True si solo tiene sentido justo después de cambiar el volumen o el brillo ("más", "al 30")
    necesita_contexto: bool = False


def _que_de(objeto):
    return "brillo" if objeto in DE_BRILLO else "volumen"


def indirecta(comando):
    """True si la frase cuenta lo que pasa ("la pantalla me deja ciego") en vez de pedirlo ("baja el brillo")."""
    return not VERBO.match(comando) and bool(INDIRECTAS.search(comando))


def entender(comando):
    """La frase ya normalizada -> Ajuste, o None si no va de volumen ni de brillo."""
    if CONSULTA.match(comando) and not SUBE_O_BAJA.search(comando):
        objetos = {o.group("objeto") for o in OBJETO.finditer(comando)} & FUERTES
        if len({_que_de(o) for o in objetos}) == 1:
            return Ajuste(_que_de(objetos.pop()), "consultar")
        if CONSULTA_SIN_OBJETO.match(comando):
            return Ajuste(None, "consultar")
        return None

    texto, que, direccion = re.sub(r"^que ", "", comando), None, None   # direccion None: no lo dice; 0: "pon"
    verbo = VERBO.match(texto)
    if verbo:
        direccion = DIRECCION[verbo.lastgroup]
        que = "brillo" if verbo.lastgroup in ("aclarar", "oscurecer") else None
        texto = texto[verbo.end():]

    def sacar(patron):
        nonlocal texto
        encontrado = re.search(patron, texto)
        if encontrado:
            texto = " ".join((texto[:encontrado.start()] + " " + texto[encontrado.end():]).split())
        return encontrado

    # Se quitan todas las que digan lo mismo ("no veo nada, la pantalla está muy apagada"). Si otra dice lo
    # contrario ("suena muy alto, no se oye"), se queda en el texto y la frase no se entiende: mejor no adivinar.
    sentido = que_sentido = None
    for patron, hacia, de_que, _ in SENTIDOS:
        if sentido is not None and (hacia, de_que) != (sentido, que_sentido):
            continue
        while sacar(patron):
            sentido, que_sentido = hacia, de_que
    nivel = puntos = suelto = None
    del_todo = sacar(r"\bdel todo\b")
    if (encontrado := sacar(A_NOMBRADO)):
        nivel = NOMBRADOS[encontrado.group("n")]
    elif (encontrado := sacar(A_NUMERO)):
        n = numero_de(encontrado.group("n"))
        if encontrado.group("prep") == "en" and direccion:   # "bájalo en 20": 20 puntos
            puntos = n
        else:
            nivel = n
    elif (encontrado := sacar(NUMERO_SUELTO)):
        n = numero_de(encontrado.group("n"))
        if encontrado.group("unidad") and "punto" in encontrado.group("unidad") or encontrado.group("un"):
            puntos = n                                     # "sube 20 puntos", "súbelo un 20 por ciento"
        else:
            suelto = n                                     # "súbelo 80": hasta 80 o 80 más, según esté
    cantidad = None
    for patron, puntos_de in CANTIDADES:
        if sacar(patron):
            cantidad = puntos_de
            break
    vertical = sacar(VERTICAL)
    objetos = []
    while (encontrado := sacar(OBJETO)):
        objetos.append(encontrado.group("objeto"))
    seguir = sacar(SEGUIR) if verbo is None and sentido is None else None

    # ¿Qué se ajusta?
    de_objetos = {_que_de(o) for o in objetos}
    if que:
        de_objetos.add(que)
    fuerte = any(o in FUERTES for o in objetos)
    # "Muy alto" suele ser el volumen, pero "el brillo está muy alto" es el brillo: si se dice qué, manda eso
    if que_sentido and not (fuerte and que_sentido not in de_objetos):
        de_objetos.add(que_sentido)
    if len(de_objetos) > 1:
        return None                                        # "el volumen y el brillo": mejor no adivinar
    que = de_objetos.pop() if de_objetos else None

    # ¿Sobra algo? Entonces no es esto ("baja la página"), o no se ha entendido el nivel ("al tururú").
    sobra = [p for p in texto.split() if p not in RELLENO]
    if sobra:
        raro = NIVEL_RARO.search(comando)
        if fuerte and raro and raro.group("palabra") in sobra and (verbo or OBJETO.match(comando)):
            return Ajuste(que, "no_entendido")
        return None

    if sentido is not None and direccion in (None, 0):
        direccion = sentido
    if vertical:
        if not objetos:
            return None                                    # "baja hacia abajo" es la página
        if direccion in (None, 0):
            direccion = 1 if vertical.group("lado") == "arriba" else -1
    if del_todo and direccion:
        nivel = 100 if direccion > 0 else 0
    if objetos and not fuerte and not direccion and nivel is None:
        return None                                        # "pon música", "pon la pantalla"

    if nivel is not None:
        return Ajuste(que, "poner", nivel, direccion or 0, necesita_contexto=verbo is None and not objetos)
    if puntos is not None:
        return Ajuste(que, "cambiar", direccion * puntos, direccion) if direccion else Ajuste(que, "poner", puntos)
    if suelto is not None:
        if direccion:
            return Ajuste(que, "hasta", suelto, direccion)
        if direccion == 0 or fuerte:
            return Ajuste(que, "poner", suelto)            # "pon el volumen 30", "volumen 30"
        return None
    if direccion:
        return Ajuste(que, "cambiar", direccion * (cantidad or 10), direccion)
    if verbo is None and (seguir or cantidad):
        hacia = 0
        if seguir and seguir.group("menos"):
            hacia = -1
        elif seguir and seguir.group("sentido"):
            hacia = 1 if seguir.group("sentido") == "subiendo" else -1
        return Ajuste(que, "seguir", cantidad or 0, hacia, necesita_contexto=True)
    if direccion == 0 and fuerte:
        return Ajuste(que, "preguntar")                    # "pon el volumen": ¿a cuánto?
    if verbo is None and fuerte:
        return Ajuste(que, "consultar")                    # "volumen", "el brillo"
    return None


def calcular(modo, valor, direccion, actual):
    """El nivel nuevo (0 a 100) a partir del actual."""
    if modo == "poner":
        nuevo = valor
    elif modo == "cambiar":
        nuevo = actual + valor
    elif direccion > 0:            # "hasta": "súbelo 80" -> hasta 80; si ya estaba más alto, 80 puntos más
        nuevo = valor if valor > actual else actual + valor
    else:
        nuevo = valor if valor < actual else actual - valor
    return max(0, min(100, round(nuevo)))

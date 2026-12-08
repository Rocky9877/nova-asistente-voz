"""Reconoce a quién va una frase durante la conversación."""

import re

from comun import normalizar


_NOMBRES = """
adrian agustin ainhoa alba alberto alejandra alejandro alfonso alicia alvaro amaya ana andres
angel angela antonio ariadna beatriz belen blanca carla carlos carmen catalina celia cesar
clara claudia cristina daniel daniela david diego eduardo elena elisa emilio emma enrique
esteban esther eva felipe fernando francisco gabriel gema gloria gonzalo guillermo hector
helena hugo ignacio ines irene isabel ivan jaime javier jesus joaquin jorge jose juan julia
julio laura leire leticia lola lucas lucia luis luz manuel marc marcos margarita maria marian
marina mario marta martina mateo mercedes miguel miriam monica natalia nerea nicolas noelia
nuria olga oscar pablo paco paloma patricia paula paz pedro pepe pilar rafael raquel ricardo
roberto rocio rosa ruben sandra sara sergio silvia sofia sonia susana teresa tomas valeria
vanesa veronica vicente victor victoria yolanda
"""
_COMPUESTOS = "ana maria|jose antonio|jose luis|juan carlos|juan jose|maria del mar|maria jose|miguel angel"
_TRATOS = (
    r"mama|papa|mami|papi|cariño|amor|cielo|tio|tia|abuel[oa]|hij[oa]|chic[oa]s?|"
    r"chaval(?:a|es|as)?|tronc[oa]|colega|herman[oa]|nen[ea]|peque"
)
_PERSONAS = rf"(?:{_COMPUESTOS}|{'|'.join(_NOMBRES.split())}|{_TRATOS})"
_PERSONA = re.compile(_PERSONAS)
_NOVA = re.compile(r"\bnova\b")

# Whisper puede marcar la llamada con una coma, o con una pregunta detrás del nombre.
_LLAMADA_CON_COMA = re.compile(
    r"^[\s¿¡«“\"]*(?:(?:oye|hola|mira|no)[, ]+)?([\w ]+?)(?=,)"
    r"|,\s*([\w ]+?)[\s.!?…»”\"]*$",
    re.IGNORECASE,
)
_NOMBRE_ANTES_DE_PREGUNTA = re.compile(r"^\s*([A-ZÁÉÍÓÚÜÑ][\w ]*?)\s*¿")

_A_TI = (
    r"(?:ti|contigo|usted|ustedes|eres|puedes|sabes|quieres|crees|piensas|tienes|"
    r"harias|podrias|querrias|deberias|vienes|vas|andas|viste|dijiste|"
    r"recuerdas|sientes|pareces|opinas|prefieres|necesitas|"
    r"has (?:ya )?(?:\w+(?:ado|ido)|visto|hecho|puesto|dicho|abierto|vuelto|roto|escrito|resuelto|impreso)\b)"
)
_TE = r"(?<!\bun )(?<!\bel )(?<!\bdel )(?<!\bde )\bte\b"
_SEGUNDA_PERSONA = re.compile(
    rf"\b{_A_TI}\b|{_TE}|\btu(?= (?:que|mism[oa]|{_A_TI})\b|$)"
    r"|\b(?:como |donde |ya |te |no |tu )estas\b"
    r"|\bestas (?=bien\b|mal\b|mejor\b|segur[oa]\b|\w+(?:ando|iendo|yendo)\b)"
)
_TILDES_PERSONALES = re.compile(r"\b(?:tú|estás)\b", re.IGNORECASE)

_VERBOS = (
    r"(?:busca|abre|pon|escribe|lee|cierra|quita|sube|baja|envia|apunta|traduce|calcula|"
    r"repite|reproduce|pausa|silencia|cambia|guarda|borra|copia|pega|corrige|resume|"
    r"redacta|muestra|minimiza|maximiza|activa|desactiva|bloquea|enciende|apaga|"
    r"recuerda|avisa|dime|cuenta|explica|enseña)"
    r"(?:melo|mela|melos|melas|me|lo|la|los|las|le|les)?"
)
# Primero recoge los usos que cuentan lo que hace alguien («mi hermano busca piso»).
_ORDEN = re.compile(
    r"\b(?:(?:el|ella|alguien|nadie) |"
    r"(?<!\ben )(?<!\bde )(?<!\ba )(?<!\bpor )(?:mi|tu|su|el|la|un|una) \w+ )"
    rf"(?:siempre |tambien )?{_VERBOS}\b"
    r"|\b(?:una|la|de) (?:baja|cuenta|copia|pausa|pega)\b"
    rf"|\b(?P<orden>{_VERBOS}|haz(?:me)? una captura|haz clic)\b"
)
_VALORA = re.compile(
    r"^(?:(?:pues |ah |uy )?no (?:pero|a ver|era eso|es eso|eso|asi|queria decir|(?:el|la) otr[oa])|"
    r"eso no|te has equivocado|esta mal|otra vez|gracias|muchas gracias|"
    r"genial|perfecto|muy bien|bien hecho|buen trabajo)\b"
)
_NO_CON_PAUSA = re.compile(r"^\s*[¡¿]?no\s*(?:[,;…]|\.{2,})", re.IGNORECASE)
_PREGUNTA = re.compile(
    r"^(?:(?:y|pero) )?(?:que|quien(?:es)?|como|cuando|donde|cuant[oa]s?|cual(?:es)?|por que)\b"
)
_COMENTARIO = re.compile(
    r"^(?:(?:y|pero) )?(?:que (?:calor|frio|sueño|hambre|sed|pena|lastima|rollo|"
    r"barbaridad|bien|bonit[oa]|mal|ganas|asco)|como (?:siempre|cada|todos|ayer))\b"
)

# Sin comas, hacen falta más pistas. «Pedro viene mañana» puede estar hablando de Pedro.
_PETICION_A_PERSONA = r"ven|vente|mira|oye|escucha|espera|pasa(?:me)?|trae(?:me)?|dame|llama(?:me)?"
_SALUDO = r"hola|adios|que tal|buenos dias|buenas (?:tardes|noches)|hasta luego"
_LLAMADA_INICIAL = re.compile(
    rf"^(?:(?:oye|hola|mira) )?{_PERSONAS} (?:no )?(?=(?:{_A_TI}|{_PETICION_A_PERSONA}|"
    rf"{_VERBOS}|{_SALUDO}|"
    r"te|por favor|donde estas|como estas|que haces|que pasa|me voy|me ayudas|nos vamos|gracias)\b)"
)
_LLAMADA_FINAL = re.compile(rf" {_PERSONAS}$")
_ANTES_DE_LLAMAR = re.compile(
    rf"\b(?:{_PETICION_A_PERSONA}|{_VERBOS}|{_SALUDO}|que ocurre|que sucede|ayudame|porfa|por favor)\b"
)
_NOMBRE_EN_LA_FRASE = re.compile(
    rf"\b(?:a|al|de|del|con|para|por|el|la|los|las|llama|{_VERBOS}|buscar|escribir|llamar|"
    r"archivo|carpeta|contacto|señor|señora)$"
)

_APARTE = re.compile(
    r"\b(?:no (?:(?:estoy|estaba|sigo) hablando|hablo|hablaba|hable) (?:contigo|con usted|a ti)|"
    r"no te (?:hablo|hablaba|hable)(?: a ti\b|$)|no (?:era|es|iba|va) para (?:ti|usted)|"
    r"(?:estoy|estaba) (?:hablando por (?:el )?(?:telefono|movil)|al telefono))\b"
)
_MULETILLA = re.compile(r"(vale|ok|okey|ya|ah|aja|m{2,}|eh|bueno|venga|vaya|uf|nada)(?: \1)?")
_CIERRE = re.compile(r"para(?: ya|te| te)?|calla(?:te| te)?|basta(?: ya)?|eso es todo|nada mas|adios|hasta luego")
_RUIDO = re.compile(
    r"^(?:subtitulos (?:por|de|hechos por|realizados por|creados por|traducidos por)|"
    r"subtitulado por|suscribete|no olvides suscribirte|(?:muchas )?gracias por ver"
    r"(?: el| este)? (?:video|canal)|amara org)\b"
)
_DA_PASO = re.compile(r"(?:^| )(?:digame en que puedo ayudarle|en que puedo ayudarle)$")


def _llama_a_otra_persona(texto, frase):
    """Busca un nombre usado para llamar, al principio o al final."""
    for llamada in _LLAMADA_CON_COMA.finditer(texto):
        candidato = llamada[1] or llamada[2]
        if _PERSONA.fullmatch(normalizar(candidato)):
            return True
    nombre = _NOMBRE_ANTES_DE_PREGUNTA.match(texto)
    if nombre and _PERSONA.fullmatch(normalizar(nombre[1])):
        return True
    if _LLAMADA_INICIAL.match(frase):
        return True
    final = _LLAMADA_FINAL.search(frase)
    if final:
        antes = frase[:final.start()]
        return not _NOMBRE_EN_LA_FRASE.search(antes) and bool(
            _SEGUNDA_PERSONA.search(antes) or _ANTES_DE_LLAMAR.search(antes) or _VALORA.match(antes)
        )
    return False


def a_quien(texto: str, ultimo_dicho: str = "") -> str:
    """Devuelve «nova», «otro» o «duda» según a quién parece ir lo oído."""
    frase = normalizar(texto)
    if _NOVA.search(frase):
        return "nova"
    if not frase:
        return "duda"
    if (_MULETILLA.fullmatch(frase) or _RUIDO.match(frase) or _APARTE.search(frase)
            or _llama_a_otra_persona(texto, frase)):
        return "otro"

    anterior = normalizar(ultimo_dicho)
    if (ultimo_dicho.rstrip().endswith("?") or anterior in ("digame", "a su servicio")
            or _DA_PASO.search(anterior) or _CIERRE.fullmatch(frase)):
        return "nova"
    if (_SEGUNDA_PERSONA.search(frase) or _TILDES_PERSONALES.search(texto)
            or _VALORA.match(frase) or _NO_CON_PAUSA.match(texto)
            or "¿" in texto or "?" in texto):
        return "nova"
    if _PREGUNTA.match(frase) and not _COMENTARIO.match(frase):
        return "nova"
    if any(coincidencia["orden"] for coincidencia in _ORDEN.finditer(frase)):
        return "nova"
    return "duda"

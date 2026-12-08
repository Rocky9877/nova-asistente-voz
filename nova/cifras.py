"""Los números escritos con cifras, pasados a palabras para decirlos en voz alta.

La voz clonada (Pocket TTS) no sabe leer cifras: «63 %» le sale como ruido («panisterme»), y «14:00» igual.
Con palabras («sesenta y tres por ciento») las dice perfectas. Por eso, antes de hablar, Nova cambia:
- 63 % -> sesenta y tres por ciento        - 14:00 -> catorce horas; 7:30 -> siete y media
- 1.299 € -> mil doscientos noventa y nueve euros   - 7,5 -> siete coma cinco
- -5 °C -> menos cinco grados               - 06/12/2026 -> seis de diciembre de dos mil veintiséis
- 21 minutos -> veintiún minutos; 1 hora -> una hora; a la 1 -> a la una
- 612345678 (teléfonos y códigos largos) -> cifra a cifra
"""

import re

UNIDADES = ["cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez", "once",
            "doce", "trece", "catorce", "quince", "dieciséis", "diecisiete", "dieciocho", "diecinueve", "veinte",
            "veintiuno", "veintidós", "veintitrés", "veinticuatro", "veinticinco", "veintiséis", "veintisiete",
            "veintiocho", "veintinueve"]
DECENAS = {3: "treinta", 4: "cuarenta", 5: "cincuenta", 6: "sesenta", 7: "setenta", 8: "ochenta", 9: "noventa"}
CENTENAS = {1: "ciento", 2: "doscientos", 3: "trescientos", 4: "cuatrocientos", 5: "quinientos", 6: "seiscientos",
            7: "setecientos", 8: "ochocientos", 9: "novecientos"}
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]
ORDINALES = {1: "primer", 2: "segund", 3: "tercer", 4: "cuart", 5: "quint", 6: "sext", 7: "séptim", 8: "octav",
             9: "noven", 10: "décim"}

# Palabras que acaban en -a y son masculinas ("21 días" -> "veintiún días"), y femeninas que no acaban en -a
MASCULINAS_EN_A = {"dia", "dias", "mapa", "mapas", "problema", "problemas", "programa", "programas", "sistema",
                   "sistemas", "tema", "temas", "idioma", "idiomas", "clima", "planeta", "planetas", "sofa", "sofas",
                   "esquema", "esquemas", "diploma", "poema", "poemas", "pijama", "telegrama", "dilema", "megapixel"}
FEMENINAS = {"vez", "veces", "imagen", "imagenes", "foto", "fotos", "mano", "manos", "red", "redes", "flor", "flores",
             "moto", "motos", "radio", "mujer", "mujeres", "noche", "noches", "tarde", "tardes", "parte", "partes",
             "clase", "clases", "llave", "llaves", "calle", "calles", "gente", "nube", "nubes", "piel", "sal",
             "leche", "carne", "fuente", "fuentes", "frase", "frases", "pestañas", "pestana", "pestanas"}
# Lo que puede seguir a un número sin ser lo que se cuenta ("1 de enero", "1 y 2"): se dice "uno"
NO_CUENTAN = {"de", "del", "y", "o", "u", "a", "al", "en", "por", "para", "con", "sin", "que", "es", "son", "mas",
              "menos", "coma", "entre", "hasta", "desde", "x", "e", "ni"}
SIMBOLOS = {"€": ("euro", "euros"), "$": ("dólar", "dólares"), "£": ("libra", "libras"), "°": ("grado", "grados"),
            "º": ("grado", "grados")}


def _sin_tildes(palabra):
    return palabra.lower().translate(str.maketrans("áéíóúü", "aeiouu"))


def _hasta_999(n):
    if n < 30:
        return UNIDADES[n]
    if n < 100:
        d, u = divmod(n, 10)
        return DECENAS[d] + (f" y {UNIDADES[u]}" if u else "")
    if n == 100:
        return "cien"
    c, resto = divmod(n, 100)
    return CENTENAS[c] + (" " + _hasta_999(resto) if resto else "")


def _genero(texto, genero):
    """'veintiuno' -> 'veintiún' (m) o 'veintiuna' (f); 'doscientos' -> 'doscientas' (f). genero "uno": tal cual."""
    if genero == "f":
        texto = re.sub(r"ientos\b", "ientas", texto)
    if genero in ("m", "f") and re.search(r"uno$", texto):
        if texto == "veintiuno":
            return "veintiún" if genero == "m" else "veintiuna"
        return texto[:-3] + ("un" if genero == "m" else "una")
    return texto


def en_letras(n, genero="uno"):
    """1299 -> 'mil doscientos noventa y nueve'. genero: "uno" (suelto), "m" (21 -> veintiún), "f" (veintiuna)."""
    if n < 0:
        return "menos " + en_letras(-n, genero)
    if n == 0:
        return "cero"
    if n >= 10 ** 12:
        return cifra_a_cifra(str(n))
    partes = []
    millones, resto = divmod(n, 1_000_000)
    miles, unidades = divmod(resto, 1000)
    if millones:
        partes.append("un millón" if millones == 1 else _genero(en_letras(millones), "m") + " millones")
    if miles:
        partes.append("mil" if miles == 1 else _genero(_hasta_999(miles), "f" if genero == "f" else "m") + " mil")
    if unidades:
        partes.append(_genero(_hasta_999(unidades), genero))
    elif millones and not miles and genero in ("m", "f"):
        partes.append("de")               # "2 millones de euros"
    return " ".join(partes)


def cifra_a_cifra(cifras):
    return " ".join(UNIDADES[int(c)] for c in cifras if c.isdigit())


def _genero_de(siguiente, anterior=""):
    """Si lo que se cuenta es masculino ("m": 21 minutos -> veintiún), femenino ("f": 21 horas -> veintiuna) o
    nada ("uno": 1 de enero)."""
    anterior = _sin_tildes(anterior)
    if anterior in ("la", "las"):
        return "f"                        # "a la 1", "las 21": son horas
    palabra = _sin_tildes(re.sub(r"[^\wñÑáéíóúÁÉÍÓÚüÜ]", "", siguiente or ""))
    if not palabra or not palabra.isalpha() or palabra in NO_CUENTAN:
        return "uno"
    if palabra in MASCULINAS_EN_A:
        return "m"
    if palabra in FEMENINAS or palabra.endswith(("a", "as", "cion", "ciones", "sion", "siones", "dad", "dades",
                                                 "tud", "tudes")):
        return "f"
    return "m"


def _hora(h, m):
    """14, 0 -> 'catorce horas'; 7, 30 -> 'siete y media'; 0, 19 -> 'doce y diecinueve'."""
    palabra = en_letras(12 if h == 0 else h, "f")
    if m == 0:
        return palabra + (" horas" if h > 12 else " en punto")
    if m == 15:
        return palabra + " y cuarto"
    if m == 30:
        return palabra + " y media"
    return f"{palabra} y {en_letras(m)}"


def _numero(entero, decimales=""):
    """'1.299' o '1299' y '5' -> el número en palabras (sin género)."""
    texto = en_letras(int(entero.replace(".", "")))
    if decimales:
        texto += " coma " + (cifra_a_cifra(decimales) if decimales.startswith("0") or len(decimales) > 2
                             else en_letras(int(decimales)))
    return texto


NUMERO = r"(?P<signo>-)?(?P<entero>\d{1,3}(?:\.\d{3})+|\d+)(?:[,.](?P<decimales>\d+))?"


def en_palabras(texto):
    """El texto con todos los números pasados a palabras, listo para la voz."""
    if not texto or not re.search(r"\d", texto):
        return texto

    def fecha(m):
        dia, mes, año = int(m["d"]), int(m["m"]), m["a"]
        if not (1 <= dia <= 31 and 1 <= mes <= 12):
            return m.group(0)
        resultado = f"{en_letras(dia)} de {MESES[mes - 1]}"
        if año:
            año = int(año) + (2000 if len(año) == 2 else 0)
            resultado += f" de {en_letras(año)}"
        return resultado
    texto = re.sub(r"\b(?P<d>\d{1,2})/(?P<m>\d{1,2})(?:/(?P<a>\d{4}|\d{2}))?\b", fecha, texto)

    def duracion(m):                      # 1:23:45 (lo que dura un vídeo)
        h, mi, s = int(m[1]), int(m[2]), int(m[3])
        return (f"{_genero(en_letras(h), 'f')} {'hora' if h == 1 else 'horas'}, "
                f"{_genero(en_letras(mi), 'm')} {'minuto' if mi == 1 else 'minutos'} y "
                f"{_genero(en_letras(s), 'm')} {'segundo' if s == 1 else 'segundos'}")
    texto = re.sub(r"\b(\d{1,2}):(\d{2}):(\d{2})\b", duracion, texto)
    texto = re.sub(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", lambda m: _hora(int(m[1]), int(m[2])), texto)
    # Rangos: "2-3 días" -> "dos a tres días"
    texto = re.sub(r"(?<=\d)\s*[-–]\s*(?=\d)", " a ", texto)
    # Ordinales: "1º", "2ª", "1.º" -> "primero", "segunda"
    texto = re.sub(r"\b(10|[1-9])\.?([ºª°])(?=\s|$|[,.;:!?)])",
                   lambda m: ORDINALES[int(m[1])] + ("a" if m[2] == "ª" else "o"), texto)

    # Con un símbolo delante o detrás: "63 %", "1.299 €", "€5", "-5 °C"
    def con_simbolo(m):
        numero = _numero(m["entero"], m["decimales"] or "")
        if m["signo"]:
            numero = "menos " + numero
        simbolo = m["antes"] or m["despues"]
        if simbolo == "%":
            return f"{numero} por ciento"
        uno, varios = SIMBOLOS[simbolo]
        if simbolo in "°º" and m["grados"]:
            varios = "grados"             # "-5 °C"
        es_uno = not m["decimales"] and m["entero"] == "1"
        return f"{_genero(numero, 'm') if not m['decimales'] else numero} {uno if es_uno else varios}"
    texto = re.sub(rf"(?P<antes>[€$£])\s?{NUMERO}(?P<despues>)(?P<grados>)", con_simbolo, texto)
    texto = re.sub(rf"(?<![\w.,]){NUMERO}\s?(?P<despues>%|€|\$|£|°|º)(?P<grados>\s?[CF]\b)?(?P<antes>)",
                   con_simbolo, texto)

    # El resto de números, mirando la palabra de antes y la de después para el género
    def numero(m):
        entero, decimales = m["entero"], m["decimales"]
        if re.fullmatch(r"\d{7,}", entero) and not entero.endswith("000") and not decimales:
            resultado = cifra_a_cifra(entero)          # teléfonos y códigos
        else:
            resultado = _numero(entero, decimales or "")
            if not decimales:
                antes = re.findall(r"[\wñáéíóú]+", texto[:m.start()][-20:])
                despues = re.match(r"\s*([\wñáéíóúÁÉÍÓÚ]+)", texto[m.end():])
                resultado = _genero(resultado, _genero_de(despues[1] if despues else "", antes[-1] if antes else ""))
        if m["signo"]:
            resultado = "menos " + resultado
        # Pegado a letras ("mp3", "4b"): con espacios, para que se oiga
        izquierda = " " if m.start() > 0 and texto[m.start() - 1].isalpha() else ""
        derecha = " " if m.end() < len(texto) and texto[m.end()].isalpha() else ""
        return izquierda + resultado + derecha
    # El signo menos solo cuando no va pegado a una palabra ("-5", no "COVID-19")
    patron = re.compile(r"(?P<signo>(?<![\w])-)?(?P<entero>\d{1,3}(?:\.\d{3})+(?!\d)|\d+)(?:[,.](?P<decimales>\d+))?")
    partes, ultimo = [], 0
    for m in patron.finditer(texto):
        partes += [texto[ultimo:m.start()], numero(m)]
        ultimo = m.end()
    partes.append(texto[ultimo:])
    return re.sub(r" {2,}", " ", "".join(partes))

"""Escribe «Libreta grande.md»: miles de preguntas que salen de reglas exactas (números, idiomas, siglos, elementos
químicos...). No se edita a mano; para eso está «Lo que sabe Nova.md», que además manda si repite una pregunta.

    python generar_libreta.py
"""

from datetime import date, timedelta
from pathlib import Path

from cifras import en_letras, en_palabras
from datos_libreta import IDIOMAS, MONEDAS, PAISES, PALABRAS, PALABRAS_IT_DE, tabla

LETRAS = dict(zip("abcdefghijklmnopqrstuvwxyz", (
    "a|be|ce|de|e|efe|ge|hache|i|jota|ka|ele|eme|ene|o|pe|cu|erre|ese|te|u|uve|uve doble|equis|i griega|zeta"
).split("|")))


def lista(cosas):
    """['uno', 'dos', 'tres'] -> 'uno, dos y tres'."""
    return cosas[0] if len(cosas) == 1 else ", ".join(cosas[:-1]) + " y " + cosas[-1]


def mayuscula(texto):
    return texto[0].upper() + texto[1:]


# --- Números en otros idiomas ---------------------------------------------------------------------------------------

def ingles(n):
    unidades = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                "sixteen seventeen eighteen nineteen").split()
    decenas = "twenty thirty forty fifty sixty seventy eighty ninety".split()
    if n < 20:
        return unidades[n]
    if n < 100:
        return decenas[n // 10 - 2] + (" " + unidades[n % 10] if n % 10 else "")
    if n < 1000:
        return unidades[n // 100] + " hundred" + (" and " + ingles(n % 100) if n % 100 else "")
    return "one thousand"


def frances(n):
    unidades = ("zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize "
                "dix-sept dix-huit dix-neuf").split()
    decenas = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}
    if n < 20:
        return unidades[n]
    if n < 70:
        d, u = divmod(n, 10)
        return decenas[d] + ("" if not u else " et un" if u == 1 else "-" + unidades[u])
    if n < 80:
        return "soixante et onze" if n == 71 else "soixante-" + unidades[n - 60]
    if n < 100:
        return "quatre-vingts" if n == 80 else "quatre-vingt-" + unidades[n - 80]
    if n < 1000:
        c, resto = divmod(n, 100)
        cientos = "cent" if c == 1 else unidades[c] + (" cent" if resto else " cents")
        return cientos + (" " + frances(resto) if resto else "")
    return "mille"


def italiano(n):
    unidades = ("zero uno due tre quattro cinque sei sette otto nove dieci undici dodici tredici quattordici quindici "
                "sedici diciassette diciotto diciannove").split()
    decenas = "venti trenta quaranta cinquanta sessanta settanta ottanta novanta".split()
    if n < 20:
        return unidades[n]
    if n == 100:
        return "cento"
    d, u = divmod(n, 10)
    base = decenas[d - 2]
    if u in (1, 8):
        base = base[:-1]
    return base + ("" if not u else "tré" if u == 3 else unidades[u])


def aleman(n):
    unidades = ("null eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn fünfzehn "
                "sechzehn siebzehn achtzehn neunzehn").split()
    decenas = "zwanzig dreißig vierzig fünfzig sechzig siebzig achtzig neunzig".split()
    if n < 20:
        return unidades[n]
    if n == 100:
        return "hundert"
    d, u = divmod(n, 10)
    return ("" if not u else ("ein" if u == 1 else unidades[u]) + "und") + decenas[d - 2]


def romano(n):
    letras = ""
    for valor, signo in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"),
                         (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        veces, n = divmod(n, valor)
        letras += signo * veces
    return letras


def factores(n):
    primo, salida = 2, []
    while n > 1:
        while n % primo == 0:
            salida.append(primo)
            n //= primo
        primo += 1
    return salida


# --- Elementos químicos, por número atómico -------------------------------------------------------------------------

ELEMENTOS = """hidrógeno H, helio He, litio Li, berilio Be, boro B, carbono C, nitrógeno N, oxígeno O, flúor F,
neón Ne, sodio Na, magnesio Mg, aluminio Al, silicio Si, fósforo P, azufre S, cloro Cl, argón Ar, potasio K,
calcio Ca, escandio Sc, titanio Ti, vanadio V, cromo Cr, manganeso Mn, hierro Fe, cobalto Co, níquel Ni, cobre Cu,
cinc Zn, galio Ga, germanio Ge, arsénico As, selenio Se, bromo Br, kriptón Kr, rubidio Rb, estroncio Sr, itrio Y,
circonio Zr, niobio Nb, molibdeno Mo, tecnecio Tc, rutenio Ru, rodio Rh, paladio Pd, plata Ag, cadmio Cd, indio In,
estaño Sn, antimonio Sb, telurio Te, yodo I, xenón Xe, cesio Cs, bario Ba, lantano La, cerio Ce, praseodimio Pr,
neodimio Nd, prometio Pm, samario Sm, europio Eu, gadolinio Gd, terbio Tb, disprosio Dy, holmio Ho, erbio Er,
tulio Tm, iterbio Yb, lutecio Lu, hafnio Hf, tántalo Ta, wolframio W, renio Re, osmio Os, iridio Ir, platino Pt,
oro Au, mercurio Hg, talio Tl, plomo Pb, bismuto Bi, polonio Po, astato At, radón Rn, francio Fr, radio Ra,
actinio Ac, torio Th, protactinio Pa, uranio U, neptunio Np, plutonio Pu, americio Am, curio Cm, berkelio Bk,
californio Cf, einstenio Es, fermio Fm, mendelevio Md, nobelio No, lawrencio Lr, rutherfordio Rf, dubnio Db,
seaborgio Sg, bohrio Bh, hasio Hs, meitnerio Mt, darmstatio Ds, roentgenio Rg, copernicio Cn, nihonio Nh,
flerovio Fl, moscovio Mc, livermorio Lv, teneso Ts, oganesón Og"""
FEMENINOS = {"plata"}


def preguntas():
    """(título, [(preguntas, respuesta)]). Los números van con cifras y al final se pasan todos a palabras."""
    for idioma, traducir, hasta in (("inglés", ingles, 1000), ("francés", frances, 1000),
                                    ("italiano", italiano, 100), ("alemán", aleman, 100)):
        yield f"Números en {idioma}", [
            ([f"cómo se dice el número {n} en {idioma}", f"cómo se dice {n} en {idioma}"],
             f"Se dice {traducir(n)}.") for n in range(hasta + 1)]

    yield "Números romanos", [
        ([f"cómo se escribe {n} en números romanos", f"cómo se escribe {n} en romano"],
         mayuscula(", ".join(LETRAS[c] for c in romano(n))) + ".") for n in range(1, 2101)]

    yield "Siglos", [
        ([f"a qué siglo pertenece el año {a}", f"en qué siglo está el año {a}"],
         f"El año {en_letras(a)} es del siglo {en_letras((a - 1) // 100 + 1)}.") for a in range(1, 2101)]

    yield "Años bisiestos", [
        ([f"es bisiesto el año {a}", f"el año {a} es bisiesto"],
         f"{'Sí' if a % 4 == 0 and (a % 100 or a % 400 == 0) else 'No'}, el año {en_letras(a)} "
         f"{'' if a % 4 == 0 and (a % 100 or a % 400 == 0) else 'no '}es bisiesto.") for a in range(1800, 2201)]

    primos = []
    for n in range(2, 1201):
        partes = factores(n)
        primos.append(([f"es primo el número {n}", f"{n} es un número primo", f"el {n} es primo"],
                       f"Sí, {en_letras(n)} es un número primo." if len(partes) == 1 else
                       f"No. Se puede dividir entre {en_letras(partes[0])}."))
    yield "Números primos", primos

    yield "Divisores", [
        ([f"cuáles son los divisores de {n}", f"dime los divisores de {n}"],
         mayuscula(lista([en_letras(d) for d in range(1, n + 1) if n % d == 0])) + ".") for n in range(2, 601)]

    yield "Factores primos", [
        ([f"cómo se descompone {n} en factores primos", f"cuáles son los factores primos de {n}"],
         f"Es un número primo: solo {en_letras(n)}." if len(factores(n)) == 1 else
         mayuscula(" por ".join(en_letras(f) for f in factores(n))) + ".") for n in range(2, 601)]

    yield "Cuadrados y cubos", [
        ([f"cuál es el cuadrado de {n}"], mayuscula(en_letras(n * n)) + ".") for n in range(1, 301)
    ] + [([f"cuál es el cubo de {n}"], mayuscula(en_letras(n ** 3)) + ".") for n in range(1, 101)
         ] + [([f"cuál es la raíz cuadrada de {n * n}"], mayuscula(en_letras(n)) + ".") for n in range(1, 301)]

    yield "Tablas grandes", [
        ([f"cuál es la tabla del {n}", f"dime la tabla del {n}"],
         mayuscula(lista([en_letras(n * i) for i in range(1, 11)])) + ".") for n in range(13, 101)]

    yield "Grados Fahrenheit", [
        ([f"cuántos grados fahrenheit son {g} grados {escala}"],
         f"{mayuscula(decimal(g * 9 / 5 + 32))} grados fahrenheit.")
        for escala in ("celsius", "centígrados") for g in range(0, 201)]

    yield "Millas y kilómetros", [
        ([f"cuántas millas son {k} kilómetros"], f"Unas {en_letras_f(round(k * 0.621371, 1))} millas.")
        for k in range(2, 301)
    ] + [([f"cuántos kilómetros son {m} millas"], f"Unos {decimal(m * 1.609344)} kilómetros.")
         for m in range(2, 301)]

    elementos = []
    for numero, elemento in enumerate(ELEMENTOS.replace("\n", " ").split(","), start=1):
        nombre, simbolo = elemento.split()
        el = "la" if nombre in FEMENINOS else "el"
        del_ = "de la" if el == "la" else "del"
        dicho = ", ".join(LETRAS[c] for c in simbolo.lower())
        elementos += [
            ([f"cuál es el símbolo químico {del_} {nombre}", f"cuál es el símbolo {del_} {nombre}"],
             mayuscula(dicho) + "."),
            ([f"cuál es el número atómico {del_} {nombre}"], mayuscula(en_letras(numero)) + "."),
            ([f"qué elemento tiene el número atómico {numero}"], f"{mayuscula(el)} {nombre}."),
        ]
    yield "Elementos químicos", elementos

    paises = []
    for continente, texto in PAISES.items():
        for pais, capital in tabla(texto, 2):
            paises += [([f"cuál es la capital de {pais}"], f"{capital}."),
                       ([f"en qué continente está {pais}"], f"En {continente}.")]
            if capital != pais:
                paises.append(([f"de qué país es capital {capital}", f"{capital} es la capital de qué país"],
                               f"De {pais}."))
    yield "Países y capitales", paises

    palabras = tabla(PALABRAS, 3)
    for columna, idioma in ((1, "inglés"), (2, "francés")):
        yield f"Palabras en {idioma}", [
            ([f"cómo se dice {fila[0]} en {idioma}"], f"Se dice {fila[columna]}.") for fila in palabras]
    for columna, idioma in ((1, "italiano"), (2, "alemán")):
        yield f"Palabras en {idioma}", [
            ([f"cómo se dice {fila[0]} en {idioma}"], f"Se dice {fila[columna]}.") for fila in tabla(PALABRAS_IT_DE, 3)]
    # Al revés, solo las palabras inglesas que significan una cosa
    significados = {}
    for espanol, ingles_, _ in palabras:
        significados.setdefault(ingles_, []).append(espanol)
    yield "Del inglés al español", [
        ([f"qué significa {extranjera} en inglés"], f"Significa {lista(cosas)}.")
        for extranjera, cosas in significados.items() if not extranjera.startswith("to ") and extranjera != cosas[0]]

    # Qué día de la semana cae cada fecha
    dias = "lunes martes miércoles jueves viernes sábado domingo".split()
    meses = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()
    fechas, dia = [], date(1900, 1, 1)
    while dia.year <= 2050:
        # Una forma basta: interprete.forma() iguala «fue», «es», «será», «cae», «de la semana» y «primero»
        fechas.append(([f"qué día fue el {dia.day} de {meses[dia.month - 1]} de {dia.year}"],
                       f"{mayuscula(dias[dia.weekday()])}."))
        dia += timedelta(days=1)
    yield "Días de la semana", fechas

    yield "Monedas e idiomas", [
        ([f"cuál es la moneda de {pais}", f"qué moneda se usa en {pais}"], f"{mayuscula(moneda)}.")
        for pais, moneda in tabla(MONEDAS, 2)
    ] + [([f"qué idioma se habla en {pais}", f"cuál es el idioma de {pais}"], f"{mayuscula(idioma)}.")
         for pais, idioma in tabla(IDIOMAS, 2)]

    cifra_hablada = lambda texto: mayuscula(", ".join(LETRAS[c] if c in LETRAS else en_letras(int(c)) for c in texto)) + "."
    yield "Binario y hexadecimal", [
        ([f"cómo se escribe {n} en binario", f"cuál es el {n} en binario"], cifra_hablada(format(n, "b")).replace("Cero", "Cero"))
        for n in range(1, 1025)
    ] + [([f"cómo se escribe {n} en hexadecimal", f"cuál es el {n} en hexadecimal"], cifra_hablada(format(n, "x")))
         for n in range(1, 513)]

    yield "Potencias", [
        ([f"cuánto es dos elevado a {n}", f"cuánto es dos a la {n}"], mayuscula(en_letras(2 ** n)) + ".") for n in range(2, 40)
    ] + [([f"cuánto es tres elevado a {n}", f"cuánto es tres a la {n}"], mayuscula(en_letras(3 ** n)) + ".")
         for n in range(2, 25)
    ] + [([f"cuánto es diez elevado a {n}"], mayuscula(en_letras(10 ** n)) + ".") for n in range(2, 12)]

    yield "Doble, triple y mitad", [
        ([f"cuál es el doble de {n}", f"cuánto es el doble de {n}"], mayuscula(en_letras(n * 2)) + ".") for n in range(1, 1001)
    ] + [([f"cuál es el triple de {n}", f"cuánto es el triple de {n}"], mayuscula(en_letras(n * 3)) + ".")
         for n in range(1, 501)
    ] + [([f"cuál es la mitad de {n}", f"cuánto es la mitad de {n}"], mayuscula(en_letras(n // 2)) + ".")
         for n in range(2, 2001, 2)]

    yield "Temperaturas", [
        ([f"cuántos grados celsius son {g} grados fahrenheit", f"cuántos grados centígrados son {g} grados fahrenheit"],
         mayuscula(f"{'unos ' if (g - 32) * 5 % 9 else ''}{decimal((g - 32) * 5 / 9)} grados celsius."))
        for g in range(32, 301)
    ] + [([f"cuántos kelvin son {g} grados celsius", f"cuántos kelvin son {g} grados centígrados"],
          f"Unos {decimal(g + 273.15)} kelvin.") for g in range(0, 101)]

    meses_ = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()
    dias_mes = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    yield "Meses", [
        ([f"cuántos días tiene {mes}"],
         "Veintiocho, o veintinueve si el año es bisiesto." if i == 1 else f"{mayuscula(en_letras(dias_mes[i]))}.")
        for i, mes in enumerate(meses_)
    ] + [([f"qué mes es el número {i + 1}", f"cuál es el mes número {i + 1}"], f"{mayuscula(mes)}.")
         for i, mes in enumerate(meses_)
    ] + [([f"qué número de mes es {mes}", f"qué número tiene el mes de {mes}"], f"{mayuscula(en_letras(i + 1))}.")
         for i, mes in enumerate(meses_)]

    # Tiempo: (lo que se pide, de qué, por cuánto se multiplica, femenino)
    for pedida, dada, factor, femenina in (
            ("cuántos segundos", "minutos", 60, False), ("cuántos minutos", "horas", 60, False),
            ("cuántos segundos", "horas", 3600, False), ("cuántas horas", "días", 24, True),
            ("cuántos días", "semanas", 7, False), ("cuántas horas", "semanas", 168, True),
            ("cuántos meses", "años", 12, False), ("cuántos minutos", "días", 1440, False)):
        nombre = pedida.split()[1]
        yield f"De {dada} a {nombre}", [
            ([f"{pedida} son {n} {dada}", f"{pedida} hay en {n} {dada}"],
             f"{mayuscula(en_letras(n * factor, 'f') if femenina else en_letras(n * factor))} {nombre}.")
            for n in range(2, 301)]

    # Medidas: (lo que se pide, de qué, por cuánto se multiplica, la respuesta es femenina)
    for pedida, dada, factor, femenina in (
            ("cuántas libras", "kilos", 2.204623, True), ("cuántos kilos", "libras", 0.453592, False),
            ("cuántos pies", "metros", 3.28084, False), ("cuántos metros", "pies", 0.3048, False),
            ("cuántas pulgadas", "centímetros", 0.393701, True), ("cuántos centímetros", "pulgadas", 2.54, False),
            ("cuántos galones", "litros", 0.264172, False), ("cuántos litros", "galones", 3.785412, False),
            ("cuántas yardas", "metros", 1.093613, True), ("cuántas onzas", "gramos", 0.035274, True)):
        nombre = pedida.split()[1]
        decir = en_letras_f if femenina else decimal
        yield f"De {dada} a {nombre}", [
            ([f"{pedida} son {n} {dada}"],
             f"{'Unas' if femenina else 'Unos'} {decir(n * factor)} {nombre}.") for n in range(2, 501)]


def decimal(valor):
    """12.34 -> 'doce coma tres' (un decimal, y ninguno si es redondo)."""
    entero, resto = divmod(round(valor * 10), 10)
    return en_letras(entero) + (f" coma {en_letras(resto)}" if resto else "")


def en_letras_f(valor):
    """Como decimal(), delante de una palabra femenina: 'veintiuna millas'."""
    entero, resto = divmod(round(valor * 10), 10)
    return en_letras(entero, "uno" if resto else "f") + (f" coma {en_letras(resto)}" if resto else "")


def texto_de_la_libreta():
    lineas = ["Libreta grande de Nova. La escribe `generar_libreta.py`: no la edite a mano.", ""]
    for titulo, entradas in preguntas():
        lineas += [f"# {titulo}", ""]
        for formas, respuesta in entradas:
            lineas += ["## " + " | ".join(en_palabras(f) for f in formas), respuesta, ""]
    return "\n".join(lineas)


if __name__ == "__main__":
    texto = texto_de_la_libreta()
    (Path(__file__).parent / "Libreta grande.md").write_text(texto, encoding="utf-8")
    print("preguntas:", texto.count("\n## "))

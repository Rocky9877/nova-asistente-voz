"""Piezas que usan varias partes de Nova."""

import re
import unicodedata
from dataclasses import dataclass
from typing import Callable, Optional


def normalizar(texto):
    """Minúsculas, sin tildes ni signos, con un solo espacio entre palabras."""
    texto = texto.lower().replace("ñ", "\0")
    texto = unicodedata.normalize("NFD", texto)
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    texto = texto.replace("\0", "ñ")
    texto = re.sub(r"[^a-zñ0-9 ]", " ", texto)
    return " ".join(texto.split())


def recuperar(original, fragmento, hasta_el_final=False):
    """Devuelve el trozo de `original` (con tildes, mayúsculas y signos) que corresponde a
    `fragmento`, que es parte de la frase ya normalizada. Si no lo encuentra, el fragmento tal cual.

    hasta_el_final: incluye todo lo que va detrás (para dictar, así no se pierde el punto final).
    """
    buscadas = fragmento.split()
    if not buscadas or not original:
        return fragmento
    palabras = []   # (palabra normalizada, dónde empieza y dónde acaba su trozo en el original)
    for trozo in re.finditer(r"\S+", original):
        for palabra in normalizar(trozo.group()).split():
            palabras.append((palabra, trozo.start(), trozo.end()))
    n = len(buscadas)
    for i in range(len(palabras) - n + 1):
        if [p for p, _, _ in palabras[i:i + n]] == buscadas:
            fin = len(original) if hasta_el_final else palabras[i + n - 1][2]
            return original[palabras[i][1]:fin].strip()
    return fragmento


# --- Números ------------------------------------------------------------------

NUMEROS = {
    "cero": 0, "un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6,
    "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14,
    "quince": 15, "dieciseis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19, "veinte": 20,
    "veintiuno": 21, "veintiun": 21, "veintiuna": 21, "veintidos": 22, "veintitres": 23, "veinticuatro": 24,
    "veinticinco": 25, "veintiseis": 26, "veintisiete": 27, "veintiocho": 28, "veintinueve": 29,
    "treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "setenta": 70, "ochenta": 80,
    "noventa": 90, "cien": 100, "ciento": 100,
}
NIVELES = {"tope": 100, "maximo": 100, "todo": 100, "minimo": 0, "mitad": 50, "medio": 50}


def numero_de(texto):
    """'50', 'cincuenta', 'treinta y cinco por ciento', 'el máximo' -> número (o None)."""
    texto = re.sub(r"\b(por ciento|porciento|por cien)\b", "", texto)
    texto = re.sub(r"^(el|la|lo)\s+", "", texto.strip()).strip()
    texto = re.sub(r"^(un|una)\s+(?=\d|[a-z])", "", texto) if len(texto.split()) > 1 else texto   # "un treinta"
    if re.fullmatch(r"\d{1,4}", texto):
        return int(texto)
    if texto in NIVELES:
        return NIVELES[texto]
    palabras = [p for p in texto.split() if p != "y"]
    if not palabras or any(p not in NUMEROS for p in palabras):
        return None
    return sum(NUMEROS[p] for p in palabras)


# --- Horas --------------------------------------------------------------------

HORAS = ["doce", "una", "dos", "tres", "cuatro", "cinco", "seis",
         "siete", "ocho", "nueve", "diez", "once"]


def hora_en_palabras(momento):
    """17:40 -> 'las seis menos 20 de la tarde'; 13:15 -> 'la una y cuarto de la tarde'."""
    h, m = momento.hour, momento.minute
    if m > 30 and m % 5 == 0:
        h = (h + 1) % 24
        minutos = " menos cuarto" if m == 45 else f" menos {60 - m}"
    elif m == 0:
        minutos = " en punto"
    elif m == 15:
        minutos = " y cuarto"
    elif m == 30:
        minutos = " y media"
    else:
        minutos = f" y {m}"

    if 6 <= h < 12:
        periodo = "de la mañana"
    elif h == 12:
        periodo = "del mediodía"
    elif 13 <= h < 21:
        periodo = "de la tarde"
    elif h >= 21 or h == 0:
        periodo = "de la noche"
    else:
        periodo = "de la madrugada"

    palabra = HORAS[h % 12]
    articulo = "la" if palabra == "una" else "las"
    return f"{articulo} {palabra}{minutos} {periodo}"


def hora_hablada(ahora):
    """17:40 -> 'Son las seis menos 20 de la tarde.'"""
    texto = hora_en_palabras(ahora)
    return f"{'Es' if texto.startswith('la ') else 'Son'} {texto}."


# --- Respuestas -----------------------------------------------------------------

class NoSePuede(Exception):
    """Una acción que no se ha podido hacer. El mensaje es lo que dirá Nova."""


@dataclass
class Respuesta:
    texto: str
    # Lo que hace en el ordenador. Si devuelve un texto, Nova dice ese texto en lugar de `texto`.
    accion: Optional[Callable[[], Optional[str]]] = None
    salir: bool = False                           # cerrar Nova del todo
    # "Apágate": como apagada (sin esfera ni la IA cargada), pero sin cerrarse, para poder oír su nombre
    dormir: bool = False
    fin_conversacion: bool = False                # volver a esperar a que la llamen
    si_acepta: Optional["Respuesta"] = None       # qué hacer si después dicen "sí"
    # Si ha hecho una pregunta ("¿Qué quiere que busque?"): qué hacer con la contestación
    # None como resultado deja que la frase siga por las reglas normales.
    al_contestar: Optional[Callable[[str], Optional["Respuesta"]]] = None
    # False si conviene repasar la frase con el transcriptor preciso antes de actuar
    # (búsquedas con texto libre, o cosas que no ha entendido).
    fiable: bool = True
    entendida: bool = True                        # False si no ha sabido qué hacer
    # True si hace falta el texto exacto, con tildes y signos (dictar): siempre se repasa con Whisper.
    dictado: bool = False
    # Volver a esperar a que la llamen solo si está sonando algo (música, un vídeo), para no
    # confundirlo con órdenes. Si no suena nada, se le puede seguir hablando ("más", "un poco menos").
    fin_si_suena: bool = False
    # Si ha cambiado el volumen o el brillo: (qué, dirección +1/-1, puntos), para entender "más" o "otro poco"
    ajuste: Optional[tuple] = None
    # La frase podría seguir ("baja el volumen..." "...al 30"): esperar algo más de silencio antes de actuar
    puede_seguir: bool = False
    # Lo que dice mientras arranca una acción larga o se prepara una búsqueda.
    antes: Optional[str] = None
    # Si está, la acción es larga (una tarea entera): se hace en otro hilo y se puede cortar con
    # «Nova, para» o con un clic en la esfera. Al cortarla se llama a esto, que devuelve qué decir.
    # (Si la acción devuelve una Respuesta, se dice su texto y queda pendiente su "sí" o su pregunta.)
    al_cortar: Optional[Callable[[], str]] = None
    # Una frase que cuenta algo en vez de pedirlo ("esta canción no me gusta", "la pantalla me deja ciego"):
    # solo se hace si la han llamado por su nombre. En mitad de una conversación, sin "Nova", será que
    # se lo dicen a otra persona.
    indirecta: bool = False
    # Una contestación de la IA al charlar: lo siguiente que se diga, aunque no lleve "Nova", sigue la charla.
    charla: bool = False
    # Una pregunta de saber ("¿qué significa especial?", "¿cómo se dice perro en inglés?"): si la IA está lista,
    # la contesta ella; esta respuesta (buscarlo en Google) queda solo para cuando la IA no lo sabe.
    saber: bool = False
    # Prepara en segundo plano mientras Nova dice `antes`. Devuelve la acción que se ejecuta al acabar de hablar.
    preparar_accion: Optional[Callable[[], Callable[[], Optional[str]]]] = None
    pedido_musical: str = ""                     # título que se puede recuperar con «ponla»
    sitio_musical: str = ""                      # destino elegido en esta orden
    si_rechaza: Optional["Respuesta"] = None      # qué hacer si después dicen "no"
    leer_con_magpie: bool = False                 # El usuario confirmó el envío de este texto a Magpie.
    privada: bool = False                        # Excluir el turno del contexto que puede salir a la nube.


def para_hablar(texto, maximo=500):
    """Lo que escribe la IA, listo para decirlo en voz alta: sin asteriscos, almohadillas, emojis ni comillas
    alrededor, en una sola línea y no demasiado largo (cortado al final de una frase)."""
    texto = re.sub(r"[*_#`~|>\[\]{}]", " ", str(texto or ""))
    texto = "".join(c for c in texto if ord(c) < 0x2190)   # fuera flechas, símbolos y emojis
    texto = " ".join(texto.split()).strip(" \"'«»")
    if len(texto) > maximo:
        corte = max(texto.rfind(signo, 0, maximo) for signo in ".!?")
        texto = texto[:corte + 1] if corte > maximo // 3 else texto[:maximo].rsplit(" ", 1)[0] + "…"
    return texto

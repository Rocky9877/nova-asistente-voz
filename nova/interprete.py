"""Entender frases dichas «a su manera» con la IA gratis (Ollama, en este mismo ordenador).

Cuando Nova no entiende una frase («la pantalla me está dejando ciego»), le pregunta a la IA cuál de sus
órdenes sencillas resuelve lo que se pide («baja el brillo»). La IA solo puede elegir de una lista corta y
sin peligro: no puede apagar, borrar, escribir ni enviar nada. Nova pregunta antes de hacerlo
(«¿Quiere que baje el brillo?») y, si le dicen que sí, se aprende la frase: la próxima vez la entiende a la
primera, sin la IA (se guarda en aprendidas.json). Lo que contesta a una pregunta de saber («explícame qué son
las sumas») también se guarda (respuestas.json): la próxima vez se lo dice al momento.

Si no se pide ninguna orden (se charla, se cuenta algo, se pregunta algo que la IA sabe), la IA elige «charlar» y
escribe ella misma lo que contesta Nova: así se puede hablar con Nova de cualquier cosa. La IA tiene presente lo
que la persona le pidió recordar (memoria.py).

Para que vaya rápido, la conversación con la IA solo crece por el final: así recuerda lo que ya leyó (las
instrucciones) y cada frase nueva tarda unos 4 s en vez de 20. Por eso se prepara al arrancar Nova, en
segundo plano, y se vuelve a preparar cuando «encárgate de...» (que usa la misma IA) la ha ocupado. Por lo
mismo, lo que se apunta o se olvida en la memoria se le cuenta delante de la frase siguiente, sin empezar de cero.
"""

import json
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import nube
from cifras import en_palabras
from agente import MODELO, URL, preparar_ia
from comun import NoSePuede, normalizar, para_hablar

CONTEXTO = 4096      # lo que la IA tiene presente (en tokens). Con 4096 ocupa unos 3 GB de memoria.
# Cuando la conversación pasa de esto (en tokens, más o menos), se empieza otra (en segundo plano, unos 20 s), para
# no pasarse del contexto: una orden con su respuesta ocupa unos 40 tokens; una charla, unos 100.
MAX_LARGO = 3200
ESPERA = 25          # segundos, como mucho, sin que la IA mande nada (va mandando la respuesta a trozos)
# Y como mucho en total: una charla larga con el ordenador muy ocupado puede pasar de 25 s, y es una pena perderla
ESPERA_TOTAL = 40
MAX_APRENDIDAS = 500
MAX_RECUERDOS = 30   # lo que se le cuenta a la IA de la memoria (lo más reciente)
ESPERA_NUBE = 12     # con la IA de pago: si tarda más, se usa la gratis
# Lo hablado hace un momento, lo resuelvan las reglas o la IA, para entender «otra de él», «eso» o «y en Sevilla»
TURNOS_RECIENTES = 6
CADUCA_LO_HABLADO = 300     # segundos
# De esto no se guarda nada: no hace falta para entender la frase siguiente y no debe salir del ordenador
PRIVADO = re.compile(r"\b(contraseña|contrasena|clave|pin|tarjeta|correo|email|gmail|mensaje|portapapeles)s?\b")
# La frase se apoya en algo dicho antes (ya normalizada, sin tildes)
REFERENCIA = re.compile(
    r"^(?:y |pero |mejor (?:que |a )|en vez de )|\b(eso|esto|aquello|ese|esa|esos|esas|otra|otro|mismo|misma|antes|alli|ahi)\b|"
    r"\bde (el|ella|ellos)$|"
    r"\b(pon|abre|busca|cierra|quita|ensena|dime|repite|para|pausa|sigue|cambia|baja|sube|deja)"
    r"(me)?(lo|la|los|las)\b")

# Solo para la IA de pago (la gratis es pequeña y sus instrucciones están medidas: no se tocan)
INSTRUCCIONES_NUBE = (
    "\nLa frase sale de un reconocedor de voz: puede tener palabras mal escritas, gramática informal o estar a "
    "medias; entiéndela por el sentido. Si dice «eso», «lo», «otra», «él» o empieza por «y», busca a qué se "
    "refiere en lo hablado hace un momento y en lo que te pidió recordar, y pon en el dato el nombre concreto. "
    "No inventes personas, horas, cantidades, nombres ni intenciones que no haya dicho, ni cambies el sentido: "
    "«no pongas música» no es poner música (es charlar: «Entendido, no pongo nada»). Elige aclarar solo si de "
    "verdad caben dos lecturas o no se sabe a qué se refiere, con una pregunta corta y concreta; si con el "
    "contexto basta, no preguntes."
)
INSTRUCCIONES_INFORMALES = (
    " Distingue una instrucción afirmativa («esto está altísimo, un pelín menos») "
    "de una hipótesis, una cita o una petición de dejarlo igual. Si la persona corrige su propia frase, "
    "sigue la petición corregida y conserva sus límites («bájalo un poco, sin quitarlo» no pide silenciar). "
    "Usa el contexto más reciente que encaje, pero pide aclaración si sigue habiendo varios referentes posibles. "
    "Si corrige un dato anterior («mejor que sean quince»), conserva el resto de esa petición. "
    "Si Nova pidió confirmar algo, trata la pregunta como pendiente hasta que la persona lo confirme."
)

# acción: (para qué sirve, la orden de Nova ({d} es el dato), qué pregunta antes de hacerlo)
# Sin pregunta (None): no cambia nada, así que lo hace directamente.
# La lista es corta a propósito: cada opción de más confunde a una IA pequeña.
ACCIONES = {
    "bajar_brillo": ("la pantalla deslumbra o molesta su luz", "baja el brillo", "¿Quiere que baje el brillo?"),
    "subir_brillo": ("la pantalla se ve oscura", "sube el brillo", "¿Quiere que suba el brillo?"),
    "bajar_volumen": ("suena muy alto", "baja el volumen", "¿Quiere que baje el volumen?"),
    "subir_volumen": ("se oye poco", "sube el volumen", "¿Quiere que suba el volumen?"),
    "silenciar": ("quitar todo el sonido", "silencia el sonido", "¿Quiere que quite el sonido?"),
    "pausa": ("parar música o vídeo", "pausa", "¿Quiere que lo ponga en pausa?"),
    "siguiente": ("cambiar de canción", "siguiente canción", "¿Quiere que pase a la siguiente canción?"),
    "abrir": ("usar un programa o web; dato: cuál", "abre {d}", "¿Quiere que abra {d}?"),
    "buscar": ("averiguar algo; dato: qué", "busca {d} en google", "¿Quiere que busque {d} en Google?"),
    "poner": ("escuchar o ver algo; dato: qué", "pon {d} en youtube", "¿Quiere que ponga {d} en YouTube?"),
    "temporizador": ("cuenta atrás; dato: minutos", "pon un temporizador de {d} minutos",
                     "¿Quiere que ponga un temporizador de {d} minutos?"),
    "despertador": ("levantarse; dato: hora", "despiértame a las {d}", "¿Quiere que le despierte a las {d}?"),
    "recordar": ("que le avise de algo más tarde; dato: qué y cuándo", "recuérdame {d}",
                 "¿Quiere que le recuerde {d}?"),
    "captura": ("guardar imagen de la pantalla", "captura de pantalla", "¿Quiere que haga una captura de pantalla?"),
    "modo_oscuro": ("molesta el fondo blanco", "modo oscuro", "¿Quiere que ponga el modo oscuro?"),
    "minimizar": ("despejar las ventanas", "minimiza todo", "¿Quiere que minimice todas las ventanas?"),
    "bloquear": ("se va y nadie debe usar el ordenador", "bloquea el ordenador", "¿Quiere que bloquee el ordenador?"),
    "bateria": ("cuánta carga queda", "cuánta batería queda", None),
    "hora": ("qué hora es", "qué hora es", None),
    # Sin orden: lo que contesta Nova lo escribe la IA (el dato)
    "aclarar": ("no está claro lo que quiere: frase cortada, sin sentido o que puede ser dos cosas distintas; "
                "dato: una pregunta corta para saber qué quiere exactamente", "", None),
    "charlar": ("no pide nada de lo de arriba: charla, cuenta algo, pregunta algo que sabes o pide tu opinión; "
                "dato: lo que le contestas", "", None),
}

# Solo para la IA de pago, que no se confunde con una lista larga (la gratis es pequeña: se queda con la de arriba)
ACCIONES_NUBE = {
    "mirar_pantalla": ("ver, describir, resumir o responder algo sobre lo que se ve en la pantalla", "qué ves en la pantalla", None),
    "pulsar": ("entrar, abrir o pinchar algo que se ve en la ventana (una clase, un botón, un enlace); dato: su "
               "nombre", "haz clic en {d}", "¿Quiere que pulse {d}?"),
    "leer_pantalla": ("leer en voz alta, palabra por palabra, lo escrito", "lee la pantalla", None),
    "botones": ("saber qué se puede pulsar", "qué botones hay", None),
    "bajar_pagina": ("ver lo que hay más abajo", "rueda abajo", None),
    "subir_pagina": ("ver lo que hay más arriba", "rueda arriba", None),
    "al_final": ("ir al final de la página", "baja al final", None),
    "fecha": ("qué día es", "qué día es hoy", None),
    "avisos": ("alarmas y recordatorios pendientes", "qué avisos tengo", None),
    "atras": ("volver a la página anterior", "vuelve atrás", "¿Quiere que vuelva atrás?"),
    "adelante": ("avanzar a la página siguiente", "adelante", "¿Quiere que vaya adelante?"),
    "recargar": ("la página no carga bien", "recarga la página", "¿Quiere que recargue la página?"),
    "nueva_pestana": ("abrir una pestaña", "nueva pestaña", "¿Quiere que abra una pestaña nueva?"),
    "cerrar_pestana": ("quitar la pestaña actual", "cierra la pestaña", "¿Quiere que cierre la pestaña?"),
    "recuperar_pestana": ("cerró una pestaña sin querer", "reabre la pestaña", "¿Quiere que recupere la pestaña?"),
    "otra_pestana": ("pasar a otra pestaña", "siguiente pestaña", "¿Quiere que pase a la siguiente pestaña?"),
    "pestana_anterior": ("volver a la otra pestaña", "pestaña anterior", "¿Quiere que vuelva a la pestaña anterior?"),
    "ampliar": ("la letra se ve pequeña", "amplía", "¿Quiere que amplíe?"),
    "pantalla_completa": ("ver a pantalla completa", "pantalla completa", "¿Quiere que ponga pantalla completa?"),
    "salir_completa": ("quitar la pantalla completa", "sal de pantalla completa", "¿Quiere que quite la pantalla completa?"),
    "cerrar_ventana": ("cerrar la ventana actual", "cierra la ventana", "¿Quiere que cierre la ventana?"),
    "minimizar_ventana": ("apartar solo esta ventana", "minimiza la ventana", "¿Quiere que minimice la ventana?"),
    "maximizar": ("agrandar la ventana", "maximiza la ventana", "¿Quiere que maximice la ventana?"),
    "cambiar_ventana": ("volver a lo otro que tenía abierto", "cambia de ventana", "¿Quiere que cambie de ventana?"),
    "escritorio": ("ver el escritorio", "muestra el escritorio", "¿Quiere que muestre el escritorio?"),
    "ventana_izquierda": ("colocar la ventana a la izquierda", "pon la ventana a la izquierda", "¿Quiere que ponga la ventana a la izquierda?"),
    "ventana_derecha": ("colocar la ventana a la derecha", "pon la ventana a la derecha", "¿Quiere que ponga la ventana a la derecha?"),
    "cancion_anterior": ("repetir la canción de antes", "canción anterior", "¿Quiere que vuelva a la canción anterior?"),
    "continuar": ("seguir con la música o el vídeo", "continúa", "¿Quiere que continúe?"),
    "activar_sonido": ("volver a oír", "activa el sonido", "¿Quiere que active el sonido?"),
    "modo_claro": ("fondo blanco", "modo claro", "¿Quiere que ponga el modo claro?"),
    "copiar": ("copiar lo seleccionado", "copia", "¿Quiere que copie lo seleccionado?"),
    "deshacer": ("deshacer lo último", "deshaz", "¿Quiere que deshaga lo último?"),
    "seleccionar_todo": ("marcar todo", "selecciona todo", "¿Quiere que seleccione todo?"),
    "descargas": ("ver lo descargado", "abre las descargas", "¿Quiere que abra sus descargas?"),
    "notificaciones": ("ver las notificaciones", "abre las notificaciones", "¿Quiere que abra las notificaciones?"),
    "wifi": ("problemas o ajustes del wifi", "abre el wifi", "¿Quiere que abra los ajustes del wifi?"),
    "bluetooth": ("conectar cascos u otro aparato", "abre el bluetooth", "¿Quiere que abra los ajustes del bluetooth?"),
    "administrador_tareas": ("el ordenador va lento o algo está colgado", "abre el administrador de tareas", "¿Quiere que abra el administrador de tareas?"),
    "volumen_al": ("volumen a una cifra; dato: número", "sube el volumen al {d}", "¿Quiere que ponga el volumen al {d}?"),
    "brillo_al": ("brillo a una cifra; dato: número", "pon el brillo al {d}", "¿Quiere que ponga el brillo al {d}?"),
    "buscar_en_pagina": ("encontrar una palabra en la página; dato: cuál", "busca en la página {d}", "¿Quiere que busque {d} en la página?"),
    "buscar_archivo": ("encontrar un archivo suyo; dato: nombre o tema", "busca el archivo {d}", "¿Quiere que busque el archivo {d}?"),
    "apuntar": ("anotar algo en sus notas; dato: qué", "apunta {d}", "¿Quiere que apunte «{d}»?"),
}
TODAS = {**ACCIONES, **ACCIONES_NUBE}
# No se aprenden: dependen de lo que haya delante, y pulsar siempre se pregunta
SIN_APRENDER = {"mirar_pantalla", "pulsar", "apuntar"}

# Primero hace de "intérprete" (así acierta más con las órdenes) y solo al charlar habla como Nova
INSTRUCCIONES = (
    "Eres el intérprete de Nova, un asistente de voz. Elige la acción que resuelve lo que dice la persona "
    "y rellena el dato si hace falta (si no, déjalo vacío).\n"
    + "\n".join(f"{nombre}: {para}" for nombre, (para, _, _) in ACCIONES.items())
    + "\nAl charlar, el dato es lo que contesta Nova, que es elegante como una buena mayordoma y trata siempre de "
    "usted (nunca de tú: «pruebe», no «prueba»; «le recomiendo», no «te recomiendo»): una o dos frases cortas y "
    "naturales, en español; se dicen en voz alta, así que sin listas, "
    "emojis ni símbolos. Lo que se sabe sin internet (qué significa una palabra, cómo se dice algo en otro idioma, "
    "cultura general, ciencia, historia, consejos) lo contestas tú charlando, como en una conversación normal. "
    "Si no está claro lo que pide (la frase está cortada, no tiene sentido o puede querer decir dos cosas), no "
    "adivines ni contestes cualquier cosa: elige aclarar y pregúntale qué quiere exactamente. "
    "No te inventes datos: elige buscar solo si te preguntan algo que no sabes seguro o de actualidad (noticias, "
    "resultados, precios, qué tiempo hará). Un comentario no se busca: se charla."
)

# Ejemplos que la IA lee una sola vez, al prepararse: le enseñan cómo contestar.
# (Ninguno es de las frases de prueba de prueba_ia.py, para que la nota de la prueba sea justa.)
EJEMPLOS = [
    ("me molesta lo fuerte que suena", "bajar_volumen", ""),
    ("con esta luz no veo bien lo que pone", "subir_brillo", ""),
    ("me apetece escuchar algo de rock", "poner", "rock"),
    ("el arroz tarda veinte minutos", "temporizador", "20"),
    ("tengo que llamar a mi madre a las ocho", "recordar", "llamar a mi madre a las 8"),
    ("hoy he ido al gimnasio", "charlar", "Excelente. Seguro que le ha sentado de maravilla."),
    ("qué me recomiendas para cenar", "charlar", "Algo ligero: una tortilla francesa con ensalada nunca falla."),
    ("qué quiere decir efímero", "charlar", "Efímero es lo que dura muy poco tiempo, como una pompa de jabón."),
    ("cómo se dice gracias en inglés", "charlar", "Se dice thank you."),
    ("quién escribió el Quijote", "charlar", "Miguel de Cervantes, a principios del siglo diecisiete."),
    ("cómo quedó ayer el partido del madrid", "buscar", "resultado del partido del real madrid de ayer"),
    ("ponme lo del otro día pero el otro", "aclarar", "Perdone, no le sigo. ¿Qué quiere que le ponga exactamente?"),
    ("por qué escrito no se está dale al de la", "aclarar", "Disculpe, no le he entendido bien. ¿Qué quiere que haga?"),
]

FORMATO = {
    "type": "object",
    "properties": {"accion": {"type": "string", "enum": list(ACCIONES)}, "dato": {"type": "string"}},
    "required": ["accion", "dato"],
}
FORMATO_NUBE = {**FORMATO, "properties": {"accion": {"type": "string", "enum": list(TODAS)},
                                          "dato": {"type": "string"}}}


def orden_de(accion, dato=""):
    """(orden de Nova, pregunta para confirmarla o None) para lo que eligió la IA; None si no hay nada que hacer
    (también al charlar: no es una orden)."""
    if accion not in TODAS or not TODAS[accion][1]:
        return None
    _, orden, pregunta = TODAS[accion]
    dato = " ".join((dato or "").split()).strip(" .,;:¿?¡!")
    if accion in ("buscar", "poner"):          # la IA a veces repite el sitio: «... en Google en Google»
        dato = re.sub(r"\s+en (google|youtube)$", "", dato, flags=re.I)
    if "{d}" in orden and not dato:
        return None
    if accion == "temporizador":
        dato = re.sub(r"\s*minutos?$", "", dato)
        if dato in ("1", "uno", "un"):
            orden, pregunta = "pon un temporizador de 1 minuto", "¿Quiere que ponga un temporizador de un minuto?"
        elif not re.fullmatch(r"\d+|[a-zñáéíóú]+( y [a-zñáéíóú]+)?", dato) or re.search(r"\bhora", dato):
            # "media hora", "un cuarto de hora", "1 hora y media": sin "minutos" detrás
            orden, pregunta = f"pon un temporizador de {dato}", f"¿Quiere que ponga un temporizador de {dato}?"
    if accion == "despertador" and not re.match(r"\d", dato):
        dato = re.sub(r"^(a las|a la)\s+", "", dato)   # "a las siete" -> "siete"; "mañana a las 7" se queda
        if not re.match(r"^(una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce)\b", dato):
            orden, pregunta = "despiértame {d}", "¿Quiere que le despierte {d}?"
    return orden.format(d=dato), pregunta.format(d=dato) if pregunta else None


def _patron_de(orden):
    """La orden de una acción como patrón (normalizado), para comprobar las frases aprendidas."""
    trozos = normalizar(orden.replace("{d}", " DATO ")).split()
    return " ".join(".+" if t == "dato" else re.escape(t) for t in trozos)


# Lo único que puede guardarse como frase aprendida: órdenes de la lista de arriba (y sus variantes)
PERMITIDAS = re.compile("^(" + "|".join(
    [_patron_de(orden) for nombre, (_, orden, _) in TODAS.items() if orden and nombre not in SIN_APRENDER]
    + [_patron_de("pon un temporizador de {d}"), _patron_de("despiértame {d}")]) + ")$")


# Preguntas de saber: la contestación vale para otro día, así que se guarda (respuestas.json) y la próxima vez se
# dice al momento, sin «Un momento» ni IA.
ENTRADILLA = re.compile(r"^((me )?(explicame|explicas|explica|explicar|explicarme|dime|dices|decirme|sabes) )+")
DE_SABER = re.compile(
    r"^(que (es|son|era|fue|fueron|significa|quiere decir)|como (se dice|se escribe|se hace|funciona|funcionan)|"
    r"quien (es|fue|era|escribio|pinto|invento|descubrio)|quienes (son|fueron|eran)|para que sirven?|por que|"
    r"cual es|cuales son|cuando (fue|nacio|murio)|donde (esta|queda)|cuanto (es|son|mide|miden|pesa|pesan)|"
    r"traduce)\b")
# Con alguna de estas palabras, la contestación depende de lo que se hablaba, de quién pregunta o del día
NO_SIEMPRE_IGUAL = set("""eso esto aquello ese esa esos esas este estos estas lo ella ellos ellas aqui ahi alli asi
otro otra otros otras mas tambien entonces antes despues luego
mi mis me yo conmigo tu tus te ti usted nos nuestro nuestra tengo soy estoy
hoy ayer mañana ahora actual actualmente ultimo ultima ultimos proximo proxima hora fecha tiempo temperatura
precio cuesta noticias resultado partido presidente
opinas piensas crees parece recomiendas chiste cuento adivinanza""".split())
# Si la IA no lo sabía, no se guarda: otra vez puede que acierte
NO_LO_SABIA = re.compile(r"\b(no lo se|no tengo acceso|no dispongo|no estoy segur[oa]|no lo conozco|no tengo (esa |ese )?(informacion|dato))\b")


def clave_de_saber(frase):
    """Con qué se guarda la respuesta a una pregunta de saber («explícame qué son las sumas» -> «que son las
    sumas»), o None si la respuesta puede cambiar de una vez a otra («¿y eso por qué?», «¿qué es mi...?»)."""
    texto = normalizar(frase)
    entrada = ENTRADILLA.match(texto)
    resto = texto[entrada.end():] if entrada else texto
    if NO_SIEMPRE_IGUAL.intersection(resto.split()):
        return None
    pregunta = DE_SABER.match(resto)
    if pregunta:
        # tiene que decir de qué: «¿cuál es?» o «¿por qué no?» a secas siguen lo que se hablaba
        return resto if any(len(p) >= 3 for p in resto[pregunta.end():].split()) else None
    if entrada and "explica" in entrada.group() and len(resto.split()) >= 2:
        return "explica " + resto                           # «explícame las sumas»
    return None


LIBRETA = "Lo que sabe Nova.md"     # respuestas escritas a mano, que se pueden ampliar con Obsidian
LIBRETA_GRANDE = "Libreta grande.md"   # miles de preguntas generadas (generar_libreta.py), al lado de la otra
ARTICULOS = set("el la los las un una unos unas".split())
# «qué día de la semana será el primero de mayo de...» y «qué día fue el uno de mayo de...» son la misma pregunta
DIA_DE_UNA_FECHA = re.compile(r"^que dia (?:de (?:la )?semana )?(?:fue|es|era|sera|cae|caera|cayo) (?:el )?(\w+(?: y \w+)?) "
                              r"(?:de )?(?=(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|"
                              r"octubre|noviembre|diciembre) (?:de|del) )")


def _singular(palabra):
    """«sumas» y «suma», «fracciones» y «fracción» quedan igual (no hace falta que sea una palabra de verdad)."""
    if len(palabra) <= 3:
        return palabra
    palabra = palabra[:-1] if palabra.endswith("s") else palabra
    return palabra[:-1] if len(palabra) > 3 and palabra.endswith("e") else palabra


def forma(frase):
    """La pregunta sin lo que no la cambia, para reconocerla dicha de otra manera: «explícame qué son las sumas»,
    «¿qué es una suma?» y «explícame la suma» dan lo mismo."""
    texto = normalizar(en_palabras(frase))          # «el cuadrado de 25» y «de veinticinco» son lo mismo
    entrada = ENTRADILLA.match(texto)
    resto = texto[entrada.end():] if entrada else texto
    resto = re.sub(r"^(cual es|cuales son|que son)\b", "que es", resto)
    resto = re.sub(r"^que quiere decir\b", "que significa", resto)
    resto = re.sub(r"^quien fue\b", "quien es", resto)
    resto = DIA_DE_UNA_FECHA.sub(lambda m: f"que dia fue {'uno' if m[1] == 'primero' else m[1]} de ", resto)
    if entrada and resto.split(" ", 1)[0] in ARTICULOS:
        resto = "que es " + resto                     # «explícame la gravedad», «dime la capital de Francia»
    resto = re.sub(r"(ientos|ientas|\bciento|\bmil) (un|una)\b", r"\1 uno", resto)   # 201 no es 200
    return " ".join(_singular(p) for p in resto.split() if p not in ARTICULOS)


def leer_libreta(texto):
    """{forma de la pregunta: respuesta} de la libreta: cada «## pregunta | otra manera» y, debajo, la respuesta."""
    respuestas, preguntas, lineas = {}, [], []
    for linea in texto.splitlines() + ["#"]:
        if linea.startswith("#"):
            contestacion = para_hablar(" ".join(lineas), maximo=600)
            for pregunta in preguntas:
                if contestacion and forma(pregunta):
                    respuestas[forma(pregunta)] = contestacion
            preguntas = linea[3:].split("|") if linea.startswith("## ") else []
            lineas = []
        elif "[[" not in linea:                       # los enlaces de Obsidian no se dicen
            lineas.append(linea)
    return respuestas


class Libreta:
    """Las respuestas de «Lo que sabe Nova.md» y, si está al lado, de la libreta grande. Se vuelve a leer sola cuando se cambia, sin reiniciar Nova."""

    def __init__(self, archivo=None):
        self.archivo = Path(archivo) if archivo else None
        self._respuestas = {}
        self._cambiada = None
        self._leidas = {}                  # {archivo: (cuándo se cambió, sus respuestas)}: la grande tarda en leerse
        self._candado = threading.Lock()   # que no la lean dos a la vez

    def respuesta(self, frase):
        if self.archivo:
            try:
                with self._candado:
                    grande = self.archivo.with_name(LIBRETA_GRANDE)
                    archivos = ([grande] if grande.exists() else []) + [self.archivo]   # la escrita a mano manda
                    cambiada = [(a, a.stat().st_mtime_ns) for a in archivos]
                    if cambiada != self._cambiada:
                        respuestas = {}
                        for a, cuando in cambiada:    # solo se vuelve a leer la que ha cambiado
                            if self._leidas.get(a, (None,))[0] != cuando:
                                self._leidas[a] = cuando, leer_libreta(a.read_text(encoding="utf-8-sig"))
                            respuestas.update(self._leidas[a][1])
                        self._respuestas, self._cambiada = respuestas, cambiada
            except (OSError, UnicodeError):
                pass                                  # a medio guardar o borrada: se queda con lo que tenía
        return self._respuestas.get(forma(frase))


class Respuestas:
    """Lo que Nova contesta al momento: lo escrito en la libreta y lo que ya contestó la IA a preguntas de saber.
    Una respuesta vacía quiere decir «esto se busca en Google» (la IA no lo sabía). Lo de la IA, si hay archivo,
    se guarda para la próxima vez."""

    def __init__(self, archivo=None, libreta=None):
        self.archivo = Path(archivo) if archivo else None
        self.libreta = Libreta(libreta)
        if libreta:                       # la grande tarda un par de segundos: se lee ya, sin hacer esperar
            threading.Thread(target=self.libreta.respuesta, args=("",), daemon=True).start()
        self._respuestas = {}
        if self.archivo and self.archivo.exists():
            try:
                datos = json.loads(self.archivo.read_text(encoding="utf-8"))
                self._respuestas = {clave: texto for clave, texto in datos.items() if isinstance(texto, str)}
            except (OSError, ValueError, AttributeError):
                self._respuestas = {}

    @staticmethod
    def _clave(frase):
        clave = clave_de_saber(frase)
        return forma(clave) if clave else None

    def respuesta(self, frase):
        """La respuesta escrita o guardada («» si hay que buscarlo en Google), o None si no hay ninguna."""
        escrita = self.libreta.respuesta(frase)
        # La de la libreta manda, salvo que dijeran que estaba mal (si luego la corrigen, vuelve a valer)
        if escrita and escrita != self._respuestas.get("no: " + forma(frase)):
            return escrita
        return self._respuestas.get(self._clave(frase))

    def guardar(self, frase, texto):
        clave = self._clave(frase)
        # Si acaba preguntando, no es una respuesta que valga para otra vez
        if not clave or texto.endswith("?") or NO_LO_SABIA.search(normalizar(texto)):
            return
        self._respuestas.pop(clave, None)
        self._respuestas[clave] = texto
        while len(self._respuestas) > MAX_APRENDIDAS:      # las más viejas, fuera
            self._respuestas.pop(next(iter(self._respuestas)))
        self._escribir()

    def olvidar(self, frase):
        escrita = self.libreta.respuesta(frase)
        if escrita:
            self._respuestas["no: " + forma(frase)] = escrita
        habia = self._respuestas.pop(self._clave(frase), None)
        if escrita or habia is not None:
            self._escribir()

    def __len__(self):
        return len(self._respuestas)

    def _escribir(self):
        if not self.archivo:
            return
        try:
            self.archivo.write_text(json.dumps(self._respuestas, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass


class Aprendidas:
    """Frases que Nova no entendía y que, tras preguntar, resultaron ser una orden
    («la pantalla me deja ciego» -> «baja el brillo»). Si hay archivo, se guardan para la próxima vez."""

    def __init__(self, archivo=None):
        self.archivo = Path(archivo) if archivo else None
        self._frases = {}
        if self.archivo and self.archivo.exists():
            try:
                datos = json.loads(self.archivo.read_text(encoding="utf-8"))
                self._frases = {normalizar(frase): orden for frase, orden in datos.items()
                                if isinstance(orden, str) and PERMITIDAS.match(normalizar(orden))}
            except (OSError, ValueError, AttributeError):
                self._frases = {}

    def orden(self, frase):
        """La orden aprendida para esa frase (ya normalizada), o None."""
        return self._frases.get(normalizar(frase))

    def aprender(self, frase, orden):
        frase = normalizar(frase)
        # «ponme otra de él» quiere decir una cosa distinta cada vez: no se aprende
        if (not 1 <= len(frase.split()) <= 8 or REFERENCIA.search(frase)
                or not PERMITIDAS.match(normalizar(orden))):
            return False
        self._frases.pop(frase, None)
        self._frases[frase] = orden
        while len(self._frases) > MAX_APRENDIDAS:      # las más viejas, fuera
            self._frases.pop(next(iter(self._frases)))
        self._escribir()
        return True

    def olvidar(self, frase):
        if self._frases.pop(normalizar(frase), None) is not None:
            self._escribir()

    def __len__(self):
        return len(self._frases)

    def _escribir(self):
        if not self.archivo:
            return
        try:
            self.archivo.write_text(json.dumps(self._frases, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass


def _pedir(ruta, cuerpo=None, espera=10):
    datos = json.dumps(cuerpo).encode("utf-8") if cuerpo is not None else None
    peticion = urllib.request.Request(URL + ruta, data=datos, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(peticion, timeout=espera) as respuesta:
        return json.load(respuesta)


def _validar(elegida):
    """(acción, dato) si lo que contestó la IA tiene sentido; si no, None."""
    if not isinstance(elegida, dict) or elegida.get("accion") not in TODAS:
        return None
    dato = elegida.get("dato") or ""
    if not isinstance(dato, str):
        dato = str(dato)
    dato = " ".join(dato.split())
    return elegida["accion"], dato if elegida["accion"] in ("charlar", "aclarar") else dato[:80]   # la charla se acorta al decirla


class Interprete:
    def __init__(self, archivo=None, modelo=MODELO, pensar=None, memoria=None, nube_permitida=False):
        """archivo: dónde se guardan las frases aprendidas (None: solo en memoria, como en las pruebas).
        pensar: para las pruebas, una función (frase) -> {"accion": ..., "dato": ...} que hace de IA.
        memoria: lo que la persona pidió recordar (memoria.Memoria), para que la IA lo tenga presente.
        nube_permitida: puede usar la IA de pago si está encendida en config.json (solo la Nova de verdad)."""
        self.nube_permitida = nube_permitida
        self.aprendidas = Aprendidas(archivo)
        carpeta = Path(archivo).parent if archivo else None
        self.respuestas = Respuestas(carpeta / "respuestas.json", carpeta / LIBRETA) if carpeta else Respuestas()
        self.modelo = modelo
        self._pensar_con = pensar
        self.memoria = memoria
        self._notas = []              # cambios en la memoria que aún no sabe la IA (se le cuentan con la próxima frase)
        self._activo = False          # True cuando Nova la ha puesto en marcha con preparar()
        self._lista = False           # la IA está cargada y ya ha leído las instrucciones
        self._calentando = False
        self._no_antes_de = 0.0       # si falló al prepararse, no se reintenta hasta entonces
        self._mensajes = []
        self._cerrojo = threading.Lock()
        self._hablado = []            # (número, cuándo, lo que dijo la persona, lo que contestó Nova)
        self._turno = 0
        self._sabe_hasta = 0          # hasta qué turno se le ha contado a la IA gratis

    def lista(self):
        """True si puede contestar ya (unos 4 s; con la de pago, 1 o 2); si no, entender() devuelve None enseguida."""
        return self._pensar_con is not None or self._lista or self._con_nube()

    def _con_nube(self):
        """True si ahora se usa la IA de pago (solo la Nova de verdad: en las pruebas, nunca)."""
        return self.nube_permitida and nube.activa()

    # --- Prepararla --------------------------------------------------------------------------

    def preparar(self, solo_local=False):
        """Carga la IA y le hace leer las instrucciones, en segundo plano (tarda unos 20 a 30 s).
        No hace nada si ya está lista o preparándose. Con la IA de pago activa no carga la gratis (así no
        ocupa sus 3 GB de memoria): solo se carga si la de pago falla."""
        if (self._pensar_con is not None or self._calentando or time.monotonic() < self._no_antes_de
                or (not solo_local and self._con_nube())):
            return
        self._activo = True
        self._calentando = True
        threading.Thread(target=self._calentar, name="ia", daemon=True).start()

    def _calentar(self):
        try:
            with self._cerrojo:
                if self._lista and self._sigue_cargada():
                    return
                self._lista = False
                preparar_ia(self.modelo, solo_local=True)
                self._notas.clear()       # las instrucciones ya llevan la memoria tal como está ahora
                mensajes = [{"role": "system", "content": self.instrucciones()}]
                for frase, accion, dato in EJEMPLOS:
                    mensajes += [{"role": "user", "content": frase},
                                 {"role": "assistant", "content": json.dumps({"accion": accion, "dato": dato},
                                                                             ensure_ascii=False)}]
                mensajes.append({"role": "user", "content": "hola"})
                mensajes.append({"role": "assistant", "content": self._preguntar(mensajes, espera=240)})
                self._mensajes = mensajes
                self._lista = True
        except (NoSePuede, urllib.error.URLError, OSError, ValueError, KeyError, TypeError):
            self._lista = False
            self._no_antes_de = time.monotonic() + 120
        finally:
            self._calentando = False

    def instrucciones(self):
        """Las instrucciones, con lo que la persona le ha pedido recordar (lo más reciente)."""
        recuerdos = self.memoria.textos(MAX_RECUERDOS) if self.memoria is not None else []
        if not recuerdos:
            return INSTRUCCIONES
        return (INSTRUCCIONES + "\nLo que la persona te ha pedido que recuerdes (úsalo si viene a cuento):\n"
                + "\n".join(f"- {texto}" for texto in recuerdos))

    def anotar(self, nota):
        """Un cambio en la memoria («La persona te ha contado: ...»): la IA lo sabrá con la próxima frase."""
        self._notas.append(nota)

    def apuntar(self, dicho, contestado):
        """Un turno de la conversación, para que la IA sepa de qué se venía hablando."""
        dicho = " ".join((dicho or "").split())
        contestado = " ".join((contestado or "").split())
        if not dicho or PRIVADO.search(normalizar(dicho)) or PRIVADO.search(normalizar(contestado)):
            return
        self._turno += 1
        self._hablado = (self._hablado + [(self._turno, time.monotonic(), dicho[:120],
                                           contestado[:120])])[-TURNOS_RECIENTES:]

    def _recientes(self):
        ahora = time.monotonic()
        return [turno for turno in self._hablado if ahora - turno[1] < CADUCA_LO_HABLADO]

    @staticmethod
    def _contado(turnos):
        return "\n".join(f"- La persona: «{dicho}». Nova: «{contestado}»" for _, _, dicho, contestado in turnos)

    def _con_notas(self, frase):
        """La frase, con delante lo que ha cambiado en la memoria desde la última. Si se apoya en algo anterior
        («eso», «otra») que la IA gratis no ha oído, se le cuentan los dos últimos turnos (solo entonces: cada
        palabra de más le cuesta tiempo)."""
        if REFERENCIA.search(normalizar(frase)):
            nuevos = [t for t in self._recientes() if t[0] > self._sabe_hasta][-2:]
            if nuevos:
                frase = f"(Hace un momento:\n{self._contado(nuevos)})\n{frase}"
        if not self._notas:
            return frase
        return "".join(f"({nota})\n" for nota in self._notas) + frase

    def _entender_en_la_nube(self, frase, cancelar=None):
        """(acción, dato) según la IA de pago, None si contestó algo sin sentido, o False si ha fallado.
        Cada vez se manda todo (instrucciones, ejemplos y lo hablado hace un momento), en una sola llamada."""
        sistema = (self.instrucciones() + "\nTambién puedes elegir:\n"
                   + "\n".join(f"{nombre}: {para}" for nombre, (para, _, _) in ACCIONES_NUBE.items())
                   + "\nSÍ puedes ver la pantalla (mirar_pantalla) y pulsar lo que hay en ella: nunca digas que no tienes "
                     "acceso. «Entra en X», si X no es un programa ni una web conocida, es pulsar." + INSTRUCCIONES_NUBE + INSTRUCCIONES_INFORMALES)
        recientes = self._recientes()
        if recientes:
            sistema += "\nLo hablado hace un momento (lo último, al final):\n" + self._contado(recientes)
        mensajes = [{"role": "system", "content": sistema}]
        for ejemplo, accion, dato in EJEMPLOS:
            mensajes += [{"role": "user", "content": ejemplo},
                         {"role": "assistant", "content": json.dumps({"accion": accion, "dato": dato},
                                                                     ensure_ascii=False)}]
        mensajes.append({"role": "user", "content": frase})
        contenido = nube.intentar(mensajes, FORMATO_NUBE, maximo=300, temperatura=0, espera=ESPERA_NUBE,
                                  encargo=frase, cancelar=cancelar)
        if cancelar is not None and cancelar.is_set():
            return None
        if contenido is None:
            return False
        try:
            elegida = _validar(json.loads(contenido))
        except ValueError:
            return False
        if elegida is None:
            return False
        self._notas.clear()                # las instrucciones ya llevan la memoria tal como está ahora
        return elegida

    def _sigue_cargada(self):
        """True si la IA sigue cargada tal como la dejamos. Si «encárgate de...» la ha usado (con más
        contexto) o Ollama la ha descargado, habría que volver a leerlo todo."""
        try:
            cargados = _pedir("/api/ps", espera=3).get("models", [])
        except (urllib.error.URLError, OSError, ValueError):
            return False
        for modelo in cargados:
            if self.modelo in (modelo.get("name"), modelo.get("model")):
                return modelo.get("context_length") in (None, CONTEXTO)
        return False

    def _preguntar(self, mensajes, espera, total=None, cancelar=None):
        """Lo que contesta la IA. espera: segundos, como mucho, sin que mande nada; total: como mucho en total
        (si no se da, espera). Si se pasa, TimeoutError, y Ollama deja de escribir al cortarse la conexión."""
        cuerpo = {
            "model": self.modelo, "messages": mensajes, "stream": True,   # a trozos: se ve que sigue escribiendo
            "think": False,           # sin "pensar en voz alta": tardaría mucho más
            "keep_alive": -1,         # cargada mientras Nova esté abierta (soltar() la descarga al cerrar)
            "format": FORMATO,
            "options": {"temperature": 0, "num_ctx": CONTEXTO, "num_predict": 160},   # 160: cabe una charla
        }
        limite = time.monotonic() + (total or espera)
        peticion = urllib.request.Request(URL + "/api/chat", data=json.dumps(cuerpo).encode("utf-8"),
                                          headers={"Content-Type": "application/json"})
        trozos = []
        with urllib.request.urlopen(peticion, timeout=espera) as respuesta:
            for linea in respuesta:
                if cancelar is not None and cancelar.is_set():
                    return None
                if not linea.strip():
                    continue
                trozo = json.loads(linea)
                trozos.append(trozo["message"]["content"])        # si Ollama manda un error, KeyError
                if trozo.get("done"):
                    return "".join(trozos)
                if time.monotonic() > limite:
                    raise TimeoutError("la IA tarda demasiado")
        raise ValueError("la IA no ha terminado de contestar")

    def soltar(self):
        """Al cerrar o dormir Nova: descarga la IA para devolver la memoria (unos 3 GB).
        preparar() la vuelve a cargar."""
        if not self._activo:
            return
        self._lista = False
        try:
            _pedir("/api/generate", {"model": self.modelo, "keep_alive": 0}, espera=5)
        except (urllib.error.URLError, OSError, ValueError):
            pass

    # --- Entender una frase ------------------------------------------------------------------

    def entender(self, frase, cancelar=None):
        """(acción, dato) que elige la IA para la frase, o None si no está lista, tarda demasiado o falla."""
        if self._pensar_con is not None:
            return _validar(self._pensar_con(frase))
        if self._con_nube():
            entendida = self._entender_en_la_nube(frase, cancelar)
            if entendida is not False:
                return entendida
            if not self._lista:            # la de pago ha fallado: la gratis se prepara para la próxima frase
                self.preparar(solo_local=True)
                return None
        if not self._lista:
            if self._activo:
                self.preparar()
            return None
        if not self._cerrojo.acquire(blocking=False):
            return None                                  # se está preparando
        volver_a_preparar = False
        try:
            if not self._sigue_cargada():
                self._lista, volver_a_preparar = False, True
                return None
            notas = list(self._notas)
            contado = self._turno
            turno = {"role": "user", "content": self._con_notas(frase)}
            try:
                contenido = self._preguntar(self._mensajes + [turno], ESPERA, ESPERA_TOTAL, cancelar)
            except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError):
                self._lista, volver_a_preparar = False, True
                return None
            if cancelar is not None and cancelar.is_set():
                return None
            del self._notas[:len(notas)]       # ya las sabe
            if REFERENCIA.search(normalizar(frase)):
                self._sabe_hasta = contado
            self._mensajes.append(turno)
            self._mensajes.append({"role": "assistant", "content": contenido})
            if sum(len(m["content"]) for m in self._mensajes) / 3.2 > MAX_LARGO:
                self._lista, volver_a_preparar = False, True   # demasiado larga: otra conversación nueva
            try:
                return _validar(json.loads(contenido))
            except ValueError:
                return None
        finally:
            self._cerrojo.release()
            if volver_a_preparar:
                self.preparar()

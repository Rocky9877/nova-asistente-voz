"""Traduce peticiones indirectas claras a órdenes que Nova ya entiende."""

import re

from comun import NUMEROS, numero_de


_CORTESIA = re.compile(r"^(?:por favor|porfa) | (?:por favor|porfa|porfavor)$")
_EQUIPO = r"(?:ordenador|computadora|computador|pc|portatil|laptop|equipo)"
_AUDIO = r"(?:el (?:audio|sonido|volumen)|la musica)"
_REPRODUCCION = r"(?:la (?:musica|cancion|reproduccion)|el (?:video|video que esta sonando))"
_MINUTOS = (
    rf"(?:[0-9]{{1,4}}|{'|'.join(NUMEROS)}|"
    r"(?:treinta|cuarenta|cincuenta|sesenta|setenta|ochenta|noventa) y "
    r"(?:uno|un|dos|tres|cuatro|cinco|seis|siete|ocho|nueve))"
)

# Con la puntuación ya quitada, una petición musical puede llevar otra orden pegada al título.
_OTRA_PETICION = re.compile(
    r"\b(?:y|luego|despues|tambien|ademas|entonces|ahora) "
    r"(?:(?:luego|despues|tambien|ademas|ahora) )?(?:no )?"
    r"(?:abre|abreme|entra|cierra|pon|ponme|reproduce|sube|subeme|baja|bajame|pausa|silencia|quita|"
    r"activa|desactiva|minimiza|maximiza|siguiente|pasa|busca|buscame|dime|avisa|avisame|bloquea|"
    r"subas|bajes|cierres|abras|pares|quites)\b"
    r"|\b(?:apaga|apagate|apagalo|reinicia|suspende|d[ei]scon+ect\w*|desactivate|cierrate|"
    r"vete a dormir|borra|vacia la papelera|escribe|escribeme|teclea|envia|envialo|manda|mandalo|compra|compralo)\b"
)
# Cerebro reconoce estas expresiones incluso en mitad de «pon ... en YouTube».
_SE_CONFUNDE_CON_UNA_ORDEN = re.compile(
    r"\b(?:captura de pantalla|captura la pantalla|pantallazo|screenshot|haz(?:me)? una captura|saca una captura|"
    r"adios|hasta luego|hasta pronto|nos vemos|hasta otra|chao|chau|eso es todo|nada mas|ya esta|descansa|"
    r"espacio libre|espacio en el disco|espacio en disco|espacio (?:me )?queda|espacio tengo|espacio hay|"
    r"cuanto espacio|almacenamiento libre|nivel de (?:carga|bateria))\b"
)
_MUSICA_DUDOSA = re.compile(
    r"^(?:si|como|cuando|donde|porque|por que|que|a alguien|lo que|lo de)\b"
    r"|^(?:tu|su|una|la) (?:opinion|respuesta|explicacion|version de los hechos)\b"
    r"|^(?:un[ao]? |el |la )?(?:alarma|recordatorio|temporizador|cuenta atras|chiste)\b"
    r"|^(?:algo|algo de|un poco|un poco de|un poquito|un poquito de|nada|todo|eso|esto|aquello|otra cosa|"
    r"(?:la|esa|esta|otra|una) cancion|(?:el|ese|este|otro|un) (?:video|tema)|(?:la )?musica|"
    r"(?:el )?(?:sonido|audio|volumen|brillo)|la radio|las noticias|el noticiero|(?:en )?youtube)$"
    r"|\b(?:pero|aunque|mientras|para que|si puedes|ayer|anteayer|el otro dia|hace rato|mañana|"
    r"a las|dentro de|con (?:el|la) (?:volumen|sonido|brillo)|o)\b"
    r"|\ben (?:spotify|apple music|amazon music|soundcloud|netflix|la radio|mi (?:movil|celular))\b"
)


def _poner(coincidencia):
    tema = coincidencia["tema"].removesuffix(" en youtube")
    if _MUSICA_DUDOSA.search(tema) or _OTRA_PETICION.search(tema) or _SE_CONFUNDE_CON_UNA_ORDEN.search(tema):
        return None
    return f"pon {tema} en youtube"


def _temporizador(coincidencia):
    minutos = numero_de(coincidencia["minutos"])
    if not minutos:
        return None
    unidad = "minuto" if minutos == 1 else "minutos"
    return f"pon un temporizador de {minutos} {unidad}"


_REGLAS = [
    # Bajar y subir el brillo.
    (r"me (?:esta deslumbrando|deslumbra) (?:la pantalla|el brillo de la pantalla)", "baja el brillo"),
    (r"la pantalla (?:me (?:deslumbra|ciega|deja cieg[oa]|esta dejando cieg[oa])|brilla demasiado)", "baja el brillo"),
    (r"me molesta (?:la luz|el brillo) (?:de la pantalla|del monitor)", "baja el brillo"),
    (r"(?:la pantalla esta|el monitor esta) (?:muy|demasiado) brillante", "baja el brillo"),
    (r"(?:hay|tiene) demasiado brillo (?:en la pantalla|el monitor)", "baja el brillo"),
    (r"(?:la pantalla|el monitor) (?:esta|se ve) (?:muy |demasiado )?oscur[oa]", "sube el brillo"),
    (r"(?:no|casi no|apenas) veo (?:nada |bien )?(?:en (?:la )?pantalla|en el monitor)", "sube el brillo"),
    (r"no se ve (?:nada|bien) (?:en la pantalla|en el monitor) de lo oscur[oa] que esta", "sube el brillo"),
    (r"(?:le falta brillo a la pantalla|la pantalla necesita mas luz)", "sube el brillo"),
    (r"(?:pon|deja) la pantalla un poco mas clara", "sube el brillo"),

    # Bajar y subir el volumen.
    (rf"(?:{_AUDIO} )?(?:esta|suena|se oye|se escucha) (?:muy|demasiado) (?:alt[oa]|fuerte)", "baja el volumen"),
    (r"(?:me revienta los oidos|me (?:esta dejando|deja) sord[oa] (?:el audio|el sonido|la musica))", "baja el volumen"),
    (r"(?:un poco |un poquito )?mas (?:bajito|bajita|suavecito|flojito)", "baja el volumen"),
    (r"(?:el audio|el sonido|la musica) (?:me retumba|me taladra) en los oidos", "baja el volumen"),
    (r"no (?:oigo|escucho) (?:nada|casi nada)(?: de la musica| del (?:audio|video))?", "sube el volumen"),
    (r"(?:no|casi no) se (?:oye|escucha)(?: nada| la musica| el (?:audio|video))?", "sube el volumen"),
    (r"(?:apenas se (?:oye|escucha)|casi no te (?:oigo|escucho))", "sube el volumen"),
    (rf"{_AUDIO} (?:esta|suena|se oye|se escucha) (?:muy|demasiado) (?:baj[oa]|bajit[oa]|flojo)", "sube el volumen"),
    (r"(?:un poco |un poquito )?mas (?:alto|fuerte)", "sube el volumen"),

    # Quitar todo el sonido o parar lo que se está reproduciendo.
    (r"(?:calla|quita|quitame|corta) (?:el (?:audio|sonido)|la musica)", "silencia el sonido"),
    (r"(?:dejalo|deja todo) sin (?:audio|sonido)", "silencia el sonido"),
    (rf"(?:deja|pon) (?:la |el )?{_EQUIPO} (?:sin sonido|en silencio)", "silencia el sonido"),
    (r"(?:no quiero que suene nada|que no suene nada|pon todo en mute)", "silencia el sonido"),
    (rf"(?:para|deten|suspende) {_REPRODUCCION}(?: un (?:momento|segundo|ratito))?", "pausa"),
    (rf"(?:deja|pon) {_REPRODUCCION} en pausa", "pausa"),
    (r"(?:espera|un momento|un segundo) que (?:me llaman|me estan llamando|suena el telefono)", "pausa"),
    (r"(?:pausalo|pausala) un (?:momento|segundo|ratito)", "pausa"),

    # Pasar a otra canción.
    (r"(?:esta cancion no me gusta(?: nada)?|no me gusta(?: nada)? (?:esta|esa) cancion)", "siguiente cancion"),
    (r"(?:pasa|pasate|salta|saltate) (?:de cancion|(?:la|esta|esa) cancion|al siguiente tema)", "siguiente cancion"),
    (r"(?:otra cancion|cambia esta|(?:pon(?:me)?|quiero) otra cancion)", "siguiente cancion"),
    (r"(?:cambia|cambiame) (?:esta|esa) (?:cancion|rola)", "siguiente cancion"),

    # Abrir programas conocidos.
    (r"(?:quiero|necesito) (?:ver|mirar|revisar|consultar|checar) (?:mi|el) correo(?: electronico)?", "abre gmail"),
    (r"(?:quiero|necesito) (?:ver|revisar|checar) (?:mis correos|mi bandeja de entrada|mi gmail)", "abre gmail"),
    (r"(?:necesito|quiero|quiero usar|necesito usar|me hace falta|pasame) (?:la|una) calculadora", "abre calculadora"),
    (r"(?:quiero|necesito) (?:escribir|redactar|crear) un documento(?: (?:nuevo|de word|en word))?", "abre word"),
    (r"(?:necesito|quiero usar|necesito usar) word", "abre word"),

    # Poner música o avisar al acabar una cuenta atrás.
    (r"(?:(?:me apetece|quiero|tengo ganas de) (?:escuchar|oir) (?:(?:algo|un poco|un poquito) de )?"
     r"|ponme (?:algo|un poco|un poquito) de )(?P<tema>.+)", _poner),
    (rf"(?:avisame|avisa me|me avisas|me puedes avisar|dame un aviso) (?:en|dentro de) "
     rf"(?P<minutos>{_MINUTOS}) minutos?", _temporizador),
    (rf"(?:cuenta|cuentame|cronometra|cronometrame|mide|mideme) (?P<minutos>{_MINUTOS}) minutos?", _temporizador),

    # Captura, tema de Windows, ventanas, bloqueo y batería.
    (r"(?:quiero|necesito) (?:una (?:foto|imagen)|guardar una (?:foto|imagen)) de (?:la|esta) pantalla", "captura de pantalla"),
    (r"(?:guarda|guardame) (?:una (?:foto|imagen) de la pantalla|lo que se ve en la pantalla como imagen)", "captura de pantalla"),
    (r"(?:toma|tomame|saca|sacame) (?:un pantallazo|una captura de lo que hay en pantalla)", "captura de pantalla"),
    (r"(?:me molesta el fondo blanco|quiero (?:un|el) fondo oscuro (?:en windows|para las ventanas))", "modo oscuro"),
    (rf"(?:pon|deja) (?:la |el )?{_EQUIPO} (?:en|con el) tema (?:oscuro|nocturno)", "modo oscuro"),
    (r"(?:cambia|pon) (?:las ventanas|windows) (?:al|en) modo oscuro", "modo oscuro"),
    (r"(?:quiero|necesito|dejame) ver (?:el|mi) escritorio", "minimiza todo"),
    (r"(?:esconde|oculta|apartame) todas las ventanas", "minimiza todo"),
    (r"(?:deja|dejame) (?:libre el escritorio|el escritorio (?:libre|a la vista|visible))", "minimiza todo"),
    (r"(?:deja|dejame|pon) (?:la (?:pantalla|sesion)|el equipo) bloquead[oa]", "bloquea el ordenador"),
    (rf"(?:tranca|asegura) (?:la |el )?{_EQUIPO} que me voy", "bloquea el ordenador"),
    (rf"(?:me voy|ahora vuelvo)(?: un momento)? (?:y )?(?:bloquealo|deja bloquead[oa] (?:la |el )?{_EQUIPO})",
     "bloquea el ordenador"),
    (r"(?:cuanta|que) (?:carga|bateria) (?:me |le )?(?:queda|tengo|tiene)(?: (?:al|el) (?:portatil|equipo|pc))?",
     "cuanta bateria queda"),
    (rf"(?:en|a) que porcentaje (?:va|esta) (?:la bateria|(?:la |el )?{_EQUIPO})", "cuanta bateria queda"),
    (rf"(?:el|la) {_EQUIPO} (?:tiene|todavia tiene|aun tiene) (?:carga|bateria)", "cuanta bateria queda"),
    (r"(?:dime|muestrame|enseñame) (?:la carga que me queda|el porcentaje de bateria)", "cuanta bateria queda"),
]
_REGLAS = [(re.compile(patron), orden) for patron, orden in _REGLAS]

# Peticiones completas que tienen un significado claro por sí solas.
ORDENES_HABITUALES = {
    # Sonido y reproducción.
    "sube el volumen": (
        "dale mas volumen", "que se oiga mas fuerte",
    ),
    "baja el volumen": (
        "dale menos volumen", "que se oiga mas bajito",
    ),
    "silencia el sonido": (
        "silencia todo lo que suena", "pon el audio en mute", "silencia todos los sonidos", "deja el volumen mudo",
    ),
    "activa el sonido": (
        "quita el modo mudo", "vuelve a activar el audio",
    ),
    "pausa": (
        "pausa lo que suena", "deja en pausa lo que se reproduce", "deten lo que esta sonando", "pausa el reproductor",
    ),
    "reanuda": (
        "reanuda lo que sonaba", "continua la reproduccion", "sigue reproduciendo lo mismo", "retoma la reproduccion",
    ),
    "siguiente cancion": (
        "avanza a la siguiente pista", "pon la proxima cancion", "salta a la proxima pista", "pasa a la pista siguiente",
    ),
    "cancion anterior": (
        "retrocede una pista", "vuelve a la pista anterior", "regresa al tema anterior", "pon el tema que sono antes",
    ),
    # Pantalla, ventanas y navegador.
    "sube el brillo": (
        "aumenta la luminosidad del monitor", "dale mas luz a la pantalla",
    ),
    "baja el brillo": (
        "atenua la pantalla", "dale menos luz a la pantalla",
    ),
    "modo claro": (
        "vuelve al tema claro", "cambia windows al tema claro",
    ),
    "modo oscuro": (
        "oscurece el tema de windows", "cambia windows al tema oscuro",
    ),
    "captura de pantalla": (
        "guarda lo que veo como una imagen", "fotografia lo que hay en pantalla", "captura lo que estoy viendo",
        "quiero una imagen de lo que aparece en el monitor",
    ),
    "minimiza todo": (
        "quiero el escritorio despejado", "deja el escritorio sin ventanas a la vista",
    ),
    "maximiza la ventana": (
        "expande esta ventana", "lleva la ventana a su tamaño maximo",
    ),
    "nueva pestaña": (
        "quiero otra pestaña en blanco", "dame una pestaña nueva en blanco", "abre una pestaña en blanco",
        "crea una pestaña vacia",
    ),
    "recupera la ultima pestaña": (
        "recupera la pestaña que acabo de cerrar", "reabre lo ultimo que cerre en el navegador",
        "restaura la ultima pestaña cerrada", "devuelveme la pestaña que cerre",
    ),
    "recarga la pagina": (
        "carga la web otra vez", "actualiza la pestaña actual",
    ),
    "pestaña anterior": ("regresa a la pestaña de antes", "cambia a la pestaña de la izquierda"),
    "siguiente pestaña": ("avanza a la pestaña que sigue", "cambia a la pestaña de la derecha"),
    "acerca la pagina": ("aumenta el tamaño de la pagina", "acerca el contenido de la pagina"),
    "zoom normal": ("vuelve al zoom de siempre", "pon el zoom al cien por cien"),
    # Escritura y archivos.
    "copia el texto": (
        "copia la seleccion", "copia lo que tengo seleccionado",
    ),
    "pega aqui": (
        "pega lo que copie", "pega el contenido del portapapeles", "inserta lo que hay en el portapapeles",
        "pega aqui lo que acabo de copiar",
    ),
    "deshaz el ultimo cambio": (
        "deshaz el cambio anterior", "deshaz el paso anterior", "revierte el ultimo cambio", "deshaz lo que acabo de hacer",
    ),
    "guarda los cambios": (
        "guarda lo que llevo editado", "guarda el documento abierto",
    ),
    "abre descargas": (
        "llevame a mis descargas", "muestrame la carpeta de descargas", "enseñame donde estan mis descargas",
        "llevame a la carpeta donde se guardan las descargas",
    ),
    "selecciona todo el texto": ("marca todo el texto", "selecciona el texto entero"),
    "repite": ("dime otra vez lo ultimo", "repiteme lo que acabas de decir"),
    "lee la pantalla": ("leeme las palabras que ves", "puedes leerme el texto visible"),
    "abre gmail": ("llevame a mi bandeja de gmail", "muestrame la bandeja de gmail"),
    "abre calculadora": ("muestrame la calculadora", "traeme la calculadora del equipo"),
    # Consultas de estado.
    "cuanta bateria queda": (
        "cuanta energia le queda al portatil", "indica el porcentaje de carga del equipo",
        "cuanto le queda de carga al portatil", "dime la carga restante del equipo",
    ),
    "cuanto tiempo falta": (
        "cuanto rato falta en la cuenta atras", "cuanto le resta a la cuenta atras",
        "dime el tiempo restante de la cuenta atras", "la cuenta atras cuanto lleva pendiente",
    ),
    "pon un temporizador de cinco minutos": ("programa cinco minutos de cuenta atras", "pon cinco minutos en el contador"),
    "que alarmas tengo": ("tengo el despertador programado", "cuales son mis despertadores programados"),
    "abre los ajustes del wifi": ("muestrame los ajustes de la red inalambrica", "llevame al panel del wifi"),
}
_ORDEN_POR_FRASE = {frase: orden for orden, frases in ORDENES_HABITUALES.items() for frase in frases}
_VERBOS_EN_INFINITIVO = {
    "abrir": "abre", "activar": "activa", "aumentar": "aumenta", "cambiar": "cambia", "capturar": "captura",
    "copiar": "copia", "crear": "crea", "deshacer": "deshaz", "detener": "deten", "guardar": "guarda",
    "pausar": "pausa", "pegar": "pega", "poner": "pon", "recuperar": "recupera", "silenciar": "silencia",
}


def orden_habitual(comando):
    """Reconoce una petición completa y ya normalizada."""
    comando = _CORTESIA.sub("", comando)
    if orden := _ORDEN_POR_FRASE.get(comando):
        return orden
    verbo, _, resto = comando.partition(" ")
    if imperativo := _VERBOS_EN_INFINITIVO.get(verbo):
        return _ORDEN_POR_FRASE.get(f"{imperativo} {resto}")
    return None


def traducir(comando: str) -> str | None:
    """Devuelve la orden de una frase ya normalizada, o None si hay duda."""
    comando = _CORTESIA.sub("", comando)
    for patron, orden in _REGLAS:
        if coincidencia := patron.fullmatch(comando):
            return orden(coincidencia) if callable(orden) else orden
    return None

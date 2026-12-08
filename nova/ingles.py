"""Inglés inmediato para órdenes y respuestas conocidas de Nova."""

import re

from cifras import MESES, en_letras

__all__ = ["a_espanol", "al_ingles"]


# Cada variante es una frase entera. En particular, «don't» nunca es una muletilla.
_FORMAS = {
    "¿qué hora es?": "what time is it|what's the time|what is the time|tell me the time|what time is it now",
    "¿qué día es hoy?": "what day is it|what day is it today|what's today's date|what is today's date|what's the date|what is the date|what's the date today|what is the date today|tell me today's date",
    "¿qué día es mañana?": "what day is it tomorrow|what's tomorrow's date",
    "¿qué día fue ayer?": "what day was it yesterday|what was yesterday's date",
    "sube el volumen": "turn up the volume|turn the volume up|volume up|raise the volume|increase the volume|make it louder",
    "baja el volumen": "turn down the volume|turn the volume down|volume down|lower the volume|decrease the volume|make it quieter",
    "¿a cuánto está el volumen?": "what's the volume|what's the volume level|check the volume",
    "silencia el sonido": "mute|mute the sound|mute the volume|mute the audio",
    "quita el silencio": "unmute|unmute the sound|unmute the audio",
    "sube el brillo": "turn up the brightness|turn the brightness up|increase the brightness|raise the brightness|make the screen brighter",
    "baja el brillo": "turn down the brightness|turn the brightness down|lower the brightness|decrease the brightness|dim the screen",
    "¿a cuánto está el brillo?": "what's the brightness|check the brightness",
    "activa el modo oscuro": "turn on dark mode|enable dark mode|switch to dark mode",
    "activa el modo claro": "turn on light mode|enable light mode|switch to light mode",
    "pausa": "pause|pause the music|pause playback|pause the video|stop the music",
    "continúa": "resume playback|resume the music|resume the video|unpause",
    "pon música": "play music|play some music|put on some music",
    "siguiente canción": "next song|next track|skip this song|skip this track|skip to the next song",
    "pon la anterior": "previous song|previous track|go back one track",
    "haz una captura de pantalla": "take a screenshot|take a screen shot|capture the screen|screenshot",
    "cierra la ventana": "close the window|close this window|close the current window",
    "minimiza la ventana": "minimize the window|minimise the window|minimize this window",
    "maximiza la ventana": "maximize the window|maximise the window|maximize this window",
    "minimiza todo": "minimize all windows|minimise all windows",
    "muestra el escritorio": "show the desktop|show desktop",
    "cambia de ventana": "switch windows|switch to the next window",
    "abre una pestaña nueva": "open a new tab|new tab",
    "cierra la pestaña": "close the tab|close this tab",
    "recupera la pestaña": "reopen the last tab|restore the closed tab",
    "siguiente pestaña": "next tab|switch to the next tab",
    "pestaña anterior": "previous tab|switch to the previous tab",
    "recarga la página": "refresh the page|reload the page",
    "copia": "copy|copy the selection", "pega": "paste", "deshaz": "undo", "rehaz": "redo",
    "selecciona todo": "select all|select everything", "guarda": "save|save the document",
    "salto de línea": "new line", "nuevo párrafo": "new paragraph",
    "escribe": "write|type|dictate",
    "pon un temporizador": "set a timer|start a timer",
    "pon una alarma": "set an alarm|set the alarm",
    "recuérdame": "set a reminder|remind me",
    "¿cuánto le queda al temporizador?": "how much time is left on the timer|how long is left on the timer|check the timer",
    "¿qué alarmas tengo?": "list my alarms|what alarms do i have|show my alarms",
    "¿qué recordatorios tengo?": "list my reminders|what reminders do i have|show my reminders",
    "¿qué temporizadores tengo?": "list my timers|show my timers",
    "cancela el temporizador": "cancel the timer|stop the timer|cancel my timers",
    "cancela la alarma": "cancel the alarm|turn off the alarm|cancel my alarms",
    "cancela los recordatorios": "cancel my reminders|cancel the reminder",
    "¿qué listas tengo?": "list my lists|what lists do i have",
    "lee mis notas": "read my notes|read out my notes",
    "enséñame mis notas": "show my notes|open my notes",
    "lee la lista de la compra": "read my shopping list|what's on my shopping list|read my grocery list",
    "lee mis tareas": "read my tasks|what's on my to-do list",
    "apágate": "go to sleep|go to sleep now|power yourself down",
    "ciérrate del todo": "quit completely|close yourself completely",
    "para": "stop|stop listening|stop talking|be quiet",
    "eso es todo": "that's all|that is all|goodbye",
    "gracias": "thanks|thank you|thank you very much",
    "sí": "yes|yes please|yes, please", "no": "no|no thanks|no, thanks|no thank you",
    "hola": "hello|hi|good morning|good afternoon|good evening",
    "¿quién eres?": "who are you", "¿cómo estás?": "how are you",
    "bloquea el ordenador": "lock the computer|lock my computer|lock my pc",
    "apaga el ordenador": "shut down the computer|shut down my pc|turn off my computer",
    "reinicia el ordenador": "restart the computer|restart my pc|reboot my computer",
    "cancela el apagado": "cancel the shutdown",
    "abre la carpeta de descargas": "open downloads|open my downloads|open the downloads folder",
    "abre mis documentos": "open my documents|open the documents folder",
    "abre la papelera": "open the recycle bin",
}
_ORDENES = {forma: es for es, formas in _FORMAS.items() for forma in formas.split("|")}

_MARCAS = ("Google", "YouTube", "Gmail", "Wikipedia", "Netflix", "Twitch", "Instagram", "TikTok",
           "Facebook", "WhatsApp", "Amazon", "Spotify", "ChatGPT", "GitHub", "Reddit", "LinkedIn",
           "Outlook", "Google Maps", "Google Drive", "Google Docs", "Google Calendar", "YouTube Music",
           "Discord", "Steam", "Word", "Excel", "PowerPoint", "Visual Studio Code", "Chrome", "Google Chrome",
           "Firefox", "Microsoft Edge", "Edge", "Mozilla Firefox", "X")
_APPS = {nombre.lower(): nombre for nombre in _MARCAS}
_APPS.update({"notepad": "Bloc de notas", "calculator": "Calculadora", "file explorer": "Explorador de archivos",
              "settings": "Configuración", "photos": "Fotos", "google photos": "Google Fotos"})
_NOMBRES = {marca.lower(): marca for marca in _MARCAS}
_NOMBRES.update({"bloc de notas": "Notepad", "calculadora": "Calculator", "fotos": "Photos",
                 "explorador de archivos": "File Explorer", "configuración": "Settings",
                 "configuracion": "Settings", "google fotos": "Google Photos"})
_CIUDADES = {"London": "Londres", "Madrid": "Madrid", "Barcelona": "Barcelona", "Seville": "Sevilla",
             "Valencia": "Valencia", "Paris": "París", "New York": "Nueva York", "Berlin": "Berlín"}
_LUGARES = {es.casefold(): en for en, es in _CIUDADES.items()}
_LISTAS = {"shopping list": "la lista de la compra", "grocery list": "la lista de la compra",
           "task list": "la lista de tareas", "to-do list": "la lista de tareas"}
_COMPRA = set("milk bread eggs cheese butter apples bananas coffee tea chocolate".split())
_DESTINOS = {"la lista de la compra": "your shopping list", "la lista de tareas": "your task list",
             "sus notas": "your notes"}

_UNIDADES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_DECENAS = "twenty thirty forty fifty sixty seventy eighty ninety".split()


def _numero(n):
    if n < 0:
        return "minus " + _numero(-n)
    if n < 20:
        return _UNIDADES[n]
    if n < 100:
        d, u = divmod(n, 10)
        return _DECENAS[d - 2] + ("-" + _UNIDADES[u] if u else "")
    divisor, palabra = (100, " hundred") if n < 1000 else (1000, " thousand")
    mayor, resto = divmod(n, divisor)
    return _numero(mayor) + palabra + (" " + _numero(resto) if resto else "")


_CANTIDADES = {_numero(n).replace("-", " "): n for n in range(101)}
_CANTIDADES.update({"a": 1, "an": 1})
_MEDIDAS = {"minute": "minuto", "second": "segundo", "hour": "hora"}


def _cantidad(texto):
    if re.fullmatch(r"[0-9]{1,4}", texto):
        return int(texto)
    return _CANTIDADES.get(texto.replace("-", " "))


def _duracion_es(texto):
    if texto in ("half an hour", "half hour"):
        return "media hora"
    if texto in ("a quarter of an hour", "a quarter hour"):
        return "un cuarto de hora"
    if texto == "an hour and a half":
        return "una hora y media"
    partes = []
    for trozo in texto.split(" and "):
        m = re.fullmatch(r"(.+?) (second|minute|hour)(s?)", trozo)
        if not m or not (n := _cantidad(m[1])) or n > 999:
            return None
        unidad = _MEDIDAS[m[2]]
        # El cerebro entiende las centenas escritas con cifras.
        cantidad = en_letras(n, "f" if unidad == "hora" else "m") if n <= 100 else str(n)
        partes.append(f"{cantidad} {unidad}" + ("s" if n != 1 else ""))
    return " y ".join(partes)


def _reloj_es(texto):
    especial = re.fullmatch(r"(tomorrow )?(?:at |for )?(noon|midnight)( tomorrow)?", texto)
    if especial:
        dia = "mañana " if especial[1] or especial[3] else ""
        return dia + ("a las 12 pm" if especial[2] == "noon" else "a las 12 am")
    m = re.fullmatch(r"(tomorrow )?(?:at |for )?(\w+)(?::([0-5][0-9])| (thirty|fifteen|forty-five))?"
                     r"(?: ?(a\.?m\.?|p\.?m\.?))?( tomorrow)?", texto)
    if not m:
        return None
    h = _cantidad(m[2])
    if h is None or h > (12 if m[5] else 23) or (m[5] and not h):
        return None
    mm = int(m[3]) if m[3] else _cantidad(m[4] or "zero")
    dia = "mañana " if m[1] or m[6] else ""
    periodo = " " + m[5].replace(".", "") if m[5] else ""
    return f"{dia}a {'la' if h == 1 else 'las'} {h}" + (f" {mm:02}" if mm else "") + periodo


_PREGUNTAS_TIEMPO = {
    "what's the weather like": "qué tiempo hace", "how's the weather": "qué tiempo hace",
    "what is the weather like": "qué tiempo hace", "what's the weather": "qué tiempo hace",
    "what's the forecast": "qué tiempo hará", "will it rain": "va a llover",
    "is it going to rain": "va a llover", "do i need an umbrella": "hace falta un paraguas",
    "what's the temperature": "qué temperatura hace", "how cold is it": "qué temperatura hace",
}
_DIAS = dict(zip("lunes martes miércoles jueves viernes sábado domingo".split(),
                 "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()))
_DIAS_EN = {**{en.lower(): "el " + es for es, en in _DIAS.items()},
            "today": "hoy", "tomorrow": "mañana", "right now": "ahora"}


def _tiempo_es(texto):
    m = re.fullmatch(r"(.+?)(?: (?:on )?(today|tomorrow|right now|\w+day))?(?: in ([a-z ]+?))?"
                     r"(?: (?:on )?(today|tomorrow|right now|\w+day))?", texto)
    if not m or m[1] not in _PREGUNTAS_TIEMPO or (m[2] and m[4]):
        return None
    pregunta = _PREGUNTAS_TIEMPO[m[1]]
    dia = m[2] or m[4]
    if dia and dia not in _DIAS_EN:
        return None
    if dia:
        pregunta += " " + _DIAS_EN[dia]
    if m[3]:
        ciudad = _CIUDADES.get(m[3].title())
        if not ciudad:
            return None
        pregunta += " en " + ciudad
    return "¿" + pregunta + "?"


# Un hueco libre no debe tragarse otra orden, una condición o una petición de redactar.
def _literal(texto):
    return (any(c.isalnum() for c in texto) and len(texto.split()) <= 18
            and not re.search(r"\b(?:and then|and (?:open|close|send|play|write|search|set|turn)|"
                              r"y (?:abre|cierra|env[ií]a(?:lo)?|m[aá]nda(?:lo)?|busca)|if you|unless)\b", texto, re.I))


def _orden(texto):
    frase = texto.rstrip(".!?").strip()
    clave = frase.lower().replace("’", "'")
    if clave in _ORDENES:
        return _ORDENES[clave]
    m = re.fullmatch(r"(?:open|launch|start|go to|close|quit) (?:the )?(.+)", clave)
    if m and m[1] in _APPS:
        return ("cierra " if clave.startswith(("close ", "quit ")) else "abre ") + _APPS[m[1]]
    m = re.fullmatch(r"set (?:the )?(volume|brightness) to (.+?)(?: ?%| percent)?", clave)
    if m and (n := _cantidad(m[2])) is not None and 0 <= n <= 100:
        return f"pon el {'volumen' if m[1] == 'volume' else 'brillo'} al {n}"
    m = re.fullmatch(r"(?:set|start) (?:a |the )?timer for (.+)|(?:set|start) (?:a |an )?(.+?)[ -]timer", clave)
    if m:
        medida = re.sub(r"-(?=minute|second|hour)", " ", m[1] or m[2])
        if duracion := _duracion_es(medida):
            return "pon un temporizador de " + duracion
    m = re.fullmatch(r"(wake me up|set an alarm) (.+)", clave)
    if m:
        cuando = _reloj_es(m[2])
        if m[2].startswith("in ") and (duracion := _duracion_es(m[2][3:])):
            cuando = "en " + duracion
        if cuando:
            return ("despiértame " if m[1] == "wake me up" else "pon una alarma ") + cuando
    m = re.fullmatch(r"(?:notify me|alert me) in (.+)", clave)
    if m and (duracion := _duracion_es(m[1])):
        return "avísame en " + duracion
    m = re.fullmatch(r"remind me (?:in (.+?) to (.+)|to (.+?) in (.+))", frase, re.I)
    if m and (duracion := _duracion_es((m[1] or m[4]).lower())) and _literal(m[2] or m[3]):
        return f"recuérdame en {duracion} {m[2] or m[3]}"
    m = re.fullmatch(r"remind me to (.+?) (at .+|tomorrow at .+)", frase, re.I)
    if m and _literal(m[1]) and (cuando := _reloj_es(m[2].lower())):
        return f"recuérdame {m[1]} {cuando}"
    if clave.startswith(tuple(_PREGUNTAS_TIEMPO)):
        return _tiempo_es(clave)
    m = re.fullmatch(r"search (Google|YouTube|Wikipedia) for (.+)", texto, re.I)
    if m and _literal(m[2]):
        return f"busca en {_APPS[m[1].lower()]} {m[2]}"
    m = re.fullmatch(r"search for (.+?) on (Google|YouTube|Wikipedia)", frase, re.I)
    if m and _literal(m[1]):
        return f"busca en {_APPS[m[2].lower()]} {m[1]}"
    m = re.fullmatch(r"(?:google|search for) (.+)", texto, re.I)
    if m and _literal(m[1]) and not re.search(r"\b(?:on|using) \w+$|\bin (?:my|the) (?:files|folder|page|document)\b",
                                              m[1].rstrip(".!?"), re.I):
        return "busca en Google " + m[1]
    m = re.fullmatch(r"play (.+) on (YouTube|Spotify)", frase, re.I)
    if m and _literal(m[1]):
        return f"pon en {_APPS[m[2].lower()]} {m[1]}"
    m = re.fullmatch(r"(?:add|put) (.+?) (?:to|on) (?:my|the) (.+)", frase, re.I)
    if m and m[2].lower() in _LISTAS and _literal(m[1]):
        entrada = m[1]
        if " and " in entrada.lower():
            # «milk and bread» son dos entradas; «fish and chips» podría ser un plato.
            partes = re.split(" and ", entrada, flags=re.I)
            if not all(p.lower() in _COMPRA for p in partes):
                return None
            entrada = " y ".join(partes)
        return f"añade {entrada} a {_LISTAS[m[2].lower()]}"
    m = re.fullmatch(r"(?:make a note|take a note|create a note|write a note)(?: that|:)? (.+)", texto, re.I)
    if m and _literal(m[1]):
        return "crea una nota: " + m[1]
    m = re.fullmatch(r"(?:write|type|dictate) (.+)", texto, re.I)
    if m and _literal(m[1]):
        ambiguo = (r"me |(?:an?|the|my) (?:\w+ )?(?:email|letter|story|message|essay|poem|note|report|function)\b"
                   r"|(?:it|that|this)(?:\s|[.!?]?$)")
        if not re.match(ambiguo, m[1], re.I):
            return "escribe " + m[1]
    return None


def a_espanol(texto: str) -> str | None:
    """Traduce la orden entera. El nombre va delante para que no acabe en el dictado."""
    texto = texto.strip()
    if not texto or len(texto) > 240 or len(texto.split()) > 32 or "\n" in texto:
        return None
    if re.fullmatch(r"(?:hey[, ]+)?nova[.!?]?", texto, re.I):
        return "Nova"
    inicio = re.match(r"^(?:hey[, ]+)?nova(?:\s*[,!:]\s*|\s+)", texto, re.I)
    if inicio:
        texto = texto[inicio.end():]
    # En «write Hello Nova» el nombre puede ser parte de lo dictado. La coma
    # distingue la llamada final en los comandos con texto libre.
    final = re.search(r"(?:,\s*|\s+)nova[.!?]?$", texto, re.I)
    if final and ("," in final[0] or not _orden(texto)):
        texto = texto[:final.start()].rstrip()
    else:
        final = None
    texto = re.sub(r"^(?:(?:could|can|would) you (?:please )?|please[, ]+)", "", texto, flags=re.I)
    orden = _orden(texto)
    if not orden:
        cortesia = re.sub(r",? please[.!?]?$", "", texto, flags=re.I)
        if cortesia != texto:
            orden = _orden(cortesia)
    if not orden:
        return None
    return "Nova, " + orden if inicio or final else orden


_RESPUESTAS = {
    "Un momento.": "One moment, please.", "Dígame.": "Yes?", "A su servicio.": "At your service.",
    "¿En qué puedo ayudarle?": "How may I help you?",
    "Buenos días.": "Good morning.", "Buenas tardes.": "Good afternoon.", "Buenas noches.": "Good evening.",
    "Soy Nova, su asistente personal.": "I am Nova, your personal assistant.",
    "Funcionando a la perfección, gracias por preguntar.": "Everything is running smoothly, thank you for asking.",
    "Es un placer.": "My pleasure.", "Para eso estoy.": "That is what I am here for.",
    "No hay de qué.": "You are very welcome.", "Como desee.": "As you wish.",
    "Aquí estaré si me necesita.": "I will be here if you need me.", "Muy bien.": "Very well.",
    "Llámeme cuando me necesite.": "Call me whenever you need me.",
    "Entendido. Me retiro. Diga «Nova» cuando me necesite.": "Very well. Just say Nova when you need me.",
    "Cerrando del todo. Que tenga un buen día.": "Closing now. Have a pleasant day.",
    "Hecho.": "Done.", "Siguiente.": "Next track.", "Anterior.": "Previous track.",
    "Subo el volumen.": "Turning the volume up.", "Bajo el volumen.": "Turning the volume down.",
    "Subo el brillo.": "Increasing the brightness.", "Bajo el brillo.": "Lowering the brightness.",
    "Miro el volumen.": "Checking the volume.", "Miro el brillo.": "Checking the brightness.",
    "Silenciado.": "Sound muted.", "Sonido activado.": "Sound on.",
    "El sonido ya estaba silenciado.": "The sound was already muted.", "El sonido está silenciado.": "The sound is muted.",
    "Esta pantalla no deja cambiar el brillo desde Windows. Tendrá que hacerlo con los botones del monitor.":
        "Windows cannot adjust this display's brightness. Please use the buttons on your monitor.",
    "Modo oscuro activado.": "Dark mode is on.", "Modo claro activado.": "Light mode is on.",
    "El modo oscuro ya estaba puesto.": "Dark mode was already on.",
    "El modo claro ya estaba puesto.": "Light mode was already on.",
    "Captura guardada en sus imágenes, en la carpeta de capturas de pantalla.": "Your screenshot is saved in the Screenshots folder under Pictures.",
    "Ventana cerrada.": "Window closed.", "Ventana minimizada.": "Window minimized.",
    "Ventana maximizada.": "Window maximized.", "Ventanas minimizadas.": "All windows minimized.",
    "Aquí tiene el escritorio.": "Here is your desktop.", "Nueva pestaña.": "New tab.",
    "Pestaña cerrada.": "Tab closed.", "Pestaña recuperada.": "Tab restored.",
    "Siguiente pestaña.": "Next tab.", "Pestaña anterior.": "Previous tab.", "Recargando.": "Reloading.",
    "Copiado.": "Copied.", "Pegado.": "Pasted.", "Deshecho.": "Undone.", "Rehecho.": "Redone.",
    "Todo seleccionado.": "Everything is selected.", "Guardando.": "Saving.",
    "Nueva línea.": "New line.", "Nuevo párrafo.": "New paragraph.", "Escrito.": "Typed.",
    "¿Qué quiere que escriba?": "What would you like me to type?",
    "Aquí tiene sus descargas.": "Here are your downloads.", "Aquí tiene sus documentos.": "Here are your documents.",
    "Aquí tiene la papelera.": "Here is the Recycle Bin.",
    "Bloqueando el ordenador.": "Locking your computer.",
    "¿Seguro que quiere apagar el ordenador ahora?": "Are you sure you would like to shut down your computer now?",
    "¿Seguro que quiere reiniciar el ordenador?": "Are you sure you would like to restart your computer?",
    "Apagando el ordenador. Hasta pronto.": "Shutting down your computer. Goodbye for now.",
    "Reiniciando el ordenador. Enseguida vuelvo.": "Restarting your computer. I will be back shortly.",
    "Apagado cancelado.": "Shutdown cancelled.", "No había ningún apagado programado.": "No shutdown was scheduled.",
    "¿A qué hora?": "At what time?", "¿De cuánto tiempo?": "For how long?",
    "¿Qué quiere que le recuerde?": "What would you like me to remind you of?",
    "¿Cuándo quiere que se lo recuerde?": "When would you like me to remind you?",
    "No tiene ningún temporizador.": "You have no timers.", "No tiene ninguna alarma.": "You have no alarms.",
    "No tiene ningún recordatorio.": "You have no reminders.", "Alarma cancelada.": "Alarm cancelled.",
    "Temporizador cancelado.": "Timer cancelled.", "Recordatorio cancelado.": "Reminder cancelled.",
    "No tiene nada en marcha: ni temporizadores, ni alarmas, ni recordatorios.": "You have no active timers, alarms or reminders.",
    "No tiene nada pendiente: ni alarmas, ni recordatorios, ni temporizadores.": "You have no pending alarms, reminders or timers.",
    "Es la hora de su alarma.": "It is time for your alarm.", "Hecho. Ya no suena.": "Done. The alert has stopped.",
    "Disculpe la interrupción.": "Pardon the interruption.",
    "Me pidió que le avisara a esta hora.": "You asked me to notify you at this time.",
    "¿En qué ciudad está usted?": "Which city are you in?", "Lo consulto.": "I will check.",
    "Dígame el nombre de la ciudad, por favor.": "Please tell me the name of the city.",
    "No consigo consultar el tiempo ahora mismo.": "I cannot check the weather at the moment.",
    "Sí, mejor lleve paraguas.": "Yes, I would take an umbrella.",
    "No parece que le haga falta un paraguas.": "It looks as though you can leave your umbrella at home.",
    "Es probable que llueva.": "Rain is likely.", "No parece que vaya a llover.": "Rain looks unlikely.",
    "Aún no tiene listas.": "You have no lists yet.", "No tiene notas.": "You have no notes.",
    "La lista de la compra está vacía.": "Your shopping list is empty.",
    "La lista de tareas está vacía.": "Your task list is empty.", "Aquí tiene sus notas.": "Here are your notes.",
    "Poniendo musica en YouTube.": "Playing music on YouTube.",
}

_MESES_EN = dict(zip(MESES, "January February March April May June July August September October November December".split()))
_ORDINALES = ("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth "
              "fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth twenty-first twenty-second "
              "twenty-third twenty-fourth twenty-fifth twenty-sixth twenty-seventh twenty-eighth twenty-ninth "
              "thirtieth thirty-first").split()
_NUM_ES = {en_letras(n): n for n in range(101)}
_NUM_ES.update({"una": 1, "un": 1})


def _hora(texto):
    m = re.fullmatch(r"(?:las|la) (\w+) (en punto|y (\w+(?: y \w+)?)|menos (\w+(?: y \w+)?)) "
                     r"(de la mañana|de la tarde|de la madrugada|del mediodía|de la noche)", texto)
    if not m or (h := _NUM_ES.get(m[1], 0)) not in range(1, 13):
        return None
    nombre = _numero(h)
    periodo = {"de la mañana": "in the morning", "de la madrugada": "in the morning",
               "del mediodía": "in the afternoon", "de la tarde": "in the afternoon" if h < 6 else "in the evening",
               "de la noche": "at night"}[m[5]]
    if m[2] == "en punto":
        if h == 12 and m[5] in ("del mediodía", "de la noche"):
            return "noon" if m[5] == "del mediodía" else "midnight"
        return f"{nombre} o'clock {periodo}"
    minutos = m[3] or m[4]
    n = int(minutos) if re.fullmatch(r"[0-9]{1,2}", minutos) else _NUM_ES.get(minutos)
    if minutos in ("media", "cuarto"):
        cantidad = "half" if minutos == "media" else "a quarter"
    elif n and 1 <= n < 60:
        # A las 4:39 Nova dice «las cuatro y 39». En inglés se lee «four thirty-nine».
        if n > 30 and m[3]:
            return f"{nombre} {_numero(n)} {periodo}"
        cantidad = _numero(n)
        if n % 5:
            cantidad += " minute" if n == 1 else " minutes"
    else:
        return None
    if m[4] and h == 12 and m[5] in ("del mediodía", "de la noche"):
        return f"{cantidad} to " + ("noon" if m[5] == "del mediodía" else "midnight")
    return f"{cantidad} {'past' if m[3] else 'to'} {nombre} {periodo}"


_UNIDAD_EN = {"segundo": "second", "minuto": "minute", "hora": "hour"}


def _duracion_en(texto):
    if texto == "unos segundos":
        return "a few seconds"
    partes = []
    for trozo in texto.split(" y "):
        m = re.fullmatch(r"(un|una|[0-9]{1,7}) (segundo|minuto|hora)s?", trozo)
        if not m:
            return None
        n = 1 if m[1] in ("un", "una") else int(m[1])
        partes.append(_numero(n) + " " + _UNIDAD_EN[m[2]] + ("s" if n != 1 else ""))
    return " and ".join(partes)


def _cuando(texto):
    if texto == "esta noche a las doce":
        return "at midnight tonight"
    if texto.startswith("dentro de "):
        duracion = _duracion_en(texto.removeprefix("dentro de "))
        return "in " + duracion if duracion else None
    m = re.fullmatch(r"(?:(mañana|pasado mañana|el \w+) a |a )?(.+)", texto)
    hora = _hora(m[2])
    if not hora:
        return None
    if not m[1]:
        return "at " + hora
    dia = {"mañana": "tomorrow", "pasado mañana": "the day after tomorrow"}.get(m[1])
    if not dia and m[1].removeprefix("el ") in _DIAS:
        dia = "on " + _DIAS[m[1][3:]]
    return f"{dia} at {hora}" if dia else None


# al_ingles solo recibe la respuesta. Un hueco puede proceder de una nota
# antigua en español. Se copia únicamente si todas sus palabras son conocidas.
_VOCABULARIO = set("""
a an the of at by from with without and or to for my your me i in on is are it how what why when where who
new best cheap flights flight tickets london paris weather today tomorrow morning evening weekend
hello world good bye thank you please relaxing jazz sleep music piano classical rock pop lofi study beats
rain sounds playlist songs videos funny cats dogs cat dog birds recipes easy pasta bread milk eggs cheese
butter apples bananas shopping list call mom mum dad home buy groceries pick up take out trash laundry
water plants meeting team book appointment dentist pay bills send email finish report project Friday
work notes lunch coffee tea break practice guitar chocolate cake recipe learn english python tutorial
windows update tips news night light blue green red flowers train times schedule tickets headphones
cute kittens funny videos hotels nearby shops restaurants places visit how to make cook learn play
classical guitar instrumental peaceful background focus deep sleep ocean waves summer spring winter
""".lower().split())


def _contenido_en(texto):
    palabras = texto.split()
    if not palabras or len(palabras) > 24:
        return None
    resultado = []
    for palabra in palabras:
        if palabra.casefold() in _VOCABULARIO:
            resultado.append(palabra)
        elif palabra.casefold() in _NOMBRES:
            resultado.append(_NOMBRES[palabra.casefold()])
        elif re.fullmatch(r"[0-9]{1,6}", palabra):
            if len(palabra) > 1 and palabra.startswith("0"):
                resultado.append(" ".join(_numero(int(c)) for c in palabra))
            else:
                resultado.append(_numero(int(palabra)))
        else:
            return None
    return " ".join(resultado)


def _enumeracion(texto, traducir):
    partes = re.split(r", | [ye] ", texto)
    ingles = [traducir(parte) for parte in partes]
    if not all(ingles):
        return None
    if len(ingles) == 1:
        return ingles[0]
    return ", ".join(ingles[:-1]) + " and " + ingles[-1]


def _avisos_en(texto):
    for patron, formato, traducir in (
        (r"Temporizador de (.+) en marcha\.", "Timer set for {}.", _duracion_en),
        (r"Al temporizador le quedan (.+)\.", "Time remaining on your timer: {}.", _duracion_en),
        (r"Disculpe\. El temporizador de (.+) ha terminado\.", "Excuse me. Your timer for {} has finished.", _duracion_en),
        (r"Alarma puesta para (.+)\.", "Your alarm is set {}.", _cuando),
        (r"Tiene una alarma para (.+)\.", "You have an alarm set {}.", _cuando),
        (r"De acuerdo\. Se lo recordaré (.+)\.", "Certainly. I will remind you {}.", _cuando),
        (r"De acuerdo\. Le avisaré (.+)\.", "Certainly. I will notify you {}.", _cuando),
        (r"De acuerdo\. Le vuelvo a avisar (.+)\.", "Certainly. I will notify you again {}.", _cuando),
        (r"Le recuerdo: (.+)\.", "A reminder for you: {}.", _contenido_en),
        (r"Le recuerdo que tiene que (.+)\.", "A reminder for you: {}.", _contenido_en),
    ):
        if m := re.fullmatch(patron, texto):
            parte = traducir(m[1])
            return formato.format(parte) if parte else None
    if m := re.fullmatch(r"Tiene un temporizador de (.+), al que le quedan (.+)\.", texto):
        total, resto = map(_duracion_en, m.groups())
        if total and resto:
            return f"You have a timer set for {total}, with {resto} remaining."
    if m := re.fullmatch(r"Tiene un recordatorio ([^:]+)(?:: (.+))?\.", texto):
        cuando = _cuando(m[1])
        contenido = _contenido_en(m[2]) if m[2] else None
        if cuando and (contenido or not m[2]):
            return f"You have a reminder {cuando}" + (f": {contenido}." if contenido else ".")
    if m := re.fullmatch(r"Faltan (.+) para su (alarma|recordatorio)\.", texto):
        if falta := _duracion_en(m[1]):
            tipo = "alarm" if m[2] == "alarma" else "reminder"
            return f"Time until your {tipo}: {falta}."
    if m := re.fullmatch(r"He cancelado sus ([0-9]{1,5}) (alarmas|recordatorios|temporizadores|avisos)\.", texto):
        tipo = {"alarmas": "alarms", "recordatorios": "reminders", "temporizadores": "timers", "avisos": "alerts"}[m[2]]
        return f"I have cancelled your {_numero(int(m[1]))} {tipo}."
    return None


_CIELO = {"cielo despejado": "clear skies", "cielo casi despejado": "mostly clear skies",
          "nubes y claros": "partly cloudy skies", "cielo nublado": "cloudy skies", "niebla": "fog",
          "niebla helada": "freezing fog", "tormenta": "thunderstorms", "granos de nieve": "snow grains",
          "tormenta con algo de granizo": "thunderstorms with hail", "tormenta con granizo fuerte": "thunderstorms with heavy hail"}
for _es, _en in (("lluvia", "rain"), ("nieve", "snow"), ("llovizna", "drizzle"), ("lluvia helada", "freezing rain"),
                 ("llovizna helada", "freezing drizzle"), ("chubascos", "showers"), ("chubascos de nieve", "snow showers")):
    for _grado, _adj in (("ligera", "light"), ("moderada", "moderate"), ("intensa", "heavy"),
                         ("ligeros", "light"), ("moderados", "moderate"), ("intensos", "heavy"), ("fuertes", "heavy")):
        _CIELO[f"{_es} {_grado}"] = f"{_adj} {_en}"


def _grados(n):
    return _numero(int(n)) + (" degree" if abs(int(n)) == 1 else " degrees")


def _tiempo_en(texto):
    m = re.fullmatch(r"En (.+?) (?:ahora )?hace (-?[0-9]{1,3}) grados?(?:, con (.+))?\.", texto)
    if m and (ciudad := _LUGARES.get(m[1].casefold())):
        if m[3] and m[3] not in _CIELO:
            return None
        return f"It is {_grados(m[2])} in {ciudad}" + (f", with {_CIELO[m[3]]}." if m[3] else ".")
    if m := re.fullmatch(r"Hoy, máxima de (-?[0-9]{1,3}) y mínima de (-?[0-9]{1,3})\.", texto):
        return f"Today's high is {_numero(int(m[1]))} and the low is {_numero(int(m[2]))}."
    if m := re.fullmatch(r"Hay un ([0-9]{1,3}) % de probabilidad de (lluvia|precipitación)\.", texto):
        tipo = "rain" if m[2] == "lluvia" else "precipitation"
        return f"There is a {_numero(int(m[1]))} percent chance of {tipo}."
    m = re.fullmatch(r"(Hoy|Mañana|Pasado mañana|El \w+) en (.+?) (?:se espera (.+?), con temperaturas|habrá) "
                     r"entre (-?[0-9]{1,3}) y (-?[0-9]{1,3}) grados\.", texto)
    if m and (ciudad := _LUGARES.get(m[2].casefold())):
        dia = {"Hoy": "Today", "Mañana": "Tomorrow", "Pasado mañana": "The day after tomorrow"}.get(m[1])
        if not dia and m[1][3:] in _DIAS:
            dia = "On " + _DIAS[m[1][3:]]
        if dia and (not m[3] or m[3] in _CIELO):
            cielo = _CIELO[m[3]] + " and " if m[3] else ""
            return f"{dia} in {ciudad}, expect {cielo}temperatures between {_numero(int(m[4]))} and {_grados(m[5])}."
    return None


def _respuesta(texto):
    if texto in _RESPUESTAS:
        return _RESPUESTAS[texto]
    if m := re.fullmatch(r"No encuentro (.+) en su ordenador\. Si quiere buscarlo en la web, diga «busca \1 en Google»\.", texto):
        if nombre := _NOMBRES.get(m[1].casefold()):
            return f"I cannot find {nombre} on your computer. To look for it on the web, say “search Google for {nombre}”."
    if m := re.fullmatch(r"¿Escribo «(.+)» y lo envío\?", texto, re.DOTALL):
        return f"Shall I type “{m[1]}” and send it?"
    if m := re.fullmatch(r"(Abriendo|Cerrando|No veo) (.+?)((?: abierto)?\.)", texto):
        nombre = _NOMBRES.get(m[2].casefold())
        if nombre:
            if m[1] == "No veo" and m[3] == " abierto.":
                return f"{nombre} does not appear to be open."
            if m[3] == "." and m[1] in ("Abriendo", "Cerrando"):
                return ("Opening " if m[1] == "Abriendo" else "Closing ") + nombre + "."
    if m := re.fullmatch(r"(Buscando|Poniendo) (.+) en (Google|YouTube|Spotify|Wikipedia)\.", texto):
        if contenido := _contenido_en(m[2]):
            return f"Searching {m[3]} for {contenido}." if m[1] == "Buscando" else f"Playing {contenido} on {m[3]}."
    if m := re.fullmatch(r"(?:Apuntado en|Apuntadas en|En) (.+?)( tiene)?: (.+)[.!?]", texto):
        destino = _DESTINOS.get(m[1])
        if destino and (contenido := _enumeracion(m[3], _contenido_en)):
            return f"In {destino}: {contenido}." if m[2] else f"Added to {destino}: {contenido}."
    if m := re.fullmatch(r"Tiene estas listas: (.+)\.", texto):
        nombres = {"compra": "shopping", "tareas": "tasks", "notas": "notes"}
        if listas := _enumeracion(m[1], nombres.get):
            return f"Your lists are: {listas}."
    if m := re.fullmatch(r"(?:Es|Son) (la[s]? .+)\.", texto):
        hora = _hora(m[1])
        return f"It is {hora}." if hora else None
    if m := re.fullmatch(r"Hoy es (\w+), ([0-9]{1,2}) de (\w+) de ([0-9]{4})\.", texto):
        if m[1] in _DIAS and m[3] in _MESES_EN and 1 <= int(m[2]) <= 31:
            return f"Today is {_DIAS[m[1]]}, the {_ORDINALES[int(m[2])-1]} of {_MESES_EN[m[3]]}, {_numero(int(m[4]))}."
    if m := re.fullmatch(r"(Mañana será|Ayer fue) (\w+), ([0-9]{1,2}) de (\w+)\.", texto):
        if m[2] in _DIAS and m[4] in _MESES_EN and 1 <= int(m[3]) <= 31:
            dia = "Tomorrow is" if m[1] == "Mañana será" else "Yesterday was"
            return f"{dia} {_DIAS[m[2]]}, the {_ORDINALES[int(m[3])-1]} of {_MESES_EN[m[4]]}."
    m = re.fullmatch(r"(?:El )?(volumen|brillo)(?: está(?: puesto)?)? al ([0-9]{1,3}) por ciento\.", texto, re.I)
    if m:
        nombre = "Volume" if m[1].lower() == "volumen" else "Brightness"
        return f"{nombre} is at {_numero(int(m[2]))} percent."
    if m := re.fullmatch(r"El (volumen|brillo) ya está al (máximo|mínimo)\.", texto):
        nombre = "Volume" if m[1] == "volumen" else "Brightness"
        return f"{nombre} is already at its {'maximum' if m[2] == 'máximo' else 'minimum'}."
    if m := re.fullmatch(r"(?:Sonido activado|El sonido ya estaba activado), al ([0-9]{1,3}) por ciento\.", texto):
        estado = "Sound is on" if texto.startswith("Sonido") else "Sound was already on"
        return f"{estado}, at {_numero(int(m[1]))} percent."
    return _avisos_en(texto) or _tiempo_en(texto)


def al_ingles(texto_es: str) -> str | None:
    """Solo devuelve una respuesta si se entiende entera, incluidos sus huecos."""
    texto = texto_es.strip()
    if not texto or len(texto) > 700:
        return None
    if respuesta := _respuesta(texto):
        return respuesta
    frases = re.split(r"(?<=[.!?])\s+", texto)
    if len(frases) > 1:
        partes = [_respuesta(frase) for frase in frases]
        if all(partes):
            return " ".join(partes)
    return None

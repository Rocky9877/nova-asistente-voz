"""Lo que Nova sabe hacer en el ordenador: abrir programas, webs, carpetas y archivos, y buscar."""

import difflib
import json
import os
import re
import subprocess
import threading
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

from comun import NoSePuede, Respuesta, normalizar, numero_de
from sistema import buscar_archivo

CARPETA_NOVA = Path(__file__).resolve().parent.parent

# "abre el archivo presupuesto", "abre la foto de la playa", "abre el excel de gastos"
IMAGENES = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".tif", ".tiff"}
PRESENTACIONES = {".pptx", ".ppt", ".odp", ".key"}
TIPOS_DE_ARCHIVO = {
    "pdf": {".pdf"}, "foto": IMAGENES, "imagen": IMAGENES, "presentacion": PRESENTACIONES,
    "powerpoint": PRESENTACIONES, "word": {".docx", ".doc", ".rtf", ".odt"},
    "excel": {".xlsx", ".xls", ".xlsm", ".csv", ".ods"},
    "documento": {".docx", ".doc", ".pdf", ".odt", ".txt", ".rtf", ".md", ".pages"},
}
ARCHIVO = re.compile(r"^(archivo|fichero|documento|pdf|foto|imagen|presentacion)"
                     r"( que se llama| llamado| llamada| de| del)?\s+(?P<nombre>.+)$")
# "abre word" es el programa: para un archivo tiene que decir "el word de...".
ARCHIVO_DE_PROGRAMA = re.compile(r"^(word|excel|powerpoint)( que se llama| llamado| de| del)\s+(?P<nombre>.+)$")

# clave -> (nombre para decirlo, dirección)
WEBS = {
    "google": ("Google", "https://www.google.com"),
    "youtube": ("YouTube", "https://www.youtube.com"),
    "gmail": ("Gmail", "https://mail.google.com"),
    "wikipedia": ("Wikipedia", "https://es.wikipedia.org"),
    "netflix": ("Netflix", "https://www.netflix.com"),
    "twitch": ("Twitch", "https://www.twitch.tv"),
    "instagram": ("Instagram", "https://www.instagram.com"),
    "tiktok": ("TikTok", "https://www.tiktok.com"),
    "twitter": ("X", "https://x.com"),
    "facebook": ("Facebook", "https://www.facebook.com"),
    "whatsapp": ("WhatsApp", "https://web.whatsapp.com"),
    "amazon": ("Amazon", "https://www.amazon.es"),
    "spotify": ("Spotify", "https://open.spotify.com"),
    "chatgpt": ("ChatGPT", "https://chatgpt.com"),
    "claude": ("Claude", "https://claude.ai"),
    "github": ("GitHub", "https://github.com"),
    "reddit": ("Reddit", "https://www.reddit.com"),
    "linkedin": ("LinkedIn", "https://www.linkedin.com"),
    "outlook": ("Outlook", "https://outlook.live.com"),
    "google maps": ("Google Maps", "https://www.google.com/maps"),
    "google drive": ("Google Drive", "https://drive.google.com"),
    "classroom": ("Google Classroom", "https://classroom.google.com"),
    "google meet": ("Google Meet", "https://meet.google.com"),
    "google fotos": ("Google Fotos", "https://photos.google.com"),
    "google docs": ("Google Docs", "https://docs.google.com"),
    "google calendar": ("Google Calendar", "https://calendar.google.com"),
    "google noticias": ("Google Noticias", "https://news.google.com"),
    "traductor": ("el traductor", "https://translate.google.com"),
    "youtube music": ("YouTube Music", "https://music.youtube.com"),
    "gemini": ("Gemini", "https://gemini.google.com"),
    "copilot": ("Copilot", "https://copilot.microsoft.com"),
    "deepl": ("DeepL", "https://www.deepl.com/translator"),
    "canva": ("Canva", "https://www.canva.com"),
    "duolingo": ("Duolingo", "https://www.duolingo.com"),
    "pinterest": ("Pinterest", "https://www.pinterest.es"),
    "telegram": ("Telegram", "https://web.telegram.org"),
    "discord": ("Discord", "https://discord.com/app"),
    "kick": ("Kick", "https://kick.com"),
    "prime video": ("Prime Video", "https://www.primevideo.com"),
    "disney plus": ("Disney+", "https://www.disneyplus.com"),
    "max": ("Max", "https://www.max.com"),
    "movistar plus": ("Movistar Plus+", "https://ver.movistarplus.es"),
    "dazn": ("DAZN", "https://www.dazn.com"),
    "crunchyroll": ("Crunchyroll", "https://www.crunchyroll.com"),
    "rtve": ("RTVE Play", "https://www.rtve.es/play"),
    "marca": ("Marca", "https://www.marca.com"),
    "as": ("AS", "https://as.com"),
    "mundo deportivo": ("Mundo Deportivo", "https://www.mundodeportivo.com"),
    "el pais": ("El País", "https://elpais.com"),
    "el mundo": ("El Mundo", "https://www.elmundo.es"),
    "aemet": ("la AEMET", "https://www.aemet.es"),
    "wallapop": ("Wallapop", "https://es.wallapop.com"),
    "milanuncios": ("Milanuncios", "https://www.milanuncios.com"),
    "vinted": ("Vinted", "https://www.vinted.es"),
    "aliexpress": ("AliExpress", "https://es.aliexpress.com"),
    "shein": ("Shein", "https://es.shein.com"),
    "temu": ("Temu", "https://www.temu.com"),
    "zara": ("Zara", "https://www.zara.com/es"),
    "el corte ingles": ("El Corte Inglés", "https://www.elcorteingles.es"),
    "pccomponentes": ("PcComponentes", "https://www.pccomponentes.com"),
    "mediamarkt": ("MediaMarkt", "https://www.mediamarkt.es"),
    "ikea": ("IKEA", "https://www.ikea.com/es/es"),
    "mercadona": ("Mercadona", "https://www.mercadona.es"),
    "glovo": ("Glovo", "https://glovoapp.com"),
    "just eat": ("Just Eat", "https://www.just-eat.es"),
    "idealista": ("Idealista", "https://www.idealista.com"),
    "booking": ("Booking", "https://www.booking.com"),
    "airbnb": ("Airbnb", "https://www.airbnb.es"),
    "renfe": ("Renfe", "https://www.renfe.com"),
    "hacienda": ("la Agencia Tributaria", "https://sede.agenciatributaria.gob.es"),
    "dgt": ("la DGT", "https://www.dgt.es"),
}
# Cómo se dicen o se oyen a veces -> clave de WEBS
ALIAS_WEBS = {
    "you tube": "youtube", "tik tok": "tiktok", "whats app": "whatsapp", "guasap": "whatsapp",
    "chat gpt": "chatgpt", "chat g p t": "chatgpt", "git hub": "github", "linked in": "linkedin",
    "x": "twitter", "mapas": "google maps", "maps": "google maps", "drive": "google drive",
    "google traductor": "traductor", "navegador": "google", "internet": "google",
    "el correo": "gmail", "correo": "gmail", "email": "gmail", "hotmail": "outlook",
    "spoti": "spotify", "espotify": "spotify", "spotifai": "spotify", "es potify": "spotify", "spotfy": "spotify",
    "fotos de google": "google fotos", "calendario": "google calendar", "documentos de google": "google docs",
    "google classroom": "classroom", "clafrum": "classroom", "meet": "google meet", "docs": "google docs",
    "noticias": "google noticias", "youtube musica": "youtube music", "amazon prime": "prime video",
    "prime": "prime video", "disney": "disney plus", "hbo": "max", "hbo max": "max", "movistar": "movistar plus",
    "el tiempo de la aemet": "aemet", "corte ingles": "el corte ingles", "pc componentes": "pccomponentes",
    "media markt": "mediamarkt", "la agencia tributaria": "hacienda", "agencia tributaria": "hacienda",
    "ali express": "aliexpress", "wala pop": "wallapop", "guala pop": "wallapop",
}

# Páginas de Configuración de Windows: clave -> (frase para decirla, dirección)
AJUSTES = {
    "wifi": ("los ajustes del wifi", "ms-settings:network-wifi"),
    "wi fi": ("los ajustes del wifi", "ms-settings:network-wifi"),
    "red": ("los ajustes de red", "ms-settings:network-status"),
    "bluetooth": ("los ajustes del bluetooth", "ms-settings:bluetooth"),
    "sonido": ("los ajustes de sonido", "ms-settings:sound"),
    "pantalla": ("los ajustes de pantalla", "ms-settings:display"),
    "fondo de pantalla": ("los ajustes del fondo de pantalla", "ms-settings:personalization-background"),
    "fondo": ("los ajustes del fondo de pantalla", "ms-settings:personalization-background"),
    "colores": ("los ajustes de colores", "ms-settings:colors"),
    "modo oscuro": ("los ajustes de colores", "ms-settings:colors"),
    "actualizaciones": ("Windows Update", "ms-settings:windowsupdate"),
    "windows update": ("Windows Update", "ms-settings:windowsupdate"),
    "bateria": ("los ajustes de batería", "ms-settings:batterysaver"),
    "energia": ("los ajustes de energía", "ms-settings:powersleep"),
    "aplicaciones": ("sus aplicaciones", "ms-settings:appsfeatures"),
    "notificaciones": ("los ajustes de notificaciones", "ms-settings:notifications"),
    "almacenamiento": ("los ajustes de almacenamiento", "ms-settings:storagesense"),
    "privacidad": ("los ajustes de privacidad", "ms-settings:privacy"),
    "microfono": ("los ajustes del micrófono", "ms-settings:privacy-microphone"),
    "camara": ("los ajustes de la cámara", "ms-settings:privacy-webcam"),
    "raton": ("los ajustes del ratón", "ms-settings:mousetouchpad"),
    "impresoras": ("sus impresoras", "ms-settings:printers"),
    "idioma": ("los ajustes de idioma", "ms-settings:regionlanguage"),
    "fecha y hora": ("los ajustes de fecha y hora", "ms-settings:dateandtime"),
}
# Herramientas de Windows que se abren con una orden
HERRAMIENTAS = {
    "panel de control": ("el panel de control", "control"),
    "administrador de tareas": ("el administrador de tareas", "taskmgr"),
}
AJUSTES_DE = re.compile(r"^(ajustes|configuracion|opciones) (de |del )?")
PAGINA_DE = re.compile(r"^(pagina web|pagina|web|sitio web) (de |del )?")

# clave -> (frase para decirla, ruta de Windows)
CARPETAS = {
    "descargas": ("sus descargas", "shell:Downloads"),
    "documentos": ("sus documentos", "shell:Personal"),
    "escritorio": ("su escritorio", "shell:Desktop"),
    "imagenes": ("sus imágenes", "shell:My Pictures"),
    "musica": ("su música", "shell:My Music"),
    "videos": ("sus vídeos", "shell:My Video"),
    "papelera": ("la papelera", "shell:RecycleBinFolder"),
    "papelera de reciclaje": ("la papelera", "shell:RecycleBinFolder"),
    "este equipo": ("este equipo", "shell:MyComputerFolder"),
    "mi pc": ("este equipo", "shell:MyComputerFolder"),
    "mis archivos": ("sus documentos", "shell:Personal"),
    "archivos": ("sus documentos", "shell:Personal"),
}
# Solo cuentan si se dice "carpeta", porque también son programas
CARPETAS_CON_PALABRA = {
    "fotos": ("sus imágenes", "shell:My Pictures"),
    "nova": ("la carpeta de Nova", str(CARPETA_NOVA)),
    "proyecto": ("la carpeta de Nova", str(CARPETA_NOVA)),
}

# Sitios donde puede buscar: clave -> (nombre, dirección con {} para la búsqueda)
BUSCADORES = {
    "google": ("Google", "https://www.google.com/search?q={}"),
    "youtube": ("YouTube", "https://www.youtube.com/results?search_query={}"),
    "wikipedia": ("Wikipedia", "https://es.wikipedia.org/w/index.php?search={}"),
    "amazon": ("Amazon", "https://www.amazon.es/s?k={}"),
    "mapas": ("Google Maps", "https://www.google.com/maps/search/{}"),
    "google maps": ("Google Maps", "https://www.google.com/maps/search/{}"),
    "imagenes": ("Google Imágenes", "https://www.google.com/search?tbm=isch&q={}"),
    "google imagenes": ("Google Imágenes", "https://www.google.com/search?tbm=isch&q={}"),
    "spotify": ("Spotify", "https://open.spotify.com/search/{}"),   # si está el programa, se usa el programa
}

# Teclas multimedia del teclado (las mismas que usan Spotify, YouTube, etc.)
TECLA_PLAY_PAUSA, TECLA_SIGUIENTE, TECLA_ANTERIOR = 0xB3, 0xB0, 0xB1
# (El volumen no se toca con teclas: Windows se salta las pulsaciones seguidas. Ver sistema.py.)

NAVEGADOR = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/131.0 Safari/537.36",
    "Accept-Language": "es-ES,es;q=0.9",
    "Cookie": "SOCS=CAI",   # evita la página de "Antes de ir a YouTube" (cookies)
}

# Programas que se dicen de otra forma -> nombre en el menú Inicio (normalizado)
ALIAS_APPS = {
    "chrome": "google chrome", "cromo": "google chrome", "edge": "microsoft edge", "vs code": "visual studio code",
    "visual": "visual studio code", "ajustes": "configuracion", "tienda": "microsoft store",
    "explorador": "explorador de archivos", "consola": "terminal", "recortes": "herramienta recortes",
    "bloc": "bloc de notas", "blog de notas": "bloc de notas",
    "spoti": "spotify", "espotify": "spotify", "spotifai": "spotify", "es potify": "spotify", "spotfy": "spotify",
    "whats app": "whatsapp", "guasap": "whatsapp",
    # Programas de la tienda de Windows que se llaman distinto que su web
    "telegram": "telegram desktop", "prime video": "prime video para windows", "disney plus": "disney",
}

# Entradas del menú Inicio que no son el programa en sí
BASURA = re.compile(r"desinstal|uninstall|leeme|readme|\bayuda\b|\bhelp\b|documentation|"
                    r"\bdocs?\b|manual|release notes|website|faq|support center")
ARTICULOS = re.compile(r"^(el|la|los|las|un|una|mi|mis|su|sus)\s+")
# Nombres de webs o programas que también son palabras normales: dichos solos, no se abren
NO_SOLO_EL_NOMBRE = {"marca", "mundo", "max", "kick", "prime", "drive", "ayuda", "inicio", "consejos", "personas",
                     "mensajes", "musica", "meet", "docs", "cromo"}

RELLENO_AL_ABRIR = re.compile(
    r"^(?:(?:abre|abreme|abrir|entra(?: en| al| a)?|quiero(?: que)?|por favor|pues|"
    r"(?:la )?(?:web|pagina)(?: es| de)?|el programa es|es|se llama|el|la|los|las|un|una)\s+)+"
)
CANCELA_ABRIR = re.compile(r"^(no|mejor no|da igual|dejalo|olvidalo)\b|\beres (?:muy )?inutil\b")
OTRA_ORDEN = re.compile(r"^(?:que|como|donde|cuando|dime|busca|escribe|manda|envia|pon|reproduce|"
                        r"sube|baja|cierra|minimiza|maximiza|pausa|corrige|cancela)\b")


def sin_articulo(texto):
    return ARTICULOS.sub("", texto)


def abrir_ruta(ruta):
    os.startfile(ruta)


def abrir_url(url):
    if webbrowser.open(url) is False:
        raise NoSePuede("No he podido abrir el navegador.")


def pulsar(tecla, veces=1):
    """Pulsa una tecla multimedia, como si se hiciera en el teclado."""
    import ctypes
    for _ in range(veces):
        ctypes.windll.user32.keybd_event(tecla, 0, 1, 0)       # bajar (tecla extendida)
        ctypes.windll.user32.keybd_event(tecla, 0, 1 | 2, 0)   # soltar


def descargar(url):
    peticion = urllib.request.Request(url, headers=NAVEGADOR)
    with urllib.request.urlopen(peticion, timeout=8) as respuesta:
        return respuesta.read().decode("utf-8", "replace")


def buscar_en_youtube(consulta, filtro=""):
    return descargar("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(consulta) + filtro)


def primer_video(consulta):
    """Dirección del primer vídeo que sale al buscar en YouTube, o None."""
    try:
        html = buscar_en_youtube(consulta)
    except Exception:
        return None
    for patron in (r'"videoRenderer":\{"videoId":"([\w-]{11})"', r'"watchEndpoint":\{"videoId":"([\w-]{11})"'):
        encontrado = re.search(patron, html)
        if encontrado:
            return f"https://www.youtube.com/watch?v={encontrado.group(1)}"
    return None


def canal_de_youtube(consulta):
    """Dirección del primer canal que sale al buscar en YouTube, o None."""
    try:
        html = buscar_en_youtube(consulta, "&sp=EgIQAg%3D%3D")   # filtro: solo canales
    except Exception:
        return None
    encontrado = re.search(r'"channelRenderer":\{"channelId":"([\w-]+)"', html)
    return f"https://www.youtube.com/channel/{encontrado.group(1)}" if encontrado else None


def ultimo_video(consulta):
    """Dirección del último vídeo subido por ese canal (o del canal, si no se encuentra)."""
    canal = canal_de_youtube(consulta)
    if canal is None:
        return None
    try:
        encontrado = re.search(r'"videoId":"([\w-]{11})"', descargar(canal + "/videos"))
    except Exception:
        encontrado = None
    return f"https://www.youtube.com/watch?v={encontrado.group(1)}" if encontrado else canal


def primera_web(consulta):
    """Dirección del primer resultado (sin anuncios) al buscar en internet, o None."""
    try:
        html = descargar("https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(consulta))
    except Exception:
        return None
    for enlace in re.findall(r'class="result__a" href="([^"]+)"', html):
        destino = urllib.parse.parse_qs(urllib.parse.urlparse(enlace.replace("&amp;", "&")).query).get("uddg", [""])[0]
        if destino.startswith("http") and "duckduckgo.com/y.js" not in destino:
            return destino
    return None


def abrir_web(url_o_none, si_falla):
    """Abre la dirección; si no se pudo averiguar, abre la de reserva (una búsqueda)."""
    abrir_url(url_o_none or si_falla)


class Acciones:
    def __init__(self, apps=None):
        """apps: lista de (nombre, AppID). Si no se da, se lee del menú Inicio."""
        self._apps = []
        self._listo = threading.Event()
        if apps is not None:
            self._guardar(apps)
            self._listo.set()

    # --- Programas instalados ---------------------------------------------

    def cargar_en_segundo_plano(self):
        threading.Thread(target=self._cargar, daemon=True).start()

    def _cargar(self):
        try:
            orden = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                     "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress")
            salida = subprocess.run(
                ["powershell", "-NoProfile", "-Command", orden],
                capture_output=True, timeout=60,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).stdout.decode("utf-8", "replace")
            datos = json.loads(salida) if salida.strip() else []
            if isinstance(datos, dict):
                datos = [datos]
            self._guardar([(d["Name"], d["AppID"]) for d in datos])
        except Exception:
            pass  # Sin la lista, seguirá abriendo webs y carpetas.
        finally:
            self._listo.set()

    def _guardar(self, apps):
        self._apps = []
        for nombre, appid in apps:
            clave = sin_articulo(normalizar(nombre))
            if not clave or BASURA.search(clave) or str(appid).lower().startswith("http"):
                continue
            self._apps.append((clave, nombre, appid))

    def buscar_app(self, que, solo_exacta=False, solo_parcial=False):
        """Devuelve (nombre, AppID) del programa que mejor encaja, o None."""
        self._listo.wait(15)
        que = ALIAS_APPS.get(que, que)
        mejor, mejor_puntos = None, 0.0
        for clave, nombre, appid in self._apps:
            if solo_parcial and f" {que} " not in f" {clave} ":
                continue
            puntos = self._puntuar(que, clave)
            if solo_exacta and puntos < 1.0:
                continue
            # A igualdad de puntos, gana el nombre más corto ("Steam" antes que "Steam Support Center").
            if puntos > mejor_puntos or (puntos == mejor_puntos and mejor and len(clave) < len(mejor[0])):
                mejor, mejor_puntos = (clave, nombre, appid), puntos
        if mejor and mejor_puntos >= 0.8:
            return mejor[1], mejor[2]
        return None

    def conoce(self, que):
        """True si `que` es justo el nombre de un programa instalado o de una web conocida (para abrirlo cuando
        solo se dice el nombre: «Nova, Spotify»). Sin parecidos ni esperas: si aún no ha leído los programas,
        solo mira las webs."""
        que = sin_articulo(que.strip())
        if len(que) < 4 or que in NO_SOLO_EL_NOMBRE:
            return False
        if ALIAS_WEBS.get(que, que) in WEBS:
            return True
        clave = ALIAS_APPS.get(que, que)
        return self._listo.is_set() and any(clave == c for c, _, _ in self._apps)

    def nombres_instalados(self):
        """Los programas ya leídos del menú Inicio, sin esperar a que acabe la carga."""
        return tuple(nombre for _, nombre, _ in self._apps)

    @staticmethod
    def _puntuar(que, clave):
        if que == clave or que.replace(" ", "") == clave.replace(" ", ""):
            return 1.0
        if clave.startswith(que + " "):
            return 0.92
        if len(que) >= 4 and f" {que} " in f" {clave} ":
            return 0.88
        return difflib.SequenceMatcher(None, que, clave).ratio() * 0.95

    def _nombre_parecido(self, que):
        """Solo se abre una aproximación clara a un destino conocido."""
        if len(que) < 5:
            return None, None
        destinos = {}
        for clave, _, _ in self._apps:
            destinos[clave] = ("app", clave)
        for alias, clave in ALIAS_APPS.items():
            if clave in destinos:
                destinos[alias] = ("app", clave)
        for clave in WEBS:
            destinos.setdefault(clave, ("web", clave))
        for alias, clave in ALIAS_WEBS.items():
            destinos.setdefault(alias, ("web", clave))
        puntos = {}
        for nombre, destino in destinos.items():
            if len(nombre) >= 5:
                valor = difflib.SequenceMatcher(None, que, nombre).ratio()
                puntos[destino] = max(puntos.get(destino, 0), valor)
        mejores = sorted(puntos, key=puntos.get, reverse=True)
        if (mejores and puntos[mejores[0]] >= 0.85
                and (len(mejores) == 1 or puntos[mejores[0]] - puntos[mejores[1]] >= 0.05)):
            return mejores[0]
        return None, None

    # --- Abrir ------------------------------------------------------------

    def abrir(self, que, intento=0):
        """Decide qué abrir con lo que ha dicho (ya normalizado). Devuelve Respuesta."""
        que = re.sub(r"\s+(por favor|porfa|ahora|ya)$", "", que.strip())
        que = sin_articulo(que)

        # "la carpeta de descargas", "mis documentos"
        con_palabra = re.match(r"^(carpeta|directorio)( de)?\s+", que)
        if con_palabra:
            que = sin_articulo(que[con_palabra.end():])
        carpetas = {**CARPETAS, **(CARPETAS_CON_PALABRA if con_palabra else {})}
        if que in carpetas:
            frase, ruta = carpetas[que]
            return Respuesta(f"Aquí tiene {frase}.", accion=lambda: abrir_ruta(ruta))

        archivo = ARCHIVO.match(que) or ARCHIVO_DE_PROGRAMA.match(que)
        if archivo:
            return self.abrir_archivo(sin_articulo(archivo.group("nombre")), TIPOS_DE_ARCHIVO.get(archivo.group(1)))

        # "los ajustes del wifi", "la configuración de sonido"
        ajustes = AJUSTES_DE.match(que)
        if ajustes and sin_articulo(que[ajustes.end():]) in AJUSTES:
            return self._abrir_ajustes(sin_articulo(que[ajustes.end():]))
        if que in HERRAMIENTAS:
            frase, orden = HERRAMIENTAS[que]
            return Respuesta(f"Abriendo {frase}.", accion=lambda: abrir_ruta(orden))

        # "marca punto com"
        dominio = re.match(r"^(.+?) punto (com|es|org|net|io|ai|tv|app|dev|eu)$", que)
        if dominio:
            web = dominio.group(1).replace(" ", "") + "." + dominio.group(2)
            return Respuesta(f"Abriendo {web}.", accion=lambda: abrir_url("https://" + web))

        # "la página de la Renfe", "la web del ayuntamiento de Madrid"
        pagina = PAGINA_DE.match(que)
        if pagina:
            return self.abrir_pagina(sin_articulo(que[pagina.end():]))

        # "el canal de Ibai (en YouTube)"
        canal = re.match(r"^canal (de |del )?(?P<quien>.+?)( en youtube)?$", que)
        if canal:
            return self.abrir_canal(canal.group("quien"))

        app = self.buscar_app(que, solo_exacta=True)
        clave_web = ALIAS_WEBS.get(que, que)
        if app is None and clave_web != que:
            app = self.buscar_app(clave_web, solo_exacta=True)
        if app is None and que in AJUSTES:       # "abre el bluetooth"
            return self._abrir_ajustes(que)
        if app is None and clave_web not in WEBS and (not intento or len(que.split()) <= 4):
            app = self.buscar_app(que, solo_parcial=True)
            if app is None:
                tipo, clave = self._nombre_parecido(que)
                if tipo == "app":
                    app = self.buscar_app(clave, solo_exacta=True)
                elif tipo == "web":
                    clave_web = clave

        if app:
            nombre, appid = app
            sitio = normalizar(nombre)
            return Respuesta(f"Abriendo {nombre}.", accion=lambda: abrir_ruta(f"shell:AppsFolder\\{appid}"),
                             sitio_musical=sitio if sitio in {"spotify", "youtube"} else "")
        if clave_web in WEBS:
            nombre, url = WEBS[clave_web]
            return Respuesta(f"Abriendo {nombre}.", accion=lambda: abrir_url(url),
                             sitio_musical=clave_web if clave_web in {"spotify", "youtube"} else "")

        if intento:
            return self._preguntar_que_abrir(que, intento)
        if len(que.split()) > 3 or re.search(r"\b(y|que|escribe|escribir|manda|envia|pon|busca)\b", que):
            # "Entra en mi correo y escribe un gmail a esta persona": no es el nombre de nada. Mejor preguntar.
            return self._preguntar_que_abrir(que)
        return Respuesta(
            f"No encuentro {que} en su ordenador. Si quiere buscarlo en la web, diga «busca {que} en Google».",
            fiable=False,
        )

    def _preguntar_que_abrir(self, dicho, intento=0):
        if intento >= 2:
            return Respuesta("No consigo identificarlo. Si quiere, pídame que mire su pantalla.", fiable=False)

        def contestar(frase):
            if CANCELA_ABRIR.search(frase):
                return Respuesta("Como desee.")
            nombre = RELLENO_AL_ABRIR.sub("", frase).strip()
            if len(nombre.split()) > 4 or OTRA_ORDEN.search(nombre) or re.search(r"\b(que|y)\b", nombre):
                return None
            return self.abrir(nombre, intento + 1) if nombre else self._preguntar_que_abrir(dicho, intento + 1)

        return Respuesta(f"No sé bien qué quiere que abra con «{dicho}». ¿Qué programa o web quiere exactamente?",
                         fiable=False, al_contestar=contestar)

    @staticmethod
    def abrir_perfil_chrome(pedido):
        """Lee únicamente la lista local de perfiles de Chrome."""
        local = os.environ.get("LOCALAPPDATA")
        try:
            if not local:
                raise OSError
            ruta = Path(local) / "Google" / "Chrome" / "User Data" / "Local State"
            datos = json.loads(ruta.read_text(encoding="utf-8"))["profile"]["info_cache"]
            perfiles = [
                (carpeta, perfil.get("name") or carpeta, perfil.get("user_name") or "")
                for carpeta, perfil in datos.items()
                if re.fullmatch(r"Default|Profile [0-9]+", carpeta) and isinstance(perfil, dict)
            ]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            perfiles = []
        if not perfiles:
            return Respuesta("No encuentro perfiles de Chrome en este ordenador.", fiable=False)

        def abrir(perfil):
            carpeta, nombre, _ = perfil
            return Respuesta(f"Abriendo Google Chrome con el perfil {nombre}.",
                             accion=lambda: os.startfile("chrome.exe", arguments=f'--profile-directory="{carpeta}"'))

        def elegir(frase, intento=0):
            nombre = RELLENO_AL_ABRIR.sub("", frase)
            nombre = re.sub(r"^(?:(?:perfil|cuenta)(?: de| del)? |(?:donde )?pone )+", "", nombre)
            if intento:
                indice = numero_de(nombre)
                if indice is not None and 1 <= indice <= len(perfiles):
                    return abrir(perfiles[indice - 1])
            claves = {"insti", "instituto"} if nombre in {"insti", "instituto"} else {nombre}
            iguales = [p for p in perfiles if normalizar(p[1]) in claves]
            coincidencias = []
            for perfil in perfiles:
                identidad = normalizar(f"{perfil[1]} {perfil[2].split('@', 1)[0]}")
                if any(re.search(rf"\b{re.escape(clave)}\b", identidad) for clave in claves if clave):
                    coincidencias.append(perfil)
            candidatos = coincidencias if claves == {"insti", "instituto"} else iguales or coincidencias
            if len(candidatos) == 1:
                return abrir(candidatos[0])
            if intento >= 2:
                return Respuesta("No he podido identificar el perfil de Chrome.", fiable=False)
            lista = ", ".join(f"{i}. {p[1]}" for i, p in enumerate(perfiles, 1))

            def contestar(dicho):
                if CANCELA_ABRIR.search(dicho):
                    return Respuesta("Como desee.")
                sin_relleno = RELLENO_AL_ABRIR.sub("", dicho)
                if sin_relleno.startswith(("perfil ", "cuenta ", "donde pone ", "pone ")):
                    return elegir(dicho, intento + 1)
                if (sin_relleno in {"chrome", "google chrome", "cromo"} or OTRA_ORDEN.search(sin_relleno)
                        or len(dicho.split()) > 4):
                    return None
                return elegir(dicho, intento + 1)

            return Respuesta(f"Estos son sus perfiles de Chrome: {lista}. ¿Cuál quiere abrir?", fiable=False,
                             al_contestar=contestar)

        return elegir(pedido)

    @staticmethod
    def abrir_archivo(nombre, extensiones=None):
        """Busca el archivo en las carpetas personales (escritorio, documentos, descargas...) y lo abre."""
        def accion():
            ruta = buscar_archivo(nombre, extensiones)
            if ruta is None:
                raise NoSePuede(f"No encuentro ningún archivo que se llame {nombre}.")
            abrir_ruta(str(ruta))
            return f"Abriendo {ruta.stem}."
        # fiable=False: el nombre es texto libre, mejor repasarlo con Whisper.
        return Respuesta(f"Buscando el archivo {nombre}.", accion=accion, fiable=False)

    def _abrir_ajustes(self, clave):
        frase, ruta = AJUSTES[clave]
        return Respuesta(f"Aquí tiene {frase}.", accion=lambda: abrir_ruta(ruta))

    def aplicaciones_instaladas(self):
        """Abre las aplicaciones instaladas de Windows. Nova nunca desinstala nada por su cuenta."""
        frase, ruta = AJUSTES["aplicaciones"]
        return Respuesta(f"Aquí tiene {frase}. No desinstalo nada sin su permiso: hágalo usted desde allí.",
                         accion=lambda: abrir_ruta(ruta))

    def abrir_pagina(self, sitio):
        """Abre la página web de algo: la conocida, o el primer resultado al buscarlo."""
        clave = ALIAS_WEBS.get(sitio, sitio)
        if clave in WEBS:
            nombre, url = WEBS[clave]
            return Respuesta(f"Abriendo {nombre}.", accion=lambda: abrir_url(url),
                             sitio_musical=clave if clave in {"spotify", "youtube"} else "")
        def abrir_pagina_encontrada():
            url = primera_web(sitio)
            if not url:
                return f"No encontré la página de {sitio}."
            abrir_url(url)
        return Respuesta(f"Abriendo la página de {sitio}.", accion=abrir_pagina_encontrada, fiable=False)

    # --- Buscar y poner ---------------------------------------------------

    def buscar(self, consulta, sitio="google"):
        nombre, plantilla = BUSCADORES.get(sitio, BUSCADORES["google"])
        if sitio == "spotify":
            accion = lambda: self._buscar_en_spotify(consulta)
        else:
            url = plantilla.format(urllib.parse.quote_plus(consulta))
            accion = lambda: abrir_url(url)
        return Respuesta(f"Buscando {consulta} en {nombre}.", accion=accion, fiable=False)

    def _buscar_en_spotify(self, consulta):
        if self.buscar_app("spotify", solo_exacta=True):
            abrir_ruta("spotify:search:" + urllib.parse.quote(consulta))     # en el programa
        else:
            abrir_url(BUSCADORES["spotify"][1].format(urllib.parse.quote(consulta)))

    def poner(self, consulta):
        """Pone en YouTube el primer vídeo que sale al buscarlo (o el último de un canal)."""
        canal = re.match(r"^(el )?canal (de |del )?(?P<quien>.+)$", consulta)
        if canal:
            return self.abrir_canal(canal.group("quien"))
        ultimo = re.match(r"^(el |lo )?ultimo (video )?(de |del )(?P<quien>.+)$", consulta)
        if ultimo:
            quien = ultimo.group("quien")
            return self._poner_youtube(f"Poniendo el último vídeo de {quien}.", ultimo_video, quien)
        # "pon un vídeo de gatos" -> gatos
        consulta = re.sub(r"^(un |el |algun )?videos? (de |del )", "", consulta) or consulta
        return self._poner_youtube(f"Poniendo {consulta} en YouTube.", primer_video, consulta)

    @staticmethod
    def _poner_youtube(texto, buscar_video, consulta):
        reserva = BUSCADORES["youtube"][1].format(urllib.parse.quote_plus(consulta))

        def preparar():
            url = buscar_video(consulta)
            return lambda: abrir_web(url, reserva)

        def accion():
            abrir = preparar()
            abrir()

        # fin_conversacion: así no confunde lo que se oiga en el vídeo con órdenes.
        return Respuesta(texto, fiable=False, fin_conversacion=True,
                         antes=texto, accion=accion, preparar_accion=preparar)

    def abrir_canal(self, quien):
        reserva = BUSCADORES["youtube"][1].format(urllib.parse.quote_plus(quien))
        return Respuesta(f"Abriendo el canal de {quien}.", fiable=False,
                         accion=lambda: abrir_web(canal_de_youtube(quien), reserva))

    # --- Música (el volumen está en control.py) ------------------------------

    @staticmethod
    def tecla(tecla, texto, fin_conversacion=False, veces=1):
        """Pulsa una tecla multimedia. fin_conversacion si vuelve a sonar algo:
        así Nova no confunde la música con órdenes y espera a que la llamen."""
        return Respuesta(texto, accion=lambda: pulsar(tecla, veces), fin_conversacion=fin_conversacion)

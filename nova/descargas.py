"""Guarda enlaces directos y acciona el botón de descarga de la página visible."""

import http.client
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PureWindowsPath
from threading import Event

import pantalla
import sistema
from _util_modulos import Dictado
from acciones import NAVEGADOR
from comun import NoSePuede, Respuesta


CLAVE_DESCARGAS = "{374DE290-123F-4565-9164-39C4925E467B}"
SITIOS_YOUTUBE = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
OCULTO = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _direccion(texto):
    try:
        url = urllib.parse.urlsplit(texto.strip())
        if (url.scheme in ("https", "http") and url.hostname and
                url.username is None and url.password is None and
                not re.search(r"[\s\x00-\x1f\\]", texto.strip())):
            return url
    except ValueError:
        pass
    raise NoSePuede("Necesito un enlace válido que empiece por HTTPS o HTTP.")


class Redirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _direccion(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _nombre_archivo(respuesta):
    ruta = urllib.parse.unquote(urllib.parse.urlsplit(respuesta.geturl()).path).rstrip("/")
    nombre = PureWindowsPath(respuesta.headers.get_filename() or ruta or "descarga").name
    nombre = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", nombre).strip(" .")
    if not nombre or PureWindowsPath(nombre).is_reserved():
        return "descarga" + Path(nombre).suffix[:20]
    return Path(nombre).stem[:145] + Path(nombre).suffix[:25]


def _guardar(temporal, carpeta, nombre, parar):
    nombre = Path(nombre)
    for numero in range(1000):
        if parar.is_set():
            return None
        destino = carpeta / (nombre.name if not numero else f"{nombre.stem} ({numero}){nombre.suffix}")
        try:
            # En Windows rename es atómico y falla si el destino ya existe.
            temporal.rename(destino)
            return destino
        except FileExistsError:
            continue
    raise NoSePuede("Hay demasiados archivos con este nombre en Descargas.")


def _carpeta_descargas():
    carpeta = sistema.carpeta_del_usuario(CLAVE_DESCARGAS, "Downloads")
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def _marcar_archivo(ruta):
    if os.name == "nt":
        # Conserva el aviso habitual de Windows para archivos procedentes de internet.
        with open(str(ruta) + ":Zone.Identifier", "w", encoding="ascii") as marca:
            marca.write("[ZoneTransfer]\nZoneId=3\n")


def _video_youtube(url):
    if url.hostname not in SITIOS_YOUTUBE:
        return None
    ruta = url.path.rstrip("/")
    if url.hostname == "youtu.be":
        identificador = ruta.removeprefix("/")
    elif ruta == "/watch":
        identificador = urllib.parse.parse_qs(url.query).get("v", [""])[0]
    else:
        corto = re.fullmatch(r"/(?:shorts|live|embed)/([\w-]+)", ruta)
        identificador = corto[1] if corto else ""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{11}", identificador):
        raise NoSePuede("Copie el enlace de un vídeo concreto de YouTube.")
    return "https://www.youtube.com/watch?v=" + identificador


def guardar_youtube(url, parar):
    if parar.is_set():
        return "Descarga cancelada."
    programa = shutil.which("yt-dlp")
    if not programa:
        raise NoSePuede("Hace falta tener yt-dlp instalado para descargar vídeos de YouTube.")
    ffmpeg = shutil.which("ffmpeg")
    formato = "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b" if ffmpeg else "b[ext=mp4]/b"
    opciones = [programa, "--ignore-config", "--no-plugin-dirs", "--no-cache-dir",
                "--no-playlist", "--no-progress", "--windows-filenames", "--socket-timeout", "15",
                "--match-filters", "!is_live", "-f", formato]
    if ffmpeg:
        opciones += ["--ffmpeg-location", ffmpeg, "--merge-output-format", "mp4"]
    try:
        carpeta = _carpeta_descargas()
        with tempfile.TemporaryDirectory(dir=carpeta, prefix="Nova-YouTube-") as temporal:
            orden = opciones + ["-o", "%(title).120B [%(id)s].%(ext)s", "--", url]
            with subprocess.Popen(orden, cwd=temporal, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  creationflags=OCULTO) as proceso:
                while proceso.poll() is None:
                    if parar.wait(.2):
                        if proceso.poll() is None:
                            # Solo el proceso de descarga y sus hijos (por ejemplo FFmpeg).
                            subprocess.run(["taskkill.exe", "/PID", str(proceso.pid), "/T", "/F"],
                                           capture_output=True, creationflags=OCULTO)
                            if proceso.poll() is None:
                                proceso.kill()
                        proceso.wait()
                        return "Descarga cancelada."
            if parar.is_set():
                return "Descarga cancelada."
            archivos = [ruta for ruta in Path(temporal).iterdir()
                        if ruta.suffix.lower() in (".mp4", ".webm", ".mkv") and ruta.is_file()]
            if proceso.returncode or len(archivos) != 1 or not archivos[0].stat().st_size:
                raise NoSePuede("YouTube no entregó un vídeo completo. Compruebe que el vídeo esté "
                                "disponible y que yt-dlp esté actualizado.")
            _marcar_archivo(archivos[0])
            destino = _guardar(archivos[0], carpeta, archivos[0].name, parar)
            return f"Guardé «{destino.name}» en Descargas." if destino else "Descarga cancelada."
    except OSError as error:
        raise NoSePuede("No pude ejecutar la descarga de YouTube o guardar el vídeo en Descargas.") from error


def guardar_enlace(url, parar):
    if parar.is_set():
        return "Descarga cancelada."
    temporal = None
    try:
        carpeta = _carpeta_descargas()
        peticion = urllib.request.Request(url, headers={"User-Agent": NAVEGADOR["User-Agent"]})
        with urllib.request.build_opener(Redirecciones()).open(peticion, timeout=15) as respuesta:
            nombre = _nombre_archivo(respuesta)
            if (respuesta.headers.get_content_type() == "text/html" and
                    respuesta.headers.get_content_disposition() != "attachment" and
                    Path(nombre).suffix.lower() not in (".html", ".htm")):
                raise NoSePuede("El enlace devolvió una página web. Abra la página en su navegador "
                                "y diga «descarga este archivo» al ver el botón de descarga.")
            if respuesta.status != 200:
                raise NoSePuede("El servidor no entregó el archivo completo.")
            longitud = respuesta.headers.get("Content-Length")
            cantidad = 0
            with tempfile.NamedTemporaryFile(dir=carpeta, prefix="Nova-", suffix=".part", delete=False) as salida:
                temporal = Path(salida.name)
                while not parar.is_set():
                    bloque = respuesta.read(128 * 1024)
                    if not bloque:
                        break
                    salida.write(bloque)
                    cantidad += len(bloque)
            if parar.is_set():
                return "Descarga cancelada."
            if longitud and longitud.isdecimal() and int(longitud) != cantidad:
                raise NoSePuede("La descarga se interrumpió antes de recibir todo el archivo.")
        _marcar_archivo(temporal)
        destino = _guardar(temporal, carpeta, nombre, parar)
        return f"Guardé «{destino.name}» en Descargas." if destino else "Descarga cancelada."
    except (OSError, http.client.HTTPException, ValueError) as error:
        if parar.is_set():
            return "Descarga cancelada."
        raise NoSePuede("No pude guardar el archivo. Compruebe el enlace o pruebe desde la página abierta.") from error
    finally:
        if temporal is not None:
            temporal.unlink(missing_ok=True)


class Descargas:
    def responder(self, comando, original, ahora):
        if not re.match(r"^descarga(?:me|lo)?\b", comando):
            return None
        enlace = re.search(r"https?://[^\s<>«»“”\"]+", original, re.I)
        if enlace:
            return Respuesta("", accion=lambda: self._proponer(enlace[0]), fiable=False)
        if re.fullmatch(r"descarga(?:me|lo)? (?:un |el |este |ese )?videos? (?:de |desde )?youtube"
                        r"|descarga(?:me|lo)? (?:de |desde )?youtube", comando):
            return Respuesta("", accion=lambda: self._proponer(
                pantalla.leer_portapapeles() or "", solo_youtube=True))
        if comando in ("descarga el enlace copiado", "descarga el enlace del portapapeles",
                       "descarga lo que he copiado"):
            return Respuesta("", accion=lambda: self._proponer(pantalla.leer_portapapeles() or ""))
        if comando in ("descarga", "descarga esto", "descarga este archivo", "descarga ese archivo", "descargalo",
                       "descarga el archivo", "descarga el enlace"):
            return Respuesta("", accion=lambda: self._visible(("descargar", "download", "descargar archivo",
                                                                "download file")))
        nombrado = re.fullmatch(r"^descarga (?:el |la )?(?:enlace|boton)(?: de| que dice| que pone)? (?P<nombre>.+)$", comando)
        if nombrado:
            nombre = Dictado(comando, original).grupo(nombrado, "nombre")
            return Respuesta("", accion=lambda: self._visible((nombre,)), fiable=False)
        return Respuesta("Abra la página y diga «descarga este archivo», o copie el enlace y diga "
                         "«descarga el enlace copiado».", fiable=False)

    @staticmethod
    def _proponer(texto, solo_youtube=False):
        if solo_youtube and not texto.strip():
            raise NoSePuede("Copie el enlace de un vídeo de YouTube y vuelva a pedirme la descarga.")
        url = _direccion(texto)
        video = _video_youtube(url)
        if solo_youtube and not video:
            raise NoSePuede("Copie el enlace de un vídeo de YouTube y vuelva a pedirme la descarga.")
        parar = Event()

        def cortar():
            parar.set()
            return "Cancelaré la descarga."

        pregunta = "¿Guardo el vídeo de YouTube en Descargas?" if video else (
            f"¿Descargo el archivo de {url.hostname} en Descargas?")
        descargar = guardar_youtube if video else guardar_enlace
        return Respuesta(pregunta,
                         si_acepta=Respuesta("", antes="Descargando el archivo.",
                                            accion=lambda: descargar(video or url.geturl(), parar), al_cortar=cortar))

    @staticmethod
    def _visible(nombres):
        hwnd = pantalla.ventana_principal()
        if not hwnd or not pantalla.pulsar_descarga_visible(hwnd, nombres):
            raise NoSePuede("No encontré un único botón o enlace de descarga con ese nombre. "
                            "Diga «descarga el enlace» y su nombre exacto, o copie su dirección.")
        return "Pulsé la descarga. Puede ver el progreso en la aplicación."

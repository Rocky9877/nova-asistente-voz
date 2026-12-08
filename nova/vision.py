"""Órdenes de VISION y permiso para enviar una imagen, un audio o un vídeo."""

import ctypes
import re
import threading
from ctypes import wintypes as wt
from pathlib import Path

import numpy as np

import nube
import pantalla
import sistema
import vision_nvidia
from comun import NoSePuede, Respuesta, para_hablar, recuperar
from nemotron import Cancelado

ORDEN = re.compile(r"^vision (pantalla|rapida|localiza|audio|video|imagen)(?: +(.+))?$")
ORDEN_NATURAL = re.compile(
    r"^(?:mira|mire|vea) (?:mi |la |su )?pantalla(?: (.+))?$|"
    r"^(?:que (?:hay|se ve) en (?:la )?pantalla|que error aparece en (?:mi |la )?pantalla|"
    r"explique este ejercicio en pantalla)$"
)
ARCHIVOS = {
    "imagen": (("Imágenes PNG o JPEG", "*.png *.jpg *.jpeg"),
               {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}),
    "audio": (("Audio WAV o MP3", "*.wav *.mp3"), {".wav": "audio/wav", ".mp3": "audio/mpeg"}),
    "video": (("Vídeo MP4", "*.mp4"), {".mp4": "video/mp4"}),
}
PREGUNTAS = {
    "pantalla": "Describa y explique lo importante de esta ventana.",
    "rapida": "Diga en una frase qué se ve en esta ventana.",
    "imagen": "Describa y explique lo importante de esta imagen.",
    "audio": "Resuma lo que se oye y explique qué ocurre.",
    "video": "Resuma lo que ocurre usando tanto la imagen como el sonido.",
}
TAREAS = {"rapida": "rapida", "localiza": "localizar", "audio": "audio", "video": "video_con_sonido"}

sistema._tipos(sistema.user32.PrintWindow, wt.BOOL, wt.HWND, wt.HDC, wt.UINT)
sistema._tipos(sistema.user32.IsHungAppWindow, wt.BOOL, wt.HWND)


def _capturar_ventana(esperada=None):
    """Pide a Windows la imagen de una sola ventana, sin copiar el escritorio."""
    user32, gdi32 = sistema.user32, sistema.gdi32
    hwnd = user32.GetForegroundWindow()
    if esperada is not None and hwnd != esperada:
        raise NoSePuede("Cambió la ventana activa. Pida el análisis de nuevo si quiere compartirla.")
    if (not hwnd or hwnd == user32.GetShellWindow() or not user32.IsWindowVisible(hwnd)
            or user32.IsIconic(hwnd) or user32.IsHungAppWindow(hwnd)
            or sistema.es_de_nova(hwnd) or sistema.clase(hwnd) in pantalla.BARRAS_DE_TAREAS):
        raise NoSePuede("Ponga delante la ventana que quiere que analice.")
    anterior = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    try:
        rect = wt.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            raise NoSePuede("No consigo encontrar la ventana activa.")
        ancho, alto = rect.right - rect.left, rect.bottom - rect.top
        if min(ancho, alto) <= 0 or ancho * alto > 20_000_000:
            raise NoSePuede("La ventana tiene un tamaño que VISION no puede capturar.")
        origen = user32.GetDC(hwnd)
        if not origen:
            raise NoSePuede("Windows no dio acceso a la imagen de la ventana.")
        memoria = mapa = viejo = None
        try:
            memoria = gdi32.CreateCompatibleDC(origen)
            mapa = gdi32.CreateCompatibleBitmap(origen, ancho, alto)
            if not memoria or not mapa:
                raise NoSePuede("Windows no pudo preparar la imagen de la ventana.")
            viejo = gdi32.SelectObject(memoria, mapa)
            if not viejo or hwnd != user32.GetForegroundWindow() or not user32.PrintWindow(hwnd, memoria, 2):
                raise NoSePuede("No pude capturar esa ventana. Puede probar con un archivo de imagen.")
            gdi32.SelectObject(memoria, viejo)
            viejo = None
            cabecera = sistema.BITMAPINFOHEADER(
                biSize=ctypes.sizeof(sistema.BITMAPINFOHEADER), biWidth=ancho, biHeight=-alto,
                biPlanes=1, biBitCount=32,
            )
            datos = ctypes.create_string_buffer(ancho * alto * 4)
            if gdi32.GetDIBits(memoria, mapa, 0, alto, datos, ctypes.byref(cabecera), 0) != alto:
                raise NoSePuede("Windows no dio la imagen completa de la ventana.")
        finally:
            if viejo:
                gdi32.SelectObject(memoria, viejo)
            if mapa:
                gdi32.DeleteObject(mapa)
            if memoria:
                gdi32.DeleteDC(memoria)
            user32.ReleaseDC(hwnd, origen)
    finally:
        if anterior:
            user32.SetThreadDpiAwarenessContext(anterior)

    rgb = np.frombuffer(datos, dtype=np.uint8).reshape(alto, ancho, 4)[:, :, 2::-1]
    if not rgb.any():
        raise NoSePuede("Windows devolvió una imagen en negro. Puede probar con un archivo de imagen.")
    if nube.ajuste_nvidia("vision_nemotron_mejorada"):
        rgb = vision_nvidia.limitar_imagen(rgb)
    imagen = sistema._png(rgb)
    if len(imagen) > vision_nvidia.MAX_BYTES:
        imagen = sistema._png(rgb[::2, ::2])
    return imagen, "image/png"


def _elegir_archivo(tipo):
    import tkinter
    from tkinter import filedialog

    filtro, formatos = ARCHIVOS[tipo]
    ventana = tkinter.Tk()
    try:
        ventana.withdraw()
        ventana.attributes("-topmost", True)
        elegido = filedialog.askopenfilename(parent=ventana, title="Elija el archivo para VISION",
                                              filetypes=[filtro])
    finally:
        ventana.destroy()
    if not elegido:
        return None
    ruta = Path(elegido)
    if not _en_disco_local(ruta):
        raise NoSePuede("Seleccione un archivo guardado en un disco local.")
    ruta = ruta.resolve(strict=True)
    if not _en_disco_local(ruta):
        raise NoSePuede("Seleccione un archivo guardado en un disco local.")
    mime = formatos.get(ruta.suffix.lower())
    if mime is None or not ruta.is_file():
        raise NoSePuede("Elija un archivo del formato indicado en la ventana.")
    return ruta, mime


def _en_disco_local(ruta):
    return bool(ruta.anchor) and ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(ruta.anchor)) == 3


class Vision:
    def responder(self, comando, original, ahora):
        coincidencia = ORDEN.fullmatch(comando)
        if coincidencia is None:
            natural = ORDEN_NATURAL.fullmatch(comando) if nube.ajuste_nvidia("vision_nemotron_mejorada") else None
            if natural is None:
                return None
            tipo, detalle = "pantalla", natural[1]
        else:
            tipo, detalle = coincidencia.groups()
        if detalle:
            detalle = recuperar(original, detalle, hasta_el_final=True).strip()
        pregunta = detalle or PREGUNTAS.get(tipo)
        if tipo == "localiza":
            if not detalle:
                return Respuesta("Diga «Nova, visión localiza» y el nombre del elemento.")
            pregunta = (f"Localice este elemento: {detalle}. Indique su posición respecto a la ventana y a otro "
                        "elemento cercano. Si no se distingue, dígalo.")
        if tipo in ARCHIVOS:
            return Respuesta(
                "Puede elegir el archivo en la ventana que voy a abrir.",
                accion=lambda: self._pedir_archivo(tipo, pregunta), fiable=False,
            )
        return self._pedir_envio(tipo, pregunta)

    def _pedir_archivo(self, tipo, pregunta):
        try:
            elegido = _elegir_archivo(tipo)
        except OSError:
            return "No pude abrir el archivo que eligió."
        if elegido is None:
            return "Selección cancelada."
        return self._pedir_envio(tipo, pregunta, elegido)

    def _pedir_envio(self, tipo, pregunta, elegido=None):
        destino = f"el archivo «{elegido[0].name}»" if elegido else "una imagen de la ventana activa"
        ventana = None if elegido else sistema.user32.GetForegroundWindow() or 0
        cancelar = threading.Event()

        def cortar():
            cancelar.set()
            return "De acuerdo, lo dejo."

        def accion():
            try:
                if cancelar.is_set():
                    return None
                if elegido:
                    ruta, mime = elegido
                    with ruta.open("rb") as flujo:
                        datos = flujo.read(vision_nvidia.MAX_BYTES + 1)
                else:
                    datos, mime = _capturar_ventana(ventana)
                if cancelar.is_set():
                    return None
                texto = vision_nvidia.analizar(pregunta, datos, mime, tarea=TAREAS.get(tipo, "razonar"),
                                               cancelar=cancelar)
            except Cancelado:
                return None
            except OSError:
                raise NoSePuede("No pude leer el archivo seleccionado.") from None
            return para_hablar(texto, maximo=900) if not cancelar.is_set() else None

        confirmar = Respuesta("Listo.", antes="Un momento, lo analizo.", accion=accion, al_cortar=cortar)
        return Respuesta(f"¿Me autoriza a enviar {destino} y la pregunta a NVIDIA para analizarlo? "
                         "Cancele si hay información privada que prefiera conservar en su ordenador.",
                         si_acepta=confirmar, fiable=False)

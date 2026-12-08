"""Manejo de Windows por dentro: teclado, ventanas, energía, pantalla, archivos e información del equipo.

Todo con funciones de Windows (ctypes) y órdenes que ya trae el sistema: no hace falta instalar nada.
"""

import collections
import ctypes
import ctypes.wintypes as wt
import difflib
import os
import shutil
import struct
import subprocess
import threading
import time
import uuid
import winreg
import zlib
from datetime import datetime
from pathlib import Path

import numpy as np

from comun import NoSePuede, normalizar

# Copias propias de las librerías de Windows, para poder darles tipos sin tocar las que usa la esfera.
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
powrprof = ctypes.WinDLL("powrprof")

SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TITULO_NOVA = "Nova"   # título de la ventana negra de Nova (lo pone main.py al arrancar)


def _tipos(funcion, devuelve, *argumentos):
    funcion.restype = devuelve
    funcion.argtypes = argumentos


# --- Teclado ------------------------------------------------------------------------

class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):   # no se usa, pero hace que INPUT tenga el tamaño correcto
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _ENTRADA(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _ENTRADA)]


_tipos(user32.SendInput, wt.UINT, wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int)

CTRL, MAYUS, ALT, WIN = 0x11, 0x10, 0x12, 0x5B
TAB, INTRO, RETROCESO = 0x09, 0x0D, 0x08
IZQUIERDA, ARRIBA, DERECHA, ABAJO = 0x25, 0x26, 0x27, 0x28
RE_PAG, AV_PAG, FIN, INICIO = 0x21, 0x22, 0x23, 0x24
F5, F11 = 0x74, 0x7A
MAS, MENOS = 0xBB, 0xBD       # las teclas + y - del teclado principal
# Teclas que Windows marca como "extendidas" (si no, a veces se confunden con las del teclado numérico)
EXTENDIDAS = {RE_PAG, AV_PAG, FIN, INICIO, IZQUIERDA, ARRIBA, DERECHA, ABAJO, 0x2D, 0x2E, WIN}

# Nombre de la tecla dicho en voz alta -> código de Windows
TECLAS = {
    "intro": INTRO, "enter": INTRO, "entrar": INTRO, "escape": 0x1B, "esc": 0x1B, "espacio": 0x20,
    "barra espaciadora": 0x20, "tabulador": TAB, "tab": TAB, "borrar": 0x08, "retroceso": 0x08,
    "suprimir": 0x2E, "arriba": ARRIBA, "abajo": ABAJO, "izquierda": IZQUIERDA, "derecha": DERECHA,
    "flecha arriba": ARRIBA, "flecha abajo": ABAJO, "flecha izquierda": IZQUIERDA, "flecha derecha": DERECHA,
    "inicio": INICIO, "fin": FIN, "avanzar pagina": AV_PAG, "av pag": AV_PAG, "retroceder pagina": RE_PAG,
    "re pag": RE_PAG, "windows": WIN, "imprimir pantalla": 0x2C, "impr pant": 0x2C,
    **{f"f{n}": 0x6F + n for n in range(1, 13)},
}


def _tecla(codigo, soltar=False):
    banderas = (2 if soltar else 0) | (1 if codigo in EXTENDIDAS else 0)   # KEYUP, EXTENDEDKEY
    return INPUT(type=1, u=_ENTRADA(ki=KEYBDINPUT(wVk=codigo, dwFlags=banderas)))


def _enviar(eventos):
    for i in range(0, len(eventos), 200):
        trozo = eventos[i:i + 200]
        user32.SendInput(len(trozo), (INPUT * len(trozo))(*trozo), ctypes.sizeof(INPUT))


def combinacion(*teclas):
    """Pulsa varias teclas a la vez, como Ctrl+C: las baja en orden y las suelta al revés."""
    _enviar([_tecla(t) for t in teclas] + [_tecla(t, soltar=True) for t in reversed(teclas)])


def escribir(texto):
    """Escribe el texto en la ventana que esté delante, letra a letra (sirve con tildes, ñ y emojis)."""
    eventos = []
    for caracter in texto.replace("\r\n", "\n"):
        if caracter == "\n":
            eventos += [_tecla(INTRO), _tecla(INTRO, soltar=True)]
            continue
        datos = caracter.encode("utf-16-le")
        for i in range(0, len(datos), 2):
            unidad = int.from_bytes(datos[i:i + 2], "little")
            for soltar in (False, True):
                banderas = 4 | (2 if soltar else 0)                     # UNICODE (+ KEYUP)
                eventos.append(INPUT(type=1, u=_ENTRADA(ki=KEYBDINPUT(wScan=unidad, dwFlags=banderas))))
    _enviar(eventos)


# --- Ventanas -----------------------------------------------------------------------

WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
_tipos(user32.EnumWindows, wt.BOOL, WNDENUMPROC, wt.LPARAM)
_tipos(user32.GetForegroundWindow, wt.HWND)
_tipos(user32.GetWindowTextLengthW, ctypes.c_int, wt.HWND)
_tipos(user32.GetWindowTextW, ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)
_tipos(user32.GetClassNameW, ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)
_tipos(user32.GetWindowThreadProcessId, wt.DWORD, wt.HWND, ctypes.POINTER(wt.DWORD))
_tipos(user32.IsWindowVisible, wt.BOOL, wt.HWND)
_tipos(user32.GetWindow, wt.HWND, wt.HWND, wt.UINT)
_tipos(user32.GetWindowLongW, wt.LONG, wt.HWND, ctypes.c_int)
_tipos(user32.GetAncestor, wt.HWND, wt.HWND, wt.UINT)
_tipos(user32.PostMessageW, wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
_tipos(user32.ShowWindowAsync, wt.BOOL, wt.HWND, ctypes.c_int)
_tipos(kernel32.GetConsoleWindow, wt.HWND)
_tipos(kernel32.SetConsoleTitleW, wt.BOOL, wt.LPCWSTR)
_tipos(kernel32.OpenProcess, wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
_tipos(kernel32.QueryFullProcessImageNameW, wt.BOOL, wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD))
_tipos(kernel32.CloseHandle, wt.BOOL, wt.HANDLE)
_tipos(dwmapi.DwmGetWindowAttribute, ctypes.c_long, wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD)

WM_CLOSE = 0x0010
SW_MAXIMIZAR, SW_MINIMIZAR = 3, 6
# Ventanas de Windows que no son programas: la barra de tareas y el escritorio
DEL_ESCRITORIO = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW"}
NAVEGADORES = {"chrome", "msedge", "firefox", "opera", "brave", "vivaldi"}
# Cómo se llama un programa -> nombre de su ejecutable (sin .exe)
PROGRAMAS = {
    "chrome": "chrome", "google chrome": "chrome", "edge": "msedge", "microsoft edge": "msedge",
    "firefox": "firefox", "opera": "opera", "brave": "brave", "bloc de notas": "notepad",
    "blog de notas": "notepad", "notepad": "notepad", "word": "winword", "excel": "excel",
    "powerpoint": "powerpnt", "outlook": "outlook", "paint": "mspaint", "explorador": "explorer",
    "explorador de archivos": "explorer", "visual studio code": "code", "vs code": "code",
    "spotify": "spotify", "discord": "discord", "steam": "steam", "telegram": "telegram",
    "obs": "obs64", "vlc": "vlc", "zoom": "zoom", "teams": "ms-teams", "obsidian": "obsidian",
    "blender": "blender", "roblox": "robloxplayerbeta", "roblox studio": "robloxstudiobeta",
    "epic games": "epicgameslauncher", "whatsapp": "whatsapp", "calculadora": "calculatorapp",
}


def titulo(hwnd):
    largo = user32.GetWindowTextLengthW(hwnd)
    texto = ctypes.create_unicode_buffer(largo + 1)
    user32.GetWindowTextW(hwnd, texto, largo + 1)
    return texto.value


def clase(hwnd):
    texto = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, texto, 256)
    return texto.value


def proceso(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def programa(hwnd):
    """Nombre del ejecutable de la ventana, en minúsculas y sin .exe ("chrome")."""
    manejador = kernel32.OpenProcess(0x1000, False, proceso(hwnd))   # PROCESS_QUERY_LIMITED_INFORMATION
    if not manejador:
        return ""
    try:
        ruta = ctypes.create_unicode_buffer(1024)
        largo = wt.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(manejador, 0, ruta, ctypes.byref(largo)):
            return Path(ruta.value).stem.lower()
        return ""
    finally:
        kernel32.CloseHandle(manejador)


def _escondida(hwnd):
    """True si Windows la tiene oculta aunque diga que es visible (apps en pausa, otros escritorios)."""
    valor = wt.DWORD()
    return (dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(valor), ctypes.sizeof(valor)) == 0
            and valor.value != 0)   # DWMWA_CLOAKED


def ventanas():
    """[(ventana, título, programa)] de las ventanas que salen en la barra de tareas."""
    encontradas = []

    def cada_una(hwnd, _):
        if (user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, 4)               # GW_OWNER
                and not user32.GetWindowLongW(hwnd, -20) & 0x80                          # WS_EX_TOOLWINDOW
                and clase(hwnd) not in DEL_ESCRITORIO and not _escondida(hwnd)):
            nombre = titulo(hwnd)
            if nombre:
                encontradas.append((hwnd, nombre, programa(hwnd)))
        return True

    user32.EnumWindows(WNDENUMPROC(cada_una), 0)
    return encontradas


def poner_titulo_de_nova():
    """Pone «Nova» de título en su ventana negra, para reconocerla y no cerrarla por error."""
    kernel32.SetConsoleTitleW(TITULO_NOVA)


_tipos(user32.SetWindowPos, wt.BOOL, wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT)
# La ventana negra clásica de Windows y la de Windows Terminal (según con cuál se haya abierto Nova)
VENTANAS_NEGRAS = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"}


def sacar_ventana_de_nova():
    """Pone delante la ventana negra de Nova, aunque estuviera escondida o minimizada, para ver que la han
    llamado. No le quita el teclado a la ventana con la que se está trabajando: lo que se dicte sigue yendo ahí."""
    consola = kernel32.GetConsoleWindow()
    ventana = consola and (user32.GetAncestor(consola, 3) or consola)   # GA_ROOTOWNER: la de Windows Terminal
    if not ventana or clase(ventana) not in VENTANAS_NEGRAS:
        return
    user32.ShowWindowAsync(ventana, 4)                       # SW_SHOWNOACTIVATE: sale, sin quitar el teclado
    quieta = 0x0001 | 0x0002 | 0x0010 | 0x0040               # sin moverla, sin cambiar su tamaño, sin activarla
    user32.SetWindowPos(ventana, wt.HWND(-1), 0, 0, 0, 0, quieta)   # delante de todas...
    user32.SetWindowPos(ventana, wt.HWND(-2), 0, 0, 0, 0, quieta)   # ...pero sin quedarse siempre encima


def es_de_nova(hwnd):
    """True si la ventana es la de Nova (su ventana negra o la esfera)."""
    if not hwnd:
        return False
    if proceso(hwnd) == os.getpid():
        return True
    consola = kernel32.GetConsoleWindow()
    if consola and hwnd in (consola, user32.GetAncestor(consola, 3)):   # GA_ROOTOWNER
        return True
    return titulo(hwnd) == TITULO_NOVA


def delante_es_nova():
    """True si la ventana que está delante es la de Nova: ahí no hay que pulsar ni escribir nada."""
    return es_de_nova(user32.GetForegroundWindow())


def ventana_delante(tambien_nova=False):
    """La ventana con la que se está trabajando, o None si delante solo está el escritorio
    (o la de Nova, salvo que se pida)."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd or clase(hwnd) in DEL_ESCRITORIO or (not tambien_nova and es_de_nova(hwnd)):
        return None
    return hwnd


def cerrar_ventana(hwnd):
    """Cierra la ventana como si se pulsara su X (si hay algo sin guardar, el programa lo pregunta)."""
    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)


def mostrar_ventana(hwnd, como):
    user32.ShowWindowAsync(hwnd, como)


def ventanas_de(que):
    """Las ventanas del programa `que` (ya normalizado), la más reciente primero, sin las de Nova.
    Devuelve [(ventana, en_pestana)]; en_pestana: es el navegador y `que` solo sale en el título
    (p. ej. "YouTube - Google Chrome")."""
    ejecutable = PROGRAMAS.get(que, que.replace(" ", ""))
    encontradas = []
    for hwnd, nombre, prog in ventanas():
        if es_de_nova(hwnd):
            continue
        en_titulo = len(que) >= 3 and f" {que} " in f" {normalizar(nombre)} "
        if prog == ejecutable or en_titulo:
            encontradas.append((hwnd, prog != ejecutable and prog in NAVEGADORES))
    return encontradas


def cerrar_programa(que):
    """Cierra las ventanas del programa `que` (ya normalizado).
    Devuelve (cuántas ha cerrado, si está abierto en una pestaña del navegador)."""
    cerradas, en_pestana = 0, False
    for hwnd, pestana in ventanas_de(que):
        if pestana:
            en_pestana = True    # cerrar la ventana del navegador cerraría todas sus pestañas
        else:
            cerrar_ventana(hwnd)
            cerradas += 1
    return cerradas, en_pestana


_tipos(user32.IsIconic, wt.BOOL, wt.HWND)
_tipos(user32.GetForegroundWindow, wt.HWND)
_tipos(user32.SetForegroundWindow, wt.BOOL, wt.HWND)
_tipos(user32.BringWindowToTop, wt.BOOL, wt.HWND)
_tipos(user32.AttachThreadInput, wt.BOOL, wt.DWORD, wt.DWORD, wt.BOOL)
_tipos(user32.SwitchToThisWindow, None, wt.HWND, wt.BOOL)
_tipos(kernel32.GetCurrentThreadId, wt.DWORD)
SW_RESTAURAR = 9


def traer_delante(hwnd):
    """Pone la ventana delante, restaurándola si estaba minimizada. True si lo ha conseguido."""
    if user32.IsIconic(hwnd):
        user32.ShowWindowAsync(hwnd, SW_RESTAURAR)
    # Windows no deja que un programa en segundo plano (Nova) pase otra ventana delante así como así:
    # se "engancha" un momento a la ventana que está delante para tener permiso.
    delante = user32.GetForegroundWindow()
    hilo = user32.GetWindowThreadProcessId(delante, None) if delante else 0
    mio = kernel32.GetCurrentThreadId()
    enganchado = bool(hilo) and hilo != mio and user32.AttachThreadInput(mio, hilo, True)
    try:
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
    finally:
        if enganchado:
            user32.AttachThreadInput(mio, hilo, False)
    if user32.GetForegroundWindow() != hwnd:
        user32.SwitchToThisWindow(hwnd, True)     # como hace Alt+Tab
    return user32.GetForegroundWindow() == hwnd


# --- Energía ------------------------------------------------------------------------

_tipos(user32.LockWorkStation, wt.BOOL)
_tipos(powrprof.SetSuspendState, ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_ubyte)


def _orden(*argumentos):
    return subprocess.run(argumentos, capture_output=True, timeout=20, creationflags=SIN_VENTANA)


def en_unos_segundos(funcion, segundos=3.0):
    """Lo hace dentro de unos segundos, para que a Nova le dé tiempo a decir que lo va a hacer."""
    threading.Timer(segundos, funcion).start()


def apagar(segundos=0):
    """Apaga el ordenador. Con 0 segundos, si hay algo sin guardar, Windows pregunta antes.
    Con más tiempo, Windows avisa y a esa hora cierra todo, aunque haya algo sin guardar."""
    _orden("shutdown", "/s", "/t", str(int(segundos)))


def reiniciar():
    _orden("shutdown", "/r", "/t", "0")


def cerrar_sesion():
    _orden("shutdown", "/l")


def cancelar_apagado():
    """True si había un apagado programado y se ha cancelado."""
    return _orden("shutdown", "/a").returncode == 0


def bloquear():
    user32.LockWorkStation()


def suspender():
    powrprof.SetSuspendState(0, 0, 0)


# --- Sonido -------------------------------------------------------------------------
# El volumen se maneja con el mezclador de Windows (Core Audio), sin pulsar teclas: así se puede
# poner un número exacto y saber a cuánto está. (Pulsar la tecla de volumen muchas veces seguidas
# no sirve: Windows se salta la mayoría de pulsaciones.)

ole32 = ctypes.WinDLL("ole32")
P = ctypes.POINTER


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD), ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def de(cls, texto):
        return cls.from_buffer_copy(uuid.UUID(texto).bytes_le)


CLSID_ENUMERADOR = GUID.de("BCDE0395-E52F-467C-8E3D-C4579291692E")   # MMDeviceEnumerator
IID_ENUMERADOR = GUID.de("A95664D2-9614-4F35-A746-DE8DB63617E6")     # IMMDeviceEnumerator
IID_VOLUMEN = GUID.de("5CDF2C82-841E-4546-9722-0CF74078229A")        # IAudioEndpointVolume
IID_MEDIDOR = GUID.de("C02216F6-8C67-4B5B-9D00-D008E73E0064")        # IAudioMeterInformation
CLSCTX_ALL = 0x17
_tipos(ole32.CoInitializeEx, ctypes.c_long, ctypes.c_void_p, wt.DWORD)
_tipos(ole32.CoUninitialize, None)
_tipos(ole32.CoCreateInstance, ctypes.HRESULT, P(GUID), ctypes.c_void_p, wt.DWORD, P(GUID), P(ctypes.c_void_p))


def _llamar(objeto, indice, tipos=(), *valores, devuelve=ctypes.HRESULT):
    """Llama al método número `indice` de un objeto COM (como hace C++ por dentro)."""
    tabla = ctypes.cast(objeto, P(P(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(devuelve, ctypes.c_void_p, *tipos)(tabla[indice])(objeto, *valores)


def _con_el_altavoz(hacer, iid):
    """Abre el control `iid` del altavoz que se está usando y devuelve hacer(control)."""
    iniciado = ole32.CoInitializeEx(None, 0) in (0, 1)   # si no, este hilo ya lo tenía preparado
    objetos = []
    try:
        enumerador = ctypes.c_void_p()
        ole32.CoCreateInstance(ctypes.byref(CLSID_ENUMERADOR), None, CLSCTX_ALL,
                               ctypes.byref(IID_ENUMERADOR), ctypes.byref(enumerador))
        objetos.append(enumerador)
        altavoz = ctypes.c_void_p()
        try:   # GetDefaultAudioEndpoint(salida, multimedia)
            _llamar(enumerador, 4, (ctypes.c_int, ctypes.c_int, P(ctypes.c_void_p)), 0, 1, ctypes.byref(altavoz))
        except OSError:
            raise NoSePuede("No encuentro ningún altavoz ni auricular conectado.") from None
        objetos.append(altavoz)
        control = ctypes.c_void_p()
        _llamar(altavoz, 3, (P(GUID), wt.DWORD, ctypes.c_void_p, P(ctypes.c_void_p)),   # Activate
                ctypes.byref(iid), CLSCTX_ALL, None, ctypes.byref(control))
        objetos.append(control)
        return hacer(control)
    finally:
        for objeto in reversed(objetos):
            if objeto:
                _llamar(objeto, 2, devuelve=ctypes.c_ulong)   # Release
        if iniciado:
            ole32.CoUninitialize()


def _leer_volumen(control):
    nivel, silencio = ctypes.c_float(), wt.BOOL()
    _llamar(control, 9, (P(ctypes.c_float),), ctypes.byref(nivel))     # GetMasterVolumeLevelScalar
    _llamar(control, 15, (P(wt.BOOL),), ctypes.byref(silencio))        # GetMute
    return round(nivel.value * 100), bool(silencio.value)


def volumen():
    """(nivel de 0 a 100, True si está silenciado)."""
    return _con_el_altavoz(_leer_volumen, IID_VOLUMEN)


def cambiar_volumen(nuevo=None, silenciar=None):
    """nuevo: el nivel (0 a 100) o una función que lo calcula a partir del actual.
    silenciar: True o False para poner o quitar el silencio. Al cambiar el volumen se quita
    el silencio, como con las teclas. Devuelve (nivel antes, nivel ahora, silenciado)."""
    def hacer(control):
        antes, silenciado = _leer_volumen(control)
        ahora, quitar = antes, silenciar
        if nuevo is not None:
            ahora = max(0, min(100, round(nuevo(antes) if callable(nuevo) else nuevo)))
            _llamar(control, 7, (ctypes.c_float, ctypes.c_void_p), ahora / 100, None)   # SetMasterVolumeLevelScalar
            if quitar is None and silenciado and ahora > 0:
                quitar = False
        if quitar is not None and quitar != silenciado:
            _llamar(control, 14, (wt.BOOL, ctypes.c_void_p), quitar, None)               # SetMute
            silenciado = quitar
        return antes, ahora, silenciado
    return _con_el_altavoz(hacer, IID_VOLUMEN)


def suena_algo(durante=0.4):
    """True si está sonando algo por el altavoz (música, un vídeo...). Escucha `durante` segundos."""
    def hacer(medidor):
        pico = ctypes.c_float()
        fin = time.monotonic() + durante
        while True:
            _llamar(medidor, 3, (P(ctypes.c_float),), ctypes.byref(pico))    # GetPeakValue
            if pico.value > 0.01:
                return True
            if time.monotonic() >= fin:
                return False
            time.sleep(0.05)
    try:
        if volumen()[1]:
            return False          # silenciado: no se oye nada
        return _con_el_altavoz(hacer, IID_MEDIDOR)
    except Exception:
        return True               # si no se sabe, como antes: mejor dar por hecho que suena


# --- Pantalla -----------------------------------------------------------------------

_brillo = {"posible": None}   # None: todavía no se sabe
LCD = r"\\.\LCD"
LEER_BRILLO = 0x230498        # IOCTL_VIDEO_QUERY_DISPLAY_BRIGHTNESS
_tipos(kernel32.CreateFileW, wt.HANDLE, wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD,
       wt.HANDLE)
_tipos(kernel32.DeviceIoControl, wt.BOOL, wt.HANDLE, wt.DWORD, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p,
       wt.DWORD, P(wt.DWORD), ctypes.c_void_p)
NO_VALE = wt.HANDLE(-1).value


def _powershell(orden, espera=30):
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", orden],
                          capture_output=True, timeout=espera, creationflags=SIN_VENTANA)


def _brillo_rapido():
    """El brillo de la pantalla del portátil, preguntándoselo directamente (tarda menos de 1 ms)."""
    pantalla = kernel32.CreateFileW(LCD, 0x80000000 | 0x40000000, 3, None, 3, 0, None)
    if pantalla in (None, 0, NO_VALE):
        return None
    try:
        datos, leidos = (ctypes.c_ubyte * 3)(), wt.DWORD()
        if not kernel32.DeviceIoControl(pantalla, LEER_BRILLO, None, 0, datos, 3, ctypes.byref(leidos), None):
            return None
        estado = bateria()
        enchufado = estado is None or estado[1]
        return datos[1] if enchufado else datos[2]   # (modo, brillo enchufado, brillo con batería)
    finally:
        kernel32.CloseHandle(pantalla)


def _brillo_lento():
    """El brillo preguntado por PowerShell (1,5 s). None si esta pantalla no lo deja cambiar."""
    try:
        r = _powershell("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness "
                        "-ErrorAction Stop | Select-Object -First 1).CurrentBrightness")
        return int(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip().isdigit() else None
    except Exception:
        return None


def brillo_actual():
    """El brillo de la pantalla (0 a 100), o None si Windows no deja cambiarlo (monitores)."""
    nivel = _brillo_rapido()
    if nivel is None and _brillo["posible"] is not False:
        nivel = _brillo_lento()
    if _brillo["posible"] is None:
        _brillo["posible"] = nivel is not None
    return nivel


def comprobar_brillo():
    """Mira (una vez) si Windows deja cambiar el brillo: suele poder en portátiles, no con monitores."""
    if _brillo["posible"] is None:
        brillo_actual()
    return _brillo["posible"]


SIN_BRILLO = ("Esta pantalla no deja cambiar el brillo desde Windows. "
              "Tendrá que hacerlo con los botones del monitor.")


def cambiar_brillo(nuevo=None, cambio=0):
    """nuevo: el nivel (0 a 100) o una función que lo calcula a partir del actual; o `cambio` puntos.
    Lo cambia en segundo plano, porque Windows tarda más de un segundo.
    Devuelve (brillo antes, brillo después); si no se sabe el de antes, (None, None)."""
    if _brillo["posible"] is False:
        raise NoSePuede(SIN_BRILLO)
    antes = brillo_actual()
    if antes is None:
        if _brillo["posible"] is False:
            raise NoSePuede(SIN_BRILLO)
        # No se ha podido leer: que lo calcule PowerShell (sin saber a cuánto queda)
        nivel = None if callable(nuevo) else nuevo
        threading.Thread(target=_powershell, args=(_orden_brillo(nivel, cambio),), daemon=True).start()
        return None, nivel
    if callable(nuevo):
        nuevo = nuevo(antes)
    ahora = max(0, min(100, round(nuevo if nuevo is not None else antes + cambio)))
    if ahora != antes:
        threading.Thread(target=_powershell, args=(_orden_brillo(ahora),), daemon=True).start()
    return antes, ahora


def _orden_brillo(nivel=None, cambio=0):
    nuevo = str(int(nivel)) if nivel is not None else f"$b.CurrentBrightness + ({int(cambio)})"
    return ("$ErrorActionPreference = 'Stop'; "
            "$b = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness | Select-Object -First 1; "
            f"$n = [Math]::Max(0, [Math]::Min(100, {nuevo})); "
            "Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | "
            "Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{Timeout=[uint32]1; Brightness=[byte]$n} "
            "| Out-Null; $n")


_tipos(user32.SendMessageTimeoutW, wt.LPARAM, wt.HWND, wt.UINT, wt.WPARAM, wt.LPCWSTR, wt.UINT, wt.UINT,
       ctypes.POINTER(ctypes.c_size_t))
TEMA = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def modo_oscuro_activado():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, TEMA) as clave:
            return winreg.QueryValueEx(clave, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def poner_modo_oscuro(activar):
    """Cambia Windows y los programas a modo oscuro (o claro), como en Configuración > Colores."""
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, TEMA, 0, winreg.KEY_SET_VALUE) as clave:
        for nombre in ("AppsUseLightTheme", "SystemUsesLightTheme"):
            winreg.SetValueEx(clave, nombre, 0, winreg.REG_DWORD, 0 if activar else 1)

    def avisar_a_las_ventanas():   # para que la barra de tareas y los programas cambien al momento
        resultado = ctypes.c_size_t()
        user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "ImmersiveColorSet", 0x2, 500, ctypes.byref(resultado))
    threading.Thread(target=avisar_a_las_ventanas, daemon=True).start()


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


_tipos(user32.SetThreadDpiAwarenessContext, ctypes.c_void_p, ctypes.c_void_p)
_tipos(user32.GetSystemMetrics, ctypes.c_int, ctypes.c_int)
_tipos(user32.GetDC, wt.HDC, wt.HWND)
_tipos(user32.ReleaseDC, ctypes.c_int, wt.HWND, wt.HDC)
_tipos(gdi32.CreateCompatibleDC, wt.HDC, wt.HDC)
_tipos(gdi32.CreateCompatibleBitmap, wt.HBITMAP, wt.HDC, ctypes.c_int, ctypes.c_int)
_tipos(gdi32.SelectObject, wt.HGDIOBJ, wt.HDC, wt.HGDIOBJ)
_tipos(gdi32.BitBlt, wt.BOOL, wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
       wt.HDC, ctypes.c_int, ctypes.c_int, wt.DWORD)
_tipos(gdi32.GetDIBits, ctypes.c_int, wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p,
       ctypes.POINTER(BITMAPINFOHEADER), wt.UINT)
_tipos(gdi32.DeleteObject, wt.BOOL, wt.HGDIOBJ)
_tipos(gdi32.DeleteDC, wt.BOOL, wt.HDC)


def _png(rgb):
    """Imagen (alto x ancho x 3, uint8) -> bytes de un archivo PNG."""
    alto, ancho, _ = rgb.shape
    filas = np.zeros((alto, ancho * 3 + 1), dtype=np.uint8)   # cada fila empieza con un 0 (sin filtro)
    filas[:, 1:] = rgb.reshape(alto, ancho * 3)

    def bloque(tipo, datos):
        return struct.pack(">I", len(datos)) + tipo + datos + struct.pack(">I", zlib.crc32(tipo + datos))
    return (b"\x89PNG\r\n\x1a\n" + bloque(b"IHDR", struct.pack(">IIBBBBB", ancho, alto, 8, 2, 0, 0, 0))
            + bloque(b"IDAT", zlib.compress(filas.tobytes(), 3)) + bloque(b"IEND", b""))


def captura_de_pantalla(carpeta=None):
    """Guarda una foto de toda la pantalla (de todas, si hay varias) en un PNG. Devuelve la ruta."""
    anterior = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))   # píxeles reales, aunque haya zoom
    try:
        x, y, ancho, alto = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))   # todo el escritorio
        pantalla = user32.GetDC(None)
        memoria = gdi32.CreateCompatibleDC(pantalla)
        mapa = gdi32.CreateCompatibleBitmap(pantalla, ancho, alto)
        viejo = gdi32.SelectObject(memoria, mapa)
        try:
            gdi32.BitBlt(memoria, 0, 0, ancho, alto, pantalla, x, y, 0x00CC0020 | 0x40000000)  # SRCCOPY|CAPTUREBLT
            cabecera = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=ancho,
                                        biHeight=-alto, biPlanes=1, biBitCount=32)   # filas de arriba abajo
            datos = ctypes.create_string_buffer(ancho * alto * 4)
            if not gdi32.GetDIBits(memoria, mapa, 0, alto, datos, ctypes.byref(cabecera), 0):
                raise OSError("Windows no ha dado la imagen de la pantalla")
        finally:
            gdi32.SelectObject(memoria, viejo)
            gdi32.DeleteObject(mapa)
            gdi32.DeleteDC(memoria)
            user32.ReleaseDC(None, pantalla)
    finally:
        if anterior:
            user32.SetThreadDpiAwarenessContext(anterior)
    rgb = np.frombuffer(datos.raw, dtype=np.uint8).reshape(alto, ancho, 4)[:, :, 2::-1]   # BGRA -> RGB
    carpeta = Path(carpeta) if carpeta else carpeta_de_capturas()
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"Captura de Nova {datetime.now():%Y-%m-%d %H.%M.%S}.png"
    ruta.write_bytes(_png(rgb))
    return ruta


# --- Carpetas y archivos ----------------------------------------------------------------

CARPETAS_DEL_USUARIO = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"


def carpeta_del_usuario(clave, por_defecto):
    """Dónde está de verdad una carpeta personal (puede estar movida, por ejemplo a OneDrive)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CARPETAS_DEL_USUARIO) as registro:
            return Path(os.path.expandvars(winreg.QueryValueEx(registro, clave)[0]))
    except OSError:
        return Path.home() / por_defecto


def carpeta_de_capturas():
    imagenes = carpeta_del_usuario("My Pictures", "Pictures")
    return carpeta_del_usuario("{B7BEDE81-DF94-4682-A7D8-57A52620B86F}", imagenes / "Screenshots")


def carpetas_personales():
    claves = [("Desktop", "Desktop"), ("Personal", "Documents"),
              ("{374DE290-123F-4565-9164-39C4925E467B}", "Downloads"), ("My Pictures", "Pictures"),
              ("My Music", "Music"), ("My Video", "Videos")]
    carpetas = [carpeta_del_usuario(clave, defecto) for clave, defecto in claves]
    if os.environ.get("OneDrive"):
        carpetas.append(Path(os.environ["OneDrive"]))
    unicas = []
    for carpeta in carpetas:
        if carpeta.is_dir() and carpeta not in unicas:
            unicas.append(carpeta)
    return unicas


# Carpetas llenas de archivos de programas, no del usuario
SALTAR = {"node_modules", "__pycache__", "site-packages", "appdata", "venv", "env", "cache", "temp"}
NO_SON_DEL_USUARIO = {".lnk", ".ini", ".tmp", ".pyc", ".dll", ".sys", ".dat", ".log"}


VACIAS = {"de", "del", "la", "el", "los", "las", "lo", "y", "un", "una", "en", "con", "para", "por", "mi", "mis"}


def _sin_vacias(texto):
    """'factura de la luz' -> 'factura luz' (las palabras que no dicen nada no cuentan)."""
    return " ".join(p for p in texto.split() if p not in VACIAS) or texto


def _parecido(buscado, palabras, nombre):
    nombre = _sin_vacias(nombre)
    if nombre == buscado or nombre.replace(" ", "") == buscado.replace(" ", ""):
        return 1.0
    if nombre.startswith(buscado + " "):
        return 0.93
    if all(p in nombre.split() for p in palabras):
        return 0.88
    return difflib.SequenceMatcher(None, buscado, nombre).ratio() * 0.9


def buscar_archivo(nombre, extensiones=None, carpetas=None, limite=4.0):
    """El archivo de las carpetas personales cuyo nombre se parece más a `nombre`, o None.
    A igualdad, el más reciente. Deja de buscar a los `limite` segundos."""
    buscado = _sin_vacias(normalizar(nombre))
    palabras = buscado.split()
    if not palabras:
        return None
    fin = time.monotonic() + limite
    mejor, mejor_nota = None, (0.0, 0.0)
    pendientes = collections.deque((Path(c), 0) for c in (carpetas or carpetas_personales()))
    while pendientes and time.monotonic() < fin and mejor_nota[0] < 1.0:   # con el nombre exacto, basta
        carpeta, nivel = pendientes.popleft()    # primero lo de arriba, luego lo de dentro
        try:
            entradas = list(os.scandir(carpeta))
        except OSError:
            continue
        for entrada in entradas:
            if entrada.name.startswith((".", "$", "~")):
                continue
            try:
                if entrada.is_dir(follow_symlinks=False):
                    if nivel < 6 and entrada.name.lower() not in SALTAR:
                        pendientes.append((Path(entrada.path), nivel + 1))
                    continue
                raiz, extension = os.path.splitext(entrada.name)
                extension = extension.lower()
                if extension in NO_SON_DEL_USUARIO or (extensiones and extension not in extensiones):
                    continue
                puntos = _parecido(buscado, palabras, normalizar(raiz))
                if puntos >= 0.75:
                    nota = (puntos, entrada.stat().st_mtime)
                    if nota > mejor_nota:
                        mejor, mejor_nota = Path(entrada.path), nota
            except OSError:
                continue
    return mejor


class SHQUERYRBINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("i64Size", ctypes.c_longlong), ("i64NumItems", ctypes.c_longlong)]


_tipos(shell32.SHQueryRecycleBinW, ctypes.c_long, wt.LPCWSTR, ctypes.POINTER(SHQUERYRBINFO))
_tipos(shell32.SHEmptyRecycleBinW, ctypes.c_long, wt.HWND, wt.LPCWSTR, wt.DWORD)


def cosas_en_la_papelera():
    """Cuántas cosas hay en la papelera (de todos los discos), o None si no se sabe."""
    info = SHQUERYRBINFO(cbSize=ctypes.sizeof(SHQUERYRBINFO))
    if shell32.SHQueryRecycleBinW(None, ctypes.byref(info)) != 0:
        return None
    return info.i64NumItems


def vaciar_papelera():
    """Borra para siempre lo que hay en la papelera (sin preguntar: Nova ya lo ha preguntado)."""
    resultado = shell32.SHEmptyRecycleBinW(None, None, 0x1 | 0x2 | 0x4)  # sin preguntar, sin barra, sin sonido
    if resultado != 0:
        raise OSError(f"Windows no ha vaciado la papelera ({resultado:#x})")


# --- Información del equipo -----------------------------------------------------------

class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", wt.DWORD), ("BatteryFullLifeTime", wt.DWORD)]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", wt.DWORD), ("dwMemoryLoad", wt.DWORD)] + [
        (nombre, ctypes.c_ulonglong) for nombre in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile",
                                                    "ullAvailPageFile", "ullTotalVirtual", "ullAvailVirtual",
                                                    "ullAvailExtendedVirtual")]


_tipos(kernel32.GetSystemPowerStatus, wt.BOOL, ctypes.POINTER(SYSTEM_POWER_STATUS))
_tipos(kernel32.GlobalMemoryStatusEx, wt.BOOL, ctypes.POINTER(MEMORYSTATUSEX))
_tipos(kernel32.GetSystemTimes, wt.BOOL, ctypes.POINTER(wt.FILETIME), ctypes.POINTER(wt.FILETIME),
       ctypes.POINTER(wt.FILETIME))
_tipos(kernel32.GetLogicalDrives, wt.DWORD)
_tipos(kernel32.GetDriveTypeW, wt.UINT, wt.LPCWSTR)


def bateria():
    """(porcentaje, enchufado, segundos que quedan o None), o None si el ordenador no tiene batería."""
    estado = SYSTEM_POWER_STATUS()
    if (not kernel32.GetSystemPowerStatus(ctypes.byref(estado)) or estado.BatteryFlag & 128
            or estado.BatteryLifePercent > 100):
        return None
    quedan = None if estado.BatteryLifeTime == 0xFFFFFFFF else estado.BatteryLifeTime
    return estado.BatteryLifePercent, estado.ACLineStatus == 1, quedan


def discos():
    """[(letra, bytes libres, bytes en total)] de los discos del ordenador (sin contar los USB)."""
    resultado = []
    letras = kernel32.GetLogicalDrives()
    for i in range(26):
        raiz = f"{chr(65 + i)}:\\"
        if letras & (1 << i) and kernel32.GetDriveTypeW(raiz) == 3:     # DRIVE_FIXED
            try:
                uso = shutil.disk_usage(raiz)
            except OSError:
                continue
            resultado.append((chr(65 + i), uso.free, uso.total))
    return resultado


def uso_del_equipo(espera=0.5):
    """(% del procesador, % de la memoria) que se está usando ahora."""
    def tiempos():
        reposo, nucleo, usuario = wt.FILETIME(), wt.FILETIME(), wt.FILETIME()
        kernel32.GetSystemTimes(ctypes.byref(reposo), ctypes.byref(nucleo), ctypes.byref(usuario))
        valor = lambda f: (f.dwHighDateTime << 32) | f.dwLowDateTime
        return valor(reposo), valor(nucleo) + valor(usuario)    # el tiempo de núcleo incluye el de reposo
    reposo1, total1 = tiempos()
    time.sleep(espera)
    reposo2, total2 = tiempos()
    procesador = 100 * (1 - (reposo2 - reposo1) / (total2 - total1)) if total2 > total1 else 0
    memoria = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
    kernel32.GlobalMemoryStatusEx(ctypes.byref(memoria))
    return round(max(0.0, min(100.0, procesador))), memoria.dwMemoryLoad

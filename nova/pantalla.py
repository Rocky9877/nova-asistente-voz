"""Ver y tocar la pantalla como lo haría una persona: leer lo que pone, encontrar botones, enlaces,
menús y casillas por su nombre, mover el ratón, hacer clic, arrastrar y usar el portapapeles.

Para ver usa dos cosas que ya trae Windows, sin internet:
- La accesibilidad (UI Automation): lo mismo que usan los lectores de pantalla para personas ciegas.
  Dice qué botones, enlaces, menús y casillas hay en cada ventana, cómo se llaman y dónde están.
- El OCR de Windows: lee cualquier texto que se vea, aunque el programa no lo cuente (juegos, imágenes).

Todo lo que mira la pantalla se hace en un hilo propio («pantalla»), preparado para hablar con Windows
(COM en modo multihilo): así no choca con la voz ni con el volumen, que usan COM en otros hilos.
"""

import asyncio
import concurrent.futures
import ctypes
import ctypes.wintypes as wt
import difflib
import re
import sys
import time
from dataclasses import dataclass

import numpy as np

import sistema
from comun import NoSePuede, normalizar
from sistema import BITMAPINFOHEADER, INPUT, MOUSEINPUT, _ENTRADA, _tipos, dwmapi, gdi32, user32

# Coordenadas en píxeles reales aunque Windows tenga zoom (125 %, 150 %...): así coinciden la
# accesibilidad, el OCR y el ratón. La esfera pide lo mismo; da igual quién lo pida primero.
_tipos(user32.SetProcessDpiAwarenessContext, wt.BOOL, ctypes.c_void_p)
user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))     # por monitor, v2

_tipos(user32.SetCursorPos, wt.BOOL, ctypes.c_int, ctypes.c_int)
_tipos(user32.GetCursorPos, wt.BOOL, ctypes.POINTER(wt.POINT))
_tipos(user32.WindowFromPoint, wt.HWND, wt.POINT)
_tipos(user32.GetWindowRect, wt.BOOL, wt.HWND, ctypes.POINTER(wt.RECT))
_tipos(user32.GetClipboardSequenceNumber, wt.DWORD)
_tipos(user32.OpenClipboard, wt.BOOL, wt.HWND)
_tipos(user32.CloseClipboard, wt.BOOL)
_tipos(user32.EmptyClipboard, wt.BOOL)
_tipos(user32.GetClipboardData, wt.HANDLE, wt.UINT)
_tipos(user32.SetClipboardData, wt.HANDLE, wt.UINT, wt.HANDLE)
_tipos(user32.IsClipboardFormatAvailable, wt.BOOL, wt.UINT)
_tipos(sistema.kernel32.GlobalLock, ctypes.c_void_p, wt.HGLOBAL)
_tipos(sistema.kernel32.GlobalUnlock, wt.BOOL, wt.HGLOBAL)
_tipos(sistema.kernel32.GlobalAlloc, wt.HGLOBAL, wt.UINT, ctypes.c_size_t)
_tipos(sistema.kernel32.GlobalFree, wt.HGLOBAL, wt.HGLOBAL)

# Tipos de cosas de la accesibilidad de Windows (ControlType) -> cómo se llaman aquí
BOTON, CASILLA, DESPLEGABLE, CAMPO, ENLACE, IMAGEN, ELEMENTO_LISTA = 50000, 50002, 50003, 50004, 50005, 50006, 50007
OPCION_MENU, OPCION, DESLIZADOR, PESTAÑA, TEXTO, ELEMENTO_ARBOL = 50011, 50013, 50015, 50019, 50020, 50024
PERSONALIZADO, FILA, DOCUMENTO, BOTON_DOBLE, ENCABEZADO = 50025, 50029, 50030, 50031, 50035
# Lo que se puede pulsar (y lleva número con «muestra los números»)
PULSABLES = {BOTON, CASILLA, DESPLEGABLE, CAMPO, ENLACE, ELEMENTO_LISTA, OPCION_MENU, OPCION, DESLIZADOR,
             PESTAÑA, ELEMENTO_ARBOL, FILA, BOTON_DOBLE, ENCABEZADO}
# Lo que además se puede buscar por su nombre (un texto, una imagen con nombre...)
CON_NOMBRE = PULSABLES | {TEXTO, IMAGEN, PERSONALIZADO}
# Donde se escribe
EDITABLES = {CAMPO, DESPLEGABLE, DOCUMENTO}
# "el botón aceptar", "la pestaña de YouTube"... -> qué tipos se prefieren
TIPOS_DICHOS = {
    "boton": {BOTON, BOTON_DOBLE}, "enlace": {ENLACE}, "link": {ENLACE}, "vinculo": {ENLACE},
    "pestaña": {PESTAÑA}, "menu": {OPCION_MENU}, "opcion": {OPCION_MENU, OPCION, ELEMENTO_LISTA},
    "casilla": {CASILLA, OPCION}, "campo": EDITABLES, "cuadro": EDITABLES, "carpeta": {ELEMENTO_LISTA, ELEMENTO_ARBOL},
    "archivo": {ELEMENTO_LISTA, FILA}, "icono": {BOTON, ELEMENTO_LISTA, IMAGEN}, "imagen": {IMAGEN},
}
# Ventanas que no interesan aunque se vean
NO_INTERESAN = {"tooltips_class32", "SysShadow", "Shell_TrayWnd_Overflow"}
# Ventanas de comandos (ahí Ctrl+C no copia: para lo que se esté haciendo)
TERMINALES = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "mintty", "VirtualConsoleClass"}
UMBRAL = 0.8           # lo que se tiene que parecer un nombre a lo dicho para darlo por bueno


@dataclass
class Cosa:
    """Algo que se ve en la pantalla: un botón, un enlace, un trozo de texto..."""
    nombre: str
    tipo: int              # ControlType de Windows (0 si viene del OCR)
    izquierda: int
    arriba: int
    derecha: int
    abajo: int
    ventana: int = 0       # la ventana donde está
    prioridad: int = 1     # 2: la ventana de delante (y sus menús); 1: el resto (barra de tareas...)
    elemento: object = None  # el elemento de la accesibilidad (solo se usa en el hilo «pantalla»)
    nota: float = 0.0      # lo que se parece a lo buscado
    secreta: bool = False  # un campo de contraseña (ahí Nova no escribe)
    valor: str = ""        # lo que pone un campo (al describir la pantalla para la IA)

    @property
    def centro(self):
        return (self.izquierda + self.derecha) // 2, (self.arriba + self.abajo) // 2

    @property
    def pulsable(self):
        return self.tipo in PULSABLES

    @property
    def editable(self):
        return self.tipo in EDITABLES

    def contiene(self, x, y):
        return self.izquierda <= x <= self.derecha and self.arriba <= y <= self.abajo


# --- El hilo «pantalla» -------------------------------------------------------------------

_hilo = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="pantalla")
_uia = {}


def _en_hilo(funcion, *argumentos, espera=20):
    """Hace funcion(*argumentos) en el hilo «pantalla» y devuelve lo que devuelva."""
    return _hilo.submit(funcion, *argumentos).result(timeout=espera)


def _accesibilidad():
    """(UIAutomation, módulo de constantes), preparados la primera vez (solo en el hilo «pantalla»)."""
    if not _uia:
        sys.coinit_flags = 0                 # COM multihilo, como recomienda Microsoft para esto
        import comtypes.client
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        try:
            uia = comtypes.client.CreateObject(U.CUIAutomation8, interface=U.IUIAutomation2)
            uia.ConnectionTimeout = 2000      # que un programa colgado no deje a Nova esperando
            uia.TransactionTimeout = 4000
        except Exception:
            uia = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
        cache = uia.CreateCacheRequest()
        for propiedad in (U.UIA_NamePropertyId, U.UIA_ControlTypePropertyId, U.UIA_BoundingRectanglePropertyId,
                          U.UIA_IsEnabledPropertyId):
            cache.AddProperty(propiedad)
        _uia.update(uia=uia, U=U, cache=cache,
                    visible=uia.CreatePropertyCondition(U.UIA_IsOffscreenPropertyId, False))
    return _uia["uia"], _uia["U"]


def preparar():
    """Prepara la accesibilidad y el OCR en segundo plano (la primera vez tardan medio segundo)."""
    def hacer():
        try:
            _accesibilidad()
            _motor_ocr()
        except Exception:
            pass
    _hilo.submit(hacer)


# --- Ratón --------------------------------------------------------------------------------

IZQ_ABAJO, IZQ_ARRIBA, DER_ABAJO, DER_ARRIBA, RUEDA = 0x2, 0x4, 0x8, 0x10, 0x800
MOVER, ABSOLUTO, TODO_EL_ESCRITORIO = 0x1, 0x8000, 0x4000


def _raton(banderas, datos=0, x=0, y=0):
    return INPUT(type=0, u=_ENTRADA(mi=MOUSEINPUT(dx=x, dy=y, mouseData=datos & 0xFFFFFFFF, dwFlags=banderas)))


def escritorio():
    """(x, y, ancho, alto) de todas las pantallas juntas."""
    return tuple(user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))


def posicion():
    punto = wt.POINT()
    user32.GetCursorPos(ctypes.byref(punto))
    return punto.x, punto.y


def mover(x, y):
    user32.SetCursorPos(int(x), int(y))


def _mover_suave(x, y):
    """Mueve el ratón como si se arrastrara de verdad (algunos programas no se enteran con SetCursorPos)."""
    ex, ey, ancho, alto = escritorio()
    nx = round((x - ex) * 65535 / max(1, ancho - 1))
    ny = round((y - ey) * 65535 / max(1, alto - 1))
    sistema._enviar([_raton(MOVER | ABSOLUTO | TODO_EL_ESCRITORIO, x=nx, y=ny)])


def clic(x=None, y=None, boton="izquierdo", veces=1):
    """Hace clic (o doble clic) donde se diga, o donde esté el ratón."""
    if x is not None:
        mover(x, y)
        time.sleep(0.06)
    abajo, arriba = (DER_ABAJO, DER_ARRIBA) if boton == "derecho" else (IZQ_ABAJO, IZQ_ARRIBA)
    for vez in range(veces):
        sistema._enviar([_raton(abajo), _raton(arriba)])
        if vez < veces - 1:
            time.sleep(0.06)


def arrastrar(x1, y1, x2, y2, pasos=25):
    """Arrastra con el botón izquierdo pulsado, poco a poco, como haría una mano."""
    mover(x1, y1)
    time.sleep(0.1)
    sistema._enviar([_raton(IZQ_ABAJO)])
    time.sleep(0.2)
    for paso in range(1, pasos + 1):
        _mover_suave(x1 + (x2 - x1) * paso / pasos, y1 + (y2 - y1) * paso / pasos)
        time.sleep(0.02)
    time.sleep(0.2)
    sistema._enviar([_raton(IZQ_ARRIBA)])


def rueda(clics):
    """Gira la rueda del ratón: positivo hacia arriba, negativo hacia abajo."""
    sistema._enviar([_raton(RUEDA, int(clics * 120))])


# --- Ventanas -----------------------------------------------------------------------------

def rectangulo(hwnd):
    """(izquierda, arriba, derecha, abajo) de lo que se ve de la ventana (sin la sombra)."""
    r = wt.RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:   # EXTENDED_FRAME_BOUNDS
        user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def ventana_en(x, y):
    """La ventana principal que hay en ese punto de la pantalla."""
    hwnd = user32.WindowFromPoint(wt.POINT(int(x), int(y)))
    return user32.GetAncestor(hwnd, 2) if hwnd else None       # GA_ROOT


_tipos(user32.GetShellWindow, wt.HWND)
BARRAS_DE_TAREAS = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "TopLevelWindowForOverflowXamlIsland",
                    "NotifyIconOverflowWindow"}


def ventana_principal():
    """La ventana con la que se está trabajando: la de delante (o el escritorio, si es lo que hay delante).
    Si delante está Nova o la barra de tareas, la primera ventana que se ve por debajo."""
    delante = user32.GetForegroundWindow()
    if (delante and user32.IsWindowVisible(delante) and not sistema._escondida(delante)
            and not sistema.es_de_nova(delante) and sistema.clase(delante) not in BARRAS_DE_TAREAS):
        return delante
    for hwnd, _, _ in sistema.ventanas():
        if not sistema.es_de_nova(hwnd) and not user32.IsIconic(hwnd):
            return hwnd
    return user32.GetShellWindow() or None


def ventanas_a_la_vista():
    """Las ventanas que se ven, de la de más arriba a la de delante (incluida): menús que se acaban de
    abrir, ventanas emergentes, la barra de tareas y la ventana de delante. Sin las de Nova.
    Devuelve [(ventana, prioridad)]: 2 la de delante y lo suyo (sus menús), 1 lo demás."""
    principal = ventana_principal()
    proceso_principal = sistema.proceso(principal) if principal else None
    encontradas = []

    def cada_una(hwnd, _):
        if (not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd) or sistema._escondida(hwnd)
                or sistema.es_de_nova(hwnd)):
            return True
        if sistema.clase(hwnd) in NO_INTERESAN:
            return True
        izquierda, arriba, derecha, abajo = rectangulo(hwnd)
        if derecha - izquierda < 4 or abajo - arriba < 4:
            return True
        clase = sistema.clase(hwnd)
        if clase in BARRAS_DE_TAREAS:
            encontradas.append((hwnd, 1))
        elif hwnd == principal or clase == "#32768" or sistema.proceso(hwnd) == proceso_principal:
            encontradas.append((hwnd, 2))
        elif clase not in ("Progman", "WorkerW") or principal is None:
            encontradas.append((hwnd, 1))
        return hwnd != principal          # al llegar a la de delante, se para (lo de debajo está tapado)

    user32.EnumWindows(sistema.WNDENUMPROC(cada_una), 0)
    return encontradas


# --- Lo que cuenta la accesibilidad ---------------------------------------------------------

def _cosas_de(hwnd, prioridad):
    uia, U = _accesibilidad()
    try:
        raiz = uia.ElementFromHandle(hwnd)
        lista = raiz.FindAllBuildCache(U.TreeScope_Descendants, _uia["visible"], _uia["cache"])
    except Exception:
        return []
    marco = rectangulo(hwnd)
    ex, ey, ancho, alto = escritorio()
    marco = (max(marco[0], ex), max(marco[1], ey), min(marco[2], ex + ancho), min(marco[3], ey + alto))
    cosas = []
    for i in range(lista.Length if lista else 0):
        try:
            elemento = lista.GetElement(i)
            tipo = elemento.CachedControlType
            if tipo not in CON_NOMBRE and tipo != DOCUMENTO:
                continue
            r = elemento.CachedBoundingRectangle
            nombre = (elemento.CachedName or "").strip()
        except Exception:
            continue
        if r.right - r.left < 3 or r.bottom - r.top < 3:
            continue
        cosa = Cosa(nombre, tipo, r.left, r.top, r.right, r.bottom, hwnd, prioridad, elemento)
        x, y = cosa.centro
        if not (marco[0] <= x <= marco[2] and marco[1] <= y <= marco[3]):
            continue                          # fuera de la ventana (desplazado fuera de la vista)
        if not nombre and tipo not in PULSABLES:
            continue
        cosas.append(cosa)
    return cosas


def _se_ve(cosa):
    """True si en el centro de la cosa se ve su ventana (no la tapa otra), o una de Nova (la esfera)."""
    encima = ventana_en(*cosa.centro)
    if not encima:
        return False
    return encima == cosa.ventana or sistema.es_de_nova(encima) or sistema.proceso(encima) == sistema.proceso(cosa.ventana)


def _cosas_a_la_vista():
    cosas = []
    for hwnd, prioridad in ventanas_a_la_vista():
        cosas += [c for c in _cosas_de(hwnd, prioridad) if _se_ve(c)]
    return cosas


# --- OCR ----------------------------------------------------------------------------------

def _motor_ocr():
    if "ocr" not in _uia:
        from winrt.windows.globalization import Language
        from winrt.windows.media.ocr import OcrEngine
        motor = None
        for idioma in ("es-ES", "es-MX", "es"):
            try:
                motor = OcrEngine.try_create_from_language(Language(idioma))
            except Exception:
                motor = None
            if motor:
                break
        _uia["ocr"] = motor or OcrEngine.try_create_from_user_profile_languages()
    if _uia["ocr"] is None:
        raise NoSePuede("Windows no tiene instalado el reconocimiento de texto en español. "
                        "Se añade en Configuración, Hora e idioma, Idioma: en el español, «Opciones».")
    return _uia["ocr"]


def foto(izquierda, arriba, derecha, abajo):
    """Los píxeles de ese trozo de pantalla (BGRA), tal como se ven."""
    ancho, alto = derecha - izquierda, abajo - arriba
    pantalla = user32.GetDC(None)
    memoria = gdi32.CreateCompatibleDC(pantalla)
    mapa = gdi32.CreateCompatibleBitmap(pantalla, ancho, alto)
    viejo = gdi32.SelectObject(memoria, mapa)
    try:
        gdi32.BitBlt(memoria, 0, 0, ancho, alto, pantalla, izquierda, arriba, 0x00CC0020 | 0x40000000)
        cabecera = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=ancho, biHeight=-alto,
                                    biPlanes=1, biBitCount=32)
        datos = ctypes.create_string_buffer(ancho * alto * 4)
        if not gdi32.GetDIBits(memoria, mapa, 0, alto, datos, ctypes.byref(cabecera), 0):
            raise OSError("Windows no ha dado la imagen de la pantalla")
        return datos.raw
    finally:
        gdi32.SelectObject(memoria, viejo)
        gdi32.DeleteObject(mapa)
        gdi32.DeleteDC(memoria)
        user32.ReleaseDC(None, pantalla)


@dataclass
class Linea:
    """Una línea leída con el OCR: su texto y cada palabra con su sitio [(texto, izq, arr, der, aba)]."""
    texto: str
    palabras: list


def _ocr(region=None):
    """Lee el texto que se ve en la región (izq, arr, der, aba) de la pantalla, o en toda."""
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import Buffer
    motor = _motor_ocr()
    ex, ey, ancho, alto = escritorio()
    izquierda, arriba, derecha, abajo = region or (ex, ey, ex + ancho, ey + alto)
    izquierda, arriba = max(izquierda, ex), max(arriba, ey)
    derecha, abajo = min(derecha, ex + ancho), min(abajo, ey + alto)
    if derecha - izquierda < 8 or abajo - arriba < 8:
        return []
    ancho, alto = derecha - izquierda, abajo - arriba
    pixeles = np.frombuffer(foto(izquierda, arriba, derecha, abajo), dtype=np.uint8).reshape(alto, ancho, 4)
    # Al doble de tamaño el OCR acierta más con la letra pequeña de los programas (y apenas tarda más)
    escala = 2 if max(ancho, alto) * 2 <= OcrEngine.max_image_dimension else 1
    if escala > 1:
        pixeles = pixeles.repeat(escala, axis=0).repeat(escala, axis=1)
    datos = pixeles.tobytes()
    almacen = Buffer(len(datos))
    almacen.length = len(datos)
    memoryview(almacen)[:] = datos
    imagen = SoftwareBitmap.create_copy_from_buffer(almacen, BitmapPixelFormat.BGRA8, ancho * escala,
                                                    alto * escala, BitmapAlphaMode.PREMULTIPLIED)

    async def reconocer():
        return await motor.recognize_async(imagen)
    resultado = asyncio.run(reconocer())
    lineas = []
    for linea in resultado.lines:
        palabras = []
        for palabra in linea.words:
            b = palabra.bounding_rect
            palabras.append((palabra.text, izquierda + int(b.x / escala), arriba + int(b.y / escala),
                             izquierda + int((b.x + b.width) / escala), arriba + int((b.y + b.height) / escala)))
        if palabras:
            lineas.append(Linea(linea.text, palabras))
    return lineas


def _cosas_del_ocr(lineas, buscado):
    """Trozos de las líneas que se parecen a lo buscado, como cosas de la pantalla."""
    largo = len(buscado.split())
    cosas = []
    for linea in lineas:
        normalizadas = [normalizar(p[0]) for p in linea.palabras]
        for inicio in range(len(linea.palabras)):
            for fin in range(inicio + 1, min(len(linea.palabras), inicio + largo + 2) + 1):
                trozo = " ".join(p for p in normalizadas[inicio:fin] if p)
                puntos = nota(buscado, trozo)
                if puntos >= UMBRAL:
                    p = linea.palabras[inicio:fin]
                    # Mejor un texto que está solo (un botón, una etiqueta) que una palabra en mitad de una frase
                    sola = 2 if fin - inicio == len(linea.palabras) else 1
                    cosas.append(Cosa(" ".join(x[0] for x in p), 0, min(x[1] for x in p), min(x[2] for x in p),
                                      max(x[3] for x in p), max(x[4] for x in p), prioridad=sola, nota=puntos))
    return cosas


# --- Encontrar cosas por su nombre -----------------------------------------------------------

VACIAS = {"de", "del", "la", "el", "los", "las", "lo", "y", "un", "una", "en", "a", "al", "mi", "mis", "tu", "su"}
# Lo que se dice -> nombres que suele tener en los programas
SINONIMOS = {
    "buscador": ["buscar", "busqueda", "search", "buscador"], "barra de busqueda": ["buscar", "busqueda", "search"],
    "cuadro de busqueda": ["buscar", "busqueda", "search"], "lupa": ["buscar", "busqueda", "search"],
    "equis": ["cerrar", "close"], "x": ["cerrar", "close"], "cruz": ["cerrar", "close"],
    "atras": ["atras", "volver", "back"], "flecha de atras": ["atras", "volver", "back"],
    "ajustes": ["ajustes", "configuracion", "settings", "opciones"],
    "tres puntos": ["mas opciones", "mas acciones", "personaliza y controla google chrome", "configuracion y mas",
                    "menu", "mas"],
    "inicio": ["inicio", "start"], "menu": ["menu", "mas opciones"],
}


def _limpio(texto):
    palabras = [p for p in normalizar(texto).split() if p not in VACIAS]
    return " ".join(palabras) or normalizar(texto)


def nota(buscado, nombre):
    """Cuánto se parece un nombre (ya normalizado) a lo buscado: 1 igual, 0 nada."""
    if not nombre or not buscado:
        return 0.0
    buscado, nombre = _limpio(buscado), _limpio(nombre)
    if nombre == buscado or nombre.replace(" ", "") == buscado.replace(" ", ""):
        return 1.0
    pb, pn = buscado.split(), nombre.split()
    sobra = max(0.0, min(0.12, 0.015 * (len(pn) - len(pb))))     # cuanto más largo el nombre, menos seguro
    if pn[:len(pb)] == pb:
        return 0.93 - sobra
    if any(pn[i:i + len(pb)] == pb for i in range(len(pn) - len(pb) + 1)):
        return 0.89 - sobra
    if len(pb) > 1 and all(p in pn for p in pb):
        return 0.84 - sobra
    parecido = difflib.SequenceMatcher(None, buscado, nombre).ratio()
    return parecido * 0.92 if parecido >= 0.84 else 0.0


def _nota_con_sinonimos(buscado, nombre):
    opciones = SINONIMOS.get(buscado, [buscado])
    return max(nota(opcion, nombre) for opcion in opciones)


def _mejores(cosas, tipos=None):
    """Ordena las candidatas y quita repetidas (el texto de dentro de un botón, el mismo sitio dos veces)."""
    def orden(c):
        preferida = 1 if tipos and c.tipo in tipos else 0
        return (round(c.nota, 2), preferida, c.prioridad, c.pulsable)
    cosas = sorted(cosas, key=orden, reverse=True)
    elegidas = []
    for cosa in cosas:
        x, y = cosa.centro
        if any(abs(x - e.centro[0]) <= 8 and abs(y - e.centro[1]) <= 8 for e in elegidas):
            continue
        if not cosa.pulsable and any(e.pulsable and e.contiene(x, y) for e in elegidas):
            continue                          # el texto que hay dentro de un botón ya elegido
        elegidas.append(cosa)
    return elegidas, orden


@dataclass
class Encontrado:
    cosa: object = None            # la que más se parece (None si no hay ninguna)
    empatadas: list = None         # si hay varias igual de parecidas: todas ellas (para preguntar cuál)


def _encontrar(que, tipos=None, solo_editables=False):
    buscado = normalizar(que)
    candidatas = []
    for cosa in _cosas_a_la_vista():
        if solo_editables and not cosa.editable:
            continue
        if cosa.tipo == DOCUMENTO and not solo_editables:
            continue                          # el documento entero (la página web) no se pulsa por su título
        cosa.nota = _nota_con_sinonimos(buscado, normalizar(cosa.nombre))
        if cosa.nota >= UMBRAL:
            candidatas.append(cosa)
    if not candidatas and not solo_editables:
        # La accesibilidad no lo cuenta: se busca con los ojos (OCR) en lo que se ve
        lineas = _ocr()
        opciones = SINONIMOS.get(buscado, [buscado])
        candidatas = [c for opcion in opciones for c in _cosas_del_ocr(lineas, opcion)
                      if not sistema.es_de_nova(ventana_en(*c.centro) or 0)]
    if not candidatas:
        return Encontrado()
    elegidas, orden = _mejores(candidatas, tipos)
    mejor = elegidas[0]
    empatadas = [c for c in elegidas if orden(c) == orden(mejor)]
    if len(empatadas) > 1:
        empatadas.sort(key=lambda c: (c.arriba // 10, c.izquierda))   # en orden de lectura
        return Encontrado(mejor, empatadas[:20])
    return Encontrado(mejor, None)


def encontrar(que, tipo_dicho=None, solo_editables=False):
    """Busca en la pantalla algo que se llame como `que` ("aceptar", "nueva carpeta").
    tipo_dicho: "boton", "enlace", "pestaña"... para preferir ese tipo. Devuelve Encontrado."""
    return _en_hilo(_encontrar, que, TIPOS_DICHOS.get(tipo_dicho), solo_editables)


def _pulsables():
    cosas = [c for c in _cosas_a_la_vista()
             if c.pulsable and c.derecha - c.izquierda >= 6 and c.abajo - c.arriba >= 6]
    elegidas = []
    for cosa in sorted(cosas, key=lambda c: (-c.prioridad, (c.derecha - c.izquierda) * (c.abajo - c.arriba))):
        x, y = cosa.centro
        if not any(abs(x - e.centro[0]) <= 10 and abs(y - e.centro[1]) <= 10 for e in elegidas):
            elegidas.append(cosa)
    if len(elegidas) < 3:
        # Programas que no cuentan nada a la accesibilidad (juegos...): cada línea de texto que se ve
        principal = ventana_principal()
        region = rectangulo(principal) if principal else None
        elegidas = [Cosa(l.texto, 0, min(p[1] for p in l.palabras), min(p[2] for p in l.palabras),
                         max(p[3] for p in l.palabras), max(p[4] for p in l.palabras)) for l in _ocr(region)]
    elegidas.sort(key=lambda c: (c.arriba // 12, c.izquierda))
    return elegidas[:300]


def pulsables():
    """Todo lo que se puede pulsar a la vista, en orden de lectura (para ponerles número)."""
    return _en_hilo(_pulsables)


# --- Para la IA: lo que se ve, contado con palabras ------------------------------------------------

NOMBRES_DE_TIPOS = {
    BOTON: "botón", BOTON_DOBLE: "botón", CASILLA: "casilla", DESPLEGABLE: "desplegable", CAMPO: "campo",
    ENLACE: "enlace", ELEMENTO_LISTA: "elemento", OPCION_MENU: "menú", OPCION: "opción", DESLIZADOR: "deslizador",
    PESTAÑA: "pestaña", ELEMENTO_ARBOL: "elemento", FILA: "fila", ENCABEZADO: "encabezado", 0: "texto",
}
# Los botones de la barra de título que no hacen falta para nada (cerrar sí se deja)
DE_LA_BARRA_DE_TITULO = {"minimizar", "maximizar", "restaurar", "sistema", "minimize", "maximize", "restore", "system"}
VALOR, MARCADA, SECRETA, ELEGIDA = 30045, 30086, 30019, 30079   # propiedades de la accesibilidad


@dataclass
class Vistazo:
    """La pantalla contada para la IA: el título de la ventana, lo que se puede pulsar (numerado desde 1)
    y el texto que se lee."""
    titulo: str
    cosas: list            # [Cosa]
    descripciones: list    # cómo se cuenta cada cosa ("campo «Nombre» (vacío)")
    texto: list            # líneas de texto que se leen (sin las que ya son nombres de cosas)
    sobran: int = 0        # cosas que no caben en la lista


def _propiedad(elemento, propiedad):
    try:
        valor = elemento.GetCurrentPropertyValue(propiedad)
    except Exception:
        return None
    return valor if isinstance(valor, (str, bool, int)) else None


def _caja(linea):
    p = linea.palabras
    return (linea.texto, min(x[1] for x in p), min(x[2] for x in p), max(x[3] for x in p), max(x[4] for x in p))


def _etiqueta(cosa, textos):
    """El texto que hay justo a la izquierda o justo encima de algo sin nombre (la etiqueta de un campo)."""
    medio = (cosa.arriba + cosa.abajo) / 2
    mejor, distancia = None, 10 ** 9
    for texto, izquierda, arriba, derecha, abajo in textos:
        if arriba - 4 <= medio <= abajo + 4 and derecha <= cosa.izquierda + 6 and cosa.izquierda - derecha < 250:
            d = cosa.izquierda - derecha                       # a la izquierda, en la misma línea
        elif cosa.arriba - 45 <= abajo <= cosa.arriba + 4 and izquierda < cosa.derecha and derecha > cosa.izquierda - 20:
            d = cosa.arriba - abajo + 30                       # justo encima
        else:
            continue
        if d < distancia and texto.strip():
            mejor, distancia = texto.strip(), d
    return mejor


def _describir(cosa, textos):
    nombre = " ".join(cosa.nombre.split())
    if len(nombre) > 45:
        nombre = nombre[:44] + "…"
    partes = [NOMBRES_DE_TIPOS.get(cosa.tipo, "cosa")]
    if nombre:
        partes.append(f"«{nombre}»")
    else:
        etiqueta = _etiqueta(cosa, textos)
        partes.append(f"sin nombre, junto a «{etiqueta[:40]}»" if etiqueta else "sin nombre")
    e = cosa.elemento
    if e is not None:
        if cosa.tipo in (CAMPO, DESPLEGABLE):
            if cosa.tipo == CAMPO and _propiedad(e, SECRETA) is True:
                cosa.secreta = True
                partes.append("(contraseña)")
            else:
                valor = _propiedad(e, VALOR)
                if isinstance(valor, str):
                    cosa.valor = valor
                    valor = " ".join(valor.split())
                    partes.append(f"(pone «{valor[:50]}{'…' if len(valor) > 50 else ''}»)" if valor else "(vacío)")
        elif cosa.tipo == CASILLA:
            estado = _propiedad(e, MARCADA)
            if isinstance(estado, int) and not isinstance(estado, bool):
                partes.append("(marcada)" if estado == 1 else "(sin marcar)")
        elif cosa.tipo in (OPCION, PESTAÑA, ELEMENTO_LISTA) and _propiedad(e, ELEGIDA) is True:
            partes.append("(elegida)")
        try:
            if not e.CachedIsEnabled:
                partes.append("(desactivado)")
        except Exception:
            pass
    return " ".join(partes)


def _vistazo(maximo=50):
    principal = ventana_principal()
    titulo = sistema.titulo(principal) if principal else ""
    todas = _cosas_a_la_vista()
    lineas = _ocr(_zona_principal(principal) if principal else None)
    textos = [(c.nombre, c.izquierda, c.arriba, c.derecha, c.abajo) for c in todas if c.tipo == TEXTO and c.nombre]
    textos += [_caja(l) for l in lineas]
    hay_principal = any(c.prioridad == 2 for c in todas)
    cosas = [c for c in todas if c.pulsable and (c.prioridad == 2 or not hay_principal)
             and c.derecha - c.izquierda >= 6 and c.abajo - c.arriba >= 6
             and not (c.tipo in (BOTON, OPCION_MENU) and normalizar(c.nombre) in DE_LA_BARRA_DE_TITULO)]
    elegidas = []
    for cosa in sorted(cosas, key=lambda c: (c.derecha - c.izquierda) * (c.abajo - c.arriba)):
        x, y = cosa.centro
        if not any(abs(x - e.centro[0]) <= 10 and abs(y - e.centro[1]) <= 10 for e in elegidas):
            elegidas.append(cosa)
    if len(elegidas) < 3:
        # Programas que no cuentan nada a la accesibilidad (juegos...): cada línea de texto que se ve
        elegidas = [Cosa(texto, 0, izquierda, arriba, derecha, abajo)
                    for texto, izquierda, arriba, derecha, abajo in map(_caja, lineas)]
    elegidas.sort(key=lambda c: (c.arriba // 12, c.izquierda))
    sobran = max(0, len(elegidas) - maximo)
    elegidas = elegidas[:maximo]
    descripciones = [_describir(c, textos) for c in elegidas]
    nombres = {_limpio(c.nombre) for c in elegidas if c.nombre}
    texto = [l.texto for l in lineas if _limpio(l.texto) not in nombres]
    return Vistazo(titulo, elegidas, descripciones, texto, sobran)


def vistazo(maximo=50):
    """La pantalla contada para la IA (ver Vistazo)."""
    return _en_hilo(_vistazo, maximo, espera=30)


def pulsar_descarga_visible(hwnd, nombres):
    """Pulsa un botón o enlace único por su etiqueta exacta en la ventana activa."""
    nombres = {normalizar(nombre) for nombre in nombres}

    def trabajar():
        if ventana_principal() != hwnd:
            return False
        opciones = [c for c in _cosas_de(hwnd, 2)
                    if c.tipo in (BOTON, ENLACE) and normalizar(c.nombre) in nombres and _se_ve(c)]
        if len(opciones) != 1 or ventana_principal() != hwnd:
            return False
        cosa = opciones[0]
        x, y = _punto(cosa)
        if ventana_en(x, y) != hwnd:
            return False
        clic(x, y)
        return True

    return _en_hilo(trabajar)


def campos_de_formulario(hwnd, valores=None):
    """Consulta o rellena campos vacíos de texto accesibles de la ventana activa."""
    def trabajar():
        if ventana_principal() != hwnd:
            return None
        _, U = _accesibilidad()
        campos = {}
        for cosa in _cosas_de(hwnd, 2):
            nombre = normalizar(cosa.nombre)
            if (cosa.tipo != CAMPO or not nombre or not _se_ve(cosa)
                    or re.search(r"\b(contrasena|contraseña|password|pin|cvv|cvc|captcha)\b", nombre)):
                continue
            elemento = cosa.elemento
            if _propiedad(elemento, SECRETA) is not False:
                continue
            try:
                patron = elemento.GetCurrentPattern(U.UIA_ValuePatternId).QueryInterface(U.IUIAutomationValuePattern)
                if not elemento.CachedIsEnabled or patron.CurrentIsReadOnly:
                    continue
                campos.setdefault(nombre, []).append((cosa.nombre, patron))
            except Exception:
                continue
        disponibles = {}
        for nombre, candidatas in campos.items():
            if len(candidatas) != 1:
                continue
            etiqueta, patron = candidatas[0]
            try:
                if not patron.CurrentValue:
                    disponibles[nombre] = (etiqueta, patron)
            except Exception:
                continue
        if valores is None:
            return {nombre: etiqueta for nombre, (etiqueta, _) in disponibles.items()}
        if not valores.keys() <= disponibles.keys():
            return None
        puestos = []
        for nombre, valor in valores.items():
            if ventana_principal() != hwnd:
                break
            _, patron = disponibles[nombre]
            try:
                if patron.CurrentValue or patron.CurrentIsReadOnly:
                    continue
                patron.SetValue(valor)
                if patron.CurrentValue == valor:
                    puestos.append(nombre)
            except Exception:
                continue
        return puestos

    return _en_hilo(trabajar)


# --- Tocar --------------------------------------------------------------------------------

def _punto(cosa):
    """Dónde pulsar: el punto que el programa dice que se puede pulsar o, si no, el centro."""
    if cosa.elemento is not None:
        try:
            punto, valido = cosa.elemento.GetClickablePoint()
            if valido and cosa.contiene(punto.x, punto.y):
                return punto.x, punto.y
        except Exception:
            pass
    return cosa.centro


def _tocar(cosa, como):
    x, y = _punto(cosa)
    if como == "encima":
        mover(x, y)
    elif como == "doble":
        clic(x, y, veces=2)
    elif como == "derecho":
        clic(x, y, "derecho")
    else:
        clic(x, y)


def tocar(cosa, como="clic"):
    """Pulsa una cosa de la pantalla. como: "clic", "doble", "derecho" o "encima" (solo poner el ratón)."""
    _en_hilo(_tocar, cosa, como)


def arrastrar_cosa(origen, destino):
    _en_hilo(lambda: arrastrar(*_punto(origen), *_punto(destino)))


# --- Leer -----------------------------------------------------------------------------------

def _zona_principal(hwnd):
    """Dónde está lo importante de la ventana: la página de un navegador, el texto de un documento...
    Si no hay nada así, toda la ventana."""
    marco = rectangulo(hwnd)
    try:
        uia, U = _accesibilidad()
        condicion = uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId, DOCUMENTO)
        documento = uia.ElementFromHandle(hwnd).FindFirst(U.TreeScope_Descendants, condicion)
        if documento:
            r = documento.CurrentBoundingRectangle
            zona = (max(r.left, marco[0]), max(r.top, marco[1]), min(r.right, marco[2]), min(r.bottom, marco[3]))
            ancho, alto = zona[2] - zona[0], zona[3] - zona[1]
            if ancho > 0 and alto > 0 and ancho * alto >= 0.3 * (marco[2] - marco[0]) * (marco[3] - marco[1]):
                return zona
    except Exception:
        pass
    return marco


def juntar_lineas(lineas):
    """Las líneas del OCR como texto para leer en voz alta: si una línea sigue la frase de la anterior
    (empieza en minúscula), van juntas; si no, se separan con un punto."""
    texto = ""
    for linea in lineas:
        linea = linea.strip()
        if not linea:
            continue
        if not texto:
            texto = linea
        elif linea[0].islower() or texto[-1] in ",;:-":
            texto += " " + linea
        elif texto[-1] in ".?!…»)\"":
            texto += " " + linea
        else:
            texto += ". " + linea
    return texto


def _texto_visible():
    principal = ventana_principal()
    region = _zona_principal(principal) if principal else None
    return [l.texto for l in _ocr(region)]


def texto_visible():
    """Las líneas de texto que se ven en la ventana con la que se trabaja (o en toda la pantalla)."""
    return _en_hilo(_texto_visible)


def texto_en_ventana(hwnd):
    """Lee el texto visible dentro del marco de una ventana concreta."""
    def leer():
        if ventana_principal() != hwnd:
            return []
        return [linea.texto for linea in _ocr(rectangulo(hwnd))]

    # El observador tiene como máximo una lectura pendiente, incluso con una ventana colgada.
    return _hilo.submit(leer).result()


def texto_de_la_pantalla():
    """Todas las líneas de texto que se ven en la pantalla entera."""
    return _en_hilo(lambda: [l.texto for l in _ocr()])


# --- Leer el contenido, sin los botones ni los menús -------------------------------------------------

# Lo que es del programa (botones, menús, pestañas...) y no de lo que se está leyendo: al leer en voz alta, el
# texto que hay dentro se salta. Si no, Nova leía «Nuevo. Buscar. Proyectos. Compartir...» antes que nada.
INTERFAZ = {BOTON, BOTON_DOBLE, OPCION_MENU, PESTAÑA, OPCION, CASILLA, DESPLEGABLE, DESLIZADOR, ELEMENTO_ARBOL,
            ENCABEZADO}
PALABRAS_DE_MENU = 6     # un enlace corto es para moverse («Inicio», una conversación de la barra); uno largo, un titular
BOTONES_DE_UN_AVISO = 5  # en una ventana pequeña (un aviso) con pocos botones, se dicen al final


@dataclass
class Lectura:
    """Lo que se lee en la ventana con la que se trabaja: el título, las líneas del contenido (sin botones ni
    menús) y los nombres de los botones, enlaces cortos y menús (lo que es del programa)."""
    titulo: str
    lineas: list
    botones: list
    aviso: bool = False      # una ventana pequeña: un aviso o un mensaje


def es_basura(texto):
    """Lo que el OCR saca de iconos y adornos: sin letras ni cifras («•», «—»), letras sueltas («Q», «x», «.i. I»)
    o números sueltos de una o dos cifras («-5», el contador de un icono)."""
    palabras = re.findall(r"[^\W\d_]+", texto)
    if palabras and max(len(p) for p in palabras) >= 2:
        return False
    return not re.search(r"\d", texto) or len("".join(texto.split())) <= 2


def _de_la_interfaz(cosa, zona):
    if cosa.tipo == ENLACE:
        if len(cosa.nombre.split()) > PALABRAS_DE_MENU:
            return False
    elif cosa.tipo not in INTERFAZ:
        return False
    area = max(1, (zona[2] - zona[0]) * (zona[3] - zona[1]))
    return (cosa.derecha - cosa.izquierda) * (cosa.abajo - cosa.arriba) < 0.15 * area   # una tarjeta enorme es contenido


def _corregida(texto, x, y, textos):
    """La línea del OCR, cambiada por el texto exacto que da la accesibilidad en ese sitio si dicen lo mismo
    (el OCR confunde letras: «Cbmpaftir» por «Compartir»)."""
    leida = normalizar(texto)
    for cosa in textos:
        if cosa.contiene(x, y) and difflib.SequenceMatcher(None, leida, normalizar(cosa.nombre)).ratio() >= 0.75:
            return " ".join(cosa.nombre.split())
    return texto


def _lectura():
    principal = ventana_principal()
    ex, ey, ancho, alto = escritorio()
    zona = _zona_principal(principal) if principal else (ex, ey, ex + ancho, ey + alto)
    lineas = _ocr(zona)
    cosas = [c for c in _cosas_de(principal, 2) if _se_ve(c)] if principal else []
    interfaz = [c for c in cosas if _de_la_interfaz(c, zona)]
    textos = [c for c in cosas if c.tipo == TEXTO and c.nombre]
    contenido, todas = [], []
    for linea in lineas:
        _, izquierda, arriba, derecha, abajo = _caja(linea)
        x, y = (izquierda + derecha) // 2, (arriba + abajo) // 2
        texto = _corregida(linea.texto, x, y, textos)
        if es_basura(texto):
            continue
        todas.append(texto)
        if not any(c.contiene(x, y) for c in interfaz):
            contenido.append(texto)
    botones = []
    for cosa in sorted(interfaz, key=lambda c: (c.arriba // 12, c.izquierda)):
        nombre = " ".join(cosa.nombre.split())
        if (nombre and len(nombre) <= 40 and normalizar(nombre) not in DE_LA_BARRA_DE_TITULO
                and nombre.lower() not in (b.lower() for b in botones)):
            botones.append(nombre)
    marco = rectangulo(principal) if principal else zona
    aviso = (marco[2] - marco[0]) * (marco[3] - marco[1]) < 0.4 * ancho * alto
    return Lectura(sistema.titulo(principal) if principal else "", contenido or todas, botones, aviso)


def lectura():
    """Lo que se lee en la ventana con la que se trabaja, sin botones ni menús (ver Lectura)."""
    return _en_hilo(_lectura, espera=30)


def _seleccion_por_accesibilidad():
    uia, U = _accesibilidad()
    elemento = uia.GetFocusedElement()
    caminante = uia.ControlViewWalker
    for _ in range(10):
        if not elemento:
            break
        try:
            patron = elemento.GetCurrentPattern(U.UIA_TextPatternId)
            if patron:
                rangos = patron.QueryInterface(U.IUIAutomationTextPattern).GetSelection()
                partes = [rangos.GetElement(i).GetText(-1) for i in range(rangos.Length if rangos else 0)]
                texto = "\n".join(p for p in partes if p).strip()
                if texto:
                    return texto
        except Exception:
            pass
        try:
            elemento = caminante.GetParentElement(elemento)
        except Exception:
            break
    return ""


def texto_seleccionado():
    """El texto que hay seleccionado en la ventana de delante, o "" si no hay nada."""
    try:
        texto = _en_hilo(_seleccion_por_accesibilidad)
    except Exception:
        texto = ""
    if texto:
        return texto
    # Si el programa no lo cuenta, se copia (Ctrl+C) y se deja el portapapeles como estaba.
    # En las ventanas de comandos no: ahí Ctrl+C para lo que se esté haciendo.
    principal = sistema.ventana_delante()
    if not principal or sistema.clase(principal) in TERMINALES:
        return ""
    antes = leer_portapapeles()
    numero = user32.GetClipboardSequenceNumber()
    sistema.combinacion(sistema.CTRL, ord("C"))
    limite = time.monotonic() + 0.8
    while user32.GetClipboardSequenceNumber() == numero and time.monotonic() < limite:
        time.sleep(0.03)
    if user32.GetClipboardSequenceNumber() == numero:
        return ""
    time.sleep(0.05)
    texto = leer_portapapeles() or ""
    if antes is not None:
        poner_en_portapapeles(antes)
    return texto.strip()


# --- Portapapeles -----------------------------------------------------------------------------

TEXTO_UNICODE = 13      # CF_UNICODETEXT


def _abrir_portapapeles():
    for _ in range(20):                       # otro programa puede tenerlo abierto un momento
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def leer_portapapeles():
    """El texto del portapapeles, o None si no hay texto."""
    if not user32.IsClipboardFormatAvailable(TEXTO_UNICODE) or not _abrir_portapapeles():
        return None
    try:
        datos = user32.GetClipboardData(TEXTO_UNICODE)
        if not datos:
            return None
        puntero = sistema.kernel32.GlobalLock(datos)
        if not puntero:
            return None
        try:
            return ctypes.wstring_at(puntero)
        finally:
            sistema.kernel32.GlobalUnlock(datos)
    finally:
        user32.CloseClipboard()


def poner_en_portapapeles(texto):
    datos = (texto + "\0").encode("utf-16-le")
    memoria = sistema.kernel32.GlobalAlloc(0x0002, len(datos))      # GMEM_MOVEABLE
    if not memoria:
        raise OSError("No hay memoria para el portapapeles")
    puntero = sistema.kernel32.GlobalLock(memoria)
    ctypes.memmove(puntero, datos, len(datos))
    sistema.kernel32.GlobalUnlock(memoria)
    if not _abrir_portapapeles():
        sistema.kernel32.GlobalFree(memoria)
        raise NoSePuede("El portapapeles está ocupado. Pruebe otra vez en un momento.")
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(TEXTO_UNICODE, memoria):
            sistema.kernel32.GlobalFree(memoria)
    finally:
        user32.CloseClipboard()


# --- Para saber dónde se está ---------------------------------------------------------------------

def titulo_principal():
    """(título, programa) de la ventana con la que se trabaja, o None."""
    hwnd = ventana_principal()
    if not hwnd:
        return None
    return sistema.titulo(hwnd), sistema.programa(hwnd)


def ventanas_abiertas():
    """[(título, programa)] de las ventanas abiertas (sin las de Nova), la más reciente primero."""
    return [(titulo, programa) for hwnd, titulo, programa in sistema.ventanas()
            if not sistema.es_de_nova(hwnd) and titulo.strip() and re.search(r"\w", titulo)]

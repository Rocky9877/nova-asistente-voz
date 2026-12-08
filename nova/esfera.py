"""La esfera de Nova y sus ventanas transparentes de Windows.

Aparece al llamarla, reacciona a la voz, y se puede pulsar o arrastrar sin cambiar el foco.
La luz de los laterales deja pasar los clics al escritorio.
"""

import ctypes
import ctypes.wintypes as wt
import math
import threading
import time

import numpy as np

from esfera_dibujo import ALTO_ESFERA, ANCHO_ESFERA, ANCHO_LATERAL, ESTADOS, RITMOS, Dibujo, DibujoLateral

FOTOGRAMAS = 24
ESPERA_PARA_IRSE = 1.5
DESAPARECER = 0.6
DESTELLO_DE_ENTRADA = 0.52

# --- Ventanas de Windows ----------------------------------------------------

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

WS_POPUP = 0x80000000
WS_EX_LAYERED, WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80000, 0x8, 0x80, 0x08000000
WS_EX_TRANSPARENT = 0x20
WM_DESTROY, WM_CLOSE, WM_TIMER = 0x0002, 0x0010, 0x0113
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSEACTIVATE = 0x0200, 0x0201, 0x0202, 0x0021
MA_NOACTIVATE, SW_HIDE, SW_SHOWNOACTIVATE, ULW_ALPHA, AC_SRC_ALPHA = 3, 0, 4, 2, 1
SPI_GETWORKAREA, IDC_HAND, SM_CXSCREEN, SM_CYSCREEN = 0x0030, 32649, 0, 1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x2, 0x4, 0x10, 0x40
HWND_TOPMOST = -1


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE),
                ("hIcon", wt.HICON), ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.CreateWindowExW.restype = wt.HWND
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.LoadCursorW.restype = wt.HANDLE
user32.LoadCursorW.argtypes = [wt.HINSTANCE, wt.LPVOID]
user32.UpdateLayeredWindow.argtypes = [wt.HWND, wt.HDC, ctypes.POINTER(wt.POINT), ctypes.POINTER(wt.SIZE), wt.HDC,
                                       ctypes.POINTER(wt.POINT), wt.COLORREF, ctypes.POINTER(BLENDFUNCTION), wt.DWORD]
user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, wt.LPVOID]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.GetDC.restype = wt.HDC
user32.GetDC.argtypes = [wt.HWND]
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.SetCapture.argtypes = [wt.HWND]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.DestroyWindow.argtypes = [wt.HWND]
user32.SystemParametersInfoW.argtypes = [wt.UINT, wt.UINT, wt.LPVOID, wt.UINT]
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.POINTER(BITMAPINFOHEADER), wt.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wt.HDC]
kernel32.GetModuleHandleW.restype = wt.HMODULE
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]


def _escala_pantalla():
    """Activa la nitidez en pantallas con zoom y devuelve la escala (1.0 = 100 %)."""
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))   # por monitor, v2
    except Exception:
        pass
    try:
        return user32.GetDpiForSystem() / 96.0
    except Exception:
        return 1.0


class Lienzo:
    """Una imagen en memoria que Windows puede pintar en una ventana con transparencia."""

    def __init__(self, ancho, alto):
        self.ancho, self.alto = ancho, alto
        self.dc = gdi32.CreateCompatibleDC(None)
        cabecera = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=ancho,
                                    biHeight=-alto, biPlanes=1, biBitCount=32, biCompression=0)
        bits = ctypes.c_void_p()
        self.mapa = gdi32.CreateDIBSection(self.dc, ctypes.byref(cabecera), 0, ctypes.byref(bits), None, 0)
        if not self.mapa:
            gdi32.DeleteDC(self.dc)
            raise OSError("no se pudo crear la imagen en memoria")
        self.anterior = gdi32.SelectObject(self.dc, self.mapa)
        # Los píxeles se escriben directamente aquí desde numpy (azul, verde, rojo, transparencia).
        self.pixeles = np.ctypeslib.as_array(ctypes.cast(bits, ctypes.POINTER(ctypes.c_uint8)),
                                             shape=(alto, ancho, 4))

    def mostrar_en(self, hwnd, x, y, opacidad=255):
        posicion, tamano, origen = wt.POINT(x, y), wt.SIZE(self.ancho, self.alto), wt.POINT(0, 0)
        mezcla = BLENDFUNCTION(0, 0, opacidad, AC_SRC_ALPHA)
        user32.UpdateLayeredWindow(hwnd, None, ctypes.byref(posicion), ctypes.byref(tamano), self.dc,
                                   ctypes.byref(origen), 0, ctypes.byref(mezcla), ULW_ALPHA)

    def liberar(self):
        gdi32.SelectObject(self.dc, self.anterior)
        gdi32.DeleteObject(self.mapa)
        gdi32.DeleteDC(self.dc)


# --- Paneles laterales de luz -------------------------------------------------

class Aura:
    """Dos ventanas transparentes a los clics, con el mismo dibujo en espejo."""

    def __init__(self, instancia, escala):
        self.nivel = 0.0
        self.visible = False
        self._tiras = []
        ancho = user32.GetSystemMetrics(SM_CXSCREEN)
        alto = user32.GetSystemMetrics(SM_CYSCREEN)
        grosor = max(1, min(round(ANCHO_LATERAL * escala), ancho // 5))
        self._dibujo = DibujoLateral(grosor, alto)
        self._procedimiento = WNDPROC(user32.DefWindowProcW)
        clase = WNDCLASSEXW(cbSize=ctypes.sizeof(WNDCLASSEXW), lpfnWndProc=self._procedimiento,
                            hInstance=instancia, lpszClassName="NovaAura")
        user32.RegisterClassExW(ctypes.byref(clase))

        try:
            for x in (0, ancho - grosor):
                hwnd = user32.CreateWindowExW(
                    WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                    "NovaAura", "Nova aura", WS_POPUP, x, 0, grosor, alto, None, None, instancia, None)
                if not hwnd:
                    raise OSError("no se pudo crear el panel lateral")
                try:
                    lienzo = Lienzo(grosor, alto)
                except Exception:
                    user32.DestroyWindow(hwnd)
                    raise
                self._tiras.append((hwnd, lienzo, x))
        except Exception:
            self.cerrar()
            raise

    def actualizar(self, color, acento, objetivo, sonido, fase, entrada, debajo_de):
        self.nivel += (objetivo - self.nivel) * (0.32 if objetivo > self.nivel else 0.16)
        if objetivo == 0.0 and self.nivel < 0.02:
            self.nivel = 0.0
            if self.visible:
                for hwnd, _, _ in self._tiras:
                    user32.ShowWindow(hwnd, SW_HIDE)
                self.visible = False
            return
        imagen = self._dibujo.fotograma(color, acento, sonido, fase, entrada)
        for (hwnd, lienzo, x), panel in zip(self._tiras, (imagen, imagen[:, ::-1])):
            lienzo.pixeles[...] = panel
            lienzo.mostrar_en(hwnd, x, 0, int(255 * self.nivel))
            if not self.visible:
                user32.SetWindowPos(hwnd, debajo_de, 0, 0, 0, 0,
                                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
        self.visible = True

    def cerrar(self):
        for hwnd, lienzo, _ in self._tiras:
            user32.DestroyWindow(hwnd)
            lienzo.liberar()
        self._tiras.clear()
        self.visible = False

# --- La esfera ----------------------------------------------------------------

class Esfera:
    def __init__(self, nivel_microfono=lambda: 0.0, nivel_voz=lambda: 0.0, al_pulsar=None, aura=True,
                 ocultar_en_reposo=False):
        self.estado = "reposo"
        self._nivel_microfono = nivel_microfono
        self._nivel_voz = nivel_voz
        self._al_pulsar = al_pulsar
        self._con_aura = aura
        self.ocultar_en_reposo = ocultar_en_reposo   # solo en pantalla al llamarla (ver arriba)
        self._opacidad = 0.0      # 0 = no se ve, 1 = se ve entera
        self._en_pantalla = False
        self._reposo_desde = None
        self._hwnd = None
        self._lista = threading.Event()
        self._hilo = threading.Thread(target=self._ejecutar, name="esfera", daemon=True)

    def iniciar(self, esperar=True):
        """Enseña la esfera. Se puede llamar más de una vez: solo la primera hace algo."""
        if self._hilo.is_alive() or self._lista.is_set():
            return
        self._hilo.start()
        if esperar:
            self._lista.wait(5)

    def cerrar(self):
        if self._hwnd:
            user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)

    # --- Hilo de las ventanas -------------------------------------------------

    def _ejecutar(self):
        escala = _escala_pantalla()
        area = wt.RECT()
        user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(area), 0)
        margen = round(10 * escala)
        escala = min(escala, (area.right - area.left) / ANCHO_ESFERA,
                     (area.bottom - area.top - margen) / ALTO_ESFERA)
        self._ancho, self._alto = round(ANCHO_ESFERA * escala), round(ALTO_ESFERA * escala)
        self._dibujo = Dibujo(self._ancho, self._alto)
        self._paleta = np.array(ESTADOS["reposo"][:2], dtype=np.float32)
        self._aparicion = 0.0
        self._energia = 0.0
        self._fase = 0.0
        self._inicio = time.monotonic()
        self._ultimo = -1.0
        self._arrastre = None

        instancia = kernel32.GetModuleHandleW(None)
        self._procedimiento = WNDPROC(self._mensaje)   # se guarda para que no lo borre Python
        clase = WNDCLASSEXW(cbSize=ctypes.sizeof(WNDCLASSEXW), lpfnWndProc=self._procedimiento,
                            hInstance=instancia, hCursor=user32.LoadCursorW(None, ctypes.c_void_p(IDC_HAND)),
                            lpszClassName="NovaEsfera")
        user32.RegisterClassExW(ctypes.byref(clase))

        self._x = (area.left + area.right - self._ancho) // 2
        self._y = area.bottom - self._alto - margen
        self._hwnd = user32.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, "NovaEsfera", "Nova",
            WS_POPUP, self._x, self._y, self._ancho, self._alto, None, None, instancia, None)
        self._lienzo = Lienzo(self._ancho, self._alto)

        self._aura = None
        if self._con_aura:
            try:
                self._aura = Aura(instancia, escala)
            except Exception as error:
                print(f"\n  (No he podido preparar el aura de la pantalla: {error})")

        self._pintar(forzar=True)   # la enseña ya, salvo que esté en reposo y solo deba salir al llamarla
        user32.SetTimer(self._hwnd, 1, int(1000 / FOTOGRAMAS), None)
        self._lista.set()

        mensaje = wt.MSG()
        while user32.GetMessageW(ctypes.byref(mensaje), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(mensaje))
            user32.DispatchMessageW(ctypes.byref(mensaje))

        if self._aura is not None:
            self._aura.cerrar()
        self._lienzo.liberar()

    def _pintar(self, forzar=False):
        estado = self.estado if self.estado in ESTADOS else "reposo"
        color, acento, base = ESTADOS[estado]
        t = time.monotonic() - self._inicio
        aura_apagada = self._aura is None or not self._aura.visible
        verse = self._debe_verse(estado, t)
        if not verse and not self._en_pantalla and aura_apagada:
            self._ultimo = t
            return      # escondida hasta que la llamen: no gasta nada en dibujarla
        # En reposo basta con menos fotogramas: gasta menos ordenador.
        tranquila = estado == "reposo" and abs(self._energia - base) < 0.08 and aura_apagada
        if tranquila and verse and not forzar and t - self._ultimo < 2.0 / FOTOGRAMAS:
            return
        paso = min(max(t - self._ultimo, 0.0), 0.25)
        self._ultimo = t
        if verse:
            self._opacidad = 1.0
        else:
            self._opacidad = max(0.0, self._opacidad - paso / DESAPARECER)
        if estado == "escuchando":
            sonido = self._nivel_microfono()
            objetivo = base + 0.65 * sonido
        elif estado == "hablando":
            sonido = self._nivel_voz()
            objetivo = base + 0.70 * sonido
        else:
            sonido = 0.0
            objetivo = base + 0.04 * math.sin(t * 1.2)    # respira
        # Al llamar a Nova, el color del estado se ve desde el primer fotograma.
        paleta = np.asarray((color, acento), dtype=np.float32)
        if not self._en_pantalla and verse:
            self._aparicion = t
            self._paleta[...] = paleta
        else:
            self._paleta += (paleta - self._paleta) * 0.23
        rapidez = 0.45 if objetivo > self._energia else 0.12
        self._energia += (objetivo - self._energia) * rapidez
        energia = min(max(self._energia, 0.0), 1.0)
        self._fase = (self._fase + paso * RITMOS[estado] * (1.0 + 1.8 * energia)) % (100.0 * math.tau)
        entrada = max(0.0, 1.0 - (t - self._aparicion) / DESTELLO_DE_ENTRADA) ** 2

        if self._opacidad > 0.0:
            imagen = self._dibujo.fotograma(*self._paleta, energia, t, self._fase, estado, entrada)
            self._lienzo.pixeles[...] = imagen
            self._lienzo.mostrar_en(self._hwnd, self._x, self._y, int(255 * self._opacidad))
            if not self._en_pantalla:
                # Por encima de todo otra vez (otra ventana "siempre delante" pudo taparla mientras no estaba).
                user32.SetWindowPos(self._hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
                self._en_pantalla = True
        elif self._en_pantalla:
            user32.ShowWindow(self._hwnd, SW_HIDE)
            self._en_pantalla = False

        if self._aura is not None:
            if estado == "reposo":
                encendida = 0.0
            elif estado == "pensando":
                encendida, sonido = 0.85, 0.25 + 0.15 * math.sin(t * 3.0)
            else:
                encendida = 0.80 + 0.20 * min(sonido * 1.5, 1.0)
            self._aura.actualizar(*self._paleta, encendida, min(max(sonido * 1.4, 0.0), 1.0),
                                  self._fase, entrada, self._hwnd)

    def _debe_verse(self, estado, t):
        """Siempre, salvo si solo sale al llamarla: entonces mientras no esté en reposo,
        y un momento más después, para que no parpadee entre una frase y otra."""
        if not self.ocultar_en_reposo or estado != "reposo":
            self._reposo_desde = None
            return True
        if not self._en_pantalla:
            return False
        if self._reposo_desde is None:
            self._reposo_desde = t
        return t - self._reposo_desde < ESPERA_PARA_IRSE

    def _mensaje(self, hwnd, mensaje, wparam, lparam):
        try:
            if mensaje == WM_TIMER:
                self._pintar()
                return 0
            if mensaje == WM_MOUSEACTIVATE:
                return MA_NOACTIVATE        # que no le quite el foco a la ventana en la que se trabaja
            if mensaje == WM_LBUTTONDOWN:
                cursor = wt.POINT()
                user32.GetCursorPos(ctypes.byref(cursor))
                self._arrastre = (cursor.x, cursor.y, self._x, self._y, False)
                user32.SetCapture(hwnd)
                return 0
            if mensaje == WM_MOUSEMOVE and self._arrastre:
                cursor = wt.POINT()
                user32.GetCursorPos(ctypes.byref(cursor))
                x0, y0, wx, wy, movida = self._arrastre
                dx, dy = cursor.x - x0, cursor.y - y0
                if movida or abs(dx) + abs(dy) > 4:
                    self._arrastre = (x0, y0, wx, wy, True)
                    self._x, self._y = wx + dx, wy + dy
                    user32.SetWindowPos(hwnd, None, self._x, self._y, 0, 0,
                                        SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
                return 0
            if mensaje == WM_LBUTTONUP and self._arrastre:
                movida = self._arrastre[4]
                self._arrastre = None
                user32.ReleaseCapture()
                if not movida and self._al_pulsar:
                    self._al_pulsar()
                return 0
            if mensaje == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if mensaje == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
        except Exception:
            pass   # un fallo dibujando no debe tumbar a Nova
        return user32.DefWindowProcW(hwnd, mensaje, wparam, lparam)

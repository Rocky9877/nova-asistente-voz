"""Los números sobre la pantalla: una etiqueta amarilla con un número encima de cada cosa que se puede
pulsar, para decir «el 5» y pulsar algo que no tiene nombre o lo tiene difícil (como el «mostrar
números» del acceso por voz de Windows).

Es una ventana transparente del tamaño de todas las pantallas, siempre encima, que deja pasar los clics
y no se pone delante. Va en su propio hilo con tkinter, que viene con Python.
"""

import ctypes
import ctypes.wintypes as wt
import queue
import threading
import tkinter as tk
from tkinter import font as tkfont

import sistema
from sistema import _tipos, user32

TRANSPARENTE = "#010203"      # este color no se pinta: se ve lo que hay debajo
FONDO, BORDE, LETRA = "#FFD60A", "#1B1B1B", "#000000"
_tipos(user32.SetWindowLongW, wt.LONG, wt.HWND, ctypes.c_int, wt.LONG)
_tipos(user32.SetWindowPos, wt.BOOL, wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
       wt.UINT)
# Deja pasar los clics, transparente, sin botón en la barra de tareas y sin ponerse delante
ESTILO = 0x20 | 0x80000 | 0x80 | 0x08000000


class Marcas:
    def __init__(self):
        self._cola = queue.Queue()
        self._hilo = None

    def mostrar(self, etiquetas, segundos=90):
        """etiquetas: [(número, izquierda, arriba, derecha, abajo)] en píxeles de la pantalla.
        Se quitan solas a los `segundos`."""
        if self._hilo is None:
            self._hilo = threading.Thread(target=self._bucle, name="marcas", daemon=True)
            self._hilo.start()
        self._cola.put(("mostrar", list(etiquetas), segundos))

    def ocultar(self):
        if self._hilo is not None:
            self._cola.put(("ocultar",))

    # --- En el hilo «marcas» -----------------------------------------------------------------

    def _bucle(self):
        raiz = tk.Tk()
        raiz.withdraw()
        raiz.overrideredirect(True)
        raiz.attributes("-topmost", True)
        raiz.attributes("-transparentcolor", TRANSPARENTE)
        raiz.configure(bg=TRANSPARENTE)
        lienzo = tk.Canvas(raiz, bg=TRANSPARENTE, highlightthickness=0, bd=0)
        lienzo.pack(fill="both", expand=True)
        letra = tkfont.Font(root=raiz, family="Segoe UI", size=10, weight="bold")
        raiz.update_idletasks()
        hwnd = user32.GetAncestor(raiz.winfo_id(), 2)            # GA_ROOT: la ventana de verdad
        user32.SetWindowLongW(hwnd, -20, user32.GetWindowLongW(hwnd, -20) | ESTILO)
        estado = {"turno": 0, "visible": False}

        def ocultar():
            lienzo.delete("all")
            if estado["visible"]:
                raiz.withdraw()
                estado["visible"] = False

        def mostrar(etiquetas, segundos):
            x, y, ancho, alto = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
            lienzo.delete("all")
            alto_letra = letra.metrics("linespace")
            for numero, izquierda, arriba, derecha, abajo in etiquetas:
                texto = str(numero)
                w, h = letra.measure(texto) + 8, alto_letra + 2
                # Justo a la izquierda de la cosa (para no tapar su texto), a media altura y dentro de la pantalla
                x0 = min(max(izquierda - x - w + 3, 0), ancho - w)
                y0 = min(max((arriba + abajo) // 2 - y - h // 2, 0), alto - h)
                lienzo.create_rectangle(x0, y0, x0 + w, y0 + h, fill=FONDO, outline=BORDE)
                lienzo.create_text(x0 + w / 2, y0 + h / 2, text=texto, font=letra, fill=LETRA)
            raiz.geometry(f"{ancho}x{alto}+{x}+{y}")
            if not estado["visible"]:
                delante = user32.GetForegroundWindow()
                raiz.deiconify()
                estado["visible"] = True
                raiz.update_idletasks()
                if delante and user32.GetForegroundWindow() != delante:
                    sistema.traer_delante(delante)          # que no le quite el sitio a la ventana de trabajo
            # Siempre encima de todo, sin activarse (SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
            user32.SetWindowPos(hwnd, wt.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
            estado["turno"] += 1
            turno = estado["turno"]
            raiz.after(int(segundos * 1000), lambda: turno == estado["turno"] and ocultar())

        def revisar():
            try:
                while True:
                    orden = self._cola.get_nowait()
                    if orden[0] == "mostrar":
                        mostrar(orden[1], orden[2])
                    else:
                        estado["turno"] += 1
                        ocultar()
            except queue.Empty:
                pass
            raiz.after(40, revisar)

        revisar()
        raiz.mainloop()

"""Ventana principal de Nova para Windows."""

import ctypes
import queue
import sqlite3
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from escritorio_chat import LIMITE_MENSAJE, MODOS, construir_mensajes
from escritorio_credenciales import Credenciales
from escritorio_datos import Historial
from escritorio_servicio import Servicio

FONDO = "#111522"
LATERAL = "#151a29"
PANEL = "#1a2032"
BORDE = "#2a334a"
TEXTO = "#eef0fb"
SUAVE = "#a9b3cd"
ACENTO = "#c8b7ff"
LISTO = "#81dbb5"
FUENTE = "Segoe UI"

PENDIENTES = {
    "Agentes": "Pendiente integrar los agentes, sus permisos y el seguimiento de sus tareas.",
    "Proyectos": "Pendiente conectar los proyectos de Nova y agrupar conversaciones por proyecto.",
    "Memoria": "Pendiente conectar la memoria personal y ofrecer controles para revisarla.",
    "Pantalla": "Pendiente conectar la lectura de pantalla y añadir controles para autorizar el acceso.",
    "Actividad": "Pendiente mostrar el progreso y el resultado de las automatizaciones.",
}
PAGINAS = ("Chat", *PENDIENTES, "Ajustes")
MARCAS = ("◈", "◇", "▤", "◉", "▣", "⌁", "⚙")


def estilos(raiz):
    estilo = ttk.Style(raiz)
    estilo.theme_use("clam")
    raiz.option_add("*TCombobox*Listbox.background", PANEL)
    raiz.option_add("*TCombobox*Listbox.foreground", TEXTO)
    raiz.option_add("*TCombobox*Listbox.selectBackground", BORDE)
    raiz.option_add("*TCombobox*Listbox.font", (FUENTE, 11))
    estilo.configure(".", font=(FUENTE, 10), background=FONDO, foreground=TEXTO,
                      bordercolor=BORDE, focuscolor=ACENTO, relief="flat")
    for nombre, fondo in (("Barra", LATERAL), ("Tarjeta", PANEL)):
        estilo.configure(f"{nombre}.TFrame", background=fondo)
        estilo.configure(f"{nombre}.TLabel", background=fondo)
    estilo.configure("Marca.TLabel", background=LATERAL, font=(FUENTE, 20, "bold"))
    estilo.configure("Titulo.TLabel", font=(FUENTE, 16, "bold"))
    estilo.configure("Heroe.TLabel", font=(FUENTE, 28, "bold"))
    estilo.configure("Suave.TLabel", foreground=SUAVE)
    estilo.configure("LateralSuave.TLabel", foreground=SUAVE, background=LATERAL)
    estilo.configure("Estado.TLabel", foreground=LISTO, background=LATERAL)
    estilo.configure("Ocupado.TLabel", foreground=ACENTO, background=LATERAL)
    estilo.configure("TButton", background=PANEL, padding=(12, 8), lightcolor=PANEL, darkcolor=PANEL)
    estilo.map("TButton", background=[("pressed", BORDE), ("active", BORDE)],
               foreground=[("disabled", "#7d89a6")])
    estilo.configure("Nav.TButton", background=LATERAL, anchor="w", borderwidth=0, padding=(12, 9))
    estilo.configure("NavSel.TButton", background=BORDE, foreground=ACENTO, anchor="w",
                      borderwidth=0, padding=(12, 9))
    estilo.configure("Primario.TButton", background=ACENTO, foreground="#221a39", font=(FUENTE, 10, "bold"))
    estilo.map("Primario.TButton", background=[("disabled", BORDE), ("active", "#dacfff")],
               foreground=[("disabled", SUAVE)])
    estilo.configure("TCombobox", fieldbackground=PANEL, foreground=TEXTO, padding=5, arrowcolor=ACENTO)
    estilo.map("TCombobox", fieldbackground=[("readonly", PANEL), ("disabled", PANEL)],
               selectbackground=[("readonly", PANEL)], selectforeground=[("readonly", TEXTO)])
    estilo.configure("TEntry", fieldbackground=FONDO, insertcolor=TEXTO, padding=8)
    estilo.configure("TCheckbutton", indicatorcolor=PANEL)
    estilo.map("TCheckbutton", indicatorcolor=[("selected", ACENTO)])
    estilo.configure("Vertical.TScrollbar", background=BORDE, troughcolor=LATERAL, arrowcolor=SUAVE,
                      lightcolor=BORDE, darkcolor=BORDE, bordercolor=LATERAL, arrowsize=11)


def texto_editable(padre, **opciones):
    return tk.Text(padre, background=FONDO, foreground=TEXTO, insertbackground=TEXTO,
                   selectbackground=BORDE, selectforeground=TEXTO, borderwidth=0, relief="flat",
                   highlightthickness=0, wrap="word", font=(FUENTE, 12), **opciones)


class NovaEscritorio:
    def __init__(self, raiz, historial, servicio, credenciales):
        self.raiz = raiz
        self.historial = historial
        self.servicio = servicio
        self.credenciales = credenciales
        self.pagina = ""
        self.chat = None
        self.turno = None
        self.operacion = ""
        self.estado = tk.StringVar(value="En espera")
        self.aviso = tk.StringVar()
        self.ajuste_aviso = tk.StringVar()
        modo = historial.leer_ajuste("modo", "Automático")
        self.modo = tk.StringVar(value=modo if modo in MODOS else "Automático")
        self.nvidia = tk.BooleanVar(value=historial.leer_ajuste("nvidia", "0") == "1")
        self.lightning = tk.BooleanVar(value=historial.leer_ajuste("lightning", "0") == "1")
        self.clave = tk.StringVar()
        self.filas = []
        self.partes = []
        self.proveedor = ""
        raiz.title("Nova")
        raiz.geometry("1110x750")
        raiz.minsize(800, 600)
        raiz.configure(bg=FONDO)
        estilos(raiz)
        icono = Path(__file__).with_name("nova.ico")
        if icono.is_file():
            raiz.iconbitmap(str(icono))
        raiz.columnconfigure(1, weight=1)
        raiz.rowconfigure(0, weight=1)
        self._crear_barra()
        self.cuerpo = ttk.Frame(raiz, padding=(30, 21, 30, 22))
        self.cuerpo.grid(row=0, column=1, sticky="nsew")
        self._crear_chat()
        self._crear_ajustes()
        self.otras = {nombre: self._crear_pendiente(nombre, mensaje) for nombre, mensaje in PENDIENTES.items()}
        self.mostrar("Chat")
        self._mostrar_conversacion(False)
        self._refrescar_historial()
        raiz.bind("<Control-n>", lambda _: self.nuevo_chat())
        raiz.bind("<Escape>", lambda _: self._cancelar())
        raiz.protocol("WM_DELETE_WINDOW", self.cerrar)

    def _crear_barra(self):
        barra = ttk.Frame(self.raiz, style="Barra.TFrame", padding=(15, 17), width=230)
        barra.grid(row=0, column=0, sticky="ns")
        barra.grid_propagate(False)
        barra.columnconfigure(0, weight=1)
        barra.rowconfigure(10, weight=1)
        ttk.Label(barra, text="✦  Nova", style="Marca.TLabel").grid(row=0, sticky="w", padx=8)
        self.nuevo = ttk.Button(barra, text="+   Nuevo chat", style="Primario.TButton", command=self.nuevo_chat)
        self.nuevo.grid(row=1, sticky="ew", pady=(17, 15))
        self.nav = {}
        for fila, (nombre, marca) in enumerate(zip(PAGINAS, MARCAS), 2):
            boton = ttk.Button(barra, text=f"{marca}   {nombre}", style="Nav.TButton",
                               command=lambda pagina=nombre: self.mostrar(pagina))
            boton.grid(row=fila, sticky="ew", pady=1)
            self.nav[nombre] = boton
        ttk.Label(barra, text="Conversaciones", style="LateralSuave.TLabel").grid(
            row=9, sticky="w", padx=8, pady=(17, 5))
        lista = ttk.Frame(barra, style="Barra.TFrame")
        lista.grid(row=10, sticky="nsew")
        self.lista = tk.Listbox(lista, background=LATERAL, foreground=TEXTO, selectbackground=BORDE,
                                selectforeground=TEXTO, exportselection=False, activestyle="none", borderwidth=0,
                                highlightthickness=1, highlightbackground=LATERAL, highlightcolor=ACENTO,
                                font=(FUENTE, 10), height=3)
        desplazamiento = ttk.Scrollbar(lista, orient="vertical", command=self.lista.yview)
        self.lista.pack(side="left", fill="both", expand=True)
        self.lista.configure(yscrollcommand=lambda inicio, fin: self._desplazar(desplazamiento, inicio, fin))
        self.lista.bind("<<ListboxSelect>>", self._abrir_conversacion)
        self.etiqueta_estado = ttk.Label(barra, textvariable=self.estado, style="Estado.TLabel")
        self.etiqueta_estado.grid(row=11, sticky="ew", padx=8, pady=(10, 0))

    def _crear_chat(self):
        self.vista_chat = vista = ttk.Frame(self.cuerpo)
        vista.columnconfigure(0, weight=1)
        vista.rowconfigure(2, weight=1)
        cabecera = ttk.Frame(vista)
        cabecera.grid(row=0, sticky="ew")
        ttk.Label(cabecera, text="Chat", style="Titulo.TLabel").pack(side="left")
        self.borrar = ttk.Button(cabecera, text="Borrar chat", command=self._borrar_chat)
        self.borrar.pack(side="right")
        self.selector = ttk.Combobox(cabecera, state="readonly", width=13, justify="center",
                                     values=MODOS, textvariable=self.modo)
        self.selector.pack(side="right", padx=(8, 12))
        self.selector.bind("<<ComboboxSelected>>", self._guardar_modo)
        ttk.Label(cabecera, text="Inteligencia", style="Suave.TLabel").pack(side="right")
        ttk.Separator(vista).grid(row=1, sticky="ew", pady=(14, 8))
        self.centro = ttk.Frame(vista)
        self.centro.grid(row=2, sticky="nsew")
        self.centro.columnconfigure(0, weight=1)
        self.centro.rowconfigure(0, weight=1)
        self._crear_inicio()
        self.conversacion = ttk.Frame(self.centro)
        self.registro = texto_editable(self.conversacion, cursor="arrow", state="disabled", padx=6, pady=10)
        vertical = ttk.Scrollbar(self.conversacion, orient="vertical", command=self.registro.yview)
        self.registro.configure(yscrollcommand=lambda inicio, fin: self._desplazar(vertical, inicio, fin))
        self.registro.pack(side="left", fill="both", expand=True)
        self.registro.tag_configure("usted", foreground=SUAVE, font=(FUENTE, 10, "bold"), spacing1=12,
                                    spacing3=4, lmargin1=10, lmargin2=10)
        self.registro.tag_configure("nova", foreground=ACENTO, font=(FUENTE, 10, "bold"), spacing1=10,
                                    spacing3=4, lmargin1=10, lmargin2=10)
        self.registro.tag_configure("texto", lmargin1=10, lmargin2=10, rmargin=15, spacing2=4, spacing3=4)
        self.registro.tag_configure("nota", foreground=SUAVE, font=(FUENTE, 10), lmargin1=10,
                                   lmargin2=10, rmargin=15, spacing1=4, spacing3=4)
        ttk.Label(vista, style="Suave.TLabel", textvariable=self.aviso, wraplength=480).grid(
            row=3, sticky="w", pady=(5, 6))
        caja = tk.Frame(vista, bg=PANEL, highlightthickness=1, highlightbackground=BORDE,
                        highlightcolor=ACENTO, padx=10, pady=9)
        caja.grid(row=4, sticky="ew")
        self.entrada = texto_editable(caja, width=22, height=3, padx=6, pady=5)
        self.entrada.configure(background=PANEL)
        self.entrada.pack(fill="x")
        self.entrada.bind("<Return>", self._intro)
        self.entrada.bind("<Shift-Return>", lambda _: None)
        acciones = ttk.Frame(caja, style="Tarjeta.TFrame")
        acciones.pack(fill="x", pady=(4, 0))
        self.micro = ttk.Button(acciones, text="Dictar", command=self._dictar)
        self.micro.pack(side="left")
        self.parar = ttk.Button(acciones, text="Detener", command=self._cancelar)
        self.enviar = ttk.Button(acciones, text="Enviar  ↑", style="Primario.TButton", command=self._enviar)
        self.enviar.pack(side="right")
        ttk.Label(vista, style="Suave.TLabel", text="Intro para enviar · Mayús + Intro para un salto de línea").grid(
            row=5, sticky="w", pady=(7, 0))

    @staticmethod
    def _desplazar(barra, inicio, fin):
        barra.set(inicio, fin)
        if float(inicio) == 0 and float(fin) == 1:
            barra.pack_forget()
        elif not barra.winfo_manager():
            barra.pack(side="right", fill="y")

    def _crear_inicio(self):
        self.inicio = vista = ttk.Frame(self.centro)
        sello = tk.Canvas(vista, width=64, height=64, bg=FONDO, highlightthickness=0)
        sello.pack(anchor="w", pady=(0, 14))
        sello.create_oval(2, 2, 62, 62, fill=PANEL, outline=BORDE)
        sello.create_oval(8, 8, 56, 56, outline="#4b426c")
        sello.create_polygon(32, 13, 37, 27, 51, 32, 37, 37, 32, 51, 27, 37, 13, 32, 27, 27, fill=ACENTO)
        titulo = ttk.Label(vista, text="¿En qué puedo ayudarle?", style="Heroe.TLabel")
        titulo.pack(anchor="w")
        ayuda = ttk.Label(vista, text="Escriba una pregunta o díctela con el micrófono.", style="Suave.TLabel")
        ayuda.pack(anchor="w", pady=(4, 21))
        vista.bind("<Configure>", lambda evento: (titulo.configure(wraplength=evento.width),
                                                  ayuda.configure(wraplength=evento.width)))
        for pregunta in ("Explíqueme un tema paso a paso", "Ayúdeme a redactar un mensaje",
                         "Ayúdeme a planificar mi semana"):
            ttk.Button(vista, text=pregunta + "   ↗", command=lambda texto=pregunta: self._sugerir(texto)).pack(
                anchor="w", pady=3)

    def _crear_ajustes(self):
        self.vista_ajustes = vista = ttk.Frame(self.cuerpo)
        ttk.Label(vista, text="Ajustes", style="Titulo.TLabel").pack(anchor="w")
        ttk.Separator(vista).pack(fill="x", pady=(15, 16))
        ttk.Label(vista, text="Inteligencia de NVIDIA", style="Titulo.TLabel").pack(anchor="w")
        ttk.Label(vista, style="Suave.TLabel", wraplength=485, justify="left",
                  text="Si activa NVIDIA, Nova envía su mensaje y parte de la conversación para generar "
                       "la respuesta. El dictado se transcribe en este equipo.").pack(anchor="w", pady=(5, 12))
        self.activar = ttk.Checkbutton(vista, text="Usar la API de NVIDIA en el chat", variable=self.nvidia,
                                      command=self._activar_nvidia)
        self.activar.pack(anchor="w", pady=(0, 12))
        ttk.Checkbutton(vista, text="Probar Lightning para consultas breves", variable=self.lightning,
                        command=self._guardar_lightning).pack(anchor="w", pady=(0, 12))
        self.estado_clave = ttk.Label(vista, style="Suave.TLabel")
        self.estado_clave.pack(anchor="w", pady=(0, 6))
        self.campo_clave = ttk.Entry(vista, show="•", textvariable=self.clave, width=38)
        self.campo_clave.pack(anchor="w", fill="x", pady=(0, 10))
        botones = ttk.Frame(vista)
        botones.pack(anchor="w")
        self.guardar_clave = ttk.Button(botones, text="Guardar clave", command=self._guardar_clave)
        self.guardar_clave.pack(side="left")
        self.quitar_clave = ttk.Button(botones, text="Quitar clave", command=self._quitar_clave)
        self.quitar_clave.pack(side="left", padx=5)
        self.probar_clave = ttk.Button(botones, text="Probar conexión", command=self._probar_clave)
        self.probar_clave.pack(side="left")
        self.cancelar_prueba = ttk.Button(botones, text="Detener prueba", command=self._cancelar)
        ttk.Label(vista, style="Suave.TLabel", wraplength=485, justify="left",
                  text="Windows guarda la clave para su cuenta. Al probar la conexión se envía un único mensaje "
                       "de prueba a NVIDIA.").pack(anchor="w", pady=(9, 0))
        ttk.Label(vista, style="Suave.TLabel", wraplength=485, textvariable=self.ajuste_aviso).pack(
            anchor="w", pady=(6, 14))
        ttk.Separator(vista).pack(fill="x", pady=(8, 16))
        ttk.Label(vista, text="Modos de inteligencia", style="Titulo.TLabel").pack(anchor="w")
        for descripcion in (
            "Rápido prioriza el tiempo de respuesta.",
            "Automático usa más razonamiento cuando detecta tareas de código, análisis o planificación.",
            "Profundo da al modelo más tiempo para razonar.",
        ):
            ttk.Label(vista, text=descripcion, style="Suave.TLabel", wraplength=485, justify="left").pack(
                anchor="w", pady=(5, 0))

    def _crear_pendiente(self, nombre, mensaje):
        vista = ttk.Frame(self.cuerpo)
        ttk.Label(vista, text=nombre, style="Titulo.TLabel").pack(anchor="w")
        ttk.Separator(vista).pack(fill="x", pady=(15, 18))
        ttk.Label(vista, text=mensaje, wraplength=470, style="Suave.TLabel", justify="left").pack(anchor="w")
        return vista

    def mostrar(self, pagina):
        if self.operacion and pagina != self.pagina:
            return
        vistas = {"Chat": self.vista_chat, "Ajustes": self.vista_ajustes, **self.otras}
        if self.pagina:
            vistas[self.pagina].pack_forget()
            self.nav[self.pagina].configure(style="Nav.TButton")
        self.pagina = pagina
        self.nav[pagina].configure(style="NavSel.TButton")
        vistas[pagina].pack(fill="both", expand=True)
        if pagina == "Ajustes":
            self._actualizar_clave()
        else:
            self.clave.set("")
        if pagina == "Chat":
            self.entrada.focus_set()

    def _sugerir(self, texto):
        self.entrada.delete("1.0", "end")
        self.entrada.insert("1.0", texto)
        self.entrada.focus_set()

    def _refrescar_historial(self):
        self.filas = self.historial.chats()
        self.lista.delete(0, "end")
        for indice, fila in enumerate(self.filas):
            self.lista.insert("end", fila["titulo"])
            if fila["id"] == self.chat:
                self.lista.selection_set(indice)
                self.lista.see(indice)
        self.borrar.configure(state="normal" if self.chat is not None and not self.operacion else "disabled")

    def _abrir_conversacion(self, _evento):
        seleccion = self.lista.curselection()
        if seleccion and not self.operacion:
            elegido = self.filas[seleccion[0]]["id"]
            if elegido != self.chat or self.pagina != "Chat":
                self._cargar_chat(elegido)

    def _cargar_chat(self, chat):
        self.chat = chat
        self.aviso.set("")
        self._sugerir("")
        self.mostrar("Chat")
        self.registro.configure(state="normal")
        self.registro.delete("1.0", "end")
        self.registro.configure(state="disabled")
        for turno in self.historial.turnos(chat):
            self._pregunta_visible(turno["pregunta"])
            self._escribir(turno["respuesta"], "texto")
            self._cerrar_turno_visible(turno["proveedor"], turno["estado"], turno["detalle"])
        self._mostrar_conversacion(chat is not None)
        self._refrescar_historial()

    def _mostrar_conversacion(self, existe):
        if existe:
            self.inicio.place_forget()
            self.conversacion.grid(row=0, column=0, sticky="nsew")
        else:
            self.conversacion.grid_remove()
            self.inicio.place(relx=0.07, rely=0.46, relwidth=0.86, anchor="w")

    def nuevo_chat(self):
        if not self.operacion:
            self._cargar_chat(None)
        return "break"

    def _borrar_chat(self):
        if self.chat is None or self.operacion:
            return
        if not messagebox.askyesno("Borrar conversación", "¿Desea borrar esta conversación de Nova?",
                                   parent=self.raiz):
            return
        try:
            self.historial.borrar(self.chat)
        except sqlite3.Error:
            self.aviso.set("No se pudo borrar la conversación.")
            return
        self.nuevo_chat()

    def _escribir(self, texto, etiqueta):
        siguiendo = self.registro.yview()[1] > 0.99
        self.registro.configure(state="normal")
        self.registro.insert("end", texto, etiqueta)
        self.registro.configure(state="disabled")
        if siguiendo:
            self.registro.see("end")

    def _pregunta_visible(self, pregunta):
        self._escribir("Usted\n", "usted")
        self._escribir(pregunta + "\n", "texto")
        self._escribir("✦  Nova\n", "nova")

    def _cerrar_turno_visible(self, proveedor, estado, detalle):
        etiqueta = {"interrumpido": "Respuesta interrumpida", "cancelado": "Respuesta detenida",
                    "error": "Respuesta incompleta"}.get(estado, "")
        nota = " · ".join(dato for dato in (proveedor, etiqueta, detalle) if dato)
        if nota:
            self._escribir("\n" + nota, "nota")
        self._escribir("\n\n", "texto")

    def _guardar_modo(self, _evento):
        try:
            self.historial.guardar_ajuste("modo", self.modo.get())
        except sqlite3.Error:
            self.aviso.set("Se usará el modo elegido durante esta sesión. No se pudo guardar.")

    def _actualizar_clave(self):
        try:
            existe = bool(self.credenciales.leer())
            texto = "Clave guardada en Windows" if existe else "Pegue su clave de API de NVIDIA"
        except (OSError, ValueError):
            existe = False
            texto = "No se pudo acceder al Administrador de credenciales."
        self.estado_clave.configure(text=texto)
        disponible = "normal" if existe and not self.operacion else "disabled"
        self.quitar_clave.configure(state=disponible)
        self.probar_clave.configure(state=disponible)

    def _activar_nvidia(self):
        if self.nvidia.get():
            try:
                existe = bool(self.credenciales.leer())
            except (OSError, ValueError):
                existe = False
            if not existe:
                self.nvidia.set(False)
                self.ajuste_aviso.set("Guarde una clave antes de activar NVIDIA.")
                return
        try:
            self.historial.guardar_ajuste("nvidia", "1" if self.nvidia.get() else "0")
            self.ajuste_aviso.set("NVIDIA activada." if self.nvidia.get() else "El chat usará Ollama.")
        except sqlite3.Error:
            self.nvidia.set(False)
            self.ajuste_aviso.set("No se pudo guardar el ajuste. El chat usará Ollama en esta sesión.")

    def _guardar_lightning(self):
        try:
            self.historial.guardar_ajuste("lightning", "1" if self.lightning.get() else "0")
        except sqlite3.Error:
            self.ajuste_aviso.set("Se usará el ajuste de Lightning durante esta sesión.")

    def _guardar_clave(self):
        try:
            self.credenciales.guardar(self.clave.get())
            self.clave.set("")
            self.ajuste_aviso.set("Clave guardada. Puede probar la conexión o activar NVIDIA.")
        except ValueError as error:
            self.ajuste_aviso.set(str(error))
        except OSError:
            self.ajuste_aviso.set("Windows no pudo guardar la clave.")
        self._actualizar_clave()

    def _quitar_clave(self):
        try:
            self.credenciales.borrar()
        except OSError:
            self.ajuste_aviso.set("Windows no pudo quitar la clave.")
            return
        self.clave.set("")
        self.nvidia.set(False)
        self._activar_nvidia()
        self._actualizar_clave()

    def _clave_guardada(self):
        try:
            return self.credenciales.leer()
        except (OSError, ValueError):
            return ""

    def _probar_clave(self):
        clave = self._clave_guardada()
        if not clave:
            self.ajuste_aviso.set("Guarde una clave antes de probar la conexión.")
            return
        mensajes = [{"role": "user", "content": "Responde solo con la palabra OK."}]
        if self.servicio.responder(mensajes, "Rápido", clave, verificar=True):
            self.ajuste_aviso.set("Conectando con NVIDIA…")
            self._ocupar("verificar", "Probando NVIDIA")
        else:
            self.ajuste_aviso.set("No se pudo iniciar la prueba.")

    def _intro(self, _evento):
        self._enviar()
        return "break"

    def _enviar(self):
        if self.operacion or self.pagina != "Chat":
            return
        pregunta = self.entrada.get("1.0", "end-1c").strip()
        if not pregunta:
            return
        if len(pregunta) > LIMITE_MENSAJE:
            self.aviso.set(f"Escriba hasta {LIMITE_MENSAJE} caracteres por mensaje.")
            return
        clave = self._clave_guardada() if self.nvidia.get() else ""
        try:
            mensajes = construir_mensajes(pregunta, self.historial.turnos(self.chat))
            self.chat, self.turno = self.historial.iniciar(self.chat, pregunta)
        except sqlite3.Error:
            self.aviso.set("No se pudo guardar el mensaje. El texto sigue en el cuadro de entrada.")
            return
        self.aviso.set("Clave no disponible. Se usará Ollama." if self.nvidia.get() and not clave else "")
        self._sugerir("")
        self._mostrar_conversacion(True)
        self._pregunta_visible(pregunta)
        self.registro.see("end")
        self._refrescar_historial()
        if self.servicio.responder(mensajes, self.modo.get(), clave, lightning=self.lightning.get()):
            self._ocupar("chat", "Preparando respuesta")
        else:
            self._terminar_chat(False, "Nova todavía está liberando la operación anterior.")

    def _dictar(self):
        if self.operacion == "dictado":
            self.servicio.detener_dictado.set()
            self._estado("Terminando grabación")
            self.micro.configure(state="disabled")
        elif not self.operacion and self.servicio.dictar():
            self.aviso.set("Hable y pulse «Terminar dictado». El texto quedará listo para revisar.")
            self._ocupar("dictado", "Abriendo micrófono")
        elif not self.operacion:
            self.aviso.set("No se pudo iniciar el dictado.")

    def _estado(self, texto):
        self.estado.set(texto)
        self.etiqueta_estado.configure(style="Ocupado.TLabel" if self.operacion else "Estado.TLabel")

    def _ocupar(self, operacion, estado):
        self.operacion = operacion
        self.partes = []
        self.proveedor = ""
        self._estado(estado)
        self._controles()
        self.raiz.after(35, self._recibir)

    def _controles(self):
        ocupado = bool(self.operacion)
        estado = "disabled" if ocupado else "normal"
        for boton in (self.nuevo, self.enviar, self.lista, self.activar, self.guardar_clave,
                      self.campo_clave, *self.nav.values()):
            boton.configure(state=estado)
        self.borrar.configure(state=estado if self.chat is not None else "disabled")
        self.selector.configure(state="disabled" if ocupado else "readonly")
        self.micro.configure(text="Terminar dictado" if self.operacion == "dictado" else "Dictar",
                             state="normal" if self.operacion in ("", "dictado") else "disabled")
        if ocupado and self.operacion != "verificar":
            self.parar.configure(state="normal")
            self.parar.pack(side="left", padx=5)
        else:
            self.parar.pack_forget()
        if self.pagina == "Ajustes":
            self._actualizar_clave()
        if self.operacion == "verificar":
            self.cancelar_prueba.configure(state="normal")
            self.cancelar_prueba.pack(side="left", padx=5)
        else:
            self.cancelar_prueba.pack_forget()

    def _cancelar(self):
        if self.operacion:
            self.servicio.cancelar.set()
            self._estado("Deteniendo…")
            self.micro.configure(state="disabled")
            self.parar.configure(state="disabled")
            self.cancelar_prueba.configure(state="disabled")

    def _recibir(self):
        nuevos = []
        for _ in range(512):
            try:
                clase, dato = self.servicio.eventos.get_nowait()
            except queue.Empty:
                break
            if clase == "texto" and self.operacion == "chat":
                nuevos.append(dato)
            if clase == "motor" and not self.servicio.cancelar.is_set():
                self.proveedor = dato
                self._estado("Conectando con " + dato)
            if clase == "aviso":
                self.aviso.set(dato + " Probando el siguiente motor…")
            if clase == "estado" and not self.servicio.cancelar.is_set():
                if dato == "Transcribiendo":
                    self.micro.configure(state="disabled")
                self._estado(dato)
            if clase == "dictado" and not self.servicio.cancelar.is_set():
                if dato:
                    anterior = self.entrada.get("1.0", "end-1c")
                    self.entrada.insert("end", (" " if anterior and not anterior[-1].isspace() else "") + dato)
                    self.aviso.set("Revise el texto antes de enviarlo.")
                else:
                    self.aviso.set("No se reconoció ninguna frase.")
            if clase == "fin":
                self._anadir_texto(nuevos)
                self._terminar(*dato)
                return
        self._anadir_texto(nuevos)
        self.raiz.after(35, self._recibir)

    def _anadir_texto(self, partes):
        if partes:
            texto = "".join(partes)
            self.partes.append(texto)
            self._escribir(texto, "texto")
            if not self.servicio.cancelar.is_set():
                self.aviso.set("")
                self._estado("Respondiendo · " + self.proveedor)

    def _terminar_chat(self, cancelado, error):
        estado = "cancelado" if cancelado else "error" if error else "completo"
        try:
            self.historial.finalizar(self.turno, "".join(self.partes), self.proveedor, estado, error)
        except sqlite3.Error:
            self.aviso.set("La respuesta quedó en pantalla, pero no se pudo guardar.")
        self._cerrar_turno_visible(self.proveedor, estado, error)
        self.registro.see("end")

    def _terminar(self, cancelado, error):
        if self.operacion == "chat":
            self._terminar_chat(cancelado, error)
        elif self.operacion == "verificar":
            self.ajuste_aviso.set("Prueba detenida." if cancelado else error or "Conexión con NVIDIA comprobada.")
        elif cancelado or error:
            self.aviso.set("Dictado detenido." if cancelado else error)
        self.operacion = ""
        self._estado("En espera")
        self._controles()
        if self.pagina == "Chat":
            self.entrada.focus_set()

    def cerrar(self):
        if self.operacion and not messagebox.askyesno(
                "Cerrar Nova", "Hay una operación en curso. ¿Desea cerrar la ventana?", parent=self.raiz):
            return
        self.servicio.cancelar.set()
        if self.operacion == "chat":
            self._terminar_chat(True, "")
        self.historial.cerrar()
        self.raiz.destroy()


def main():
    # Ajusta la escala de la ventana a Windows antes de crear controles de Tk.
    ctypes.windll.user32.SetProcessDPIAware()
    raiz = tk.Tk()
    raiz.withdraw()
    try:
        historial = Historial()
        NovaEscritorio(raiz, historial, Servicio(), Credenciales())
    except (OSError, sqlite3.Error):
        messagebox.showerror("Nova", "No se pudo abrir la carpeta de datos de Nova.", parent=raiz)
        raiz.destroy()
        return
    raiz.deiconify()
    raiz.update_idletasks()
    color_oscuro = ctypes.c_int(1)
    identificador = int(raiz.wm_frame(), 16)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(
        ctypes.c_void_p(identificador), 20, ctypes.byref(color_oscuro), ctypes.sizeof(color_oscuro)
    )
    raiz.mainloop()


if __name__ == "__main__":
    main()

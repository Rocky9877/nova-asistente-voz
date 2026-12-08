"""Documentos, facturas, borradores y tareas diarias que funcionan sin tocar la pantalla."""

import hashlib
import logging
import os
import re
import sqlite3
import tempfile
import threading
import time
import webbrowser
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from _util_modulos import Dictado
from avisos import momento_de
from bandeja import revisar_bandeja
from comun import NoSePuede, Respuesta, normalizar, numero_de, recuperar


TAREAS = {
    "facturas": ("cargar facturas", r"(?:carga|cargar|archiva|archivar) (?:las |mis )?facturas"),
    "respuestas": ("preparar respuestas de correo",
                   r"(?:(?:prepara|preparar) (?:las )?respuestas (?:de correo|a mis correos)|"
                   r"(?:responde|responder) (?:a )?(?:los |mis )?correos)"),
    "resumen": ("hacer el resumen del día", r"(?:(?:haz|hazme|hacer|genera|generar) )?(?:el |un )?resumen del dia"),
}


def tarea_de(texto):
    return next((clave for clave, (_, patron) in TAREAS.items() if re.fullmatch(patron, texto)), None)


def telefono_dictado(texto):
    cifras = dict(zip("cero uno dos tres cuatro cinco seis siete ocho nueve".split(), "0123456789"))
    partes = texto.removeprefix("mas ").split()
    numero = "".join(cifras.get(p, p) for p in partes).removeprefix("00")
    return numero if re.fullmatch(r"[1-9][0-9]{7,14}", numero) else None


def publicar_archivo(ruta, escribir, sustituir=False):
    """Publica solo archivos completos. En Windows, rename falla si el nombre ya existe."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=ruta.parent, suffix=".tmp", delete=False) as salida:
        temporal = Path(salida.name)
    try:
        escribir(temporal)
        if sustituir:
            temporal.replace(ruta)
        else:
            temporal.rename(ruta)
    finally:
        temporal.unlink(missing_ok=True)


class Oficina:
    def __init__(self, carpeta, base, correo, bandeja=revisar_bandeja, oido=lambda: "", buscar_rutina=lambda n: None):
        self.carpeta = carpeta
        self.base = base
        self.correo = correo
        self.bandeja = bandeja
        self.oido = oido
        self.buscar_rutina = buscar_rutina
        self._conexion = None
        self._cerrojo = threading.RLock()
        self._ocupadas = {clave: threading.Lock() for clave in TAREAS}

    @contextmanager
    def _datos(self):
        with self._cerrojo:
            if self._conexion is None:
                if self.base:
                    self.base.parent.mkdir(parents=True, exist_ok=True)
                conexion = sqlite3.connect(self.base or ":memory:", check_same_thread=False)
                conexion.executescript("""
                    CREATE TABLE IF NOT EXISTS horarios (
                        tarea TEXT PRIMARY KEY, proxima TEXT NOT NULL, resultado TEXT NOT NULL DEFAULT '');
                    CREATE TABLE IF NOT EXISTS respuestas (
                        id INTEGER PRIMARY KEY, origen TEXT UNIQUE NOT NULL, fecha TEXT NOT NULL,
                        direccion TEXT, asunto TEXT, cuerpo TEXT);
                """)
                self._conexion = conexion
            with self._conexion:
                yield self._conexion

    def _carpeta(self, nombre):
        if self.carpeta is None:
            raise NoSePuede("La carpeta de oficina no está configurada.")
        return self.carpeta / nombre

    def _facturas(self, ahora, cancelar):
        entrada = self._carpeta("Facturas pendientes")
        entrada.mkdir(parents=True, exist_ok=True)
        archivo = self._carpeta("Facturas archivadas")
        conocidas = {p.stem[-64:] for p in archivo.glob("*/*") if p.is_file()}
        nuevas = fallos = 0
        for ruta in entrada.iterdir():
            if cancelar.is_set():
                break
            if ruta.suffix.lower() not in {".pdf", ".jpg", ".jpeg", ".png", ".xml"} or not ruta.is_file():
                continue
            temporal = None
            try:
                # La copia y la huella salen de la misma lectura. El original se conserva.
                archivo.mkdir(parents=True, exist_ok=True)
                with ruta.open("rb") as origen, tempfile.NamedTemporaryFile(dir=archivo, delete=False) as copia:
                    temporal = Path(copia.name)
                    inicial = os.fstat(origen.fileno())
                    huella = hashlib.sha256()
                    while bloque := origen.read(1024 * 1024):
                        if cancelar.is_set():
                            return "He detenido la carga de facturas."
                        huella.update(bloque)
                        copia.write(bloque)
                    clave = huella.hexdigest()
                    if not copia.tell() or inicial.st_mtime_ns != os.fstat(origen.fileno()).st_mtime_ns:
                        fallos += 1
                        continue
                if clave in conocidas:
                    continue
                destino = archivo / ahora.date().isoformat() / f"{ruta.stem[:65]} - {clave}{ruta.suffix}"
                destino.parent.mkdir(exist_ok=True)
                temporal.rename(destino)
                conocidas.add(clave)
                nuevas += 1
            except OSError:
                fallos += 1
            finally:
                if temporal is not None:
                    temporal.unlink(missing_ok=True)
        mensaje = "He archivado una factura nueva." if nuevas == 1 else f"He archivado {nuevas} facturas nuevas."
        if fallos == 1:
            return mensaje + " Queda un archivo que no he podido copiar."
        return mensaje + (f" Quedan {fallos} archivos que no he podido copiar." if fallos else "")

    def _respuestas(self, ahora, cancelar):
        with self._datos() as db:
            conocidas = {fila[0] for fila in db.execute("SELECT origen FROM respuestas")}

        def guardar(clave, respuesta):
            with self._datos() as db:
                db.execute("INSERT OR IGNORE INTO respuestas(origen,fecha,direccion,asunto,cuerpo) VALUES(?,?,?,?,?)",
                           (clave, ahora.date().isoformat(), *(respuesta or (None, None, None))))

        return self.bandeja(conocidas, guardar, cancelar)

    def _resumen(self, ahora):
        dia = ahora.date().isoformat()
        facturas = sorted(p.stem[:-67] + p.suffix for p in (self._carpeta("Facturas archivadas") / dia).glob("*")
                          if p.is_file() and re.search(r" - [a-f0-9]{64}$", p.stem))
        lineas = [f"Resumen del {dia}", "", f"Facturas archivadas ({len(facturas)})", *facturas]
        for grupo in ("Documentos", "Propuestas"):
            titulos = sorted(p.stem for p in self._carpeta(grupo).glob("*.txt")
                             if datetime.fromtimestamp(p.stat().st_mtime).date() == ahora.date())
            lineas.extend(["", f"{grupo} con cambios ({len(titulos)})", *titulos])
        with self._datos() as db:
            asuntos = [fila[0] for fila in db.execute(
                "SELECT asunto FROM respuestas WHERE fecha=? AND asunto IS NOT NULL ORDER BY id", (dia,))]
        lineas.extend(["", f"Respuestas de correo preparadas ({len(asuntos)})", *asuntos])
        ruta = self._carpeta("Resúmenes") / f"{dia}.txt"
        publicar_archivo(ruta, lambda p: p.write_text("\n".join(lineas) + "\n", encoding="utf-8"), sustituir=True)
        cantidad = "una factura nueva" if len(facturas) == 1 else f"{len(facturas)} facturas nuevas"
        respuestas = "una respuesta preparada" if len(asuntos) == 1 else f"{len(asuntos)} respuestas preparadas"
        return f"He guardado el resumen del día. Hoy hay {cantidad} y {respuestas}."

    def _ejecutar(self, tarea, ahora, cancelar):
        if tarea.startswith("rutina "):
            pasos = self._pasos_de_rutina(tarea)
            resultados = [self._ejecutar(paso, ahora, cancelar) for paso in pasos if not cancelar.is_set()]
            return " ".join(resultados)
        cerrojo = self._ocupadas[tarea]
        if not cerrojo.acquire(blocking=False):
            raise NoSePuede("Esa tarea ya está en marcha.")
        try:
            if tarea == "facturas":
                return self._facturas(ahora, cancelar)
            if tarea == "respuestas":
                return self._respuestas(ahora, cancelar)
            return self._resumen(ahora)
        finally:
            cerrojo.release()

    def _pasos_de_rutina(self, tarea):
        rutina = self.buscar_rutina(tarea.removeprefix("rutina "))
        if not rutina:
            raise NoSePuede("No encuentro esa rutina guardada.")
        pasos = [tarea_de(normalizar(orden)) for orden in rutina["ordenes"]]
        if not pasos or None in pasos:
            raise NoSePuede("Para trabajar en segundo plano, la rutina puede cargar facturas, preparar respuestas "
                            "de correo o hacer el resumen del día.")
        return pasos

    @staticmethod
    def _nombre(tarea):
        return TAREAS[tarea][0] if tarea in TAREAS else tarea

    def vencidas(self, ahora):
        if self.base and not self.base.exists():
            return
        instante = ahora.isoformat(timespec="minutes")
        with self._datos() as db:
            filas = list(db.execute("SELECT tarea,proxima FROM horarios WHERE proxima<=? ORDER BY proxima,tarea",
                                    (instante,)))
        for tarea, prevista in filas:
            if tarea not in TAREAS and not tarea.startswith("rutina "):
                continue
            with self._datos() as db:
                if not db.execute("SELECT 1 FROM horarios WHERE tarea=? AND proxima=?", (tarea, prevista)).fetchone():
                    continue
            try:
                resultado = self._ejecutar(tarea, ahora, threading.Event())
            except NoSePuede as error:
                resultado = str(error)
            except Exception:
                resultado = "No he podido completar la tarea."
            siguiente = datetime.combine(ahora.date(), datetime.fromisoformat(prevista).time())
            if siguiente <= ahora:
                siguiente += timedelta(days=1)
            with self._datos() as db:
                db.execute("UPDATE horarios SET proxima=?, resultado=? WHERE tarea=? AND proxima=?",
                           (siguiente.isoformat(timespec="minutes"), f"{instante}: {resultado}", tarea, prevista))

    def vigilar(self):
        while True:
            try:
                self.vencidas(datetime.now())
            except (OSError, sqlite3.Error):
                logging.exception("No se han podido consultar los horarios de oficina")
            time.sleep(30)

    def _horario(self, tarea, cuando, ahora):
        # Para un horario diario, las ocho sin más son las 08:00, aunque hoy ya hayan pasado.
        medianoche = ahora.replace(hour=0, minute=0, second=0, microsecond=0)
        hora = momento_de(cuando, medianoche) if re.fullmatch(r"(?:a )?(?:la|las) .+", cuando) else None
        if hora is None:
            return Respuesta("¿A qué hora? Puede decir «a las ocho de la mañana».", fiable=False,
                             al_contestar=lambda dicho: self._horario(tarea, dicho, ahora))
        proxima = datetime.combine(ahora.date(), hora.time())
        if proxima <= ahora:
            proxima += timedelta(days=1)
        def guardar():
            with self._datos() as db:
                db.execute("INSERT OR REPLACE INTO horarios(tarea,proxima) VALUES(?,?)",
                           (tarea, proxima.isoformat(timespec="minutes")))
            return "He guardado el horario."
        detalle = ""
        if tarea.startswith("rutina "):
            try:
                detalle = "Hará lo siguiente: " + ", ".join(self._nombre(p) for p in self._pasos_de_rutina(tarea)) + ". "
            except NoSePuede as error:
                return Respuesta(str(error))
        return Respuesta(f"{detalle}¿Programo {self._nombre(tarea)} todos los días a las {hora:%H:%M}?",
                         si_acepta=Respuesta("Programado.", accion=guardar), fiable=False)

    def _listar(self):
        with self._datos() as db:
            filas = list(db.execute("SELECT tarea,proxima,resultado FROM horarios ORDER BY proxima"))
        horarios = [f"{self._nombre(t).capitalize()}, a las {p[-5:]}. {r}" for t, p, r in filas]
        return " ".join(horarios) or "No tiene tareas de oficina programadas."

    def _documento(self, tipo, titulo, cuerpo):
        nombre = normalizar(titulo)[:80]
        if not nombre:
            raise NoSePuede("Necesito un título para guardar el documento.")
        grupo = "Propuestas" if tipo == "propuesta" else "Documentos"
        ruta = self._carpeta(grupo) / f"{tipo.capitalize()} - {nombre}.txt"
        texto = f"{titulo}\n\n{cuerpo.strip()}\n"
        try:
            publicar_archivo(ruta, lambda p: p.write_text(texto, encoding="utf-8"))
        except FileExistsError:
            return "Ya tiene un archivo con ese título. Elija otro nombre."
        return f"He guardado «{titulo}» en {grupo}."

    def _pedir_contenido(self, tipo, titulo):
        def contestar(dicho):
            cuerpo = recuperar(self.oido(), dicho, hasta_el_final=True) or dicho
            return Respuesta("Guardado.", fiable=False, dictado=True,
                             accion=lambda: self._documento(tipo, titulo, cuerpo))
        return Respuesta(f"¿Qué quiere que ponga en «{titulo}»?", fiable=False, dictado=True, al_contestar=contestar)

    def _redactar(self, tipo, titulo, pedido):
        from textos import pedir_a_la_ia
        cancelar = threading.Event()
        def generar():
            cuerpo = pedir_a_la_ia(
                f"Redacta el contenido de un{'a propuesta' if tipo == 'propuesta' else ' documento'} "
                "según el encargo. No inventes importes, plazos ni compromisos. Devuelve solo el texto.",
                f"Título: {titulo}\nEncargo: {pedido}")
            if cancelar.is_set():
                return "Como desee."
            if not cuerpo.strip():
                raise NoSePuede("No he conseguido redactar el texto.")
            return self._documento(tipo, titulo, cuerpo)
        return Respuesta("Guardado.", antes="Voy a redactarlo.", accion=generar,
                         al_cortar=lambda: cancelar.set() or "Como desee.", fiable=False, dictado=True)

    def _whatsapp(self, numero, mensaje):
        telefono = telefono_dictado(numero)
        if not telefono:
            return Respuesta("Dígame el número completo con el prefijo del país, cifra por cifra.", fiable=False,
                             al_contestar=lambda dicho: self._whatsapp(dicho, mensaje))
        def abrir_chat():
            if not webbrowser.open(f"https://wa.me/{telefono}?text={quote(mensaje, safe='')}"):
                raise NoSePuede("No he podido abrir WhatsApp.")
        return Respuesta(f"¿Abro WhatsApp para {telefono} con el texto «{mensaje}»?",
                         si_acepta=Respuesta("Tiene el mensaje listo para revisarlo y enviarlo.", accion=abrir_chat),
                         fiable=False, dictado=True)

    def responder(self, comando, original, ahora):
        import proyectos
        propia = proyectos.responder(self, comando, ahora)
        if propia is not None:
            return propia
        if comando in ("que tareas tengo programadas", "que tareas programadas tengo", "lista mis tareas programadas"):
            return Respuesta("Sus horarios.", accion=self._listar)
        if m := re.fullmatch(r"programa (.+?) (?:todos los dias|cada dia|diariamente) (a (?:la|las) .+)", comando):
            pedido = m[1].removeprefix("la ")
            tarea = pedido if pedido.startswith("rutina ") else tarea_de(pedido)
            if tarea:
                return self._horario(tarea, m[2], ahora)
            return Respuesta("Puedo programar cargar facturas, preparar respuestas de correo o hacer el resumen del día.")
        if m := re.fullmatch(r"(?:cancela|quita) (?:el horario de|la tarea programada de) (.+)", comando):
            pedido = m[1].removeprefix("la ")
            tarea = pedido if pedido.startswith("rutina ") else tarea_de(pedido)
            if tarea:
                def quitar():
                    with self._datos() as db:
                        n = db.execute("DELETE FROM horarios WHERE tarea=?", (tarea,)).rowcount
                    return "He quitado el horario." if n else "Esa tarea no estaba programada."
                return Respuesta("De acuerdo.", accion=quitar)
        if tarea := tarea_de(comando):
            cancelar = threading.Event()
            return Respuesta("Hecho.", antes="Me pongo con ello.",
                             accion=lambda: self._ejecutar(tarea, ahora, cancelar),
                             al_cortar=lambda: cancelar.set() or "Como desee.")
        if comando in ("abre el resumen del dia", "abre el resumen de hoy"):
            def abrir_resumen():
                ruta = self._carpeta("Resúmenes") / f"{ahora.date()}.txt"
                if not ruta.is_file():
                    raise NoSePuede("Todavía no hay un resumen de hoy. Puede decir «haz el resumen del día».")
                os.startfile(ruta)
            return Respuesta("Abriendo el resumen.", accion=abrir_resumen)
        if comando in ("abre mi oficina", "abre la carpeta de facturas pendientes"):
            nombre = "" if comando == "abre mi oficina" else "Facturas pendientes"
            def abrir():
                self._carpeta("Facturas pendientes").mkdir(parents=True, exist_ok=True)
                os.startfile(self._carpeta(nombre))
            return Respuesta("Abriendo la carpeta.", accion=abrir)
        if m := re.fullmatch(r"redacta (?:un |una )?(?P<tipo>documento|propuesta) "
                             r"(?:llamad[oa] |titulad[oa] |para )(?P<titulo>.+?) sobre (?P<pedido>.+)", comando):
            dictado = Dictado(comando, original)
            return self._redactar(m["tipo"], dictado.grupo(m, "titulo"), dictado.grupo(m, "pedido", signos=True))
        if m := re.fullmatch(r"(?:crea|guarda|prepara) (?:un |una )?(?P<tipo>documento|propuesta) "
                             r"(?P<nexo>llamad[oa] |titulad[oa] |para )?(?P<titulo>.+?)"
                             r"(?: (?:que diga|con el texto|diciendo) (?P<cuerpo>.+))?", comando):
            dictado = Dictado(comando, original)
            titulo = dictado.grupo(m, "titulo")
            if not m["cuerpo"]:
                return self._pedir_contenido(m["tipo"], titulo) if m["nexo"] else None
            cuerpo = dictado.grupo(m, "cuerpo", signos=True)
            return Respuesta("Guardado.", fiable=False, dictado=True,
                             accion=lambda: self._documento(m["tipo"], titulo, cuerpo))
        if m := re.fullmatch(r"(?:envia|manda|prepara para enviar) la propuesta (?P<titulo>.+?) "
                             r"(?:por correo a|a) (?P<para>.+)", comando):
            ruta = self._carpeta("Propuestas") / f"Propuesta - {m['titulo'][:80]}.txt" if self.carpeta else None
            if not ruta or not ruta.is_file():
                return Respuesta("No encuentro una propuesta guardada con ese título.", fiable=False)
            nombre = Dictado(comando, original).grupo(m, "para", signos=True)
            return self.correo.proponer_envio(nombre, ruta.read_text(encoding="utf-8").strip())
        if comando in ("que respuestas de correo tengo", "lista mis respuestas de correo"):
            with self._datos() as db:
                filas = db.execute("SELECT id,asunto FROM respuestas WHERE asunto IS NOT NULL ORDER BY id DESC LIMIT 10").fetchall()
            return Respuesta(" ".join(f"Respuesta {n}: {a}." for n, a in filas) or "No hay respuestas preparadas.")
        if m := re.fullmatch(r"revisa la respuesta (?:numero )?(.+)", comando):
            with self._datos() as db:
                fila = db.execute("SELECT direccion,asunto,cuerpo FROM respuestas WHERE id=? AND asunto IS NOT NULL",
                                  (numero_de(m[1]),)).fetchone()
            return self.correo.revisar_borrador(*fila) if fila else Respuesta("No encuentro esa respuesta.")
        if m := re.fullmatch(r"(?:prepara|escribe|manda|envia) (?:un )?(?:whatsapp|guasap|whats app) "
                             r"(?:al? |al numero )?(?P<tel>.+?) (?:diciendo|que diga|con el texto) (?P<texto>.+)", comando):
            mensaje = Dictado(comando, original).grupo(m, "texto", signos=True)
            return self._whatsapp(m["tel"].removeprefix("numero "), mensaje)
        return None

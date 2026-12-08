"""Encargos de archivos que se pueden preparar, revisar y ejecutar por voz."""

import os
import re
import time
from datetime import timedelta
from pathlib import Path, PureWindowsPath

import proyectos
import sistema
from _util_modulos import Dictado
from archivos import CARPETAS_QUE_NO, buscar_archivos
from comun import NoSePuede, Respuesta, normalizar, numero_de
from datos_archivos import (DOCUMENTOS, HOJAS, TEXTO, crear_excel, editar_celda, editar_pdf,
                            editar_texto, resumen_mes, texto_archivo, unir_pdf)
from oficina import publicar_archivo


CARPETAS = {
    "descargas": proyectos.descargas,
    "documentos": lambda: sistema.carpeta_del_usuario("Personal", "Documents"),
    "escritorio": lambda: sistema.carpeta_del_usuario("Desktop", "Desktop"),
    "imagenes": lambda: sistema.carpeta_del_usuario("My Pictures", "Pictures"),
    "videos": lambda: sistema.carpeta_del_usuario("My Video", "Videos"),
    "musica": lambda: sistema.carpeta_del_usuario("My Music", "Music"),
}
MESES = "|".join(proyectos.MESES)
COPIA = "Archivos editados"


def _nombre_seguro(texto):
    nombre = texto.strip()
    if (not nombre or len(nombre) > 140 or nombre != nombre.rstrip(". ") or
            re.search(r'[<>:"/\\|?*\x00-\x1f]', nombre) or
            PureWindowsPath(nombre).is_reserved() or nombre in (".", "..")):
        raise NoSePuede("Dígame un nombre sencillo, sin barras ni caracteres especiales.")
    return nombre


def _carpeta(texto, crear=False):
    nombre = re.sub(r"^(?:(?:la |mi |mis )?carpeta (?:de )?|mis? |el |los |las )", "", texto.strip())
    base, _, subcarpeta = nombre.partition(" en carpeta ")
    if base not in CARPETAS:
        raise NoSePuede("Indique una carpeta como Descargas, Documentos, Escritorio, Imágenes, Música o Vídeos.")
    raiz = CARPETAS[base]().resolve()
    if not subcarpeta:
        return raiz
    nombre = _nombre_seguro(subcarpeta)
    if raiz.is_dir():
        candidatas = [p for p in raiz.iterdir() if p.is_dir() and normalizar(p.name) == normalizar(nombre)]
        if len(candidatas) == 1 and candidatas[0].resolve() == candidatas[0]:
            return candidatas[0]
        if candidatas:
            raise NoSePuede("No pude elegir una carpeta única con ese nombre.")
    if crear:
        return raiz / nombre
    raise NoSePuede("No encontré esa subcarpeta.")


class GestorArchivos:
    def __init__(self, oficina):
        self.oficina = oficina
        self.resultados = []
        self.elegido = None

    def responder(self, comando, original, ahora):
        if comando in ("deshaz el ultimo movimiento", "deshaz la reorganizacion", "deshaz los cambios de ubicacion"):
            return Respuesta("", accion=lambda: proyectos.deshacer(self.oficina))
        if m := re.fullmatch(r"(?:ordena|reorganiza) (?P<carpeta>.+?) por (?P<modo>tipo|mes|fecha)", comando):
            return Respuesta("", accion=lambda: proyectos.ordenar(
                self.oficina, ahora, False, _carpeta(m["carpeta"]), m["modo"] != "tipo"))
        if m := re.fullmatch(r"mueve (?:el archivo )?(?P<archivo>.+?) a (?P<destino>.+)", comando):
            if not any(k in m["destino"].split() for k in CARPETAS):
                return None
            return Respuesta("", fiable=False, accion=lambda: self._mover(
                m["archivo"], lambda ruta: _carpeta(m["destino"], crear=True) / ruta.name))
        if m := re.fullmatch(r"renombra (?:el archivo )?(?P<archivo>.+?) (?:como|a) (?P<nombre>.+)", comando):
            nombre = Dictado(comando, original).grupo(m, "nombre")
            return Respuesta("", fiable=False, accion=lambda: self._mover(
                m["archivo"], lambda ruta: ruta.with_name(_nombre_seguro(nombre) +
                                                          (ruta.suffix if ruta.suffix else ""))))
        if m := re.fullmatch(r"busca (?:archivos|documentos) que (?:contengan|digan) (?P<frase>.+?) en (?P<carpeta>.+)", comando):
            return Respuesta("", fiable=False, accion=lambda: self._buscar_contenido(m["frase"], _carpeta(m["carpeta"])))
        if m := re.fullmatch(r"(elige|abre) (?:el )?(?:resultado de archivo|archivo encontrado) (.+)", comando):
            indice = numero_de(m[2])
            if indice:
                return Respuesta("", accion=lambda: self._seleccionar(indice, m[1] == "abre"))
        if comando == "abre el archivo elegido de nova":
            return Respuesta("", accion=self._abrir_elegido)
        if m := re.fullmatch(r"(?:crea|haz|genera) (?:un |una )?(?:hoja de calculo|excel) (?:con (?:los )?datos )?"
                             r"(?:del|de) (?:documento |pdf |archivo )?(?P<archivo>.+)", comando):
            return Respuesta("", fiable=False, accion=lambda: self._copia(
                self._archivo(m["archivo"], DOCUMENTOS), " - datos", ".xlsx", crear_excel))
        if m := re.fullmatch(r"(?:añade|agrega) (?P<nuevo>.+?) al final (?:del|de) "
                             r"(?:documento|archivo) (?P<archivo>.+)", comando):
            nuevo = Dictado(comando, original).grupo(m, "nuevo", signos=True)
            return Respuesta("", fiable=False, dictado=True, accion=lambda: self._documento(m["archivo"], None, nuevo))
        if m := re.fullmatch(r"(?:reemplaza|sustituye) (?P<anterior>.+?) por (?P<nuevo>.+?) en "
                             r"(?:el )?(?:documento|archivo) (?P<archivo>.+)", comando):
            dictado = Dictado(comando, original)
            anterior = dictado.grupo(m, "anterior", signos=True).strip('"«»“”')
            nuevo = dictado.grupo(m, "nuevo", signos=True).strip('"«»“”')
            return Respuesta("", fiable=False, dictado=True, accion=lambda: self._documento(m["archivo"], anterior, nuevo))
        if m := re.fullmatch(r"(?P<operacion>extrae|quita|gira|reordena) (?:las? )?paginas? (?P<paginas>.+?)"
                             r" del pdf (?P<archivo>.+)", comando):
            paginas = Dictado(comando, original).grupo(m, "paginas", signos=True).strip('"«»“”')
            paginas = re.sub(r"\s+", " ", paginas.lower())
            return Respuesta("", fiable=False, accion=lambda: self._copia(
                self._archivo(m["archivo"], {".pdf"}), " - páginas", ".pdf",
                lambda ruta, salida: editar_pdf(ruta, salida, m["operacion"], paginas)))
        if m := re.fullmatch(r"une (?:el |los )?pdf(?:s)? (?P<primero>.+?) (?:y|con) (?:el pdf )?(?P<segundo>.+)", comando):
            return Respuesta("", fiable=False, accion=lambda: self._copia(
                self._archivo(m["primero"], {".pdf"}), " - unido", ".pdf",
                lambda ruta, salida: unir_pdf(ruta, self._archivo(m["segundo"], {".pdf"}), salida)))
        if m := re.fullmatch(r"(?:pon|escribe|cambia) (?P<nuevo>.+?) en (?:la )?celda (?P<referencia>[a-z]{1,3} ?[1-9]\d{0,6})"
                             r" (?:del|de la) (?:excel|hoja de calculo|csv) (?P<archivo>.+?)"
                             r"(?: en la pestaña (?P<pestaña>.+))?", comando):
            nuevo = Dictado(comando, original).grupo(m, "nuevo", signos=True)
            referencia = m["referencia"].replace(" ", "").upper()
            return Respuesta("", fiable=False, dictado=True, accion=lambda: self._celda(
                m["archivo"], m["pestaña"], referencia, nuevo))
        if m := re.fullmatch(r"(?:haz(?:me)? |dime |dame )?(?:el |un )?resumen (?:del mes(?: (?P<relativo>pasado|actual))?"
                             rf"|(?:del mes )?de (?P<mes>{MESES})(?: de (?P<anio>\d{{4}}))?)"
                             r" (?:del|de la) (?:excel|hoja de calculo|csv) (?P<archivo>.+?)"
                             r"(?: en la pestaña (?P<pestaña>.+))?", comando):
            fecha = ahora.date()
            if m["relativo"] == "pasado":
                fecha = fecha.replace(day=1) - timedelta(days=1)
            año = int(m["anio"]) if m["anio"] else fecha.year
            mes = proyectos.MESES.index(m["mes"]) + 1 if m["mes"] else fecha.month
            return Respuesta("", fiable=False, accion=lambda: self._resumen(m["archivo"], m["pestaña"], año, mes))
        return None

    def _archivo(self, nombre, tipos=None):
        if nombre in ("elegido", "archivo elegido", "este", "este archivo", "la copia", "copia"):
            if self.elegido and self.elegido.is_file() and (not tipos or self.elegido.suffix.lower() in tipos):
                return self.elegido
            raise NoSePuede("Elija un archivo compatible o dígame su nombre.")
        nombre_base, separador, extension = nombre.rpartition(" ")
        if separador and "." + extension in DOCUMENTOS:
            if tipos and "." + extension not in tipos:
                raise NoSePuede("Ese tipo de archivo no es compatible con esta orden.")
            tipos = {"." + extension}
            nombre = nombre_base.removesuffix(" punto")
        encontrados = buscar_archivos(nombre, tipos)
        rutas = list(dict.fromkeys(r.resolve() for _, _, r in encontrados if r.is_file() and not r.is_symlink()))
        exactas = [r for r in rutas if normalizar(r.stem) == nombre]
        rutas = exactas or rutas
        if not rutas:
            raise NoSePuede("No encontré el archivo en sus carpetas personales.")
        if len(rutas) != 1:
            raise NoSePuede(self._opciones(rutas) + " Diga «elige el archivo encontrado uno» y repita la orden usando «archivo elegido».")
        return rutas[0]

    def _opciones(self, rutas):
        self.resultados = rutas[:5]
        lista = " ".join(f"{i}. {r.name}, en {r.parent.name}." for i, r in enumerate(self.resultados, 1))
        return lista + (f" Hay {len(rutas) - 5} más." if len(rutas) > 5 else "")

    def _seleccionar(self, indice, abrir):
        if not 1 <= indice <= len(self.resultados):
            raise NoSePuede("No hay un resultado de archivo con ese número.")
        ruta = self.resultados[indice - 1]
        if not ruta.is_file():
            raise NoSePuede("Ese archivo cambió de lugar. Haga otra búsqueda.")
        if abrir:
            if ruta.suffix.lower() not in DOCUMENTOS:
                raise NoSePuede("Para abrirlo, use la orden habitual «abre el archivo» seguida de su nombre.")
            os.startfile(str(ruta))
        self.elegido = ruta
        return f"Archivo elegido: {ruta.name}."

    def _abrir_elegido(self):
        archivo = self._archivo("elegido", DOCUMENTOS)
        os.startfile(str(archivo))
        return "Abrí el archivo elegido."

    def _buscar_contenido(self, frase, raiz):
        hallados = []
        limite = time.monotonic() + 8
        revisados = 0
        incompleto = False
        for carpeta, subcarpetas, nombres in os.walk(raiz):
            subcarpetas[:] = [n for n in subcarpetas if not n.startswith((".", "$", "~")) and
                             n.lower() not in CARPETAS_QUE_NO and
                             (Path(carpeta) / n).resolve() == Path(carpeta) / n]
            for nombre in nombres:
                if time.monotonic() >= limite or revisados >= 300:
                    incompleto = True
                    break
                ruta = Path(carpeta) / nombre
                if ruta.suffix.lower() not in DOCUMENTOS or nombre.startswith((".", "~")):
                    continue
                try:
                    if ruta.is_symlink() or ruta.stat().st_size > 15_000_000:
                        continue
                    revisados += 1
                    if f" {frase} " in " " + normalizar(texto_archivo(ruta)) + " ":
                        hallados.append(ruta)
                except Exception:
                    continue  # Otro archivo bloqueado o ilegible no detiene la búsqueda.
            if incompleto or time.monotonic() >= limite:
                incompleto = True
                break
        texto = self._opciones(hallados) if hallados else "No encontré esa frase en los archivos revisados."
        if not hallados:
            self.resultados = []
        return texto + (" La búsqueda llegó a su límite. Puede acotarla a una subcarpeta." if incompleto else "")

    def _mover(self, nombre, destino_de):
        ruta = self._archivo(nombre)
        destino = destino_de(ruta)
        if destino == ruta:
            return "El archivo ya tiene ese nombre y ubicación."
        if destino.exists():
            raise NoSePuede("Ya existe un archivo con ese nombre en el destino.")
        return proyectos.proponer_movimientos(
            self.oficina, [(ruta, destino, ruta.stat())],
            f"Propongo mover «{ruta.name}» a {destino.parent.name} con el nombre «{destino.name}».")

    def _copia(self, ruta, marca, extension, escribir):
        carpeta = self.oficina._carpeta(COPIA)
        for i in range(1, 1000):
            sufijo = f" ({i})" if i > 1 else ""
            salida = carpeta / (ruta.stem[:100] + marca + sufijo + extension)
            if salida.exists():
                continue
            try:
                publicar_archivo(salida, lambda temporal: escribir(ruta, temporal))
            except FileExistsError:
                continue
            self.elegido = salida
            return f"Guardé «{salida.name}» en {COPIA}. Puede decir «abre el archivo elegido de Nova»."
        raise NoSePuede("Hay demasiadas versiones con ese nombre.")

    def _documento(self, nombre, anterior, nuevo):
        if anterior == "":
            raise NoSePuede("Dígame el texto que quiere reemplazar.")
        ruta = self._archivo(nombre, TEXTO | {".docx"})
        return self._copia(ruta, " - editado", ruta.suffix,
                           lambda entrada, salida: editar_texto(entrada, salida, anterior, nuevo))

    def _celda(self, nombre, pestaña, referencia, nuevo):
        ruta = self._archivo(nombre, HOJAS)
        return self._copia(ruta, " - editado", ruta.suffix,
                           lambda entrada, salida: editar_celda(entrada, salida, pestaña, referencia, nuevo))

    def _resumen(self, nombre, pestaña, año, mes):
        ruta = self._archivo(nombre, HOJAS)
        hoja, cantidad, sin_fecha, totales, categorias = resumen_mes(ruta, pestaña, año, mes)
        periodo = f"{proyectos.MESES[mes - 1]} de {año}"
        cabecera = f"{periodo.capitalize()}, pestaña {hoja}: {cantidad} filas."
        detalle = [f"{columna}{(' ' + moneda) if moneda else ''}: {format(valor, 'f').replace('.', ',')}."
                   + (f" {vacias} filas sin valor numérico en esa columna." if vacias else "")
                   for columna, moneda, valor, vacias in totales]
        if sin_fecha:
            detalle.append(f"Dejé fuera {sin_fecha} filas con fecha ausente o ilegible.")
        if categorias:
            detalle += ["Filas por categoría."] + [f"{k}: {v}." for k, v in categorias.most_common()]
        informe = "\n".join([ruta.name, cabecera, *detalle]) + "\n"
        copia = self._copia(ruta, f" - resumen {año}-{mes:02d}", ".txt",
                           lambda _, salida: salida.write_text(informe, encoding="utf-8"))
        return " ".join([cabecera, *detalle[:3], copia])

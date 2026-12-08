"""Busca frases en vídeos locales y prepara recortes."""

import hashlib
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from threading import Event, Thread
from uuid import uuid4

import sistema
from _util_modulos import DatosJson
from comun import NoSePuede, Respuesta, normalizar, numero_de


FORMATOS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mts"}
OPCIONES = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}


def coincidencias(segmentos, pista):
    palabras = normalizar(pista).split()
    objetivo = " ".join(palabras)
    audio = [(palabra, inicio, fin) for inicio, fin, texto in segmentos
             for palabra in normalizar(texto).split()]
    mejor = None
    for indice, (_, inicio, _) in enumerate(audio):
        for cantidad in range(max(1, len(palabras) - 1), len(palabras) + 2):
            tramo = audio[indice:indice + cantidad]
            if len(tramo) != cantidad or tramo[-1][2] - inicio > 35:
                continue
            texto = " ".join(palabra for palabra, _, _ in tramo)
            valor = SequenceMatcher(None, objetivo, texto).ratio()
            if valor >= (1 if len(palabras) == 1 else .78) and (mejor is None or valor > mejor[0]):
                mejor = valor, inicio, tramo[-1][2]
                if valor == 1:
                    return mejor
    return mejor


def segundos(texto):
    texto = texto.strip()
    reloj = re.fullmatch(r"(\d{1,3}):(\d{2})(?::(\d{2}))?", texto)
    if reloj:
        partes = [int(p) for p in reloj.groups() if p is not None]
        if all(p < 60 for p in partes[1:]):
            return sum(p * 60 ** i for i, p in enumerate(reversed(partes)))
    limpio = normalizar(texto)
    minutos = re.fullmatch(r"(?:el )?minuto (.+?)(?: y (.+?) segundos?)?", limpio)
    if minutos:
        minuto = numero_de(minutos[1])
        extra = numero_de(minutos[2]) if minutos[2] else 0
        if minuto is not None and extra is not None:
            return minuto * 60 + extra
    return numero_de(re.sub(r"^(?:el )?segundo | segundos?$", "", limpio))


class RecuerdosVideo:
    def __init__(self, oido, carpeta):
        self.oido = oido
        self.carpeta = carpeta
        self.hilo = None
        self.cancelar = Event()
        self.resultados = []
        self.elegido = None
        self.estado = "Todavía no hay una búsqueda de vídeos."

    def responder(self, comando, original, ahora):
        pedido = re.match(r"^(?:encuentra|busca(?:me)?) (?:el |un )?video"
                          r"(?: local| en mis videos| familiar| donde| en el que)\b", comando)
        if pedido:
            cita = re.search(r'[«“"]([^»”"]+)[»”"]', original)
            dicha = re.search(r"\b(?:dicen?|dijo|dijeron|se oye)\s+(.+)", comando)
            pista = cita[1] if cita else dicha[1] if dicha else ""
            if not normalizar(pista):
                return Respuesta("¿Qué frase cree que se oye en el vídeo?",
                                 al_contestar=lambda frase: self._pedido(frase, original, ahora))
            return self._pedido(pista, original, ahora)
        if comando in ("estado de la busqueda de videos", "resultados de videos", "resultados del video"):
            return Respuesta("", accion=self._resultados)
        if comando == "cancela la busqueda de videos":
            return Respuesta("Detendré la búsqueda de vídeos.", accion=self.cancelar.set)
        opcion = re.fullmatch(r"abre (?:el )?(?:resultado|video) (?:numero )?(.+)", comando)
        if opcion and numero_de(opcion[1]) is not None:
            return Respuesta("Abriendo el vídeo en la coincidencia.", accion=lambda: self._abrir(numero_de(opcion[1])))
        if comando in ("este es el video", "si ese es el video"):
            return Respuesta("Puede decir «recorta desde el segundo veinte hasta el segundo cuarenta» "
                             "o indicar dos frases que se oigan.", accion=self._confirmar_elegido)
        recorte = re.match(r"^recorta(?: el video)? desde (.+?) hasta (.+)$", comando)
        if recorte:
            tiempos = re.search(r"\bdesde (.+?) hasta (.+?)[.?!]*$", original, re.I)
            inicio, fin = tiempos.groups() if tiempos else recorte.groups()
            return Respuesta("Preparando el recorte.", accion=lambda: self._recortar(inicio, fin))
        return None

    def _pedido(self, pista, original, ahora):
        ruta = re.search(r"(?:en la carpeta|en carpeta)\s+([A-Za-z]:\\[^«“\"]+)", original, re.I)
        dia = normalizar(original)
        año = re.search(r"\b(?:del|de) (20\d\d)\b", dia)
        fecha = (ahora - timedelta(days=1)).date() if " ayer " in f" {dia} " else None
        pista = re.split(r"\s+(?:en (?:la )?carpeta|del 20\d\d|ayer)\b", pista, maxsplit=1)[0].strip()
        return Respuesta("", accion=lambda: self._empezar(
            pista, Path(ruta[1].strip()) if ruta else None, fecha, int(año[1]) if año else None))

    def _empezar(self, pista, ruta, fecha, año):
        if self.hilo and self.hilo.is_alive():
            return "Ya estoy buscando vídeos. Puede consultar los resultados o cancelar la búsqueda."
        oido = self.oido()
        if oido is None:
            raise NoSePuede("Whisper aún no está disponible para leer el audio de los vídeos.")
        if not normalizar(pista):
            raise NoSePuede("Dígame una frase que se oiga en el vídeo.")
        raiz = ruta or sistema.carpeta_del_usuario("My Video", "Videos")
        if not raiz.is_dir():
            raise NoSePuede("No encuentro la carpeta de vídeos.")
        self.cancelar.clear()
        self.resultados = []
        self.elegido = None
        self.estado = "Estoy reuniendo los vídeos candidatos."
        self.hilo = Thread(target=self._buscar, args=(oido, raiz, pista, fecha, año), daemon=True)
        self.hilo.start()
        return "Buscaré esa frase en segundo plano. Diga «resultados de vídeos» para consultar el avance."

    def _buscar(self, oido, raiz, pista, fecha, año):
        try:
            self._examinar(oido, raiz, pista, fecha, año)
        except Exception:
            self.estado = "La búsqueda se interrumpió. Puede abrir las coincidencias que ya encontré."

    def _examinar(self, oido, raiz, pista, fecha, año):
        candidatos = []
        for ruta in raiz.rglob("*"):
            if self.cancelar.is_set():
                self.estado = "Búsqueda cancelada."
                return
            if ruta.suffix.lower() not in FORMATOS or not ruta.is_file():
                continue
            try:
                datos = ruta.stat()
            except OSError:
                continue
            modificada = datetime.fromtimestamp(datos.st_mtime).date()
            if (fecha and fecha != modificada) or (año and año != modificada.year):
                continue
            candidatos.append((datos.st_mtime_ns, datos.st_size, ruta))
        candidatos.sort(reverse=True)
        total = min(30, len(candidatos))
        fallos = 0
        for indice, (modificado, tamaño, ruta) in enumerate(candidatos[:total], 1):
            self.estado = f"Revisando el vídeo {indice} de {total}."
            try:
                segmentos = self._segmentos(oido, ruta, modificado, tamaño)
                if self.cancelar.is_set():
                    break
                hallazgo = coincidencias(segmentos, pista)
                if hallazgo:
                    self.resultados.append((hallazgo, ruta, segmentos))
            except Exception:
                fallos += 1
        if self.cancelar.is_set():
            self.estado = "Búsqueda cancelada."
            return
        self.estado = f"Búsqueda terminada. Revisé {total - fallos} de {total} vídeos candidatos."
        if fallos:
            self.estado += f" No pude leer el audio de {fallos}."
        if len(candidatos) > total:
            self.estado += " Revisé los treinta más recientes. Puede acotar por carpeta o año."

    def _segmentos(self, oido, ruta, modificado, tamaño):
        cache = None
        if self.carpeta:
            carpeta = self.carpeta / "Índice de vídeos"
            carpeta.mkdir(parents=True, exist_ok=True)
            clave = hashlib.sha256(os.fsencode(ruta)).hexdigest()
            cache = DatosJson(carpeta / f"{clave}.json")
            datos = cache.leer()
            if datos.get("version") == [modificado, tamaño]:
                return datos["segmentos"]
        segmentos = []
        for segmento in oido.segmentos_de_video(ruta):
            if self.cancelar.is_set():
                return []
            segmentos.append(segmento)
        if cache:
            cache.cambiar(lambda datos: datos.update(version=[modificado, tamaño], segmentos=segmentos))
        return segmentos

    def _resultados(self):
        if not self.resultados:
            return self.estado + " Aún no tengo coincidencias." if self.hilo and self.hilo.is_alive() else (
                self.estado + " No tengo coincidencias.")
        return self.estado + " " + " ".join(
            f"Resultado {i}: {ruta.stem}, en el segundo {round(hallazgo[1])}."
            for i, (hallazgo, ruta, _) in enumerate(self.resultados[:5], 1))

    def _abrir(self, numero):
        if not 1 <= numero <= len(self.resultados):
            raise NoSePuede("No tengo un resultado con ese número.")
        reproductor = shutil.which("ffplay")
        if not reproductor:
            raise NoSePuede("Hace falta FFplay para abrir el vídeo en ese segundo.")
        hallazgo, ruta, segmentos = self.resultados[numero - 1]
        subprocess.Popen([reproductor, "-ss", str(hallazgo[1]), "-autoexit", "-i", str(ruta)], **OPCIONES)
        self.elegido = ruta, segmentos

    def _confirmar_elegido(self):
        if not self.elegido:
            raise NoSePuede("Abra primero un resultado de la búsqueda de vídeos.")

    def _recortar(self, inicio, fin):
        self._confirmar_elegido()
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg or not self.carpeta:
            raise NoSePuede("Para guardar el recorte necesito FFmpeg y una carpeta de Nova.")
        ruta, segmentos = self.elegido
        desde, hasta = segundos(inicio), segundos(fin)
        if desde is None:
            palabra = coincidencias(segmentos, inicio)
            desde = palabra[1] if palabra else None
        if hasta is None:
            palabra = coincidencias([s for s in segmentos if desde is not None and s[1] > desde], fin)
            hasta = palabra[2] if palabra else None
        if desde is None or hasta is None or not 0 <= desde < hasta:
            raise NoSePuede("No he podido situar los dos extremos. Pruebe indicando los segundos.")
        destino = self.carpeta / "Recortes"
        destino.mkdir(parents=True, exist_ok=True)
        salida = destino / f"{ruta.stem} - {uuid4().hex[:8]}.mp4"
        try:
            subprocess.run([ffmpeg, "-nostdin", "-loglevel", "error", "-n", "-ss", str(desde),
                            "-i", str(ruta), "-t", str(hasta - desde), "-map", "0:v:0",
                            "-map", "0:a:0?", "-c:v", "libx264", "-threads", "2", "-c:a", "aac",
                            str(salida)], check=True, timeout=600, **OPCIONES)
            if not salida.is_file() or salida.stat().st_size < 1024:
                raise OSError("Recorte vacío")
        except (OSError, subprocess.SubprocessError) as error:
            salida.unlink(missing_ok=True)
            raise NoSePuede("No pude guardar el recorte. Compruebe los tiempos del vídeo.") from error
        os.startfile(str(destino))
        return "Guardé el recorte en la carpeta Recortes."

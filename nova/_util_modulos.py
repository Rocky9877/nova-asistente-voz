"""Guardado y recuperación del dictado para los módulos de voz."""

import json
import re
from copy import deepcopy
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock

from comun import NoSePuede, normalizar


class DatosJson:
    """Un diccionario en memoria que solo cambia después de guardar bien."""

    def __init__(self, archivo):
        self.archivo = Path(archivo) if archivo is not None else None
        self._cerrojo = RLock()
        self._datos = {}
        if self.archivo is not None:
            try:
                datos = json.loads(self.archivo.read_text(encoding="utf-8"))
            except (FileNotFoundError, ValueError):
                return
            if isinstance(datos, dict):
                self._datos = datos

    def leer(self):
        with self._cerrojo:
            return deepcopy(self._datos)

    def cambiar(self, cambio):
        with self._cerrojo:
            datos = deepcopy(self._datos)
            resultado = cambio(datos)
            if datos != self._datos:
                if self.archivo is not None:
                    self._guardar(datos)
                self._datos = datos
            return resultado

    def _guardar(self, datos):
        temporal = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.archivo.parent,
                                    prefix=f".{self.archivo.name}.", delete=False) as salida:
                temporal = Path(salida.name)
                json.dump(datos, salida, ensure_ascii=False, indent=2)
                salida.write("\n")
            temporal.replace(self.archivo)
        except OSError as error:
            raise NoSePuede("No he podido guardar el cambio.") from error
        finally:
            if temporal is not None:
                try:
                    temporal.unlink(missing_ok=True)
                except OSError:
                    pass


class Dictado:
    """Recupera un grupo por su posición, aunque la frase repita palabras."""

    def __init__(self, comando, original):
        self.comando = comando
        self.original = original or comando
        self._palabras = dict(self._alinear())

    def _alinear(self):
        # Cada letra y sus marcas ocupan un tramo del original. Los signos separan palabras.
        oidas = []
        for m in re.finditer(r"[^\W_][\u0300-\u036f]*", self.original):
            letra = normalizar(m[0])
            if not letra:
                continue
            if oidas and oidas[-1][2] == m.start():
                palabra, inicio, _ = oidas[-1]
                oidas[-1] = palabra + letra, inicio, m.end()
            else:
                oidas.append((letra, m.start(), m.end()))
        self._oidas = oidas
        esperadas = list(re.finditer(r"\S+", self.comando))
        palabras = [m[0].replace("ñ", "n") for m in esperadas]
        oidas_normalizadas = [palabra.replace("ñ", "n") for palabra, _, _ in oidas]
        for i in range(len(oidas) - len(palabras) + 1):
            if oidas_normalizadas[i:i + len(palabras)] == palabras:
                for j, m in enumerate(esperadas, start=i):
                    yield (m.start(), m.end()), j
                break

    def grupo(self, coincidencia, nombre, signos=False):
        return self.trozo(*coincidencia.span(nombre), signos=signos)

    def trozo(self, inicio, fin, signos=False):
        if inicio < 0:
            return ""
        palabras = list(re.finditer(r"\S+", self.comando[inicio:fin]))
        if not palabras:
            return ""
        primera = self._palabras.get((inicio + palabras[0].start(), inicio + palabras[0].end()))
        ultima = self._palabras.get((inicio + palabras[-1].start(), inicio + palabras[-1].end()))
        if primera is None or ultima is None:
            return self.comando[inicio:fin].strip()
        desde, hasta = self._oidas[primera][1], self._oidas[ultima][2]
        if signos:
            desde = self._oidas[primera - 1][2] if primera else 0
            hasta = self._oidas[ultima + 1][1] if ultima + 1 < len(self._oidas) else len(self.original)
        return self.original[desde:hasta].strip(" \t\r\n,:;")


def enumera(textos):
    """Une una lista breve como se diría en voz alta."""
    textos = list(textos)
    if len(textos) < 2:
        return "".join(textos)
    enlace = " e " if re.match(r"^(i|hi(?![ae]))", normalizar(textos[-1])) else " y "
    return ", ".join(textos[:-1]) + enlace + textos[-1]


def frase(texto):
    """Cierra una frase sin duplicar la puntuación."""
    return texto if texto.endswith((".", "!", "?", "…")) else texto + "."

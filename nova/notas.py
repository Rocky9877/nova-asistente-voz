"""Listas y notas que Nova puede apuntar, leer y tachar."""

import os
import re
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from _util_modulos import DatosJson, Dictado, enumera, frase
from comun import NoSePuede, Respuesta, normalizar

_ARCHIVO = Path(__file__).with_name("notas.json")
_ALIAS = {
    "compra": "compra",
    "tareas": "tareas",
    "pendientes": "tareas",
    "cosas que hacer": "tareas",
    "to do": "tareas",
    "notas": "notas",
}
_ESPECIALES = r"compra|tareas|pendientes|cosas que hacer|to do|notas"
_DESTINO = rf"(?:(?:la |mi )?lista(?:(?: de (?:la |las |los |el )?| del )(?P<nombre>.+))?|(?:la |las |los |mis |mi )?(?P<alias>{_ESPECIALES}))"
_ANADIR = r"a[ñn]ade|agrega|apunta|anota|pon|mete|incluye|toma nota de"
_UNA_NOTA = r"(?:(?:crea|toma|haz) una nota|nueva nota)(?: que diga| con el texto)?"


def _destino(m, dictado, por_defecto="notas"):
    nombre = dictado.grupo(m, "nombre") or dictado.grupo(m, "alias") or por_defecto
    clave = normalizar(nombre)
    if clave in _ALIAS:
        clave = nombre = _ALIAS[clave]
    return clave, nombre


def _nombre_hablado(nombre):
    return {"compra": "la lista de la compra", "tareas": "la lista de tareas",
            "notas": "sus notas"}.get(nombre, f"la lista de {nombre}")


def _cantidad(cuantas):
    return f"{cuantas} {'cosa' if cuantas == 1 else 'cosas'}"


def _sin_articulo(texto):
    return re.sub(r"^(el|la|los|las|un|una|unos|unas) ", "", normalizar(texto))


class Notas:
    """Guarda el texto original y usa nombres normalizados para buscar."""

    def __init__(self, archivo=_ARCHIVO):
        self._datos = DatosJson(archivo)

    def responder(self, comando: str, original: str, ahora: datetime) -> Respuesta | None:
        dictado = Dictado(comando, original)
        if m := re.fullmatch(rf"{_UNA_NOTA} (?P<texto>.+)", comando):
            return self._anadir("notas", "notas", [dictado.grupo(m, "texto", signos=True)])
        if m := re.fullmatch(rf"(?:{_ANADIR}) (?:a|en) (?P<lista>.+)", comando):
            destino = self._destino_primero(m, dictado)
            if destino is not None:
                return self._anadir(*destino)
        if m := re.fullmatch(rf"(?:{_ANADIR}) (?:que )?(?P<texto>.+) (?:a|en) {_DESTINO}", comando):
            clave, nombre = _destino(m, dictado)
            return self._anadir(clave, nombre, self._entradas(dictado.grupo(m, "texto", signos=True)))
        if m := re.fullmatch(r"(?:a[ñn]ade|agrega|apunta|anota) "
                             r"(?P<texto>(?!(?:que|esto|eso|algo|una cosa|a|en)\b).+)", comando):
            return self._anadir("notas", "notas", [dictado.grupo(m, "texto", signos=True)])
        if re.fullmatch(r"(?:que|cuales) listas tengo|(?:dime|lee|leeme) (?:mis|las) listas", comando):
            nombres = [lista["nombre"] for lista in self._datos.leer().values()]
            texto = f"Tiene estas listas: {enumera(nombres)}." if nombres else "Aún no tiene listas."
            return Respuesta(texto)
        if re.fullmatch(r"que (?:tengo|hay) (?:pendiente|pendientes|por hacer)", comando):
            return self._leer("tareas", "tareas")
        if m := re.fullmatch(rf"(?:que (?:hay|tengo|esta apuntado) en|lee|leeme|dime) {_DESTINO}", comando):
            clave, nombre = _destino(m, dictado)
            return self._leer(clave, nombre, libre=bool(m["nombre"]))
        if m := re.fullmatch(rf"(?:borra|vacia|limpia) {_DESTINO}", comando):
            return self._vaciar(*_destino(m, dictado), libre=bool(m["nombre"]))
        if m := re.fullmatch(rf"(?:tacha|quita|elimina) (?P<texto>.+?) (?:de|en) {_DESTINO}", comando):
            clave = _destino(m, dictado)[0] if m["nombre"] or m["alias"] else None
            return self._tachar(m["texto"], clave)
        if m := re.fullmatch(r"(?:ya (?:he comprado|compre)) (?P<texto>.+)", comando):
            return self._tachar(m["texto"], "compra")
        if m := re.fullmatch(r"(?:hecho|ya he hecho|ya hice) (?P<texto>.+)", comando):
            return self._tachar(m["texto"])
        if re.fullmatch(rf"(?:abre|abreme|ense[ñn]ame|muestrame) {_DESTINO}", comando):
            return Respuesta("Aquí tiene sus notas.", accion=self._exportar)
        return None

    @staticmethod
    def _entradas(texto):
        return [parte.strip() for parte in re.split(r",|\s+(?:y|e)\s+", texto, flags=re.IGNORECASE)
                if normalizar(parte)]

    def _destino_primero(self, m, dictado):
        """Separa «a la lista de regalos un libro» o «a la lista de regalos: un libro»."""
        resto = m["lista"]
        a_lista = r"(?:(?:la |mi )?lista (?:de (?:la |las |los |el )?|del ))"
        comienzo = m.start("lista")
        if inicio := re.match(a_lista, resto):
            nombre_y_entrada = resto[inicio.end():]
            antes, separador, _ = dictado.grupo(m, "lista", signos=True).partition(":")
            anterior = normalizar(antes)
            nombres = sorted(set(self._datos.leer()) | _ALIAS.keys(), key=len, reverse=True)
            conocido = next((nombre for nombre in nombres if nombre_y_entrada.startswith(nombre + " ")), "")
            articulo = re.search(r"(?<! de)(?<! del) (?:un|una|unos|unas|el|la|los|las) ", nombre_y_entrada)
            if separador and len(anterior) > inicio.end() and resto.startswith(anterior + " "):
                largo = len(anterior) - inicio.end()
            elif articulo and articulo.start() >= len(conocido):
                largo = articulo.start()
            else:
                largo = len(conocido) or nombre_y_entrada.find(" ")
            if largo <= 0:
                return None
            final = inicio.end() + largo
            nombre = dictado.trozo(comienzo + inicio.end(), comienzo + final)
        else:
            caso = re.match(rf"(?:(?:mis |mi |la |las |los )?(?P<alias>{_ESPECIALES})|(?:la |mi )?lista)(?= )",
                            resto)
            if not caso:
                return None
            nombre = caso["alias"] or "notas"
            final = caso.end()
        clave = normalizar(nombre)
        if clave in _ALIAS:
            clave = nombre = _ALIAS[clave]
        texto = dictado.trozo(comienzo + final + 1, m.end(), signos=True)
        return clave, nombre, self._entradas(texto)

    def _anadir(self, clave, nombre, entradas):
        if not entradas:
            return None
        destino = _nombre_hablado(nombre)
        texto = frase(f"{'Apuntado' if len(entradas) == 1 else 'Apuntadas'} en {destino}: {enumera(entradas)}")

        def guardar(datos):
            lista = datos.setdefault(clave, {"nombre": nombre, "entradas": []})
            lista["entradas"].extend(entradas)

        return Respuesta(texto, accion=lambda: self._datos.cambiar(guardar), fiable=False, dictado=True)

    def _leer(self, clave, nombre, libre=False):
        lista = self._datos.leer().get(clave, {"nombre": nombre, "entradas": []})
        entradas = lista["entradas"]
        destino = _nombre_hablado(lista["nombre"])
        if not entradas:
            texto = "No tiene notas." if clave == "notas" else f"{destino.capitalize()} está vacía."
            return Respuesta(texto, fiable=not libre)
        if len(entradas) <= 8:
            return Respuesta(frase(f"En {destino} tiene: {enumera(entradas)}"), fiable=not libre)
        texto = frase(f"En {destino} tiene {_cantidad(len(entradas))}. Las 8 primeras son: {enumera(entradas[:8])}")
        return Respuesta(texto + " ¿Le digo las demás?", fiable=not libre,
                         si_acepta=Respuesta(frase(enumera(entradas[8:]))))

    def _vaciar(self, clave, nombre, libre=False):
        lista = self._datos.leer().get(clave)
        if not lista or not lista["entradas"]:
            return self._leer(clave, nombre, libre)
        destino = _nombre_hablado(lista["nombre"])

        def vaciar(datos):
            if clave in datos:
                datos[clave]["entradas"].clear()
            return "Hecho. La lista está vacía." if clave != "notas" else "Hecho. Ya no quedan notas."

        return Respuesta(f"¿Vacío {destino}? Tiene {_cantidad(len(lista['entradas']))}.", fiable=not libre,
                         si_acepta=Respuesta("Hecho.", accion=lambda: self._datos.cambiar(vaciar)))

    @staticmethod
    def _parecida(datos, texto, clave):
        buscada = _sin_articulo(texto)
        mejor, mayor = None, 0.0
        orden = [clave] if clave is not None else list(dict.fromkeys(("tareas", "notas", "compra", *datos)))
        for key in orden:
            for i, entrada in enumerate(datos.get(key, {}).get("entradas", ())):
                comparable = _sin_articulo(entrada)
                if comparable == buscada:
                    return key, i
                if len(buscada) < 3 or len(comparable) < 3:
                    continue
                coincidencia = SequenceMatcher(None, buscada, comparable).ratio()
                # Permite tachar «leche» cuando la entrada dice «leche desnatada».
                if comparable.startswith(buscada + " ") or comparable.endswith(" " + buscada):
                    coincidencia = max(coincidencia, 0.84)
                if coincidencia == mayor:
                    mejor = None
                elif coincidencia > mayor:
                    mejor, mayor = (key, i), coincidencia
        return mejor if mayor >= 0.78 else None

    def _tachar(self, texto, clave=None):
        sin_resultado = "No encuentro una entrada parecida."

        def tacha(datos):
            encontrada = self._parecida(datos, texto, clave)
            if encontrada is None:
                return sin_resultado
            lista, indice = encontrada
            entrada = datos[lista]["entradas"].pop(indice)
            return frase(f"Tachado: {entrada}")

        if self._parecida(self._datos.leer(), texto, clave) is None:
            return Respuesta(sin_resultado, fiable=False)
        return Respuesta("Hecho.", accion=lambda: self._datos.cambiar(tacha), fiable=False)

    def _exportar(self):
        if self._datos.archivo is None:
            raise NoSePuede("Las notas de esta sesión están en memoria.")
        archivo = self._datos.archivo.with_name("Notas de Nova.md")
        lineas = ["# Notas de Nova", ""]
        for lista in self._datos.leer().values():
            lineas.extend((f"## {lista['nombre']}", ""))
            lineas.extend(f"- [ ] {' '.join(entrada.splitlines())}" for entrada in lista["entradas"])
            lineas.append("")
        try:
            archivo.write_text("\n".join(lineas), encoding="utf-8")
            os.startfile(str(archivo))
        except (OSError, AttributeError) as error:
            raise NoSePuede("No he podido abrir sus notas.") from error

"""Prepara los campos del formulario activo con datos expresos del proyecto."""

import os
import re

import pantalla
import sistema
from _util_modulos import Dictado
from comun import NoSePuede, Respuesta, normalizar
from proyectos import carpeta_proyecto


ESPACIO = r"(?:el |la )?(?:campo|espacio|hueco|casilla|cuadro)"
PEDIDO = re.compile(rf"^rellena {ESPACIO}(?: (?:de|del|llamado|llamada))? (?P<nombre>.+?) con (?P<valor>.+)$")
SIGUIENTE = re.compile(rf"\s+y (?:en )?{ESPACIO}(?: (?:de|del|llamado|llamada))? (?P<nombre>.+?) (?:pon|escribe|con) ")


class Campos:
    """Rellena un formulario visible con los datos que la persona dicta."""

    def __init__(self, oido):
        self.oido = oido

    def responder(self, comando, original, ahora):
        if comando in ("que campos puedo rellenar", "que espacios puedo rellenar", "lee los campos vacios"):
            return Respuesta("", accion=self._listar)
        if comando in ("rellena el formulario", "rellena los espacios", "rellena los campos vacios",
                       "rellena los huecos"):
            return Respuesta("", accion=self._guiar)
        pedido = PEDIDO.fullmatch(comando)
        if not pedido:
            return None
        dictado = Dictado(comando, original)
        datos = {}
        nombre = pedido["nombre"]
        comienzo = pedido.start("valor")
        for otro in SIGUIENTE.finditer(comando, comienzo):
            datos[nombre] = dictado.trozo(comienzo, otro.start(), signos=True)
            nombre, comienzo = otro["nombre"], otro.end()
            if nombre in datos:
                return Respuesta(f"El campo «{nombre}» aparece dos veces. Dígame un solo valor.")
        datos[nombre] = dictado.trozo(comienzo, len(comando), signos=True)
        return Respuesta("", accion=lambda: self._preparar(datos), fiable=False, dictado=True)

    @staticmethod
    def _activos():
        hwnd = pantalla.ventana_principal()
        campos = pantalla.campos_de_formulario(hwnd) if hwnd else None
        if not campos:
            raise NoSePuede("No veo campos de texto vacíos que pueda rellenar. Deje el formulario delante.")
        return hwnd, sistema.titulo(hwnd), campos

    def _listar(self):
        _, _, campos = self._activos()
        return "Veo estos campos vacíos: " + ", ".join(campos.values()) + "."

    def _preparar(self, datos):
        hwnd, titulo, campos = self._activos()
        faltantes = [nombre for nombre in datos if nombre not in campos]
        if faltantes:
            raise NoSePuede("No veo disponibles estos campos: " + ", ".join(faltantes)
                            + ". Puede decir «qué campos puedo rellenar».")
        return confirmar(hwnd, titulo, campos, datos)

    def _guiar(self):
        hwnd, titulo, campos = self._activos()
        pendientes = list(campos)

        def pedir(indice, datos):
            if indice == len(pendientes):
                return confirmar(hwnd, titulo, campos, datos) if datos else Respuesta("No hay datos pendientes.")
            nombre = pendientes[indice]

            def contestar(comando):
                if comando in ("termina el formulario", "revisa lo dictado"):
                    return confirmar(hwnd, titulo, campos, datos) if datos else Respuesta("No hay datos pendientes.")
                if comando in ("salta", "siguiente", "salta este campo"):
                    return pedir(indice + 1, datos)
                entrada = re.fullmatch(r"^(?:pon|escribe) (?P<valor>.+)$", comando)
                if not entrada:
                    return None
                valor = Dictado(comando, self.oido()).grupo(entrada, "valor", signos=True)
                return pedir(indice + 1, {**datos, nombre: valor})

            return Respuesta(f"Campo «{campos[nombre]}». Diga «pon» y el valor, o diga «salta».",
                             al_contestar=contestar, fiable=False, dictado=True)

        return pedir(0, {})


def preparar(oficina, proyecto):
    carpeta = carpeta_proyecto(oficina, proyecto)
    ruta = carpeta / "Formulario.txt"
    if not ruta.is_file() or ruta.is_symlink() or ruta.resolve().parent != carpeta.resolve():
        os.startfile(carpeta)
        return "Coloque Formulario.txt en esa carpeta. Escriba el nombre de cada campo, dos puntos y su valor."
    datos = {}
    with ruta.open(encoding="utf-8-sig") as archivo:
        for numero, linea in enumerate(archivo, 1):
            if not linea.strip() or linea.lstrip().startswith("#"):
                continue
            etiqueta, separador, valor = linea.strip().partition(":")
            clave = normalizar(etiqueta)
            if not separador or not clave or clave in datos or not valor.strip():
                raise NoSePuede(f"Revise la línea {numero} de Formulario.txt.")
            datos[clave] = valor.strip()
    hwnd = pantalla.ventana_principal()
    if not hwnd:
        return "Abra el formulario y déjelo delante."
    titulo = sistema.titulo(hwnd)
    campos = pantalla.campos_de_formulario(hwnd)
    if not campos:
        return "No encuentro campos de texto vacíos y accesibles. Abra el formulario y deje los campos a la vista."
    encontrados = {clave: datos[clave] for clave in campos if clave in datos}
    faltan = [nombre for clave, nombre in campos.items() if clave not in encontrados]
    aviso = (" Me faltan los datos de " + ", ".join(faltan) + ".") if faltan else ""
    if not encontrados:
        return "No hay coincidencias entre los nombres de Formulario.txt y los campos visibles." + aviso
    return confirmar(hwnd, titulo, campos, encontrados, aviso)


def confirmar(hwnd, titulo, campos, encontrados, aviso=""):
    def rellenar():
        if pantalla.ventana_principal() != hwnd or sistema.titulo(hwnd) != titulo:
            return "La ventana cambió. Vuelva a pedirme que prepare el formulario."
        puestos = pantalla.campos_de_formulario(hwnd, encontrados)
        if puestos is None:
            return "El formulario cambió. Vuelva a pedirme que lo prepare."
        sin_verificar = [campos[clave] for clave in encontrados if clave not in puestos]
        detalle = (" Revise también " + ", ".join(sin_verificar) + ".") if sin_verificar else ""
        confirmados = "1 campo rellenado" if len(puestos) == 1 else f"{len(puestos)} campos rellenados"
        return f"He comprobado {confirmados}. Puede revisar el formulario." + aviso + detalle

    nombres = ", ".join(campos[clave] for clave in encontrados)
    return Respuesta(f"Puedo rellenar {nombres} en la ventana «{titulo}»." + aviso + " ¿Los relleno?",
                     si_acepta=Respuesta("Rellenando los campos.", accion=rellenar))

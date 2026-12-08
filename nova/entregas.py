"""Prepara paquetes de proyecto a partir de una lista de archivos."""

import os
import re
import shutil
import tempfile
from functools import partial
from pathlib import Path
from threading import Event
from zipfile import ZIP_DEFLATED, ZipFile

from comun import NoSePuede, Respuesta


def _version(ruta, pedido):
    if ruta.name.casefold() == pedido.name.casefold():
        return 0
    if ruta.suffix.casefold() == pedido.suffix.casefold():
        prefijo = re.escape(pedido.stem.casefold())
        coincidencia = re.fullmatch(prefijo + r"[ _-]+v([0-9]{1,9})", ruta.stem.casefold())
        if coincidencia:
            return int(coincidencia[1])
    return -1


def preparar(oficina, nombre, cancelar):
    from proyectos import carpeta_proyecto

    carpeta = carpeta_proyecto(oficina, nombre)
    lista = carpeta / "Entrega.txt"
    if not lista.is_file() or lista.resolve().parent != carpeta.resolve():
        os.startfile(carpeta)
        return "Ponga en el proyecto un archivo Entrega.txt con un nombre de archivo por línea, incluida la extensión."

    pedidos = {}
    for linea in lista.read_text(encoding="utf-8-sig").splitlines():
        nombre_archivo = linea.strip()
        if not nombre_archivo or nombre_archivo.startswith("#"):
            continue
        pedido = Path(nombre_archivo)
        if (re.search(r'[<>:"/\\|?*\x00-\x1f]', nombre_archivo) or pedido.is_reserved()
                or not pedido.suffix or pedido.suffix == "." or nombre_archivo.casefold() == "entrega.txt"):
            raise NoSePuede(f"Revise esta línea de Entrega.txt: {nombre_archivo}. Use solo el nombre y la extensión.")
        pedidos.setdefault(nombre_archivo.casefold(), pedido)
    if not pedidos:
        return "La lista Entrega.txt está vacía."

    archivos = [ruta for ruta in carpeta.iterdir()
                if ruta.is_file() and not ruta.is_symlink() and ruta != lista
                and ruta.resolve().parent == carpeta.resolve()]
    incluidos, faltan, dudas = {}, [], []
    for pedido in pedidos.values():
        opciones = [(version, ruta) for ruta in archivos if (version := _version(ruta, pedido)) >= 0]
        if not opciones:
            faltan.append(pedido.name)
            continue
        ultima = max(version for version, _ in opciones)
        finalistas = [ruta for version, ruta in opciones if version == ultima]
        if len(finalistas) > 1:
            dudas.append(f"{pedido.name}: " + ", ".join(sorted(ruta.name for ruta in finalistas)))
            continue
        incluidos[pedido.name] = finalistas[0]

    lineas = ["Archivos incluidos:", *(f"- {pedido}: {ruta.name}" for pedido, ruta in incluidos.items()),
              "", "Archivos que faltan:", *faltan, "", "Versiones que debe revisar:", *dudas]
    raiz = carpeta / "Entregas"
    if raiz.resolve().parent != carpeta.resolve() or raiz.is_symlink():
        raise NoSePuede("La carpeta Entregas apunta fuera del proyecto.")
    raiz.mkdir(exist_ok=True)
    temporal = Path(tempfile.mkdtemp(prefix=".preparando-", dir=raiz))
    salida = raiz / ("Entrega-" + temporal.name.rsplit("-", 1)[1])
    archivo_zip = f"{nombre}.zip"
    try:
        (temporal / "Revisión.txt").write_text("\n".join(lineas) + "\n", encoding="utf-8-sig")
        if incluidos:
            with ZipFile(temporal / archivo_zip, "w", compression=ZIP_DEFLATED) as paquete:
                for ruta in dict.fromkeys(incluidos.values()):
                    with ruta.open("rb") as origen, paquete.open(ruta.name, "w", force_zip64=True) as copia:
                        while bloque := origen.read(1024 * 1024):
                            if cancelar.is_set():
                                return None
                            copia.write(bloque)
        if cancelar.is_set():
            return None
        temporal.rename(salida)
    finally:
        if temporal.exists():
            shutil.rmtree(temporal)

    os.startfile(salida)
    resultado = (f"He preparado la entrega de {nombre} con {len(set(incluidos.values()))} archivos. "
                 if incluidos else "He dejado el informe de revisión en la carpeta de entregas. ")
    if faltan or dudas:
        return resultado + f"Faltan {len(faltan)} archivos y hay {len(dudas)} versiones por revisar."

    def contestar(frase):
        if frase == "no":
            return Respuesta("Tiene el paquete en la carpeta que he abierto.")
        if coincidencia := re.fullmatch(r"(?:prepara (?:el |un )?correo )?(?:para |a )(.+)", frase):
            contacto = oficina.correo.agenda.buscar(coincidencia[1])
            if not contacto:
                return Respuesta("No tengo el correo de esa persona.", al_contestar=contestar)
            from correo import abrir_borrador

            _, direccion = contacto
            return Respuesta(f"Adjunte {archivo_zip} desde la carpeta que he abierto. Cuando lo haya revisado, diga «envíalo».",
                             accion=partial(abrir_borrador, direccion, f"Entrega de {nombre}",
                                            f"Hola:\n\nLe envío la entrega de {nombre}.\n\nUn saludo."))
        return None

    return Respuesta(resultado + "Si quiere un borrador de correo, dígame para quién.", al_contestar=contestar)


def responder(oficina, comando):
    if comando in ("prepara la entrega", "preparame la entrega"):
        return Respuesta("¿De qué proyecto se trata?",
                         al_contestar=lambda nombre: responder(oficina, "prepara la entrega de " + nombre))
    if coincidencia := re.fullmatch(r"prepara(?:me)? la entrega (?:del proyecto |de la |de |del )(.+)", comando):
        cancelar = Event()
        return Respuesta("Preparando la entrega.", accion=lambda: preparar(oficina, coincidencia[1], cancelar),
                         antes="Revisando los archivos del proyecto.",
                         al_cortar=lambda: cancelar.set() or "Como desee.")

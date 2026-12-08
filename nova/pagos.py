"""Compara facturas archivadas con los cargos de un extracto local."""

import csv
import os
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from comun import NoSePuede, normalizar


def _importe(texto):
    if not re.fullmatch(r"[+-]?\d+(?:[.,]\d{1,2})?", (texto or "").strip()):
        raise ValueError()
    return Decimal(texto.strip().replace(",", "."))


def _extracto(ruta):
    with ruta.open(encoding="utf-8-sig", newline="") as archivo:
        cabecera = archivo.readline()
        archivo.seek(0)
        lector = csv.DictReader(archivo, delimiter=";" if ";" in cabecera else ",", strict=True)
        nombres = {normalizar(campo): campo for campo in lector.fieldnames or []}
        if not {"fecha", "importe", "moneda", "concepto"} <= nombres.keys():
            raise NoSePuede("El extracto necesita las columnas Fecha, Importe, Moneda y Concepto.")
        cargos = defaultdict(list)
        for fila in lector:
            linea = lector.line_num
            try:
                fecha = date.fromisoformat(fila[nombres["fecha"]])
                importe = _importe(fila[nombres["importe"]])
                moneda = fila[nombres["moneda"]].strip().upper()
                concepto = fila[nombres["concepto"]].strip()
                if not re.fullmatch(r"[A-Z]{3}", moneda):
                    raise ValueError()
            except (ValueError, TypeError, AttributeError) as error:
                raise NoSePuede(f"Revise la línea {linea} del extracto. La fecha debe estar en formato año-mes-día.") from error
            if importe < 0:
                cargos[moneda, -importe].append((fecha, concepto, linea))
        return cargos


def _celda(texto):
    texto = str(texto or "")
    return "'" + texto if texto.lstrip().startswith(("=", "+", "-", "@")) or texto.startswith(("\t", "\r", "\n")) else texto


def comprobar(oficina, mes, anio, cancelar):
    from oficina import publicar_archivo
    from proyectos import datos_factura

    periodo = f"{anio}-{mes:02}"
    carpeta = oficina._carpeta("Extractos")
    carpeta.mkdir(exist_ok=True, parents=True)
    ruta_extracto = carpeta / f"{periodo}.csv"
    if not ruta_extracto.is_file() or ruta_extracto.is_symlink() or ruta_extracto.resolve().parent != carpeta.resolve():
        os.startfile(carpeta)
        return f"Guarde el extracto como {periodo}.csv en la carpeta que he abierto."
    try:
        cargos = _extracto(ruta_extracto)
    except (UnicodeError, csv.Error) as error:
        raise NoSePuede("No he podido leer el extracto. Guárdelo como CSV en UTF-8.") from error

    filas = []
    for ruta in sorted(oficina._carpeta("Facturas archivadas").glob("*/*")):
        if cancelar.is_set():
            return None
        if ruta.is_symlink() or not ruta.is_file() or ruta.parent.is_symlink():
            continue
        fecha = proveedor = moneda = ""
        importe = None
        try:
            fecha, proveedor, total, moneda = datos_factura(ruta)
            dia = date.fromisoformat(fecha or "")
            if (dia.year, dia.month) != (anio, mes):
                continue
            importe = _importe(total)
        except (ValueError, OSError, ET.ParseError):
            if not (fecha or ruta.parent.name).startswith(periodo):
                continue
        coincidencias = []
        if importe is not None and importe > 0 and moneda:
            coincidencias = [cargo for cargo in cargos.get((moneda, importe), []) if cargo[0] >= dia]
        filas.append((ruta.name, fecha, proveedor, moneda, importe, coincidencias))
    if not filas:
        return "No he encontrado facturas archivadas de ese mes."

    usos = Counter(cargo[2] for *_, coincidencias in filas for cargo in coincidencias)
    resumen = Counter()
    ruta_salida = oficina._carpeta("Cierres") / f"Pagos {periodo} {uuid4().hex[:8]}.csv"

    def escribir(ruta):
        with ruta.open("w", newline="", encoding="utf-8-sig") as hoja:
            escritor = csv.writer(hoja, delimiter=";")
            escritor.writerow(["Factura", "Fecha", "Proveedor", "Moneda", "Importe", "Estado", "Cargos del extracto"])
            for nombre, fecha, proveedor, moneda, importe, coincidencias in filas:
                proveedor_normalizado = normalizar(proveedor or "")
                if (len(coincidencias) == 1 and usos[coincidencias[0][2]] == 1 and proveedor_normalizado
                        and f" {proveedor_normalizado} " in f" {normalizar(coincidencias[0][1])} "):
                    estado = "Coincidencia"
                elif coincidencias or importe is None or importe <= 0 or not moneda:
                    estado = "Revisar"
                else:
                    estado = "Sin cargo"
                resumen[estado] += 1
                cargos_texto = " | ".join(f"{dia} · {concepto} (línea {linea})" for dia, concepto, linea in coincidencias)
                escritor.writerow([_celda(campo) for campo in (nombre, fecha, proveedor, moneda, importe, estado, cargos_texto)])

    if cancelar.is_set():
        return None
    publicar_archivo(ruta_salida, escribir)
    os.startfile(ruta_salida)
    return (f"He cruzado las facturas con el extracto. {resumen['Coincidencia']} con coincidencia, "
            f"{resumen['Revisar']} para revisar y {resumen['Sin cargo']} sin cargo.")

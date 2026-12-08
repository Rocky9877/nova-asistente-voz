"""Lectura y edición local de documentos, PDF y hojas de cálculo."""

import csv
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal

from comun import NoSePuede, normalizar, numero_de


TEXTO = {".txt", ".md"}
HOJAS = {".xlsx", ".csv", ".tsv"}
DOCUMENTOS = TEXTO | HOJAS | {".docx", ".pdf"}


def _parrafos(objeto):
    yield from objeto.paragraphs
    for tabla in objeto.tables:
        vistos = set()
        for fila in tabla.rows:
            for celda in fila.cells:
                if celda._tc not in vistos:
                    vistos.add(celda._tc)
                    yield from _parrafos(celda)


def _csv(ruta):
    with ruta.open(encoding="utf-8-sig", newline="") as archivo:
        muestra = archivo.read(8192)
        archivo.seek(0)
        try:
            separador = "\t" if ruta.suffix.lower() == ".tsv" else csv.Sniffer().sniff(
                muestra, delimiters=",;\t").delimiter
        except csv.Error:
            separador = ","
        return list(csv.reader(archivo, delimiter=separador)), separador


def _hoja(libro, nombre):
    if not nombre:
        return libro.active
    candidatas = [hoja for hoja in libro if normalizar(hoja.title) == normalizar(nombre)]
    if len(candidatas) != 1:
        raise NoSePuede("Indique una pestaña única. Veo " + ", ".join(libro.sheetnames) + ".")
    return candidatas[0]


def _pdf(ruta):
    from pypdf import PdfReader

    lector = PdfReader(ruta)
    if lector.is_encrypted:
        raise NoSePuede("El PDF está protegido. Abra una copia sin contraseña para trabajar con ella.")
    return lector


def texto_archivo(ruta):
    extension = ruta.suffix.lower()
    if extension == ".pdf":
        return "\n".join(p.extract_text() or "" for p in _pdf(ruta).pages)
    if extension == ".docx":
        from docx import Document

        return "\n".join(p.text for p in _parrafos(Document(ruta)))
    if extension in TEXTO:
        return ruta.read_text(encoding="utf-8-sig")
    if extension in HOJAS:
        _, filas = leer_hoja(ruta, None)
        return "\n".join(" ".join(str(c) for c in fila if c is not None) for fila in filas)
    return ""


def _reemplazar_parrafo(parrafo, anterior, nuevo):
    # Conserva el estilo del primer fragmento y deja intactos los fragmentos ajenos al cambio.
    trozos = parrafo.runs
    texto = "".join(t.text for t in trozos)
    posiciones = []
    inicio = 0
    for trozo in trozos:
        posiciones.append((inicio, inicio + len(trozo.text), trozo))
        inicio += len(trozo.text)
    cambios = list(re.finditer(re.escape(anterior), texto, re.I))
    for cambio in reversed(cambios):
        primero = True
        for inicio, fin, trozo in posiciones:
            if inicio >= cambio.end() or fin <= cambio.start():
                continue
            izquierda = max(0, cambio.start() - inicio)
            derecha = min(fin, cambio.end()) - inicio
            trozo.text = trozo.text[:izquierda] + (nuevo if primero else "") + trozo.text[derecha:]
            primero = False
    return len(cambios)


def editar_texto(ruta, salida, anterior, nuevo):
    if ruta.suffix.lower() == ".docx":
        from docx import Document

        documento = Document(ruta)
        if anterior is None:
            documento.add_paragraph(nuevo)
            cantidad = 1
        else:
            cantidad = sum(_reemplazar_parrafo(p, anterior, nuevo) for p in _parrafos(documento))
        if cantidad:
            documento.save(salida)
    else:
        original = ruta.read_bytes()
        codificacion = "utf-8-sig" if original.startswith(b"\xef\xbb\xbf") else "utf-8"
        texto = original.decode(codificacion)
        if anterior is None:
            salto = "\r\n" if "\r\n" in texto else "\n"
            texto = texto + (salto if texto and not texto.endswith(("\n", "\r")) else "") + nuevo + salto
            cantidad = 1
        else:
            texto, cantidad = re.subn(re.escape(anterior), lambda _: nuevo, texto, flags=re.I)
        if cantidad:
            salida.write_bytes(texto.encode(codificacion))
    if not cantidad:
        raise NoSePuede("No encontré ese texto en el documento.")


def paginas_dichas(texto, cantidad):
    if texto in ("todas", "todas las paginas", "todo"):
        return list(range(cantidad))
    opciones = re.split(r"\s+(?:y|luego)\s+|\s*,\s*", texto)
    paginas = []
    for opcion in opciones:
        limites = re.split(r"\s+(?:a|hasta)\s+|-", opcion.removeprefix("de "), maxsplit=1)
        enteros = [numero_de(x) for x in limites]
        if any(n is None or not 1 <= n <= cantidad for n in enteros):
            raise NoSePuede(f"Indique páginas entre 1 y {cantidad}.")
        if len(enteros) == 1:
            paginas.append(enteros[0] - 1)
        else:
            a, b = enteros
            if a > b:
                raise NoSePuede("Diga primero la página inicial y luego la final del tramo.")
            paginas.extend(range(a - 1, b))
    return paginas


def editar_pdf(ruta, salida, operacion, seleccion):
    from pypdf import PdfWriter

    lector = _pdf(ruta)
    paginas = paginas_dichas(seleccion, len(lector.pages))
    if operacion == "gira":
        escritor = PdfWriter(clone_from=lector)
        for indice in set(paginas):
            escritor.pages[indice].rotate(90)
    else:
        escritor = PdfWriter()
        if operacion == "quita":
            excluidas = set(paginas)
            paginas = [i for i in range(len(lector.pages)) if i not in excluidas]
        if not paginas:
            raise NoSePuede("La copia debe conservar al menos una página.")
        escritor.append(lector, pages=paginas, import_outline=False)
    with salida.open("wb") as archivo:
        escritor.write(archivo)
    if len(_pdf(salida).pages) != (len(lector.pages) if operacion == "gira" else len(paginas)):
        raise NoSePuede("No pude comprobar las páginas de la copia.")


def unir_pdf(primero, segundo, salida):
    from pypdf import PdfWriter

    lectores = [_pdf(primero), _pdf(segundo)]
    escritor = PdfWriter()
    for lector in lectores:
        escritor.append(lector)
    with salida.open("wb") as archivo:
        escritor.write(archivo)
    if len(_pdf(salida).pages) != sum(len(lector.pages) for lector in lectores):
        raise NoSePuede("No pude comprobar todas las páginas del PDF unido.")


def _detalle_pdf(ruta):
    filas = []
    for pagina in _pdf(ruta).pages:
        texto = pagina.extract_text(extraction_mode="layout") or ""
        for linea in texto.splitlines():
            columnas = re.split(r"\s{2,}", linea.strip())
            if len(columnas) >= 2:
                filas.append(columnas)
    if not filas:
        raise NoSePuede("No encontré columnas de texto en el PDF. Funciona con tablas de texto seleccionable.")
    anchos = Counter(map(len, filas))
    if len(anchos) != 1:
        raise NoSePuede("Encontré filas con distinto número de columnas en el PDF. Necesito una tabla regular.")
    if len(filas) < 2:
        raise NoSePuede("Encontré solo una fila de datos en el PDF.")
    return [("Tabla del PDF", filas)]


def _datos_con_etiquetas(texto):
    """Convierte fichas con líneas como «Fecha: 05/11/2026» en una tabla."""
    campos = {}
    registros = []
    registro = {}
    for linea in texto.splitlines():
        etiqueta, separador, valor = linea.strip().partition(":")
        clave = normalizar(etiqueta)
        if not separador or not clave or len(etiqueta) > 40 or not valor.strip():
            if not linea.strip() and registro:
                registros.append(registro)
                registro = {}
            continue
        if clave in registro:
            registros.append(registro)
            registro = {}
        campos.setdefault(clave, etiqueta.strip())
        registro[clave] = valor.strip()
    if registro:
        registros.append(registro)
    if len(campos) < 2 or not registros or any(len(r) < 2 for r in registros):
        raise NoSePuede("Necesito una tabla regular o fichas con datos escritos como «Fecha: 05/11/2026».")
    return [("Datos", [list(campos.values()), *[[r.get(c, "") for c in campos] for r in registros]])]


def _tablas(ruta):
    extension = ruta.suffix.lower()
    if extension == ".pdf":
        try:
            return _detalle_pdf(ruta)
        except NoSePuede:
            return _datos_con_etiquetas(texto_archivo(ruta))
    if extension == ".docx":
        from docx import Document

        tablas = Document(ruta).tables
        if not tablas:
            return _datos_con_etiquetas(texto_archivo(ruta))
        return [(f"Tabla {i}", [[c.text for c in fila.cells] for fila in tabla.rows])
                for i, tabla in enumerate(tablas, 1)]
    if extension in TEXTO:
        filas, _ = _csv(ruta)
        if not filas or len(filas[0]) < 2 or any(len(f) != len(filas[0]) for f in filas if f):
            return _datos_con_etiquetas(texto_archivo(ruta))
        return [("Datos", [f for f in filas if f])]
    return [("Datos", leer_hoja(ruta, None)[1])]


def fecha_de(valor):
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    if isinstance(valor, str):
        for formato in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
            try:
                return datetime.strptime(valor.strip(), formato).date()
            except ValueError:
                continue
    return None


def numero(valor):
    if type(valor) in (int, float, Decimal):
        resultado = Decimal(str(valor))
        return resultado if resultado.is_finite() else None
    if not isinstance(valor, str):
        return None
    texto = valor.replace("\u00a0", " ").strip()
    if re.fullmatch(r"[+-]?(?:0|[1-9]\d*)(?:[.,]\d+)?", texto):
        return Decimal(texto.replace(",", "."))
    if re.fullmatch(r"[+-]?[1-9]\d{0,2}(?:\.\d{3})+,\d+", texto):
        return Decimal(texto.replace(".", "").replace(",", "."))
    return None


def _valor(valor):
    if not isinstance(valor, str):
        return valor
    if fecha := fecha_de(valor):
        return fecha
    n = numero(valor)
    if n is not None and len(n.as_tuple().digits) <= 15:
        return int(n) if n == n.to_integral_value() else float(n)
    return valor


def _poner(celda, valor):
    celda.value = valor
    if isinstance(valor, str):
        # Los datos de origen y dictados se guardan como texto aunque empiecen por igual.
        celda.data_type = "s"


def crear_excel(ruta, salida):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    libro = Workbook()
    libro.remove(libro.active)
    for nombre, filas in _tablas(ruta):
        hoja = libro.create_sheet(nombre)
        if not any(any(c not in ("", None) for c in f) for f in filas):
            continue
        anchos = defaultdict(int)
        for r, fila in enumerate(filas, 1):
            for c, valor in enumerate(fila, 1):
                celda = hoja.cell(r, c)
                _poner(celda, valor if r == 1 else _valor(valor))
                anchos[c] = max(anchos[c], min(45, len(str(valor or ""))))
                if r == 1:
                    celda.font = Font(bold=True, color="FFFFFF")
                    celda.fill = PatternFill("solid", fgColor="243B53")
        hoja.freeze_panes = "A2"
        hoja.auto_filter.ref = hoja.dimensions
        for c, ancho in anchos.items():
            hoja.column_dimensions[get_column_letter(c)].width = max(12, ancho + 3)
    libro.save(salida)


def leer_hoja(ruta, pestaña):
    if ruta.suffix.lower() in (".csv", ".tsv"):
        if pestaña:
            raise NoSePuede("Un archivo de texto separado por columnas tiene una sola tabla.")
        return ruta.stem, _csv(ruta)[0]
    from openpyxl import load_workbook

    libro = load_workbook(ruta, read_only=True, data_only=True)
    try:
        hoja = _hoja(libro, pestaña)
        return hoja.title, list(hoja.values)
    finally:
        libro.close()


def editar_celda(ruta, salida, pestaña, referencia, valor):
    from openpyxl import load_workbook
    from openpyxl.utils.cell import coordinate_to_tuple

    fila, columna = coordinate_to_tuple(referencia)
    if not 1 <= fila <= 1048576 or not 1 <= columna <= 16384:
        raise NoSePuede("La celda está fuera del rango de Excel.")
    if ruta.suffix.lower() == ".xlsx":
        libro = load_workbook(ruta)
        try:
            _poner(_hoja(libro, pestaña)[referencia], _valor(valor))
            libro.save(salida)
        finally:
            libro.close()
        return
    if pestaña:
        raise NoSePuede("Este archivo tiene una sola tabla.")
    filas, separador = _csv(ruta)
    if fila > len(filas) or columna > len(filas[fila - 1]):
        raise NoSePuede("Esa celda queda fuera de las columnas y filas que ya existen.")
    # Evita que una cadena dictada se convierta en fórmula al abrir el CSV en Excel.
    filas[fila - 1][columna - 1] = "'" + valor if valor.startswith(("=", "+", "-", "@")) and numero(valor) is None else valor
    with salida.open("w", encoding="utf-8-sig", newline="") as archivo:
        csv.writer(archivo, delimiter=separador).writerows(filas)


def resumen_mes(ruta, pestaña, año, mes):
    nombre, filas = leer_hoja(ruta, pestaña)
    encabezado = next((i for i, f in enumerate(filas[:20]) if any(
        normalizar(str(c or "")) in ("fecha", "dia", "date", "fecha de operacion", "fecha de pago", "fecha de factura")
        for c in f)), None)
    if encabezado is None:
        raise NoSePuede("Busque una pestaña con una columna llamada Fecha y dígame el nombre de esa pestaña.")
    etiquetas = [normalizar(str(c or "")) for c in filas[encabezado]]
    indices = [i for i, etiqueta in enumerate(etiquetas) if etiqueta in
               ("fecha", "dia", "date", "fecha de operacion", "fecha de pago", "fecha de factura")]
    if len(indices) != 1:
        raise NoSePuede("Encontré más de una columna de fecha. Deje una columna de fecha en la tabla que quiere resumir.")
    fecha = indices[0]
    moneda = next((i for i, c in enumerate(etiquetas) if c in ("moneda", "divisa", "currency")), None)
    categoria = next((i for i, c in enumerate(etiquetas) if c in ("categoria", "tipo", "concepto")), None)
    totales = defaultdict(Decimal)
    numeros = Counter()
    omitidos = Counter()
    categorias = Counter()
    filas_mes = sin_fecha = 0
    for fila in filas[encabezado + 1:]:
        if not any(c not in (None, "") for c in fila):
            continue
        dato = lambda i: fila[i] if i is not None and i < len(fila) else None
        dia = fecha_de(dato(fecha))
        if not dia:
            sin_fecha += 1
            continue
        if (dia.year, dia.month) != (año, mes):
            continue
        filas_mes += 1
        divisa = str(dato(moneda) or "").strip().upper()
        if dato(categoria):
            categorias[str(dato(categoria))] += 1
        for i, etiqueta in enumerate(etiquetas):
            if (i in (fecha, moneda, categoria) or not etiqueta or
                    re.search(r"\b(id|codigo|referencia|telefono|numero|porcentaje|tasa|descuento)\b", etiqueta)):
                continue
            valor_bruto = dato(i)
            divisa_valor = divisa
            if isinstance(valor_bruto, str):
                literal = re.fullmatch(r"\s*(EUR|USD|GBP|€|\$|£)?\s*(.+?)\s*(EUR|USD|GBP|€|\$|£)?\s*",
                                       valor_bruto, re.I)
                if literal and (literal[1] or literal[3]):
                    unidad = (literal[1] or literal[3]).upper()
                    explicita = {"€": "EUR", "$": "$", "£": "GBP"}.get(unidad, unidad)
                    if divisa and explicita != divisa and not (explicita == "$" and divisa.endswith("SD")):
                        omitidos[i] += 1
                        continue
                    divisa_valor = divisa or explicita
                    valor_bruto = literal[2]
            valor = numero(valor_bruto)
            if valor is None:
                omitidos[i] += 1
                continue
            totales[i, divisa_valor] += valor
            numeros[i] += 1
    detalle = [(str(filas[encabezado][i]), divisa, valor, omitidos[i])
               for (i, divisa), valor in totales.items() if numeros[i]]
    return nombre, filas_mes, sin_fecha, detalle, categorias

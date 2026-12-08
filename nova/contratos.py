"""Compara el texto de dos versiones de un contrato y enlaza las páginas."""

import os
from difflib import SequenceMatcher
from html import escape
from uuid import uuid4

from comun import NoSePuede


def _leer(ruta, cancelar):
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    lineas, paginas_sin_texto = [], []
    try:
        pdf = PdfReader(ruta)
        if pdf.is_encrypted:
            raise NoSePuede(f"{ruta.name} está protegido con contraseña.")
        for numero, pagina in enumerate(pdf.pages, 1):
            if cancelar.is_set():
                break
            texto = pagina.extract_text() or ""
            if not texto.strip():
                paginas_sin_texto.append(numero)
            for renglon in texto.splitlines():
                limpio = " ".join(renglon.split())
                if limpio:
                    lineas.append((limpio, numero))
    except (OSError, PdfReadError) as error:
        raise NoSePuede(f"No he podido leer {ruta.name}.") from error
    return lineas, paginas_sin_texto


def _bloque(lineas, ruta):
    return "".join(f'<p><a href="{escape(ruta.as_uri())}#page={pagina}">Pág. {pagina}</a> '
                   f'{escape(texto)}</p>' for texto, pagina in lineas) or "<p>Sin texto en esta versión.</p>"


def comparar(oficina, proyecto, cancelar):
    from oficina import publicar_archivo
    from proyectos import carpeta_proyecto

    carpeta = carpeta_proyecto(oficina, proyecto)
    anterior = carpeta / "Contrato anterior.pdf"
    actual = carpeta / "Contrato actual.pdf"
    if any(not ruta.is_file() or ruta.is_symlink() or ruta.resolve().parent != carpeta.resolve()
           for ruta in (anterior, actual)):
        os.startfile(carpeta)
        return "Coloque aquí Contrato anterior.pdf y Contrato actual.pdf."
    viejas, vacias_antes = _leer(anterior, cancelar)
    nuevas, vacias_ahora = _leer(actual, cancelar)
    if cancelar.is_set():
        return None
    if not viejas or not nuevas:
        return "Uno de los contratos carece de texto seleccionable. Necesito dos PDF con texto."

    comparador = SequenceMatcher(None, [texto for texto, _ in viejas], [texto for texto, _ in nuevas])
    filas = []
    for operacion, desde_a, hasta_a, desde_b, hasta_b in comparador.get_opcodes():
        if cancelar.is_set():
            return None
        if operacion != "equal":
            filas.append(f"<tr><td>{_bloque(viejas[desde_a:hasta_a], anterior)}</td>"
                         f"<td>{_bloque(nuevas[desde_b:hasta_b], actual)}</td></tr>")
    cantidad = len(filas)
    avisos = "".join(f"<p>Páginas sin texto en {ruta.name}: {', '.join(map(str, vacias))}.</p>"
                     for ruta, vacias in ((anterior, vacias_antes), (actual, vacias_ahora)) if vacias)
    informe = (f'<!doctype html><html lang="es"><meta charset="utf-8"><title>Comparación de contratos</title>'
               '<style>body{font:1rem system-ui;max-width:76rem;margin:2rem auto;padding:0 1rem}'
               'table{width:100%;border-collapse:collapse;table-layout:fixed}td,th{border:1px solid #aaa;'
               'padding:.6rem;vertical-align:top;overflow-wrap:anywhere}p{margin:.4rem 0}</style>'
               f"<h1>Comparación de contratos · {escape(proyecto)}</h1><p>{cantidad} bloques con cambios de texto.</p>"
               f"{avisos}<table><thead><tr><th>Anterior</th><th>Actual</th></tr></thead>"
               f"<tbody>{''.join(filas)}</tbody></table></html>")
    ruta = carpeta / f"Comparación {uuid4().hex[:8]}.html"
    if cancelar.is_set():
        return None
    publicar_archivo(ruta, lambda temporal: temporal.write_text(informe, encoding="utf-8"))
    os.startfile(ruta)
    bloques = "1 bloque" if cantidad == 1 else f"{cantidad} bloques"
    return (f"He encontrado {bloques} de texto con cambios. Tiene las dos versiones y sus páginas en el informe."
            + (" Algunas páginas no tenían texto seleccionable." if avisos else ""))

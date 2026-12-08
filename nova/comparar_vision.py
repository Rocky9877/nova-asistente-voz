r"""Compara dos modelos de NVIDIA con imágenes, voz y vídeos sintéticos.

Desde nova: .venv\Scripts\python.exe comparar_vision.py
Use --en-seco para comprobar la generación y la evaluación sin llamar a NVIDIA.
"""

import argparse
import base64
import json
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
import time
import unicodedata
import wave
from collections import defaultdict
from dataclasses import dataclass


ANCHO, ALTO = 960, 540
REJILLA = 1000
FONDO = "#EDF2F9"
BLANCO = "#FFFFFF"
TEXTO = "#162843"
SECUNDARIO = "#49617F"
AZUL = "#2357B2"
TURQUESA = "#037C71"
ROJO = "#AF3555"

DIBUJAR = r"""
Add-Type -AssemblyName System.Drawing
$datos = Get-Content -LiteralPath $env:NOVA_COMPARACION_DATOS -Encoding UTF8 -Raw |
    ConvertFrom-Json
foreach ($escena in $datos) {
    $imagen = [Drawing.Bitmap]::new($escena.ancho, $escena.alto)
    $lienzo = [Drawing.Graphics]::FromImage($imagen)
    try {
        $lienzo.SmoothingMode = 'AntiAlias'
        $lienzo.TextRenderingHint = 'AntiAliasGridFit'
        foreach ($elemento in $escena.elementos) {
            $color = [Drawing.ColorTranslator]::FromHtml($elemento.color)
            $pincel = [Drawing.SolidBrush]::new($color)
            try {
                $x = [int]$elemento.x
                $y = [int]$elemento.y
                switch ($elemento.tipo) {
                    'rectangulo' {
                        $lienzo.FillRectangle($pincel, $x, $y, [int]$elemento.w, [int]$elemento.h)
                    }
                    'circulo' {
                        $lienzo.FillEllipse($pincel, $x, $y, [int]$elemento.w, [int]$elemento.h)
                    }
                    'triangulo' {
                        $w = [int]$elemento.w
                        $h = [int]$elemento.h
                        $puntos = [Drawing.Point[]]@(
                            [Drawing.Point]::new(($x + $w / 2), $y),
                            [Drawing.Point]::new($x, ($y + $h)),
                            [Drawing.Point]::new(($x + $w), ($y + $h))
                        )
                        $lienzo.FillPolygon($pincel, $puntos)
                    }
                    'texto' {
                        $estilo = [Drawing.FontStyle]$elemento.estilo
                        $fuente = [Drawing.Font]::new(
                            'Segoe UI', [float]$elemento.tamano, $estilo, 'Pixel')
                        try {
                            $lienzo.DrawString($elemento.texto, $fuente, $pincel, [float]$x, [float]$y)
                        } finally {
                            $fuente.Dispose()
                        }
                    }
                }
            } finally {
                $pincel.Dispose()
            }
        }
        $imagen.Save($escena.archivo, [Drawing.Imaging.ImageFormat]::Png)
    } finally {
        $lienzo.Dispose()
        $imagen.Dispose()
    }
}
"""

@dataclass(frozen=True)
class Caja:
    x: int
    y: int
    w: int
    h: int

    def contiene(self, x, y):
        x = x * ANCHO / REJILLA
        y = y * ALTO / REJILLA
        return self.x <= x < self.x + self.w and self.y <= y < self.y + self.h


@dataclass
class Imagen:
    archivo: Path
    elementos: list

    def forma(self, tipo, caja, color):
        self.elementos.append(dict(tipo=tipo, color=color, **vars(caja)))

    def rectangulo(self, x, y, w, h, color):
        self.forma("rectangulo", Caja(x, y, w, h), color)

    def texto(self, x, y, texto, tamano=22, color=TEXTO, negrita=False):
        self.elementos.append(dict(tipo="texto", color=color, x=x, y=y, texto=texto,
                                   tamano=tamano, estilo="Bold" if negrita else "Regular"))

    def guardar_como(self):
        return dict(archivo=str(self.archivo), ancho=ANCHO, alto=ALTO, elementos=self.elementos)


@dataclass(frozen=True)
class Caso:
    nombre: str
    criterio: str
    tarea: str
    datos: bytes
    mime: str
    pregunta: str
    esperado: dict | Caja


@dataclass(frozen=True)
class Resultado:
    caso: Caso
    segundos: float
    aciertos: tuple[str, ...] = ()
    fallos: tuple[str, ...] = ()
    error: str = ""


def crear_biblioteca(carpeta):
    imagen = Imagen(carpeta / "biblioteca.png", [])
    referencia = "Ref. Órbita-7Q2 / 04"
    imagen.rectangulo(0, 0, ANCHO, ALTO, FONDO)
    imagen.rectangulo(0, 0, ANCHO, 64, "#1E3356")
    imagen.texto(24, 15, "Biblioteca del taller", 29, BLANCO, True)
    imagen.rectangulo(0, 64, 190, ALTO - 64, "#DDE7F7")
    imagen.rectangulo(8, 145, 172, 44, "#BAD0F3")
    for i, etiqueta in enumerate(("Inicio", "Documentos", "Compartidos")):
        imagen.texto(23, 100 + 52 * i, etiqueta, 22, TEXTO, etiqueta == "Documentos")
    imagen.texto(217, 91, "Carpeta de junio", 30, TEXTO, True)
    imagen.texto(217, 141, referencia, 24)
    imagen.texto(219, 199, "Estado", 19, SECUNDARIO)
    imagen.texto(304, 199, "Nombre del archivo", 19, SECUNDARIO)
    imagen.texto(687, 199, "Acciones", 19, SECUNDARIO)

    filas = (
        ("Inventario.ods", TURQUESA),
        ("Acta-de-junio.pdf", ROJO),
        ("Croquis_final.svg", TURQUESA),
        ("Archivo.zip", ROJO),
    )
    for indice, (nombre, color) in enumerate(filas):
        y = 229 + 67 * indice
        imagen.rectangulo(208, y, 726, 62, BLANCO)
        imagen.forma("circulo", Caja(239, y + 20, 22, 22), color)
        imagen.texto(304, y + 16, nombre, 25, TEXTO, True)
        imagen.rectangulo(688, y + 11, 120, 40, AZUL)
        imagen.texto(722, y + 17, "Abrir", 21, BLANCO, True)
    caja = Caja(688, 229 + 2 * 67 + 11, 120, 40)
    return imagen, referencia, caja


def crear_agenda(carpeta):
    imagen = Imagen(carpeta / "agenda.png", [])
    referencia = "Sesión Ícaro_B8 / 09:05"
    imagen.rectangulo(0, 0, ANCHO, ALTO, FONDO)
    imagen.rectangulo(0, 0, ANCHO, 70, "#173C47")
    imagen.texto(28, 16, "Agenda semanal", 31, BLANCO, True)
    imagen.texto(27, 96, referencia, 25, TEXTO, True)
    dias = ("Lunes", "Martes", "Miércoles", "Jueves")
    for col, dia in enumerate(dias):
        imagen.texto(142 + 197 * col, 157, dia, 21, SECUNDARIO, True)
    citas = {
        (0, 0): ("Arranque", TURQUESA),
        (1, 0): ("Revisión", AZUL),
        (1, 1): ("Pruebas", TURQUESA),
        (2, 1): ("Almuerzo", ROJO),
        (0, 2): ("Llamada", AZUL),
        (2, 2): ("Cierre", TURQUESA),
        (3, 0): ("Archivo", ROJO),
        (3, 2): ("Bloque libre", AZUL),
    }
    for fila, hora in enumerate(("09:00", "11:00", "13:00")):
        y = 192 + 99 * fila
        imagen.texto(28, y + 27, hora, 22, SECUNDARIO)
        for col in range(len(dias)):
            x = 119 + 197 * col
            imagen.rectangulo(x, y, 192, 91, BLANCO)
            if (col, fila) in citas:
                titulo, color = citas[col, fila]
                imagen.rectangulo(x + 8, y + 15, 174, 60, color)
                imagen.texto(x + 21, y + 30, titulo, 23, BLANCO, True)
    caja = Caja(119 + 197 + 8, 192 + 99 + 15, 174, 60)
    return imagen, referencia, caja


def powershell(carpeta, guion, datos):
    archivo = carpeta / "datos.json"
    archivo.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    env = dict(os.environ, NOVA_COMPARACION_DATOS=str(archivo))
    comando = "$ErrorActionPreference = 'Stop'\n" + guion
    codificado = base64.b64encode(comando.encode("utf-16-le")).decode("ascii")
    return ejecutar(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", codificado],
        "Windows PowerShell", env=env,
    )


def ejecutar(argumentos, programa, **opciones):
    try:
        resultado = subprocess.run(
            argumentos, capture_output=True, timeout=30, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **opciones,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"No se pudo ejecutar {programa} ({type(exc).__name__}).") from None
    if resultado.returncode:
        raise RuntimeError(f"{programa} no pudo generar la muestra (código {resultado.returncode}).")
    return resultado.stdout.decode("utf-8", errors="replace").strip()


def dibujar(carpeta, *imagenes):
    powershell(carpeta, DIBUJAR, [imagen.guardar_como() for imagen in imagenes])


def casos_visuales(carpeta):
    biblioteca, referencia_biblioteca, boton_abrir = crear_biblioteca(carpeta)
    agenda, referencia_agenda, cita_pruebas = crear_agenda(carpeta)
    dibujar(carpeta, biblioteca, agenda)
    opciones = (
        "¿Qué tipo de interfaz se muestra? Use una categoría entre "
        "gestor de archivos, calendario, hoja de cálculo y reproductor multimedia. "
        'Devuelva {"tipo":"categoría"}.'
    )
    coordenadas = (
        f"Use coordenadas normalizadas de 0 a {REJILLA} para la imagen completa, "
        f"donde 0 es el borde izquierdo o superior y {REJILLA} el borde derecho o inferior. "
        'Devuelva {"x":entero,"y":entero}.'
    )
    escenas = (
        (biblioteca, "Carpeta de junio", referencia_biblioteca, "gestor de archivos", boton_abrir,
         "¿Cuál es el centro del botón Abrir de la fila Croquis_final.svg?",
         "¿Qué archivo que aparece debajo de Croquis_final.svg comparte el color del "
         "círculo de estado con el archivo justo encima de Croquis_final.svg?", "Archivo.zip"),
        (agenda, "Agenda semanal", referencia_agenda, "calendario", cita_pruebas,
         "¿Cuál es el centro de la tarjeta de la cita Pruebas?",
         "¿Qué cita está en la misma columna que Revisión y una fila inmediatamente debajo?",
         "Pruebas"),
    )
    for imagen, titulo, referencia, tipo, caja, localizacion, relacion, respuesta in escenas:
        datos = imagen.archivo.read_bytes()
        nombre = imagen.archivo.stem
        pruebas = (
            ("reconocimiento", "rapida", opciones, {"tipo": tipo}),
            ("OCR exacto", "rapida",
             f'Transcriba solo la línea entre el título «{titulo}» y la tabla. '
             'Devuelva {"texto":"línea literal"}.',
             {"texto": referencia}),
            ("localización", "localizar", f"{localizacion} {coordenadas}", caja),
            ("relación visual", "razonar", f'{relacion} Devuelva {{"texto":"nombre literal"}}.',
             {"texto": respuesta}),
        )
        for criterio, tarea, pregunta, esperado in pruebas:
            yield Caso(nombre, criterio, tarea, datos, "image/png", pregunta, esperado)


def crear_fotograma(carpeta, momento, forma, color, codigo):
    imagen = Imagen(carpeta / f"{momento}.png", [])
    imagen.rectangulo(0, 0, ANCHO, ALTO, "#1B2C46")
    imagen.rectangulo(165, 42, 630, 448, BLANCO)
    imagen.forma(forma, Caja(346, 91, 268, 268), color)
    imagen.texto(394, 396, codigo, 58, TEXTO, True)
    return imagen


def casos_medios(carpeta):
    from piper_tts import PiperVoice, SynthesisConfig
    from voz import VOCES_PIPER, _buscar_modelo_piper

    audio = carpeta / "aviso.wav"
    pista = carpeta / "pista.wav"
    modelo, hablante, _ = VOCES_PIPER["davefx"]
    ruta = _buscar_modelo_piper(modelo)
    if ruta is None:
        raise RuntimeError(f"No está instalada la voz de Piper {modelo}.")
    voz = PiperVoice.load(ruta)
    ajustes = SynthesisConfig(speaker_id=hablante, noise_scale=0.0, noise_w_scale=0.0,
                               sentence_silence=0.20)
    muestras = (
        (audio, "La palabra de control es albahaca. El número asignado es treinta y siete."),
        (pista, "Escuche con atención. La palabra de control es membrillo."),
    )
    for archivo, texto in muestras:
        original = carpeta / "piper.wav"
        with wave.open(str(original), "wb") as wav:
            voz.synthesize_wav(texto, wav, syn_config=ajustes)
        ejecutar(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(original),
                  "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(archivo)], "FFmpeg")
    inicial = crear_fotograma(carpeta, "inicial", "circulo", TURQUESA, "N4H2")
    final = crear_fotograma(carpeta, "final", "triangulo", ROJO, "J6V8")
    dibujar(carpeta, inicial, final)
    with wave.open(str(pista), "rb") as wav:
        duracion = wav.getnframes() / wav.getframerate()
    fps = 4
    cuadros = max(8, int(duracion * fps) + 2)
    for indice in range(cuadros):
        imagen = inicial if indice < cuadros // 2 else final
        shutil.copyfile(imagen.archivo, carpeta / f"cuadro-{indice:03}.png")
    video = carpeta / "senal.mp4"
    ejecutar(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-framerate", str(fps), "-i",
         str(carpeta / "cuadro-%03d.png"), "-i", str(pista), "-map", "0:v:0", "-map", "1:a:0",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "27", "-c:a", "aac",
         "-map_metadata", "-1", "-shortest", "-movflags", "+faststart", str(video)], "FFmpeg",
    )
    return (
        Caso("aviso", "audio", "audio", audio.read_bytes(), "audio/wav",
             "Escuche el audio. ¿Qué palabra de control y qué número asignado se oyen? "
             'Conserve el idioma de la palabra. Devuelva {"palabra":"palabra","numero":entero}.',
             {"palabra": "albahaca", "numero": 37}),
        Caso("señal", "vídeo con sonido", "video_con_sonido", video.read_bytes(), "video/mp4",
             "Mire el vídeo y escuche su sonido. Indique las formas geométricas al inicio "
             "y al final en español, el código que se ve al final y la palabra de control "
             'que se oye en su idioma original. Devuelva {"forma_inicial":"forma",'
             '"forma_final":"forma","codigo_final":"código","palabra":"palabra"}.',
             {"forma_inicial": "círculo", "forma_final": "triángulo", "codigo_final": "J6V8",
              "palabra": "membrillo"}),
    )


def sin_tildes(texto):
    return "".join(letra for letra in unicodedata.normalize("NFD", texto)
                   if not unicodedata.combining(letra)).strip().casefold()


def evaluar(caso, texto):
    texto = texto.strip()
    bloque = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", texto, re.DOTALL | re.IGNORECASE)
    try:
        respuesta = json.loads(bloque[1] if bloque else texto)
    except json.JSONDecodeError:
        return (), ("respuesta fuera de JSON",)
    if not isinstance(respuesta, dict):
        return (), ("respuesta fuera de JSON",)
    if isinstance(caso.esperado, Caja):
        x, y = respuesta.get("x"), respuesta.get("y")
        if type(x) is int and type(y) is int and caso.esperado.contiene(x, y):
            return ("punto dentro del control",), ()
        return (), ("punto fuera del control o inválido",)

    aciertos, fallos = [], []
    for campo, valor in caso.esperado.items():
        recibido = respuesta.get(campo)
        if campo in ("tipo", "forma_inicial", "forma_final", "palabra") and isinstance(recibido, str):
            recibido, valor = sin_tildes(recibido), sin_tildes(valor)
        nombre = f"{campo}={caso.esperado[campo]!r}"
        if type(recibido) is type(valor) and recibido == valor:
            aciertos.append(nombre)
        else:
            fallos.append(nombre)
    return tuple(aciertos), tuple(fallos)


def comprobar_en_seco(casos):
    for caso in casos:
        esperado = caso.esperado
        if isinstance(esperado, Caja):
            correcto = {
                "x": round((esperado.x + esperado.w / 2) * REJILLA / ANCHO),
                "y": round((esperado.y + esperado.h / 2) * REJILLA / ALTO),
            }
            incorrecto = {"x": 0, "y": 0}
        else:
            correcto = esperado
            incorrecto = dict.fromkeys(esperado, "valor incorrecto")
        assert evaluar(caso, json.dumps(correcto))[1] == ()
        assert evaluar(caso, json.dumps(incorrecto))[1]
        assert evaluar(caso, "sin JSON")[1]
        firma = {"image/png": b"\x89PNG\r\n\x1a\n", "audio/wav": b"RIFF", "video/mp4": b"ftyp"}
        inicio = 4 if caso.mime == "video/mp4" else 0
        assert caso.datos[inicio:].startswith(firma[caso.mime])
        print(f"OK | {caso.nombre} | {caso.criterio} | {len(caso.datos) / 1024:.1f} KiB")


def medir(caso, modelo, analizar, error_previsto):
    inicio = time.perf_counter()
    try:
        texto = analizar(
            f"{caso.pregunta} Responda únicamente con el objeto JSON, sin explicaciones.",
            caso.datos, caso.mime, tarea=caso.tarea, modelo=modelo, verificar=True,
        )
    except error_previsto as exc:
        return Resultado(caso, time.perf_counter() - inicio, error=str(exc) or "sin respuesta")
    segundos = time.perf_counter() - inicio
    aciertos, fallos = evaluar(caso, texto)
    return Resultado(caso, segundos, aciertos, fallos)


def comparar(visuales, medios):
    from comun import NoSePuede
    from vision_nvidia import NANO_OMNI, SUPER_VL, analizar

    totales = defaultdict(list)
    for caso in (*visuales, *medios):
        modelos = (SUPER_VL, NANO_OMNI) if caso.mime == "image/png" else (NANO_OMNI,)
        for modelo in modelos:
            prefijo = f"{modelo} | {caso.nombre} | {caso.criterio}"
            print(f"{prefijo} | consultando…", flush=True)
            resultado = medir(caso, modelo, analizar, NoSePuede)
            totales[modelo, caso.criterio].append(resultado)
            if resultado.error:
                detalle = f"ERROR ({resultado.error})"
            elif resultado.fallos:
                detalle = "FALLO | sin acertar " + ", ".join(resultado.fallos)
            else:
                detalle = "OK | " + ", ".join(resultado.aciertos)
            print(f"{prefijo} | {resultado.segundos:.2f} s | {detalle}", flush=True)

    print("\nResumen por modelo y criterio")
    for (modelo, criterio), resultados in totales.items():
        recibidos = [r for r in resultados if not r.error]
        correctos = sum(not r.fallos for r in recibidos)
        mediana = f"{median(r.segundos for r in recibidos):.2f} s" if recibidos else "sin respuesta"
        errores = len(resultados) - len(recibidos)
        print(f"{modelo} | {criterio} | {correctos}/{len(resultados)} casos completos | "
              f"mediana {mediana} | {errores} errores")
    return 0 if all(not r.error and not r.fallos for grupo in totales.values() for r in grupo) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--solo-visual", action="store_true", help="Probar ambos modelos con PNG.")
    grupo.add_argument("--solo-medios", action="store_true", help="Probar Nano Omni con WAV y MP4.")
    parser.add_argument("--en-seco", action="store_true", help="Generar y comprobar sin conexión.")
    args = parser.parse_args()
    try:
        with TemporaryDirectory(prefix="nova-comparar-vision-") as temporal:
            carpeta = Path(temporal)
            visuales = () if args.solo_medios else tuple(casos_visuales(carpeta))
            medios = () if args.solo_visual else casos_medios(carpeta)
            if args.en_seco:
                comprobar_en_seco((*visuales, *medios))
                return 0
            return comparar(visuales, medios)
    except RuntimeError as exc:
        print(exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

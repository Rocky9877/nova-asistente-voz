r"""Compara Whisper local y Parakeet con WAV sintéticos creados en memoria.

Desde nova: .venv\Scripts\python.exe comparar_oido.py
El motor NVIDIA recibe solamente estas frases de prueba por internet.
"""

import argparse
import io
import math
import re
import sys
import time
import wave
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from statistics import median

import numpy as np
from piper_tts import PiperVoice, SynthesisConfig
from scipy.signal import resample_poly

import nube
from cifras import en_palabras
from comun import normalizar
from main import cargar_config, cargar_transcriptor
from oido_nvidia import ESPERA, MODELO, OidoNvidia
from voz import VOCES_PIPER, _buscar_modelo_piper


TASA = 16000
VOCES = (("davefx", 1.0), ("sharvard mujer", 0.9))


@dataclass(frozen=True)
class Caso:
    nombre: str
    trozos: tuple[str, ...]
    indicios: tuple[tuple[str, str], ...]
    pausa: float = 0.45

    @property
    def referencia(self):
        return " ".join(self.trozos)


CASOS = (
    Caso("nombre y aplicación", ("Nova, abre Classroom.",),
         (("llamada", r"^nova\b"), ("abrir Classroom", r"\babre classroom\b"))),
    Caso("dos aplicaciones", ("Nova, no abras Spotify. Abre YouTube.",),
         (("rechazo de Spotify", r"\bno abras spotify\b"), ("abrir YouTube", r"\babre youtube\b"))),
    Caso("borrador", ("Nova, no lo publiques.", "Guárdalo como borrador para Carmen.",),
         (("negar publicación", r"\bno lo publiques\b"), ("borrador y nombre", r"\bborrador para carmen\b")), 0.65),
    Caso("rectificación", ("Nova, pon un temporizador de doce minutos.", "Perdón, de diecisiete minutos.",),
         (("primera cantidad", r"\btemporizador de doce minutos\b"),
          ("cantidad corregida", r"\bperdon de diecisiete minutos\b"))),
    Caso("hora", ("Nova, recuérdame llamar a Ainhoa a las siete y media de la tarde.",),
         (("llamar a Ainhoa", r"\bllamar a ainhoa\b"), ("hora", r"\bsiete y media de la tarde\b"))),
    Caso("brillo indirecto", ("Oye, Nova, entre el reflejo y lo fuerte que está esto me estoy dejando los ojos.",),
         (("llamada intercalada", r"\bnova\b"), ("reflejo", r"\breflejo\b"),
          ("molestia", r"\bdejando los ojos\b"))),
    Caso("búsqueda interrumpida", ("Nova, busca lo que te dije del documento, el de", "Zaragoza, sobre las ayudas del alquiler.",),
         (("buscar documento", r"\bbusca\b.*\bdocumento\b"), ("ciudad", r"\bzaragoza\b"),
          ("tema", r"\bayudas del alquiler\b")), 0.70),
    Caso("correo informal", ("Mira, Nova, lo de Álvaro, pues eso, dile", "que llegaré veinte minutos tarde, pero sin enviarlo aún.",),
         (("nombre", r"\balvaro\b"), ("retraso", r"\bveinte minutos tarde\b"),
          ("aplazar el envío", r"\bsin enviarlo aun\b")), 0.60),
    Caso("archivo ambiguo", ("Nova, era el informe de febrero, el de Inés, y déjame ver primero qué pone, porfa.",),
         (("archivo y mes", r"\binforme de febrero\b"), ("nombre", r"\bines\b"),
          ("ver antes", r"\bver primero que pone\b"))),
    Caso("porcentaje", ("No lo pongas al ochenta por ciento. Déjalo al treinta y cinco por ciento.",),
         (("nivel rechazado", r"\bno lo pongas al ochenta por ciento\b"),
          ("nivel elegido", r"\bdejalo al treinta y cinco por ciento\b"))),
    Caso("parecido al nombre", ("No va a llegar a tiempo. Deja el abrigo en la entrada.",),
         (("sin falsa llamada", r"^(?!.*\bnova\b)"), ("no va", r"\bno va a llegar\b"))),
    Caso("sin llamada", ("Alicia dijo que la nueva cafetera no sirve para cápsulas.",),
         (("sin falsa llamada", r"^(?!.*\bnova\b)"), ("negación", r"\bno sirve para capsulas\b"))),
    Caso("orden de dos pasos", ("Nova, antes de cerrar Excel, guarda la hoja de ventas con el nombre resumen de junio.",),
         (("orden de los pasos", r"\bantes de cerrar excel guarda\b"), ("hoja", r"\bhoja de ventas\b"),
          ("nombre nuevo", r"\bresumen de junio\b"))),
)


@dataclass(frozen=True)
class Grabacion:
    caso: Caso
    voz: str
    pcm: bytes


@dataclass(frozen=True)
class Resultado:
    texto: str
    segundos: float
    fallo: str = ""


def sintetizar(voz, ajustes, texto):
    # La misma pronunciación de «Nova» que usa Piper en el asistente.
    texto = re.sub(r"\bNova\b([,;:.!?]*)", r"[[ nˈoba\1 ]]", texto)
    wav = io.BytesIO()
    with wave.open(wav, "wb") as salida:
        voz.synthesize_wav(texto, salida, syn_config=ajustes)
    wav.seek(0)
    with wave.open(wav, "rb") as entrada:
        if (entrada.getnchannels(), entrada.getsampwidth()) != (1, 2):
            raise ValueError("El WAV de Piper debe ser mono y de 16 bits.")
        tasa = entrada.getframerate()
        muestras = np.frombuffer(entrada.readframes(entrada.getnframes()), dtype="<i2")
    divisor = math.gcd(tasa, TASA)
    pcm = resample_poly(muestras.astype(np.float32), TASA // divisor, tasa // divisor)
    return np.clip(np.rint(pcm), -32768, 32767).astype("<i2").tobytes()


def silencio(segundos):
    return bytes(round(segundos * TASA) * 2)


def crear_grabaciones():
    for nombre, velocidad in VOCES:
        archivo, hablante, _ = VOCES_PIPER[nombre]
        ruta = _buscar_modelo_piper(archivo)
        if ruta is None:
            raise FileNotFoundError(f"Falta la voz local de Piper {archivo}.")
        voz = PiperVoice.load(ruta)
        ajustes = SynthesisConfig(speaker_id=hablante, length_scale=1 / velocidad,
                                  noise_scale=0.0, noise_w_scale=0.0, sentence_silence=0.15)
        for caso in CASOS:
            trozos = [sintetizar(voz, ajustes, texto) for texto in caso.trozos]
            pcm = silencio(0.15) + silencio(caso.pausa).join(trozos) + silencio(0.35)
            yield Grabacion(caso, nombre, pcm)


def normalizar_transcripcion(texto):
    return normalizar(en_palabras(texto))


def distancia(referencia, transcripcion):
    """Menor número de palabras que hay que añadir, quitar o sustituir."""
    anterior = list(range(len(transcripcion) + 1))
    for i, correcta in enumerate(referencia, 1):
        fila = [i]
        for j, oida in enumerate(transcripcion, 1):
            fila.append(min(anterior[j] + 1, fila[j - 1] + 1, anterior[j - 1] + (correcta != oida)))
        anterior = fila
    return anterior[-1]


def medir_whisper(grabaciones, config):
    inicio = time.perf_counter()
    motor = cargar_transcriptor(config)
    if motor is None:
        print("Whisper local no disponible.")
        return [Resultado("", 0.0, "modelo no disponible") for _ in grabaciones]
    print(f"Whisper {config['transcriptor_preciso']}, carga en {time.perf_counter() - inicio:.2f} s.")
    resultados = []
    for grabacion in grabaciones:
        inicio = time.perf_counter()
        try:
            texto = motor.transcribir(grabacion.pcm, TASA) or ""
            resultados.append(Resultado(texto, time.perf_counter() - inicio))
        except Exception as error:
            resultados.append(Resultado("", time.perf_counter() - inicio, type(error).__name__))
    return resultados


def medir_nvidia(grabaciones, espera):
    clave = nube.clave_de("nvidia")
    if not clave:
        print("Falta la clave de NVIDIA.")
        return [Resultado("", 0.0, "sin clave") for _ in grabaciones]
    print(f"{MODELO} es-ES por gRPC, espera máxima de {espera:g} s por petición.")
    motor = OidoNvidia(clave, espera=espera)
    resultados = []
    bloqueado = ""
    for grabacion in grabaciones:
        if bloqueado:
            resultados.append(Resultado("", 0.0, f"omitida tras {bloqueado}"))
            continue
        inicio = time.perf_counter()
        texto = motor.transcribir(grabacion.pcm, TASA) or ""
        fallo = motor.ultimo_fallo
        resultados.append(Resultado(texto, time.perf_counter() - inicio, fallo))
        if fallo:
            if fallo in {"UNAUTHENTICATED", "PERMISSION_DENIED", "NOT_FOUND", "ImportError", "ModuleNotFoundError"}:
                bloqueado = fallo
            elif fallo == "UNAVAILABLE" and len(resultados) == 2 and resultados[0].fallo == fallo:
                bloqueado = fallo
            else:
                # La espera y la reconexión quedan registradas, pero cada WAV tiene su oportunidad.
                motor = OidoNvidia(clave, espera=espera)
    return resultados


def mostrar_muestra(grabacion, resultados):
    caso = grabacion.caso
    referencia = normalizar_transcripcion(caso.referencia)
    print(f"\n{grabacion.voz} · {caso.nombre} ({len(grabacion.pcm) / (TASA * 2):.2f} s)")
    print(f"  Referencia: {caso.referencia}")
    for motor, resultado in resultados.items():
        if resultado.fallo:
            print(f"  {motor:<9} {resultado.segundos:5.2f} s · {resultado.fallo}")
            continue
        oido = normalizar_transcripcion(resultado.texto)
        perdidos = [nombre for nombre, regla in caso.indicios if not oido or not re.search(regla, oido)]
        sufijo = f" · faltan {', '.join(perdidos)}" if perdidos else ""
        errores = distancia(referencia.split(), oido.split())
        print(f"  {motor:<9} {resultado.segundos:5.2f} s · {resultado.texto or '[sin texto]'}"
              f" · {errores} errores de palabra{sufijo}")


def mostrar_totales(motor, grabaciones, resultados, comunes):
    respondidas = [(grabacion, resultado) for grabacion, resultado in zip(grabaciones, resultados)
                   if not resultado.fallo]
    fallos = Counter(resultado.fallo for resultado in resultados if resultado.fallo)
    print(f"\n{motor}: {len(respondidas)}/{len(grabaciones)} respondidas; "
          f"{sum(bool(r.texto) for _, r in respondidas)} con texto.")
    if fallos:
        detalle = ", ".join(f"{cantidad} {fallo}" for fallo, cantidad in fallos.items())
        print(f"  Fallos técnicos y omisiones: {detalle}.")
    if respondidas:
        tiempos = [r.segundos for _, r in respondidas]
        print(f"  Latencia de las respondidas: mediana {median(tiempos):.2f} s; máxima {max(tiempos):.2f} s.")
    if not comunes:
        print("  Sin muestras respondidas por todos los motores para puntuar la exactitud.")
        return
    errores = palabras = exactas = indicios = total_indicios = casos_completos = llamadas = nombres = 0
    for i in comunes:
        caso = grabaciones[i].caso
        referencia = normalizar_transcripcion(caso.referencia).split()
        oido = normalizar_transcripcion(resultados[i].texto)
        cambios = distancia(referencia, oido.split())
        if "nova" in referencia:
            llamadas += 1
            nombres += "nova" in oido.split()
        reconocidos = sum(bool(oido and re.search(regla, oido)) for _, regla in caso.indicios)
        errores += cambios
        palabras += len(referencia)
        exactas += cambios == 0
        indicios += reconocidos
        total_indicios += len(caso.indicios)
        casos_completos += reconocidos == len(caso.indicios)
    print(f"  WER {errores / palabras:.1%} ({errores}/{palabras} palabras); exactas {exactas}/{len(comunes)};")
    print(f"  Indicios de intención {indicios}/{total_indicios}, completos en {casos_completos}/{len(comunes)} casos.")
    print(f"  Nombre «Nova» transcrito en {nombres}/{llamadas} frases que lo incluyen.")


def main():
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    argumentos = argparse.ArgumentParser(description=__doc__)
    argumentos.add_argument("--motor", choices=("ambos", "whisper", "nvidia"), default="ambos")
    argumentos.add_argument("--espera", type=float, default=ESPERA, help="segundos por petición a NVIDIA")
    opciones = argumentos.parse_args()
    if not math.isfinite(opciones.espera) or opciones.espera <= 0:
        argumentos.error("--espera debe ser un número positivo y finito")
    grabaciones = list(crear_grabaciones())
    huella = sha256()
    for grabacion in grabaciones:
        huella.update(grabacion.pcm)
    duracion = sum(len(g.pcm) for g in grabaciones) / (TASA * 2)
    print(f"{len(grabaciones)} WAV de Piper, {duracion:.1f} s en total, PCM SHA-256 {huella.hexdigest()}.")
    resultados = {}
    if opciones.motor in ("ambos", "nvidia"):
        resultados[MODELO] = medir_nvidia(grabaciones, opciones.espera)
    if opciones.motor in ("ambos", "whisper"):
        resultados["Whisper"] = medir_whisper(grabaciones, cargar_config())
    for i, grabacion in enumerate(grabaciones):
        mostrar_muestra(grabacion, {motor: valores[i] for motor, valores in resultados.items()})
    comunes = [i for i in range(len(grabaciones)) if all(not valores[i].fallo for valores in resultados.values())]
    print("\nExactitud en muestras respondidas por todos los motores seleccionados. "
          "Se unifican cifras, tildes, mayúsculas y signos. Los indicios se comprueban en el texto.")
    for motor, valores in resultados.items():
        mostrar_totales(motor, grabaciones, valores, comunes)
    return 0 if all(any(not r.fallo for r in valores) for valores in resultados.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())

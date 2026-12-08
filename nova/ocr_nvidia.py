"""Reconocimiento de texto con Nemotron OCR v2 por orden y permiso explícitos."""

import base64
import re
import threading

import nemotron
import nube
import sistema
import vision
from comun import NoSePuede, Respuesta, para_hablar
from nvidia_json import pedir

MODELO = "nvidia/nemotron-ocr-v2"
URL = f"https://ai.api.nvidia.com/v1/cv/{MODELO}"
MAX_BYTES = 134_997  # El base64 de una imagen en línea debe tener menos de 180 000 caracteres.
ORDEN = re.compile(r"^ocr nvidia (pantalla|imagen)$")


def extraer(datos, mime, cancelar=None):
    if mime not in ("image/png", "image/jpeg") or not datos or len(datos) > MAX_BYTES:
        raise NoSePuede("Seleccione una imagen PNG o JPEG de hasta 134 kilobytes.")
    url = f"data:{mime};base64," + base64.b64encode(datos).decode("ascii")
    respuesta = pedir(MODELO, URL, {"input": [{"type": "image_url", "url": url}]}, 10, cancelar)
    if len(respuesta["data"]) != 1 or respuesta["data"][0]["index"] != 0:
        raise ValueError("Respuesta de OCR incompleta.")
    return "\n".join(fila["text_prediction"]["text"] for fila in respuesta["data"][0]["text_detections"])


class OCR:
    def __init__(self, vista):
        self.vista = vista

    def responder(self, comando, original, ahora):
        orden = ORDEN.fullmatch(comando)
        if orden is None or not nube.ajuste_nvidia("ocr_nemotron"):
            return None
        if orden[1] == "imagen":
            return Respuesta("Elija la imagen que quiere leer.", accion=self._elegir, fiable=False)
        return self._confirmar(ventana=sistema.user32.GetForegroundWindow() or 0)

    def _elegir(self):
        elegido = vision._elegir_archivo("imagen")
        return self._confirmar(elegido=elegido) if elegido else "Selección cancelada."

    def _confirmar(self, ventana=None, elegido=None):
        nombre = f"el archivo «{elegido[0].name}»" if elegido else "una captura de la ventana activa"
        cancelar = threading.Event()

        def accion():
            try:
                if cancelar.is_set():
                    return None
                if elegido:
                    ruta, mime = elegido
                    with ruta.open("rb") as flujo:
                        datos = flujo.read(MAX_BYTES + 1)
                else:
                    datos, mime = vision._capturar_ventana(ventana)
                texto = extraer(datos, mime, cancelar)
            except nemotron.Cancelado:
                return None
            except (nemotron.Fallo, KeyError, TypeError, ValueError, OSError, NoSePuede) as error:
                if cancelar.is_set():
                    return None
                if not elegido and sistema.user32.GetForegroundWindow() == ventana:
                    return "El OCR de NVIDIA no pudo leerla. " + self.vista.leer_pantalla().accion()
                if isinstance(error, NoSePuede):
                    return str(error)
                return "El OCR de NVIDIA no pudo leer la imagen."
            return para_hablar(texto, maximo=900) if texto.strip() else "No encontré texto legible."

        def cortar():
            cancelar.set()
            return "De acuerdo, dejo de leer."

        return Respuesta(f"¿Me autoriza a enviar {nombre} a NVIDIA para leer su texto?",
                         si_acepta=Respuesta("Listo.", accion=accion, al_cortar=cortar), fiable=False)

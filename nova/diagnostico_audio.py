"""Comprueba la señal de entrada y busca el micrófono visible en Meet."""

import os
import re

from comun import Respuesta, normalizar


def comprobar():
    import pantalla
    import sounddevice as sd
    from oido import nivel

    try:
        entrada = sd.query_devices(kind="input")
        nombre = entrada["name"]
        tasa = int(entrada["default_samplerate"])
    except (ValueError, KeyError, sd.PortAudioError):
        return "Windows no ofrece una entrada de sonido a Nova. Revise que el micrófono esté conectado y habilitado."

    amplitud = 0
    try:
        with sd.RawInputStream(samplerate=tasa, channels=1, dtype="int16") as flujo:
            for _ in range(10):
                audio, _ = flujo.read(tasa // 5)
                amplitud = max(amplitud, nivel(bytes(audio)))
        senal = (" Detecté señal en la entrada." if amplitud >= 80 else
                 " Apenas detecté señal. Repita la prueba hablando cerca del micrófono.")
    except (ValueError, sd.PortAudioError):
        senal = " No he podido abrir esa entrada para medir la señal."
    ventana = pantalla.titulo_principal()
    titulo = ventana[0] if ventana else ""
    resultado = f"La entrada predeterminada que puedo consultar es {nombre}." + senal
    if not re.search(r"\bmeet\b", normalizar(titulo)):
        return resultado + " Abra Google Meet y deje visibles sus ajustes de audio para comparar la entrada."

    mirada = pantalla.vistazo()
    if mirada.titulo != titulo:
        return resultado + " La ventana de Meet cambió durante la prueba."
    opciones = [c.valor for c in mirada.cosas if c.valor and "microfono" in normalizar(c.nombre)]
    if len(opciones) == 1:
        resultado += f" Meet muestra {opciones[0]} en el campo del micrófono."
    else:
        resultado += " No veo un selector de micrófono con un valor reconocible. Abra Configuración y luego Audio en Meet."

    def contestar(frase):
        if frase == "abre los ajustes de sonido":
            return Respuesta("Abriendo los ajustes de sonido de Windows.", accion=lambda: os.startfile("ms-settings:sound"))
        return None

    return Respuesta(resultado, al_contestar=contestar)

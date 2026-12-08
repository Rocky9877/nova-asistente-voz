"""Mide la API oficial de NVIDIA con preguntas inventadas, sin ejecutar órdenes ni abrir Ollama."""

import json
import re
import sys
import threading
import time
from urllib.parse import urlsplit

import nube
from escritorio_chat import Chat, ErrorChat, _abrir, construir_mensajes


def _solo_nvidia(peticion, espera):
    if urlsplit(peticion.full_url).hostname != "integrate.api.nvidia.com":
        raise OSError("La prueba solo mide NVIDIA.")
    return _abrir(peticion, espera)


def _prob_correcta(texto):
    # Algunas respuestas escriben la fracción en LaTeX (\frac{1}{10}): se pasa a 1/10 antes de mirar
    texto = re.sub(r"\\frac\{([^{}]+)\}\{([^{}]+)\}", r"\1/\2", texto)
    return bool(re.search(r"\b1\s*/\s*10\b|\b10\s*%|\b0[,.]1\b", texto))


def _plan_correcto(texto):
    return bool(re.search(r"\b5\s*h(?:oras?)?\b", texto) and not re.search(r"\b7\s*h(?:oras?)?\b", texto)
                and all(re.search(rf"\b{inicio}\D{{1,30}}{fin}\b", texto)
                        for inicio, fin in ((0, 2), (0, 4), (2, 5))))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    clave = nube.clave_de("nvidia")
    if not clave:
        print("Falta la variable de entorno NVIDIA_API_KEY.")
        return 1
    casos = [
        ("Rápido", "¿Quién escribió el Quijote? Dígamelo en una frase.",
         lambda texto: "cervantes" in texto, "Super"),
        ("Automático", "¿Cómo se dice gracias en inglés? Dígamelo en una frase.",
         lambda texto: "thank you" in texto, "Super"),
        ("Automático", "A ver, mónteme un plan con tres trabajos: A tarda 2 horas, B 4 horas y C 3 horas. "
         "C empieza al acabar A. Hay dos trabajadores y no se puede partir un trabajo. Diga el mínimo "
         "tiempo total y el horario de cada trabajo en una línea por trabajo (sin tablas), así: "
         "«Trabajo A: empieza a las 0 h y acaba a las 2 h». Compruebe que el total coincide con el último trabajo.",
         _plan_correcto, "Ultra"),
        ("Profundo", "Una caja tiene 2 bolas rojas y 3 azules. Saco dos sin devolver la primera. "
         "¿Cuál es la probabilidad exacta de sacar dos rojas? Explique el cálculo en una frase.",
         _prob_correcta, "Ultra"),
    ]
    fallos = 0
    for modo, pregunta, evaluar, esperado in casos:
        inicio = time.monotonic()
        modelos, avisos, trozos = [], [], []
        primero = None

        def evento(clase, dato):
            nonlocal primero
            if clase == "motor":
                modelos.append(dato)
            elif clase == "aviso":
                avisos.append(dato)
            elif clase == "texto":
                if primero is None:
                    primero = time.monotonic() - inicio
                trozos.append(dato)

        # Cada caso mide su propio intento de Ultra aunque el anterior haya agotado la espera.
        completo = True
        try:
            Chat(_solo_nvidia).responder(construir_mensajes(pregunta, []), modo, clave, threading.Event(), evento)
        except ErrorChat as error:
            avisos.append(str(error))
            completo = False
        texto = "".join(trozos)
        acertado = completo and evaluar(texto.casefold())
        modelo_correcto = completo and modelos[-1].endswith(esperado)
        fallos += not (acertado and modelo_correcto)
        total = time.monotonic() - inicio
        primer_texto = f"{primero:.2f} s" if primero is not None else "ninguno"
        print(f"{modo} | {' → '.join(modelos)} | primer texto {primer_texto} | total {total:.2f} s | "
              f"{len(trozos)} fragmentos | {'acierto' if acertado else 'fallo'}")
        for aviso in avisos:
            print("  " + aviso)
        print("  " + " ".join(texto.split())[:300])

    if "--activar" in sys.argv and not fallos:
        config = json.loads(nube.CONFIG.read_text(encoding="utf-8"))
        config.update(ia_de_pago=True, proveedor_de_pago="nvidia", modelo_de_pago=None)
        config.pop("url_de_pago", None)
        config.pop("esfuerzo_de_pago", None)
        nube.CONFIG.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("Nemotron queda activado a partir del próximo arranque de Nova.")
    return int(bool(fallos))


if __name__ == "__main__":
    sys.exit(main())

"""Arranca Nova al encender el ordenador. Es lo que abre Windows: el acceso directo «Nova» de la carpeta
Inicio de Windows (para que deje de encenderse sola: Administrador de tareas > Aplicaciones de arranque >
Nova > Deshabilitar).

La ventana negra de Nova empieza escondida y sale delante cuando la llaman, para ver que lo ha oído. Con
"ventana_negra_al_llamarla": false en config.json no sale nunca (como antes del 2026-12-06).
Lo que Nova escribe en su ventana se guarda también en salida.txt, por si algo falla.
Si no puede arrancar (por ejemplo, el micrófono aún no está listo al encender), lo vuelve a intentar.
"""

import json
import os
import subprocess
import time
from pathlib import Path

CARPETA = Path(__file__).resolve().parent
PYTHON = CARPETA / ".venv" / "Scripts" / "python.exe"
SALIDA = CARPETA / "salida.txt"
NO_PUDO_ARRANCAR = 2   # lo que devuelve main.py si falla al prepararse (ver main.py)
INTENTOS = 3
ESPERA = 20            # segundos entre un intento y otro
SW_HIDE = 0


def con_ventana():
    """True si Nova tiene que sacar su ventana negra al llamarla ("ventana_negra_al_llamarla" en config.json)."""
    try:
        with open(CARPETA / "config.json", encoding="utf-8") as f:
            return json.load(f).get("ventana_negra_al_llamarla", True)
    except (OSError, ValueError):
        return False


def main():
    entorno = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    orden = [str(PYTHON), "main.py", "--al-encender"]
    ventana = con_ventana()
    for intento in range(INTENTOS):
        if ventana:
            if intento == 0:
                SALIDA.write_text("", encoding="utf-8")   # main.py va copiando ahí lo que escribe en la ventana
            # Su propia ventana negra (la clásica de Windows), pero escondida: main.py la saca al llamarla.
            escondida = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=SW_HIDE)
            nova = subprocess.Popen(orden, cwd=CARPETA, env=entorno, startupinfo=escondida,
                                    creationflags=subprocess.CREATE_NEW_CONSOLE)
            codigo = nova.wait()
        else:
            with open(SALIDA, "w" if intento == 0 else "a", encoding="utf-8") as salida:
                # CREATE_NO_WINDOW: tiene su ventana negra, pero sin poder verse nunca (y lo que abra ella, tampoco).
                nova = subprocess.Popen(orden, cwd=CARPETA, stdin=subprocess.DEVNULL, stdout=salida,
                                        stderr=subprocess.STDOUT, env=entorno,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
                codigo = nova.wait()
        if codigo != NO_PUDO_ARRANCAR:
            return
        time.sleep(ESPERA)


if __name__ == "__main__":
    main()

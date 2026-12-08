"""Guarda los pasos que el usuario va confirmando mientras hace un trámite."""

import re

from comun import NoSePuede, Respuesta


def _ruta(oficina, nombre):
    from proyectos import carpeta_proyecto

    carpeta = carpeta_proyecto(oficina, nombre)
    ruta = carpeta / "Trámite.txt"
    if ruta.is_symlink() or ruta.resolve().parent != carpeta.resolve():
        raise NoSePuede("El archivo de pasos apunta fuera del proyecto.")
    return ruta


def aprender(oficina, nombre):
    from oficina import publicar_archivo

    def siguiente(pasos):
        def contestar(frase):
            if frase in ("cancela el tramite", "cancela"):
                return Respuesta("Dejo aquí el ensayo.")
            if frase == "guarda los pasos" and pasos:
                def guardar():
                    ruta = _ruta(oficina, nombre)
                    if ruta.exists():
                        return "Ya hay pasos guardados en Trámite.txt de ese proyecto."
                    publicar_archivo(ruta, lambda temporal: temporal.write_text("\n".join(pasos), encoding="utf-8-sig"))
                    return f"He guardado {len(pasos)} pasos. Puede decir «guíame con el trámite de {nombre}»."

                return Respuesta(f"¿Guardo estos {len(pasos)} pasos del trámite de {nombre}?",
                                 si_acepta=Respuesta("Guardando los pasos.", accion=guardar))
            if frase.startswith("paso "):
                dicho = (oficina.oido() or frase).strip()
                paso = re.sub(r"^(?:nova[ ,]+)?paso[ :,]+", "", dicho, flags=re.I)
                paso = re.sub(r"\bmes variable\b", "{mes}", " ".join(paso.split()), flags=re.I)
                if 0 < len(paso) <= 300 and len(pasos) < 30:
                    return siguiente([*pasos, paso])
            return Respuesta("Diga «paso» y lo que hizo, o «guarda los pasos» al terminar.", al_contestar=contestar)

        texto = "Haga el primer paso y dígame «paso» seguido de lo que hizo." if not pasos else (
            f"He anotado: {pasos[-1].replace('{mes}', 'mes variable')}. "
            "Dígame el siguiente paso o diga «guarda los pasos» al terminar.")
        return Respuesta(texto, al_contestar=contestar, dictado=True)

    return siguiente([])


def guiar(oficina, nombre, mes=None):
    ruta = _ruta(oficina, nombre)
    if not ruta.is_file():
        return "Todavía no hay pasos guardados para ese proyecto."
    pasos = [linea.strip() for linea in ruta.read_text(encoding="utf-8-sig").splitlines() if linea.strip()]
    if not pasos:
        return "La lista de pasos está vacía."
    if not mes and any("{mes}" in paso for paso in pasos):
        from proyectos import MESES

        def elegir(frase):
            return guiar(oficina, nombre, frase) if frase in MESES else None

        return Respuesta("¿Para qué mes es este trámite?", al_contestar=elegir)

    def decir(indice):
        def contestar(frase):
            if frase == "siguiente":
                return decir(indice + 1) if indice + 1 < len(pasos) else Respuesta("Ha completado la lista de pasos.")
            if frase in ("repite", "repite el paso"):
                return decir(indice)
            if frase in ("anterior", "paso anterior"):
                return decir(max(0, indice - 1))
            if frase in ("termina", "para", "cancela"):
                return Respuesta("Dejamos aquí el trámite.")
            return None

        return Respuesta(f"Paso {indice + 1} de {len(pasos)}. " + pasos[indice].replace("{mes}", mes or ""),
                         al_contestar=contestar)

    respuesta = decir(0)
    respuesta.texto += " Diga «siguiente» cuando lo haya hecho."
    return respuesta

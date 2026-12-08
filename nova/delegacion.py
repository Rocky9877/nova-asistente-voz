"""Entrada de voz para el primer encargo de Nova Core."""

import re

from comun import Respuesta
from multiagente.contratos import Solicitud
from multiagente.core import NovaCore


ORDEN = "delega un resumen de"
ORDEN_ORIGINAL = re.compile(r"\bdelega\s+un\s+resumen\s+de\b[\s,:]*", re.IGNORECASE)


class Delegacion:
    def __init__(self):
        self._core = None

    def responder(self, comando, original, ahora):
        if comando == ORDEN:
            return Respuesta("Diga «delega un resumen de» seguido del texto.")
        if not comando.startswith(ORDEN + " "):
            return None

        inicio = ORDEN_ORIGINAL.search(original)
        texto = original[inicio.end():].strip() if inicio else comando.removeprefix(ORDEN + " ")
        solicitud = Solicitud("resumen", texto)
        return Respuesta("No he podido completar el resumen.", accion=lambda: self._delegar(solicitud),
                         antes="Se lo encargo al agente de resumen.", al_cortar=lambda: "Como desee.",
                         fiable=False, dictado=True)

    def _delegar(self, solicitud):
        if self._core is None:
            try:
                self._core = NovaCore()
            except ModuleNotFoundError as error:
                if error.name != "langgraph":
                    raise
                return "Para delegar este encargo, hace falta instalar LangGraph."
        resultado = self._core.delegar(solicitud)
        return resultado.error or resultado.texto

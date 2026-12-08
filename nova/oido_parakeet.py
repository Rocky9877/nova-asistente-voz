"""Parakeet multilingüe 1.1B RNNT con el mismo transporte y respaldo que el oído TDT."""

from oido_nvidia import OidoNvidia, puntuar as puntuar

# https://build.nvidia.com/nvidia/parakeet-1_1b-rnnt-multilingual-asr/api
FUNCION = "71203149-d3b7-4460-8231-1be2543a1fca"


class OidoParakeet(OidoNvidia):
    def __init__(self, clave, *, funcion=FUNCION, **ajustes):
        super().__init__(clave, funcion=funcion, **ajustes)

    def activo(self):
        return bool(self._funcion) and super().activo()

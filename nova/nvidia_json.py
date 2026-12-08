"""Peticiones JSON a los servicios de NVIDIA con límite compartido por proceso."""

import json
import urllib.request

import nemotron
import nube


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


abrir_sin_redirigir = urllib.request.build_opener(_SinRedirecciones()).open


def pedir(modelo, url, cuerpo, espera, cancelar=None):
    clave = nube.clave_de("nvidia")
    if not clave:
        raise nemotron.Fallo("Falta la clave de NVIDIA.")
    peticion = urllib.request.Request(
        url, data=json.dumps(cuerpo).encode("utf-8"),
        headers={"Authorization": f"Bearer {clave}", "Content-Type": "application/json",
                 "Accept": "application/json"},
    )

    def enviar(_stream, restante, _publicar):
        with abrir_sin_redirigir(peticion, timeout=restante) as flujo:
            limite = 1024 * 1024
            datos = flujo.read(limite + 1)
            if len(datos) > limite:
                raise nemotron.Fallo("La respuesta de NVIDIA supera el tamaño admitido.")
            return json.loads(datos)

    return nemotron.CONTROL.ejecutar(modelo, espera, enviar, cancelar=cancelar)

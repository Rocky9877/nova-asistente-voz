"""Busca recuerdos con permiso expreso y sin crear un segundo archivo de memoria."""

import re
import threading

import numpy as np

import nemotron
import nube
from comun import Respuesta, para_hablar, recuperar
from memoria import a_usted, palabras_clave
from nvidia_json import pedir

EMBED = "nvidia/nemotron-3.5-embed-1b"
RERANK = "nvidia/nemotron-3.5-rerank-8b"
ORDEN = re.compile(r"^(?:busca|busque) en mis recuerdos (.+)$")
MAX_CANDIDATOS = 16
DIMENSIONES = 256


def _vectores(textos, tipo, cancelar):
    datos = pedir(EMBED, "https://integrate.api.nvidia.com/v1/embeddings",
                  {"model": EMBED, "input": [texto[:1500] for texto in textos], "input_type": tipo,
                   "dimensions": DIMENSIONES, "truncate": "END"}, 3, cancelar)["data"]
    ordenados = sorted(datos, key=lambda dato: dato["index"])
    if [dato["index"] for dato in ordenados] != list(range(len(textos))):
        raise ValueError("Índices de vectores inesperados.")
    vectores = np.asarray([dato["embedding"] for dato in ordenados], dtype=np.float32)
    if vectores.shape != (len(textos), DIMENSIONES) or not np.isfinite(vectores).all():
        raise ValueError("Vectores inválidos.")
    normas = np.linalg.norm(vectores, axis=1, keepdims=True)
    if not np.isfinite(normas).all() or (normas == 0).any():
        raise ValueError("Norma de vector inválida.")
    return vectores / normas


def _por_significado(pregunta, candidatos, cancelar):
    consulta = _vectores([pregunta], "query", cancelar)[0]
    similitudes = _vectores(candidatos, "passage", cancelar) @ consulta
    mejores = np.argsort(-similitudes, kind="stable")[:5]
    return [(candidatos[i], float(similitudes[i])) for i in mejores]


def _confianza_embed(puntuados):
    if not puntuados:
        return []
    texto, nota = puntuados[0]
    siguiente = puntuados[1][1] if len(puntuados) > 1 else 0
    return [texto] if nota >= 0.35 and nota - siguiente >= 0.035 else []


def _reordenar(pregunta, candidatos, cancelar):
    datos = pedir(RERANK, f"https://ai.api.nvidia.com/v1/retrieval/{RERANK}/reranking",
                  {"model": RERANK, "query": {"text": pregunta}, "truncate": "END",
                   "passages": [{"text": texto[:1500]} for texto in candidatos]}, 3, cancelar)
    notas = [(fila["index"], float(fila["logit"])) for fila in datos["rankings"]]
    if (any(type(i) is not int for i, _ in notas)
            or sorted(i for i, _ in notas) != list(range(len(candidatos)))
            or not all(np.isfinite(nota) for _, nota in notas)):
        raise ValueError("Clasificación incompleta o inválida.")
    # El proveedor entrega logits. Conserva solo coincidencias claras.
    return [candidatos[i] for i, nota in sorted(notas, key=lambda par: -par[1]) if nota >= -2.8]


class BusquedaRecuerdos:
    def __init__(self, memoria):
        self.memoria = memoria

    def responder(self, comando, original, ahora):
        orden = ORDEN.fullmatch(comando)
        if orden is None:
            return None
        pregunta = recuperar(original, orden[1], hasta_el_final=True).strip()[:500]
        embed = nube.ajuste_nvidia("memoria_nemotron_embed")
        rerank = nube.ajuste_nvidia("memoria_nemotron_rerank")
        palabras = palabras_clave(pregunta)
        candidatos = sorted(reversed(self.memoria.textos()),
                            key=lambda texto: -len(palabras & palabras_clave(texto)))
        locales = [texto for texto in candidatos if palabras & palabras_clave(texto)]
        if (not embed and (not rerank or len(locales) < 4)) or not candidatos:
            return Respuesta(self._resultado(locales), fiable=False, privada=True)
        candidatos = (candidatos if embed else locales)[:MAX_CANDIDATOS]
        cancelar = threading.Event()

        def consultar():
            # Si se olvidó un recuerdo mientras se esperaba el permiso, se excluye antes de enviar.
            vigentes = set(self.memoria.textos())
            textos = [texto for texto in candidatos if texto in vigentes]
            lista = [texto for texto in locales if texto in vigentes]
            autorizados = set(textos)
            para_ordenar = [texto for texto in lista if texto in autorizados]
            try:
                if embed and textos:
                    puntuados = _por_significado(pregunta, textos, cancelar)
                    lista = _confianza_embed(puntuados) or lista
                    if puntuados and puntuados[0][1] >= 0.20:
                        para_ordenar = [texto for texto, _ in puntuados]
            except (nemotron.Fallo, KeyError, TypeError, ValueError):
                pass
            try:
                if rerank and len(para_ordenar) >= 4:
                    lista = _reordenar(pregunta, para_ordenar, cancelar)
            except (nemotron.Fallo, KeyError, TypeError, ValueError):
                pass
            return self._resultado(lista)

        def accion():
            try:
                return consultar()
            except nemotron.Cancelado:
                return None

        def cortar():
            cancelar.set()
            return "De acuerdo, dejo la búsqueda."

        return Respuesta(f"¿Me autoriza a enviar la pregunta y hasta {len(candidatos)} recuerdos "
                         "a NVIDIA para esta búsqueda? Cancele si pueden contener información privada.",
                         si_acepta=Respuesta("Listo.", accion=accion, al_cortar=cortar, privada=True),
                         fiable=False, privada=True)

    @staticmethod
    def _resultado(textos):
        if not textos:
            return "No encontré recuerdos que encajen."
        lista = ". ".join(a_usted(texto).rstrip(".") for texto in textos[:3])
        return para_hablar(f"Estos recuerdos podrían encajar. {lista}.", maximo=900)

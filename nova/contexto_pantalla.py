"""Lee la ventana de trabajo periódicamente con el OCR local de Windows."""

import threading
import time
from dataclasses import dataclass

import pantalla
import sistema


INTERVALO = 3
VIGENCIA = 2 * INTERVALO


@dataclass(frozen=True)
class Mirada:
    ventana: int
    titulo: str
    texto: str
    instante: float


class ContextoPantalla:
    def __init__(self, despierta):
        self._despierta = despierta
        self._fin = threading.Event()
        self._mirada = None

    def iniciar(self):
        threading.Thread(target=self._vigilar, daemon=True, name="contexto de pantalla").start()

    def detener(self):
        self._fin.set()
        self.olvidar()

    def olvidar(self):
        self._mirada = None

    def _vigilar(self):
        while not self._fin.is_set():
            if self._despierta():
                try:
                    self._actualizar()
                except Exception:
                    self.olvidar()  # La ventana puede cerrar mientras se estaba leyendo.
            self._fin.wait(INTERVALO)

    def _actualizar(self):
        ventana = pantalla.ventana_principal()
        if not ventana:
            self.olvidar()
            return
        titulo = sistema.titulo(ventana)
        texto = pantalla.juntar_lineas(pantalla.texto_en_ventana(ventana))[:500]
        if self._despierta() and not self._fin.is_set() and self._misma_ventana(ventana, titulo):
            self._mirada = Mirada(ventana, titulo, texto, time.monotonic())

    @staticmethod
    def _misma_ventana(ventana, titulo):
        return pantalla.ventana_principal() == ventana and sistema.titulo(ventana) == titulo

    def mirada(self):
        mirada = self._mirada
        if (self._despierta() and mirada and time.monotonic() - mirada.instante < VIGENCIA
                and self._misma_ventana(mirada.ventana, mirada.titulo)):
            return mirada
        return None

    def programa_actual(self):
        ventana = pantalla.ventana_principal() if self._despierta() else None
        return sistema.programa(ventana) if ventana else ""

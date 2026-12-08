"""Coordina los trabajos del escritorio sin acceder a la ventana."""

import queue
import threading

from escritorio_chat import Chat, ErrorChat
from escritorio_voz import Dictado, ErrorDictado


class Servicio:
    def __init__(self):
        self.chat = Chat()
        self.dictado = Dictado()
        self.eventos = queue.SimpleQueue()
        self.cancelar = threading.Event()
        self.detener_dictado = threading.Event()
        self._activo = False

    def _emitir(self, clase, dato):
        self.eventos.put((clase, dato))

    def _iniciar(self, trabajo):
        if self._activo:
            return False
        self.cancelar.clear()
        self.detener_dictado.clear()
        self._activo = True
        hilo = threading.Thread(target=self._ejecutar, args=(trabajo,), daemon=True)
        try:
            hilo.start()
        except RuntimeError:
            self._activo = False
            return False
        return True

    def _ejecutar(self, trabajo):
        error = ""
        try:
            trabajo()
        except (ErrorChat, ErrorDictado) as fallo:
            error = str(fallo)
        except Exception:
            error = "Nova encontró un problema al completar la operación."
        finally:
            resultado = self.cancelar.is_set(), error
            self._activo = False
            self._emitir("fin", resultado)

    def responder(self, mensajes, modo, clave, verificar=False, lightning=False):
        return self._iniciar(lambda: self.chat.responder(
            mensajes, modo, clave, self.cancelar, self._emitir, verificar=verificar, lightning=lightning
        ))

    def dictar(self):
        def trabajo():
            texto = self.dictado.grabar(
                self.detener_dictado, self.cancelar, lambda estado: self._emitir("estado", estado)
            )
            if not self.cancelar.is_set():
                self._emitir("dictado", texto)
        return self._iniciar(trabajo)

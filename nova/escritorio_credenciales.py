"""Guarda la clave de esta aplicación en el Administrador de credenciales."""

import ctypes
from ctypes import wintypes

DESTINO = "Nova Escritorio / NVIDIA"
GENERICO = 1
LOCAL = 2
NO_ENCONTRADO = 1168


class _Credencial(ctypes.Structure):
    _fields_ = [
        ("flags", wintypes.DWORD), ("tipo", wintypes.DWORD),
        ("destino", wintypes.LPWSTR), ("comentario", wintypes.LPWSTR),
        ("fecha", wintypes.FILETIME), ("tamano", wintypes.DWORD),
        ("secreto", ctypes.c_void_p), ("persistencia", wintypes.DWORD),
        ("cantidad", wintypes.DWORD), ("atributos", ctypes.c_void_p),
        ("alias", wintypes.LPWSTR), ("usuario", wintypes.LPWSTR),
    ]


class Credenciales:
    def __init__(self, destino=DESTINO):
        self.destino = destino
        api = ctypes.WinDLL("advapi32", use_last_error=True)
        puntero = ctypes.POINTER(_Credencial)
        self._leer = api.CredReadW
        self._leer.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(puntero)]
        self._leer.restype = wintypes.BOOL
        self._guardar = api.CredWriteW
        self._guardar.argtypes = [puntero, wintypes.DWORD]
        self._guardar.restype = wintypes.BOOL
        self._borrar = api.CredDeleteW
        self._borrar.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        self._borrar.restype = wintypes.BOOL
        self._liberar = api.CredFree
        self._liberar.argtypes = [ctypes.c_void_p]
        self._liberar.restype = None

    def leer(self):
        puntero = ctypes.POINTER(_Credencial)()
        if not self._leer(self.destino, GENERICO, 0, ctypes.byref(puntero)):
            codigo = ctypes.get_last_error()
            if codigo == NO_ENCONTRADO:
                return ""
            raise ctypes.WinError(codigo)
        try:
            dato = puntero.contents
            return ctypes.string_at(dato.secreto, dato.tamano).decode("utf-16-le")
        finally:
            self._liberar(puntero)

    def guardar(self, clave):
        clave = clave.strip()
        if not 1 <= len(clave) <= 512 or not clave.isascii() or not all(33 <= ord(c) <= 126 for c in clave):
            raise ValueError("Introduzca una clave de NVIDIA válida, sin espacios.")
        datos = clave.encode("utf-16-le")
        secreto = ctypes.create_string_buffer(datos)
        credencial = _Credencial(tipo=GENERICO, destino=self.destino, tamano=len(datos),
                                secreto=ctypes.addressof(secreto), persistencia=LOCAL, usuario="NVIDIA")
        try:
            if not self._guardar(ctypes.byref(credencial), 0):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            ctypes.memset(secreto, 0, len(secreto))

    def borrar(self):
        if not self._borrar(self.destino, GENERICO, 0):
            codigo = ctypes.get_last_error()
            if codigo != NO_ENCONTRADO:
                raise ctypes.WinError(codigo)

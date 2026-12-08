"""Historial local y preferencias del escritorio. Las claves viven en Windows."""

import os
import sqlite3
from pathlib import Path


def carpeta_de_datos():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Nova"


class Historial:
    def __init__(self, ruta=None):
        ruta = Path(ruta) if ruta is not None else carpeta_de_datos() / "escritorio.sqlite3"
        ruta.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(ruta)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS chats (
                id INTEGER PRIMARY KEY,
                titulo TEXT NOT NULL,
                actualizado TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS turnos (
                id INTEGER PRIMARY KEY,
                chat INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
                pregunta TEXT NOT NULL,
                respuesta TEXT NOT NULL DEFAULT '',
                proveedor TEXT NOT NULL DEFAULT '',
                estado TEXT NOT NULL DEFAULT 'interrumpido',
                detalle TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS turnos_chat ON turnos(chat, id);
            CREATE TABLE IF NOT EXISTS ajustes (nombre TEXT PRIMARY KEY, valor TEXT NOT NULL);
        """)

    def chats(self):
        return self.db.execute("SELECT id, titulo FROM chats ORDER BY actualizado DESC, id DESC").fetchall()

    def turnos(self, chat):
        return self.db.execute("SELECT * FROM turnos WHERE chat = ? ORDER BY id", (chat,)).fetchall()

    def iniciar(self, chat, pregunta):
        with self.db:
            if chat is None:
                palabras = " ".join(pregunta.split())
                titulo = palabras if len(palabras) <= 68 else palabras[:67].rstrip() + "…"
                chat = self.db.execute("INSERT INTO chats(titulo) VALUES (?)", (titulo,)).lastrowid
            self.db.execute("UPDATE chats SET actualizado = CURRENT_TIMESTAMP WHERE id = ?", (chat,))
            turno = self.db.execute("INSERT INTO turnos(chat, pregunta) VALUES (?, ?)", (chat, pregunta)).lastrowid
        return chat, turno

    def finalizar(self, turno, respuesta, proveedor, estado, detalle=""):
        with self.db:
            self.db.execute("UPDATE turnos SET respuesta = ?, proveedor = ?, estado = ?, detalle = ? WHERE id = ?",
                            (respuesta, proveedor, estado, detalle, turno))

    def borrar(self, chat):
        with self.db:
            self.db.execute("DELETE FROM chats WHERE id = ?", (chat,))

    def leer_ajuste(self, nombre, defecto):
        fila = self.db.execute("SELECT valor FROM ajustes WHERE nombre = ?", (nombre,)).fetchone()
        return fila["valor"] if fila else defecto

    def guardar_ajuste(self, nombre, valor):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO ajustes(nombre, valor) VALUES (?, ?)", (nombre, valor))

    def cerrar(self):
        self.db.close()

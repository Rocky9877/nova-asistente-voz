"""Prepara una búsqueda del tesoro y dirige los turnos por voz."""

import os
import random
import re
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from comun import NoSePuede, Respuesta, normalizar, numero_de


PISTAS = (
    ("Sofá", "Tengo brazos y espalda, pero mis brazos nunca se mueven.", "Sirvo para sentarse en el salón."),
    ("Televisor", "Tengo ventana y cuento historias, pero en mí no entra el viento.", "Se enciende con el mando."),
    ("Mesa", "Tengo patas y dejo que las visitas se reúnan alrededor.", "Puede poner platos encima."),
    ("Cortina", "Me apartan para dejar entrar el sol.", "Cuelgo junto a la ventana."),
    ("Nevera", "Cuanto más calor hace fuera, más me agradecen que guarde el frío.", "En mí se guarda la leche."),
    ("Fregadero", "Me lleno de agua para que otros salgan limpios.", "Está debajo del grifo de la cocina."),
    ("Cajón de los cubiertos", "Duermo con tenedores y cucharas.", "Me abren tirando del frente."),
    ("Frutero", "Sostengo manzanas sin tener ramas.", "Contiene fruta que está a la vista."),
    ("Almohada", "Paso las noches sosteniendo sueños.", "Se apoya en la cama, bajo la cabeza."),
    ("Armario", "Guardo ropa, pero nunca me visto.", "Suele tener puertas y perchas."),
    ("Espejo", "Le devuelvo todos sus gestos sin decir una palabra.", "Puede verse la cara en él."),
    ("Zapatero", "Me quedo en casa con los zapatos que hoy no salen.", "Búsqueme cerca de donde se calzan."),
)
POR_ZONA = {"salon": (0, 1, 2, 3), "cocina": (4, 5, 6, 7),
            "dormitorio": (8, 9), "baño": (10,), "entrada": (11,)}
CLAVES = ("luna azul", "gato dorado", "isla blanca", "nube roja", "tren verde", "faro azul",
          "bosque blanco", "tigre rojo", "mar dorado", "fuego verde", "barco gris", "sol naranja")
NUMERO = r"[\w]+(?: y [\w]+)?"


class Tesoro:
    def __init__(self, carpeta=None, reloj=time.monotonic):
        self.carpeta = carpeta
        self.reloj = reloj
        self.partida = None

    def responder(self, comando, original, ahora):
        if re.match(r"^(?:prepara|monta|organiza|crea) (?:una |la )?busqueda del tesoro\b", comando):
            duracion = re.search(rf"({NUMERO}) minutos?\b", comando)
            personas = re.search(rf"({NUMERO}) (?:jugadores|personas)\b", comando)
            equipos = re.search(rf"({NUMERO}) equipos?\b", comando)
            zonas = [zona for zona in POR_ZONA if re.search(rf"\b{zona}\b", comando)]
            minutos = numero_de(duracion[1]) if duracion else 30 if "media hora" in comando else 20
            jugadores = numero_de(personas[1]) if personas else 4
            grupos = numero_de(equipos[1]) if equipos else (2 if jugadores and jugadores > 1 else 1)
            if not minutos or not jugadores or not grupos or not 1 <= grupos <= min(jugadores, 4):
                return Respuesta("Indique una duración en minutos y de uno a cuatro equipos.")
            if not zonas:
                return Respuesta("¿En qué habitaciones quiere jugar? Puede elegir salón, cocina, dormitorio, baño o entrada.",
                                 al_contestar=lambda frase: self.responder(comando + " " + frase, original, ahora)
                                 if any(zona in normalizar(frase).split() for zona in POR_ZONA) else None)
            return Respuesta("", accion=lambda: self._preparar(minutos, jugadores, grupos, zonas))
        if comando == "empieza la busqueda del tesoro":
            return Respuesta("", accion=self._empezar)
        if comando == "termina la busqueda del tesoro":
            return Respuesta("", accion=self._terminar)
        if not self.partida or not self.partida["fin"]:
            return None
        equipo = re.fullmatch(r"tesoro equipo (.+)", comando)
        if equipo and numero_de(equipo[1]) is not None:
            return Respuesta("", accion=lambda: self._equipo(numero_de(equipo[1])))
        quedan = re.fullmatch(rf"(?:nos )?quedan ({NUMERO}) minutos(?: de tesoro)?", comando)
        if quedan and numero_de(quedan[1]) is not None:
            return Respuesta("", accion=lambda: self._acortar(numero_de(quedan[1])))
        if comando in ("pista del tesoro", "ayuda del tesoro", "marcador del tesoro"):
            return Respuesta("", accion=lambda: self._turno(comando))
        respuesta = re.fullmatch(r"(?:tesoro )?(?:la clave es|encontramos) (.+)", comando)
        if respuesta:
            return Respuesta("", accion=lambda: self._validar(respuesta[1]))
        return None

    def _preparar(self, minutos, jugadores, grupos, zonas):
        lugares = [p for zona in zonas for p in POR_ZONA[zona]]
        if len(lugares) < 2:
            raise NoSePuede("Elija alguna otra habitación para disponer de al menos dos escondites.")
        random.shuffle(lugares)
        claves = dict(zip(lugares, random.sample(CLAVES, len(lugares))))
        rutas = [lugares[i::grupos] for i in range(grupos)]
        if any(not ruta for ruta in rutas):
            raise NoSePuede("Hacen falta más escondites para tantos equipos.")
        instrucciones = ["Escriba una tarjeta por escondite y déjela a la vista cerca del objeto indicado.",
                         "En la cocina coloque las tarjetas por fuera, lejos del calor, el agua y los cuchillos.",
                         f"Reparta a {jugadores} personas en {grupos} equipos. "
                         "Cuando estén preparados, diga «empieza la búsqueda del tesoro»."]
        instrucciones.extend(f"{PISTAS[lugar][0]} — {claves[lugar]}" for lugar in lugares)
        if self.carpeta:
            carpeta = Path(self.carpeta) / "Juegos"
            carpeta.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=carpeta,
                                    prefix="Tesoro - ", suffix=".txt", delete=False) as salida:
                salida.write("\n".join(instrucciones))
            os.startfile(salida.name)
        self.partida = {"claves": claves, "rutas": rutas, "minutos": minutos,
                        "aciertos": [0] * grupos, "ayudas": [0] * grupos, "equipo": 0, "fin": None}
        return ("Abrí la hoja privada para que prepare las tarjetas. Diga «empieza la búsqueda del tesoro» cuando estén listas."
                if self.carpeta else " ".join(instrucciones))

    def _empezar(self):
        if not self.partida or self.partida["fin"]:
            return "Prepare primero una nueva búsqueda del tesoro." if not self.partida else self._turno()
        self.partida["fin"] = self.reloj() + self.partida["minutos"] * 60
        return self._turno()

    def _terminar(self):
        if not self.partida:
            return "No hay una búsqueda del tesoro en marcha."
        marcador = self._marcador()
        self.partida = None
        return "Terminó la búsqueda. " + marcador

    def _marcador(self):
        return " ".join(f"Equipo {i}: {puntos} pistas resueltas."
                        for i, puntos in enumerate(self.partida["aciertos"], 1))

    def _equipo(self, numero):
        if not 1 <= numero <= len(self.partida["rutas"]):
            return "Ese equipo no está en la partida."
        self.partida["equipo"] = numero - 1
        return self._turno()

    def _acortar(self, minutos):
        if minutos <= 0:
            return self._terminar()
        partida = self.partida
        partida["fin"] = min(partida["fin"], self.reloj() + minutos * 60)
        if minutos <= 10:
            for i, ruta in enumerate(partida["rutas"]):
                partida["rutas"][i] = ruta[:partida["aciertos"][i] + 1]
        return "Ajusté el final de la partida. " + self._turno()

    def _turno(self, peticion=""):
        partida = self.partida
        if self.reloj() >= partida["fin"]:
            return self._terminar()
        if peticion == "marcador del tesoro":
            return self._marcador()
        equipo = partida["equipo"]
        indice = partida["aciertos"][equipo]
        ruta = partida["rutas"][equipo]
        if indice >= len(ruta):
            return f"El equipo {equipo + 1} completó su recorrido. Puede dar el turno a otro equipo."
        _, pista, ayuda = PISTAS[ruta[indice]]
        if peticion == "ayuda del tesoro":
            partida["ayudas"][equipo] += 1
            if partida["ayudas"][equipo] == 1:
                return ayuda
            return f"Busquen cerca de: {PISTAS[ruta[indice]][0]}."
        return f"Equipo {equipo + 1}. Pista {indice + 1}. {pista} Cuando la encuentren, digan «la clave es» y lean la tarjeta."

    def _validar(self, clave):
        partida = self.partida
        equipo = partida["equipo"]
        indice = partida["aciertos"][equipo]
        ruta = partida["rutas"][equipo]
        if self.reloj() >= partida["fin"] or indice >= len(ruta):
            return self._turno()
        if normalizar(clave) != partida["claves"][ruta[indice]]:
            return "Esa clave no abre esta pista. Puede pedir «ayuda del tesoro»."
        partida["aciertos"][equipo] += 1
        partida["ayudas"][equipo] = 0
        if all(puntos >= len(camino) for puntos, camino in zip(partida["aciertos"], partida["rutas"])):
            return "Clave correcta. " + self._terminar()
        return "Clave correcta. " + self._turno()

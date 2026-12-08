"""Esfera y paneles laterales de Nova. Todo el dibujo se calcula con NumPy."""

import math

import numpy as np


ANCHO_ESFERA, ALTO_ESFERA = 332, 232
ANCHO_LATERAL = 100

# Dos tonos por paleta para iluminar el cristal y su reflejo.
AZUL_CIELO = ((143, 215, 255), (73, 157, 223))
PLATEADO = ((239, 239, 239), (159, 159, 159))

# Paleta y energía sin voz.
ESTADOS = {
    "reposo": (*PLATEADO, 0.06),
    "escuchando": (*AZUL_CIELO, 0.26),
    "pensando": (*AZUL_CIELO, 0.38),
    "hablando": (*PLATEADO, 0.26),
}
RITMOS = {"reposo": 0.24, "escuchando": -0.75, "pensando": 1.65, "hablando": 1.0}


def _borde(distancia, pixel):
    return np.clip(0.5 - distancia / pixel, 0.0, 1.0)


def _luz(distancia, anchura):
    return np.exp(-np.square(distancia / anchura))


def _pintar(imagen, fondo, luz, reflejo, blanco, color, acento):
    """Compone en BGRA premultiplicado para las ventanas transparentes de Windows."""
    alfa = np.maximum(fondo, np.minimum(255.0, luz + reflejo + blanco))
    imagen[..., 3] = alfa
    for canal, principal, secundario in zip(range(3), color[::-1], acento[::-1]):
        brillo = fondo * (18.0 / 255.0) + luz * (principal / 255.0) + reflejo * (secundario / 255.0) + blanco
        imagen[..., canal] = np.minimum(alfa, brillo)


class Dibujo:
    """Esfera de cristal oscuro con un reflejo que se curva sobre su superficie."""

    def __init__(self, ancho, alto):
        self.imagen = np.empty((alto, ancho, 4), dtype=np.uint8)
        x = (np.arange(ancho, dtype=np.float32)[None, :] + 0.5) * ANCHO_ESFERA / ancho - ANCHO_ESFERA / 2
        y = (np.arange(alto, dtype=np.float32)[:, None] + 0.5) * ALTO_ESFERA / alto - ALTO_ESFERA / 2
        self.pixel = ANCHO_ESFERA / ancho
        radio = 84.0
        r = np.hypot(x, y)
        self.distancia = r - radio
        recorte = _borde(np.abs(y) - 102.0, 28.0)
        self.aureola = _luz(self.distancia, 18.0) * recorte
        self.halo = _luz(self.distancia, 32.0) * recorte * (0.27 + 0.73 * _luz(y - x * 0.46, 69.0))
        self.sombra = 78.0 * _luz(r, 94.0) * recorte * _borde(r - 114.0, 28.0)

        self.zona = (slice(round(alto * 24 / ALTO_ESFERA), alto - round(alto * 24 / ALTO_ESFERA)),
                     slice(round(ancho * 74 / ANCHO_ESFERA), ancho - round(ancho * 74 / ANCHO_ESFERA)))
        filas, columnas = self.zona
        self.r = r[self.zona]
        nx, ny = x[:, columnas] / radio, y[filas, :] / radio
        nz = np.sqrt(np.maximum(0.0, 1.0 - (self.r / radio) ** 2))
        # Coordenadas inclinadas del reflejo y curvatura visible del cristal.
        self.u = 0.91 * nx + 0.41 * ny
        self.v = 0.91 * ny - 0.41 * nx
        self.curva = 0.26 * nz + 0.16 * self.u * self.u
        self.reflejo_alto = _luz(self.v + 0.63 + 0.18 * self.u, 0.40) * _luz(self.u + 0.47, 0.83)
        self.reflejo_bajo = _luz(self.v - 0.61, 0.32) * _luz(self.u - 0.39, 0.79)
        luz_borde = (-0.63 * nx - 0.77 * ny)
        self.borde_claro = np.clip(luz_borde, 0.0, 1.0) ** 2.4
        self.borde_color = np.clip(-luz_borde, 0.0, 1.0) ** 1.8

    def fotograma(self, color, acento, energia, t, fase, estado, entrada=0.0):
        """La voz cambia el volumen del cristal y desplaza el reflejo."""
        radio = 83.0 + 2.5 * energia + 0.50 * math.sin(t * 2.4)
        luz = self.aureola * (18.0 + 15.0 * energia + 44.0 * entrada)
        reflejo = self.halo * (63.0 + 38.0 * energia + 85.0 * entrada)
        blanco = np.zeros_like(luz)
        fondo = self.sombra.copy()
        zona = self.zona
        d = self.r - radio
        cara = _borde(d, self.pixel)
        fondo[zona] = np.maximum(fondo[zona], cara * 252.0)
        luz[zona] *= 1.0 - 0.90 * cara
        reflejo[zona] *= 1.0 - 0.93 * cara

        # Una banda amplia parece pasar por dentro del cristal y cambia de altura al hablar.
        altura = (0.07 + 0.16 * energia) * math.sin(fase)
        perfil = self.v + self.curva - altura + 0.21 * np.sin(2.6 * self.u - fase * 0.35)
        ventana = _luz(self.u + 0.11, 0.76)
        banda = _luz(perfil, 0.145 + 0.063 * energia) * ventana
        filo = _luz(perfil + 0.055, 0.033) * ventana * _luz(self.u + 0.32, 0.51)
        tinte = _luz(perfil - 0.13, 0.22) * _luz(self.u - 0.26, 0.60)
        if estado == "pensando":
            filo *= 0.40 + 0.60 * _luz(self.u - 0.81 * math.sin(fase), 0.31)
        borde = _luz(d + 0.7, 1.3)
        media_luna = _luz(d + 4.1, 4.8)
        luz[zona] += cara * (self.reflejo_alto * 56.0 + banda * (69.0 + 59.0 * energia) + filo * 59.0)
        luz[zona] += media_luna * self.borde_claro * 98.0 + borde * (25.0 + 118.0 * self.borde_claro)
        reflejo[zona] += cara * (self.reflejo_bajo * 114.0 + tinte * (119.0 + 33.0 * energia))
        reflejo[zona] += media_luna * self.borde_color * 85.0 + borde * self.borde_color * 64.0
        blanco[zona] = (filo * cara * (85.0 + 35.0 * entrada)
                        + borde * self.borde_claro * (129.0 + 40.0 * entrada)
                        + media_luna * self.borde_claro * 22.0)
        _pintar(self.imagen, fondo, luz, reflejo, blanco, color, acento)
        return self.imagen


class DibujoLateral:
    """Un trazo curvo de luz con un reflejo tenue, en espejo a ambos lados."""

    def __init__(self, ancho, alto):
        self.imagen = np.empty((alto, ancho, 4), dtype=np.uint8)
        x = (np.arange(ancho, dtype=np.float32)[None, :] + 0.5) * ANCHO_LATERAL / ancho
        self.y = (np.arange(alto, dtype=np.float32)[:, None] + 0.5) / alto - 0.5
        alcance = _borde((np.abs(self.y) - 0.39) * 520.0, 15.0)
        recorte = alcance * _borde(x - 86.0, 27.0)
        curva = 19.0 + 38.0 * _luz(self.y, 0.21)
        distancia = x - curva
        lateral = x - 0.75 * curva + 5.0
        self.fondo = _luz(distancia, 18.0) * recorte * 34.0
        self.linea = _luz(distancia, 0.9) * alcance
        self.reflejo = _luz(distancia + 2.0, 10.0) * recorte
        self.contraluz = _luz(lateral, 0.67) * alcance * _luz(self.y, 0.28)
        self.filo = _luz(distancia, 3.2) * alcance

    def fotograma(self, color, acento, sonido, fase, entrada):
        recorrido = _luz(self.y - 0.38 * math.sin(fase * 0.68), 0.084 + 0.083 * sonido)
        pulso = _luz(self.y, 0.065 + 0.21 * sonido)
        apertura = _luz(np.abs(self.y) - 0.32 * (1.0 - entrada), 0.06) * entrada
        brillo = 62.0 + 86.0 * pulso * sonido + 83.0 * recorrido + 99.0 * apertura
        luz = self.linea * brillo + self.contraluz * (45.0 + 51.0 * pulso)
        reflejo = self.reflejo * (36.0 + 55.0 * recorrido + 71.0 * pulso * sonido + 80.0 * apertura)
        blanco = self.filo * (29.0 * recorrido + 56.0 * pulso * sonido + 37.0 * apertura)
        _pintar(self.imagen, self.fondo, luz, reflejo, blanco, color, acento)
        return self.imagen

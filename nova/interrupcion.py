"""Cortar a Nova mientras habla: «Nova, para», «Nova, basta», «Nova, calla», «Nova, silencio».

Mientras Nova habla, el micrófono también oye su voz por los altavoces. Para no
confundirla con una orden, hace falta que se cumplan dos cosas:

1. Un reconocedor que conoce esas frases y unas cuantas palabras corrientes (para no
   confundir cualquier cosa con ellas) las ha oído.
2. En el micrófono suena bastante más de lo que se explica por el eco de Nova,
   o sea, alguien más está hablando a la vez.
"""

import collections
import json

import numpy as np
from vosk import KaldiRecognizer

from oido import nivel

FRASES_PARAR = ["nova para", "nova basta", "nova calla", "nova silencio"]
# Solo mientras habla en inglés: el oído rápido (español) confunde "Nova, estoy..." o "Nova, está bien" con
# "nova stop" (probado el 2026-12-06). "enough", "quiet" y "wait" se confundían aún más: no se usan.
FRASES_PARAR_EN_INGLES = ["nova stop", "stop nova"]

RUIDO_DE_FONDO = 300       # nivel por debajo del cual se considera silencio
MARGEN_SOBRE_ECO = 2.0     # cuánto más fuerte que el eco tiene que sonar el micrófono
BLOQUES_DE_VOZ = 3         # bloques con alguien hablando necesarios en los últimos 3 s
# (3 s y no menos: Vosk da la frase por oída casi 1 s después de acabarla, y «Nova, para ya» dicho deprisa
# ya no tenía bastante voz en el último segundo y medio)
VENTANA_DE_VOZ = 30        # bloques de 0,1 s
CONFIANZA = 0.8
# A medias, la frase tiene que acabar en «Nova, para» y quedarse igual estos bloques seguidos (0,1 s cada uno).
# Lo que va oyendo a medias cambia mucho: «Nova, cierra del todo» pasaba un momento por «nova silencio».
PARCIALES_IGUALES = 3

# Palabras corrientes que también se le enseñan al reconocedor («señuelos»). Si solo conoce las frases de parar,
# encaja en ellas todo lo que oye: «Nova, cómo estás» le sonaba a «Nova, calla» y la cortaba (15 de 100 frases
# reales del usuario, el 2026-12-06; con los señuelos y PARCIALES_IGUALES, ninguna, y las de parar se siguen oyendo).
# Nunca cortan a Nova: solo cortan las frases de parar. No hay ninguna que suene como «para», «calla» o «basta»,
# para no perder las de verdad. (Las que no están en el vocabulario de Vosk se ignoran solas.)
SENUELOS = """
el la los las un una unos unas lo al del de en con sin por a y o u ni que pero si no mas menos muy ya
me te se le les nos mi mis tu tus su sus yo usted ustedes nosotros ella ellos esto eso esta este ese esa aqui ahi alli
como cuando donde cuanto cuanta cual quien porque pues bueno vale oye mira hola gracias adios bien mal claro
es son era fue ser estar estas estoy estamos hay tengo tiene tienes tenemos hace hacer hago haz hazlo
quiero quieres quiere puedes puede puedo podria necesito sabes sabe dime dice decir digo hablar habla
abre abrir cierra cerrar pon poner ponme busca buscar escribe escribir sube subir baja bajar quita quitar
llama llamar manda mandar envia enviar lee leer repite repetir sigue seguir vuelve volver cambia cambiar
copia pega guarda borra dale mirar explica explicame traduce resume apaga apagar enciende encender
entra entrar sal salir ve ven vamos voy vas va van espera esperar deja dejar pasa pasar paso
todo todos toda nada algo alguien otro otra otros mucho poco tanto siempre nunca ahora luego despues antes hoy ayer manana
tiempo hora dia noche tarde semana mes musica cancion video correo pantalla volumen brillo archivo archivos
carpeta documento pagina ventana mensaje palabra nombre numero casa cosa parte partes
siguiente anterior primero segundo ultimo nuevo nueva grande alto bajo largo corto fuerte
ordenador movil telefono google youtube internet programa aplicacion juego libro clase historia trabajo
uno dos tres cuatro cinco seis siete ocho nueve diez veinte cien mil
""".split()


def _con_el_nombre(palabras):
    """[(palabra, confianza)] con «no va» y «nueva» (como oye a veces «Nova») cambiados por «nova»."""
    juntas = []
    for palabra, confianza in palabras:
        if palabra == "va" and juntas and juntas[-1][0] == "no":
            juntas[-1] = ("nova", min(juntas[-1][1], confianza))
        else:
            juntas.append(("nova" if palabra == "nueva" else palabra, confianza))
    return juntas


class DetectorDeParar:
    def __init__(self, modelo, tasa):
        self._modelo = modelo
        self._tasa = tasa
        self._eco = None   # cuánto del sonido de los altavoces llega al micrófono (se va aprendiendo)
        self.empezar()

    def empezar(self, idioma="es"):
        """Llamar cada vez que Nova empieza a hablar (idioma: en el que habla)."""
        self._frases = FRASES_PARAR + (FRASES_PARAR_EN_INGLES if idioma == "en" else [])
        en_frases = {palabra for frase in self._frases for palabra in frase.split()}
        senuelos = [palabra for palabra in SENUELOS if palabra not in en_frases]
        self._rec = KaldiRecognizer(self._modelo, self._tasa, json.dumps(self._frases + senuelos + ["[unk]"]))
        self._rec.SetWords(True)
        self._hablando_otro = collections.deque(maxlen=VENTANA_DE_VOZ)
        self._proporciones = []
        self._seguidos = 0
        self._parcial = ""

    def terminar(self):
        """Llamar cuando Nova acaba de hablar: guarda lo aprendido sobre el eco."""
        if len(self._proporciones) >= 5:
            mediana = float(np.median(self._proporciones))
            self._eco = mediana if self._eco is None else 0.6 * self._eco + 0.4 * mediana

    def oir(self, bloque, nivel_altavoz):
        """bloque: audio del micrófono; nivel_altavoz: lo fuerte que sonaba Nova en ese momento.

        Devuelve True si le han pedido que se calle.
        """
        microfono = nivel(bloque)
        if nivel_altavoz > RUIDO_DE_FONDO:
            self._proporciones.append(microfono / nivel_altavoz)
        # Lo que se ha medido en esta frase manda; si aún es poco, lo aprendido en las anteriores.
        eco = float(np.median(self._proporciones)) if len(self._proporciones) >= 5 else self._eco
        if nivel_altavoz == 0:
            self._hablando_otro.append(microfono > RUIDO_DE_FONDO)
        elif eco is None:
            self._hablando_otro.append(False)   # aún no se sabe cuánto eco hay
        else:
            self._hablando_otro.append(microfono > MARGEN_SOBRE_ECO * eco * nivel_altavoz + RUIDO_DE_FONDO)

        if self._rec.AcceptWaveform(bloque):
            palabras = _con_el_nombre((p["word"], p["conf"]) for p in json.loads(self._rec.Result()).get("result", []))
            oida = any(f"{a} {b}" in self._frases and min(ca, cb) >= CONFIANZA
                       for (a, ca), (b, cb) in zip(palabras, palabras[1:]))
            self._seguidos = 0
            self._parcial = ""
        else:
            palabras = json.loads(self._rec.PartialResult()).get("partial", "").split()
            parcial = " ".join(p for p, _ in _con_el_nombre((p, 1.0) for p in palabras))
            parcial = parcial[:-3] if parcial.endswith(" ya") else parcial      # «Nova, para ya»
            al_final = any(parcial == f or parcial.endswith(" " + f) for f in self._frases)
            self._seguidos = (self._seguidos + 1 if parcial == self._parcial else 1) if al_final else 0
            self._parcial = parcial
            oida = self._seguidos >= PARCIALES_IGUALES
        return oida and sum(self._hablando_otro) >= BLOQUES_DE_VOZ

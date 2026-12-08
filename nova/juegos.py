"""Juegos breves para jugar con Nova, sin conexión."""

import random
import re
from datetime import datetime

from _util_modulos import Dictado, enumera
from comun import NUMEROS, Respuesta, normalizar, numero_de

_DECENAS = "treinta|cuarenta|cincuenta|sesenta|setenta|ochenta|noventa"
_UNIDADES = "un|uno|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve"
_NUMERO = rf"(?:[0-9]{{1,4}}|(?:{_DECENAS}) y (?:{_UNIDADES})|{'|'.join(NUMEROS)})"
_PARAR = {"para de jugar", "ya no quiero jugar", "se acabo el juego"}
_RENDIRSE = {"me rindo", "no lo se", "no se", "ni idea"}
_SI = {"si", "si otra", "otra", "otra vez", "vale", "de acuerdo", "por supuesto", "claro", "si por favor"}
_JUGADAS = ("piedra", "papel", "tijera")
_DESPEDIDA = "De acuerdo, lo dejamos aquí."


# La primera respuesta es la que dice Nova al revelar la solución.
ADIVINANZAS = (
    ("Blanca por dentro, verde por fuera. Si quiere que se lo diga, espere.", ("pera",)),
    ("Oro parece, plata no es. Quien no lo adivine, bien tonto es.", ("plátano", "banana", "banano")),
    ("Agua pasa por mi casa, cate de mi corazón.", ("aguacate", "palta")),
    ("Tengo agujas y no sé coser, tengo números y no sé leer.", ("reloj",)),
    ("Cuanto más se le quita, más grande se hace.", ("agujero", "hoyo", "hueco")),
    ("Me pisan y no me quejo, me cepillan si me mancho.", ("alfombra", "tapete", "felpudo")),
    ("Tiene dientes y no come, tiene cabeza y no es hombre.", ("ajo", "cabeza de ajo")),
    ("Lleva años en el mar y todavía no sabe nadar.", ("arena", "arena del mar")),
    ("Va siempre lleno, tiene dientes y no come. Le gusta andar por el pelo.", ("peine", "peineta")),
    ("Soy redondo como un queso y nadie puede darme un beso. De noche alumbro el cielo.", ("luna", "luna llena")),
    ("Sube llena y baja vacía. Si no se da prisa, la sopa se enfría.", ("cuchara",)),
    ("Con mi cara colorada y mi ojo negro, por el campo voy ligera en primavera.", ("amapola",)),
    ("Soy pequeña como un ratón y guardo la casa como un león.", ("llave", "llave de la puerta")),
    ("Una cajita blanca como la cal. Todos la saben abrir y nadie la sabe cerrar.", ("huevo",)),
    ("No tiene pies y corre, no tiene boca y murmura.", ("río", "arroyo")),
    ("Sin ser árbol tengo hojas, sin ser bestia un buen lomo, y mi nombre en cada tomo.", ("libro",)),
    ("Verde en el campo, negro en la plaza, rojo en la casa.", ("carbón", "carbón vegetal")),
    ("Todos pasan por mí, yo no paso por nadie. Todos preguntan por mí, yo no pregunto por nadie.", ("calle",)),
    ("Muchos soldaditos en fila, y al juntarlos ya queda cerrada la mochila.", ("cremallera", "cierre", "zíper")),
    ("Por el día ando con usted. Por la noche, sin una luz, me pierdo.", ("sombra",)),
    ("Tiene cuello y no tiene cabeza, tiene brazos y no tiene manos.", ("camisa", "chaqueta", "camiseta", "jersey")),
    ("Vuelo de noche, duermo de día y nunca verá plumas en el ala mía.", ("murciélago",)),
    ("Una señora muy aseñorada, que lo escucha todo y no entiende nada.", ("oreja", "oído")),
    ("Dos hermanas muy unidas que caminan al compás, con las piernas por delante y los ojos por detrás.", ("tijeras", "tijera")),
    ("En alto vive, en alto mora, en alto teje la tejedora.", ("araña",)),
    ("En el agua nací, en el agua me crié y si me echan al agua, en el agua moriré.", ("sal",)),
    ("Sin tener alas vuelo, sin tener ojos lloro. Cuando llego, el cielo se oscurece.", ("nube", "nubes")),
    ("Treinta y dos sillitas blancas en un viejo comedor, y una vieja parlanchina que las pisa sin temor.", ("boca", "dientes y lengua")),
    ("Soy blanca, caigo del cielo y en cuanto sale el sol me deshielo.", ("nieve",)),
    ("Un palito muy derechito y en su cabeza un sombrerito. Al rascarlo, hace fuego.", ("cerilla", "fósforo", "cerillo")),
    ("Largo, largo como un camino y cabe en un pucherito.", ("hilo", "ovillo", "ovillo de hilo")),
    ("Estoy al principio del oro, al final del plomo y en medio de la voz. ¿Quién soy?", ("o", "letra o")),
    ("Pequeña como una pera, alumbra la casa entera.", ("bombilla", "foco", "lámpara", "ampolleta")),
    ("Voy con mi casa al hombro, camino sin tener patas y marco mi huella con un hilito de plata.", ("caracol",)),
    ("Dos pinzas tengo, hacia atrás camino. De mar o de río, en el agua vivo.", ("cangrejo",)),
    ("Soy un animal pequeño. Añada una ene al final de rato y tendrá mi nombre en el acto.", ("ratón",)),
    ("No es cama ni es león y se esconde en cualquier rincón.", ("camaleón",)),
    ("Tiene escamas y no es pez. Tiene corona y no es rey.", ("piña", "ananá", "ananás")),
    ("De flor en flor voy sin descanso, y con lo que recojo hago algo muy dulce.", ("abeja", "abejas", "abeja melífera")),
)


TRIVIAL = (
    # Geografía.
    ("¿Cuál es la capital de Portugal?", ("Lisboa",)),
    ("¿Cuál es la capital de Canadá?", ("Ottawa",)),
    ("¿Cuál es la capital de Australia?", ("Canberra",)),
    ("¿Cuál es la capital de Japón?", ("Tokio", "Tokyo")),
    ("¿Cuál es la capital de Argentina?", ("Buenos Aires",)),
    ("¿Cuál es la capital de Marruecos?", ("Rabat",)),
    ("¿Qué océano es el más grande?", ("Pacífico", "Océano Pacífico")),
    ("¿Qué río pasa por París?", ("Sena", "Río Sena")),
    ("¿En qué país está la ciudad de Petra?", ("Jordania",)),
    ("¿En qué cordillera se encuentra el Everest?", ("Himalaya", "Cordillera del Himalaya")),
    ("¿En qué continente está el Sáhara?", ("África",)),
    ("¿Qué estrecho separa la península ibérica del norte de África?", ("Gibraltar", "Estrecho de Gibraltar")),
    # Historia.
    ("¿En qué año llegó Cristóbal Colón a América en su primer viaje?", ("1492", "mil cuatrocientos noventa y dos")),
    ("¿Quién fue el primer emperador romano?", ("Augusto", "César Augusto", "Octavio", "Octavio Augusto")),
    ("¿En qué año cayó el Muro de Berlín?", ("1989", "mil novecientos ochenta y nueve")),
    ("¿Quién fue la primera mujer en recibir un Premio Nobel?", ("Marie Curie", "Madame Curie", "María Curie")),
    ("¿En qué país comenzó la Revolución Industrial?", ("Reino Unido", "Inglaterra", "Gran Bretaña")),
    ("¿En qué isla pasó Napoleón su último destierro?", ("Santa Elena", "Isla de Santa Elena")),
    ("¿Qué civilización construyó Machu Picchu?", ("inca", "incas", "imperio inca", "civilización inca")),
    ("¿En qué país nació Leonardo da Vinci, según las fronteras actuales?", ("Italia",)),
    ("¿Qué ciudad romana quedó sepultada por el Vesubio y da nombre a un famoso yacimiento junto a Nápoles?", ("Pompeya",)),
    ("¿Cómo se apellidaban los hermanos que realizaron el primer vuelo motorizado y controlado en 1903?", ("Wright", "hermanos Wright")),
    ("¿Quién fue el primer presidente de Estados Unidos?", ("George Washington", "Washington", "Jorge Washington")),
    ("¿En qué año terminó la Segunda Guerra Mundial?", ("1945", "mil novecientos cuarenta y cinco")),
    # Ciencia.
    ("¿Qué planeta es conocido como el planeta rojo?", ("Marte",)),
    ("¿Cuál es el símbolo químico del oro?", ("Au", "a u")),
    ("¿Qué órgano bombea la sangre?", ("corazón",)),
    ("¿Cuál es el satélite natural de la Tierra?", ("Luna",)),
    ("¿Qué gas necesitan las personas para respirar?", ("oxígeno", "o dos", "o2")),
    ("¿Cuántos huesos tiene habitualmente el esqueleto de un adulto?", ("206", "doscientos seis")),
    ("¿Cuál es el planeta más cercano al Sol?", ("Mercurio",)),
    ("¿Cómo se llama el proceso que permite a las plantas producir alimento utilizando la luz?", ("fotosíntesis",)),
    ("¿Cuál es el elemento químico cuyo símbolo es Fe?", ("hierro",)),
    ("¿Cuál es la unidad del Sistema Internacional para medir la fuerza?", ("newton", "newtons", "n")),
    ("¿Qué clase de animal es la ballena?", ("mamífero", "mamífero marino", "mamíferos")),
    ("¿Qué nombre recibe el paso de líquido a sólido?", ("solidificación", "congelación")),
    # Deporte.
    ("¿Cuántos jugadores tiene en el campo un equipo de fútbol al empezar un partido?", ("11", "once")),
    ("¿En qué deporte se usa un volante y una raqueta?", ("bádminton",)),
    ("¿Cuántos anillos tiene el símbolo olímpico?", ("5", "cinco")),
    ("¿En qué deporte se disputa el Tour de Francia?", ("ciclismo", "ciclismo de carretera", "bicicleta")),
    ("¿Qué país ganó el Mundial masculino de fútbol de 2010?", ("España", "selección española")),
    ("¿Cuántos puntos vale un tiro libre en baloncesto?", ("1", "uno", "un punto")),
    ("¿De qué país es originario el judo?", ("Japón",)),
    ("¿En qué deporte se compite en Wimbledon?", ("tenis",)),
    ("¿Cómo se llama el golpe que mete la bola en el hoyo con un solo tiro en golf?", ("hoyo en uno", "hole in one")),
    ("¿Qué deporte practicaba Michael Jordan en los Chicago Bulls?", ("baloncesto", "básquetbol", "básquet", "basketball")),
    ("¿En qué deporte ganó ocho oros Michael Phelps en Pekín?", ("natación",)),
    ("¿Qué pieza del ajedrez se mueve en forma de ele?", ("caballo",)),
    # Cine.
    ("¿Quién dirigió la película Titanic de 1997?", ("James Cameron", "Cameron")),
    ("¿Cómo se llama el león protagonista de El rey león?", ("Simba",)),
    ("¿En qué saga de cine aparece Darth Vader?", ("Star Wars", "La guerra de las galaxias")),
    ("¿Qué actor interpretó a Forrest Gump?", ("Tom Hanks", "Hanks")),
    ("¿Cómo se llama el ogro verde protagonista de una saga de DreamWorks?", ("Shrek",)),
    ("¿Qué actor interpretó a Jack Sparrow en Piratas del Caribe?", ("Johnny Depp", "Depp")),
    ("¿Quién dirigió Jurassic Park, estrenada en 1993?", ("Steven Spielberg", "Spielberg")),
    ("¿Cómo se llama el vaquero de Toy Story?", ("Woody", "sheriff Woody")),
    ("¿A qué escuela de magia asiste Harry Potter?", ("Hogwarts", "Colegio Hogwarts")),
    ("¿Cuál es el apellido del niño protagonista de Solo en casa?", ("McCallister", "Kevin McCallister")),
    ("¿Cómo se llama el pez payaso que buscan en una película de Pixar?", ("Nemo",)),
    ("¿Quién dirigió El viaje de Chihiro?", ("Hayao Miyazaki", "Miyazaki")),
)


def _numero(texto):
    texto = re.sub(r"^(?:(?:el )?numero |el |creo que(?: es)? |es(?: el)? )", "", texto)
    return numero_de(texto) if re.fullmatch(_NUMERO, texto) else None


def _comparable(texto):
    texto = re.sub(r"^(?:es|creo que es|diria que es) ", "", normalizar(texto))
    return " ".join(p for p in texto.split() if p not in {"el", "la", "los", "las", "un", "una", "unos", "unas"})


def _cerca(dicha, esperada):
    if dicha == esperada:
        return True
    largo = len(esperada)
    if largo < 5 or any(c.isdigit() for c in dicha + esperada):
        return False
    limite = 1 if largo < 9 else 2
    if abs(len(dicha) - largo) > limite:
        return False
    # Distancia de edición: sustituir, quitar o añadir una letra cuesta un punto.
    fila = list(range(largo + 1))
    for i, letra in enumerate(dicha, start=1):
        siguiente = [i]
        for j, otra in enumerate(esperada, start=1):
            siguiente.append(min(fila[j] + 1, siguiente[j - 1] + 1, fila[j - 1] + (letra != otra)))
        fila = siguiente
    return fila[-1] <= limite


def _acierta(dicha, respuestas):
    return any(_cerca(dicha, _comparable(esperada)) for esperada in respuestas)


class Juegos:
    """Ofrece juegos y guarda cada partida en su conversación."""

    def __init__(self, azar=None):
        self.azar = azar if azar is not None else random.Random()

    def responder(self, comando: str, original: str, ahora: datetime) -> Respuesta | None:
        if m := re.fullmatch(rf"(?:tira|lanza) (?P<cantidad>{_NUMERO}) dados?(?: de (?P<caras>{_NUMERO}) caras)?", comando):
            cantidad = _numero(m["cantidad"])
            caras = _numero(m["caras"]) if m["caras"] else 6
            if not 1 <= cantidad <= 20 or caras < 2:
                return Respuesta("Puedo tirar de 1 a 20 dados, con al menos 2 caras.")

            def tirar():
                tiradas = [str(self.azar.randint(1, caras)) for _ in range(cantidad)]
                return f"Ha salido {tiradas[0]}." if cantidad == 1 else f"Han salido {enumera(tiradas)}."

            return Respuesta("Tiro los dados.", accion=tirar)
        if re.fullmatch(r"cara o cruz|(?:tira|lanza) (?:una|la) moneda", comando):
            return Respuesta("Lanzo la moneda.", accion=lambda: f"Ha salido {self.azar.choice(('cara', 'cruz'))}.")
        if m := re.fullmatch(rf"(?:(?:dime |dame )?(?:un )?numero (?:al azar )?)"
                             rf"(?:del (?P<desde>{_NUMERO}) al (?P<hasta>{_NUMERO})|"
                             rf"entre (?P<minimo>{_NUMERO}) y (?P<maximo>{_NUMERO}))", comando):
            minimo, maximo = _numero(m["desde"] or m["minimo"]), _numero(m["hasta"] or m["maximo"])
            if minimo > maximo:
                return Respuesta("El primer número debe ser el menor.")
            return Respuesta("Elijo un número.", accion=lambda: f"El {self.azar.randint(minimo, maximo)}.")
        if m := re.fullmatch(r"(?:elige|escoge|decide) entre (?P<opciones>.+)", comando):
            texto = Dictado(comando, original).grupo(m, "opciones", signos=True)
            opciones = [p.strip(" .¿?¡!") for p in re.split(r",|\s+(?:y|o|u)\s+", texto, flags=re.IGNORECASE)
                        if normalizar(p)]
            if len(opciones) >= 2:
                return Respuesta("Elijo una opción.", fiable=False,
                                 accion=lambda: f"Me quedo con {self.azar.choice(opciones)}.")
        if re.fullmatch(r"adivina el numero|juguemos a adivinar (?:un|el) numero", comando):
            return self._partida(self._numero_secreto)
        if re.fullmatch(r"(?:juguemos a )?piedra papel (?:(?:o|y) )?tijeras?", comando):
            return self._partida(self._piedra)
        if re.fullmatch(r"(?:dime|cuentame) una adivinanza|juguemos a (?:las )?adivinanzas", comando):
            return self._partida(self._adivina)
        if re.fullmatch(r"juguemos al trivial|(?:hazme|dime) preguntas de cultura general", comando):
            return self._partida(self._trivial)
        return None

    def _partida(self, preparar):
        """La vista previa de la respuesta no gasta azar ni empieza la partida."""
        copia = random.Random()
        copia.setstate(self.azar.getstate())
        prevista = preparar(copia)
        partida = None

        def comenzar():
            nonlocal partida
            if partida is None:
                partida = preparar(self.azar)
            return partida.texto

        def contestar(comando):
            return (partida or prevista).al_contestar(comando)

        return Respuesta(prevista.texto, accion=comenzar, al_contestar=contestar, fiable=False)

    @staticmethod
    def _numero_secreto(azar):
        secreto = azar.randint(1, 100)

        def turno(texto, intentos, puede_repetir=True):
            def contestar(comando):
                if comando in _PARAR:
                    return Respuesta("Como desee. Hasta la próxima partida.", fiable=False)
                if comando in _RENDIRSE:
                    return Respuesta(f"El número era {secreto}.", fiable=False)
                numero = _numero(comando)
                if numero is None or not 1 <= numero <= 100:
                    if puede_repetir:
                        return turno("Diga un número del 1 al 100, o diga me rindo.", intentos, puede_repetir=False)
                    return Respuesta(_DESPEDIDA, fiable=False)
                total = intentos + 1
                if numero == secreto:
                    intentos_hablados = "1 intento" if total == 1 else f"{total} intentos"
                    return Respuesta(f"Enhorabuena. Lo adivinó en {intentos_hablados}.", fiable=False)
                return turno("Más alto." if numero < secreto else "Más bajo.", total)

            return Respuesta(texto, al_contestar=contestar, fiable=False)

        return turno("He pensado un número del 1 al 100. ¿Cuál cree que es?", 0)

    def _otra(self, texto, preparar):
        def contestar(comando):
            if comando in _SI:
                return self._partida(preparar)
            return Respuesta(_DESPEDIDA, fiable=False)

        return Respuesta(texto + " ¿Otra?", al_contestar=contestar, fiable=False)

    def _piedra(self, azar):
        jugada = azar.choice(_JUGADAS)

        def turno(texto, puede_repetir):
            def contestar(comando):
                if comando in _PARAR or comando in _RENDIRSE:
                    return Respuesta("Como desee. Hasta la próxima partida.", fiable=False)
                propia = re.sub(r"^(?:elijo|escojo|digo|saco) ", "", _comparable(comando)).removesuffix("s")
                if propia not in _JUGADAS:
                    if puede_repetir:
                        return turno("Diga piedra, papel o tijera.", puede_repetir=False)
                    return Respuesta(_DESPEDIDA, fiable=False)
                diferencia = (_JUGADAS.index(jugada) - _JUGADAS.index(propia)) % len(_JUGADAS)
                veredicto = ("Empate.", "Esta vez gano yo.", "Ha ganado usted.")[diferencia]
                return self._otra(f"Yo saco {jugada}. {veredicto}", self._piedra)

            return Respuesta(texto, al_contestar=contestar, fiable=False)

        return turno("¿Piedra, papel o tijera?", puede_repetir=True)

    def _adivina(self, azar, anterior=None):
        pregunta, respuestas = azar.choice([p for p in ADIVINANZAS if p != anterior])

        def contestar(comando):
            if comando in _PARAR:
                return Respuesta("Como desee. Hasta la próxima partida.", fiable=False)
            if _acierta(_comparable(comando), respuestas):
                texto = "Ha acertado."
            elif comando in _RENDIRSE:
                texto = f"La respuesta era {respuestas[0]}."
            else:
                texto = f"Esta vez no. La respuesta era {respuestas[0]}."
            return self._otra(texto, lambda azar: self._adivina(azar, (pregunta, respuestas)))

        return Respuesta(pregunta, al_contestar=contestar, fiable=False)

    @staticmethod
    def _trivial(azar):
        preguntas = azar.sample(TRIVIAL, 5)

        def marcador(aciertos, jugadas):
            return f"Ha acertado {aciertos} de {jugadas}."

        def turno(indice, aciertos, anterior=""):
            pregunta, respuestas = preguntas[indice]

            def contestar(comando):
                if comando in _PARAR:
                    return Respuesta(f"{marcador(aciertos, indice)} Hasta la próxima partida.", fiable=False)
                correcta = _acierta(_comparable(comando), respuestas)
                total = aciertos + correcta
                texto = "Correcto." if correcta else f"La respuesta era {respuestas[0]}."
                if indice + 1 == len(preguntas):
                    return Respuesta(f"{texto} {marcador(total, len(preguntas))}", fiable=False)
                return turno(indice + 1, total, texto + " ")

            return Respuesta(anterior + pregunta, al_contestar=contestar, fiable=False)

        return turno(0, 0)

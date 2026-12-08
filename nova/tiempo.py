"""Consultas y previsiones del tiempo con Open-Meteo."""

import json
import re
from datetime import date, datetime, timedelta
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from _util_modulos import DatosJson, Dictado
from comun import NoSePuede, Respuesta, normalizar

_ARCHIVO = Path(__file__).with_name("tiempo.json")
_GEOCODIFICAR = "https://geocoding-api.open-meteo.com/v1/search"
_PREVISION = "https://api.open-meteo.com/v1/forecast"
_ACTUALES = "temperature_2m,weather_code,apparent_temperature,precipitation"
_DIARIOS = "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
_ERROR = "No consigo consultar el tiempo ahora mismo."
_SEMANA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_DIAS = {normalizar(dia): dia for dia in _SEMANA}
_DIA = rf"(?:(?:pasado |esta )?ma[ñn]ana|hoy|ahora(?: mismo)?|(?:el |el proximo |proximo )?(?:{'|'.join(_DIAS)}))"
_PREGUNTAS = {
    "tiempo": r"que tiempo (?:hace|hara|va a hacer)(?! falta)",
    "temperatura": r"que temperatura (?:hace|hara|hay)|cuantos grados (?:hace|hara|hay)",
    "lluvia": r"va a llover|llovera",
    "paraguas": r"necesito (?:un )?paraguas|(?:hace|hara) falta (?:un )?paraguas",
    "frío": r"(?:hace|hara|va a hacer) frio",
}
_CODIGOS = {
    0: "cielo despejado", 1: "cielo casi despejado", 2: "nubes y claros", 3: "cielo nublado",
    45: "niebla", 48: "niebla helada",
    51: "llovizna ligera", 53: "llovizna moderada", 55: "llovizna intensa",
    56: "llovizna helada ligera", 57: "llovizna helada intensa",
    61: "lluvia ligera", 63: "lluvia moderada", 65: "lluvia intensa",
    66: "lluvia helada ligera", 67: "lluvia helada intensa",
    71: "nieve ligera", 73: "nieve moderada", 75: "nieve intensa", 77: "granos de nieve",
    80: "chubascos ligeros", 81: "chubascos moderados", 82: "chubascos intensos",
    85: "chubascos de nieve ligeros", 86: "chubascos de nieve fuertes",
    95: "tormenta", 96: "tormenta con algo de granizo", 99: "tormenta con granizo fuerte",
}
_CON_LLUVIA = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}
_CON_NIEVE = {71, 73, 75, 77, 85, 86}
_NO_CIUDAD = {
    "casa", "mi casa", "el trabajo", "la oficina", "el coche", "el ordenador", "la cama",
    "la calle", "la ciudad", "el centro", "clase", "el colegio", "la escuela", "la universidad",
    "youtube", "spotify", "google", "internet", "bing", "la web", "la pantalla", "aqui", "ahi",
    "si", "no", "no se", "no lo se", "ni idea", "no me acuerdo",
}


def _pedir(url):
    with urlopen(Request(url, headers={"User-Agent": "Nova-asistente"}), timeout=8) as respuesta:
        return json.load(respuesta)


def _ciudad_valida(ciudad):
    nombre = normalizar(ciudad)
    return (any(letra.isalpha() for letra in nombre) and nombre not in _NO_CIUDAD
            and re.search(r" (?:en (?:google|youtube|internet)|por favor)$", nombre) is None)


def _dia_pedido(dia, hoy):
    nombre = re.sub(r"^(?:el )?(?:proximo )?", "", (dia or "").replace("manana", "mañana"))
    if nombre in _DIAS:
        indice = _SEMANA.index(_DIAS[nombre])
        return (indice - hoy.weekday()) % 7 or 7, f"El {_DIAS[nombre]}"
    if nombre == "pasado mañana":
        return 2, "Pasado mañana"
    if nombre == "mañana":
        return 1, "Mañana"
    return 0, "Hoy"


def _grados(valor):
    return f"{valor} {'grado' if abs(valor) == 1 else 'grados'}"


class Tiempo:
    """Recuerda la ciudad habitual y consulta el tiempo al ejecutar la respuesta."""

    def __init__(self, archivo=_ARCHIVO, pedir=None):
        self._datos = DatosJson(archivo)
        self.pedir = pedir if pedir is not None else _pedir

    def responder(self, comando: str, original: str, ahora: datetime) -> Respuesta | None:
        dictado = Dictado(comando, original)
        cambio = r"(?:estoy en|mi ciudad es|cambia (?:mi|la) ciudad a|pon (?:mi|la) ciudad en) (?P<ciudad>.+)"
        if m := re.fullmatch(cambio, comando):
            ciudad = dictado.grupo(m, "ciudad")
            if _ciudad_valida(ciudad):
                texto = f"De acuerdo. Usaré {ciudad} para el tiempo."
                return Respuesta(texto, accion=lambda: self._guardar(ciudad), fiable=False, dictado=True)
            return None

        for asunto, pregunta in _PREGUNTAS.items():
            forma = (rf"(?:{pregunta})(?: (?P<antes>{_DIA}))?"
                     rf"(?: en (?P<ciudad>.+?)(?: (?P<despues>{_DIA}))?)?")
            m = re.fullmatch(forma, comando)
            if m is None or (m["antes"] and m["despues"]):
                continue
            ciudad = dictado.grupo(m, "ciudad")
            if m["ciudad"] and not _ciudad_valida(ciudad):
                return None
            dia = m["antes"] or m["despues"]
            if dia is None and (re.search(r"\bhara\b", comando) or "va a hacer" in comando):
                dia = "hoy"
            if ciudad:
                return self._consulta(ciudad, asunto, dia, ahora)
            habitual = self._datos.leer().get("ciudad")
            if habitual:
                return self._consulta(habitual, asunto, dia, ahora)
            return self._pedir_ciudad(asunto, dia, ahora)
        return None

    def _pedir_ciudad(self, asunto, dia, ahora):
        def contestar(ciudad, puede_repetir=True):
            ciudad = re.sub(r"^(?:estoy en|mi ciudad es|en) ", "", ciudad.strip(), flags=re.IGNORECASE)
            if not _ciudad_valida(ciudad):
                if puede_repetir:
                    return Respuesta("Dígame el nombre de la ciudad, por favor.",
                                     al_contestar=reintentar, fiable=False, dictado=True)
                return Respuesta("De acuerdo, dejamos la consulta para otra ocasión.", fiable=False)
            return self._consulta(ciudad, asunto, dia, ahora, guardar=True)

        def reintentar(ciudad):
            return contestar(ciudad, puede_repetir=False)

        return Respuesta("¿En qué ciudad está usted?", al_contestar=contestar, fiable=False, dictado=True)

    def _guardar(self, ciudad):
        self._datos.cambiar(lambda datos: datos.update(ciudad=ciudad))

    def _consulta(self, ciudad, asunto, dia, ahora, guardar=False):
        def consultar():
            try:
                geodatos = self.pedir(f"{_GEOCODIFICAR}?{urlencode(dict(name=ciudad, count=1, language='es'))}")
                if geodatos.get("error"):
                    raise ValueError("No se pudo geocodificar.")
                lugares = geodatos.get("results")
                if not lugares:
                    return f"No encuentro la ciudad de {ciudad}."
                lugar = lugares[0]
                nombre = lugar.get("name") or ciudad
                parametros = dict(latitude=lugar["latitude"], longitude=lugar["longitude"], current=_ACTUALES,
                                  daily=_DIARIOS, timezone="auto")
                datos = self.pedir(f"{_PREVISION}?{urlencode(dict(parametros, forecast_days=7))}")
                diario = datos["daily"]
                fechas = diario.get("time")
                hoy = date.fromisoformat(fechas[0]) if fechas else ahora.date()
                dias, cuando = _dia_pedido(dia, hoy)
                if dias == 7 and len(diario["weather_code"]) <= dias:
                    # Hoy ocupa el primer día. El mismo día de la semana cae fuera de esa tanda.
                    fecha = (hoy + timedelta(days=dias)).isoformat()
                    datos = self.pedir(f"{_PREVISION}?{urlencode(dict(parametros, start_date=fecha, end_date=fecha))}")
                    dias = 0
                texto = self._describir(datos, dias, cuando, nombre, asunto, dia)
            except (OSError, HTTPException, AttributeError, IndexError, KeyError, TypeError, ValueError,
                    OverflowError) as error:
                raise NoSePuede(_ERROR) from error
            if guardar:
                self._guardar(nombre)
            return texto

        return Respuesta(_ERROR, antes="Lo consulto.", accion=consultar,
                         al_cortar=lambda: "Como desee.", fiable=False, dictado=guardar)

    @staticmethod
    def _describir(datos, dias, cuando, ciudad, asunto, dia):
        diario = datos["daily"]
        codigo = diario["weather_code"][dias]
        maxima = round(diario["temperature_2m_max"][dias])
        minima = round(diario["temperature_2m_min"][dias])
        probabilidad = diario["precipitation_probability_max"][dias]
        actual = cuando == "Hoy" and (dia is None or dia.startswith("ahora"))
        condicion = _CODIGOS.get(codigo)
        if actual and asunto in {"tiempo", "temperatura", "frío"}:
            corriente = datos["current"]
            grados = round(corriente["temperature_2m"])
            sensacion = corriente.get("apparent_temperature")
            if asunto == "frío":
                efectiva = round(sensacion) if sensacion is not None else grados
                respuesta = "Sí, hace frío." if efectiva <= 10 else "No parece que haga frío."
                texto = f"{respuesta} En {ciudad} hace {_grados(grados)}."
                if efectiva != grados:
                    texto += f" La sensación es de {_grados(efectiva)}."
                return texto
            cielo = _CODIGOS.get(corriente["weather_code"])
            detalle = f", con {cielo}" if cielo else ""
            texto = f"En {ciudad} ahora hace {_grados(grados)}{detalle}."
            if asunto == "temperatura":
                return texto
            texto += f" Hoy, máxima de {maxima} y mínima de {minima}."
        else:
            detalle = f" se espera {condicion}, con" if condicion else ""
            texto = (f"{cuando} en {ciudad}{detalle} temperaturas entre {minima} y {maxima} grados."
                     if condicion else f"{cuando} en {ciudad} habrá entre {minima} y {maxima} grados.")
        if probabilidad is not None:
            tipo = "precipitación" if codigo in _CON_NIEVE else "lluvia"
            texto += f" Hay un {round(probabilidad)} % de probabilidad de {tipo}."
        if asunto == "paraguas":
            precipitacion_actual = (datos.get("current", {}).get("precipitation") or 0) if actual else 0
            llevar = precipitacion_actual > 0 or codigo in _CON_LLUVIA or (probabilidad is not None and probabilidad >= 40)
            texto += " Sí, mejor lleve paraguas." if llevar else " No parece que le haga falta un paraguas."
        elif asunto == "lluvia" and codigo not in _CON_NIEVE:
            llover = codigo in _CON_LLUVIA or (probabilidad is not None and probabilidad >= 40)
            texto += " Es probable que llueva." if llover else " No parece que vaya a llover."
        elif asunto == "frío":
            texto += " Sí, conviene abrigarse." if minima <= 10 else " No parece que vaya a hacer frío."
        return texto

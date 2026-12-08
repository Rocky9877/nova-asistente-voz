"""Temporizadores, alarmas y recordatorios de Nova.

Se guardan en avisos.json, así no se pierden si Nova se cierra. Solo suenan con Nova encendida:
si un recordatorio vence con Nova apagada, lo dice en cuanto vuelve a arrancar.
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from comun import hora_en_palabras, normalizar, numero_de

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
UNIDADES = {"segundo": 1, "segundos": 1, "seg": 1, "minuto": 60, "minutos": 60, "min": 60,
            "hora": 3600, "horas": 3600, "h": 3600}
# tipo -> (singular, plural, "ningún/ninguna", "cancelado/cancelada")
NOMBRES = {
    "temporizador": ("temporizador", "temporizadores", "ningún", "cancelado"),
    "alarma": ("alarma", "alarmas", "ninguna", "cancelada"),
    "recordatorio": ("recordatorio", "recordatorios", "ningún", "cancelado"),
}


# --- Entender cuánto tiempo y cuándo ---------------------------------------------

def duracion_de(texto):
    """'5 minutos', 'una hora y media', 'media hora', '1 hora 30 minutos' -> segundos (o None)."""
    texto = re.sub(r"\b(un )?cuarto de hora\b", "15 minutos", texto)
    texto = re.sub(r"\bmedia hora\b", "30 minutos", texto)
    total, numero, ultima = 0.0, [], None
    for palabra in texto.split():
        if palabra in UNIDADES:
            n = numero_de(" ".join(numero)) if numero else 1      # "hora y media": una hora
            if n is None:
                return None
            total, ultima, numero = total + n * UNIDADES[palabra], UNIDADES[palabra], []
        elif palabra == "y" and not numero:
            continue
        elif palabra in ("media", "medio", "cuarto") and not numero and ultima:
            total += ultima * (0.25 if palabra == "cuarto" else 0.5)   # "una hora y media"
        else:
            numero.append(palabra)
    return int(total) if total > 0 and not numero else None


def _hora_y_minutos(texto):
    """'7', 'siete y media', '7 30', 'doce menos cuarto' -> (hora, minutos) o None."""
    m = re.fullmatch(r"(?P<h>\S+)( (?P<signo>y|menos) (?P<min>.+)| (?P<mm>\d{1,2}))?", texto)
    if not m:
        return None
    hora = numero_de(m.group("h"))
    if hora is None:
        return None
    minutos = 0
    if m.group("mm"):
        minutos = int(m.group("mm"))
    elif m.group("min"):
        minutos = {"cuarto": 15, "media": 30}.get(m.group("min"), numero_de(m.group("min")))
        if minutos is None:
            return None
        if m.group("signo") == "menos":
            hora, minutos = hora - 1, 60 - minutos
    if not (0 <= hora <= 24 and 0 <= minutos < 60):
        return None
    return hora, minutos


CUANDO_RELOJ = re.compile(
    r"(?P<dia>(pasado )?mañana )?((a|para|sobre|hacia) )?(las|la) (?P<hora>.+?)"
    r"( (?P<periodo>de la mañana|de la tarde|de la noche|de la madrugada|del mediodia|p m|pm|a m|am))?")


def momento_de(texto, ahora):
    """Cuándo: 'en 10 minutos', 'dentro de una hora', 'a las 7 y media', 'mañana a las 8 de la tarde'...
    -> fecha y hora (o None si no lo entiende)."""
    texto = re.sub(r"\ben punto\b", "", texto)
    texto = re.sub(r"\b(a|al) mediodia\b", "a las 12 del mediodia", texto)
    texto = re.sub(r"\ba medianoche\b", "a las 12 de la noche", texto)
    texto = " ".join(texto.split())

    m = re.fullmatch(r"(en|dentro de) (?P<tiempo>.+)", texto)
    if m:
        segundos = duracion_de(m.group("tiempo"))
        return ahora + timedelta(seconds=segundos) if segundos else None

    m = CUANDO_RELOJ.fullmatch(texto)
    if not m:
        return None
    hora_min = _hora_y_minutos(m.group("hora"))
    if hora_min is None:
        return None
    h, minutos = hora_min
    periodo = (m.group("periodo") or "").replace(" ", "")
    if periodo in ("delatarde", "pm") and h < 12:
        h += 12
    elif periodo == "delanoche":
        h = 0 if h == 12 else h + 12 if 5 <= h < 12 else h    # "las diez de la noche", "las dos de la noche"
    elif periodo in ("delamadrugada", "am", "delamañana") and h == 12:
        h = 0 if periodo != "delamañana" else 12
    elif periodo == "delmediodia" and 1 <= h <= 4:
        h += 12                                                # "la una del mediodía"
    if h == 24:
        h = 0
    if h > 23:
        return None

    if m.group("dia"):                       # "mañana a las 8", "pasado mañana a las 5"
        dia = ahora.date() + timedelta(days=2 if m.group("dia").startswith("pasado") else 1)
        if not periodo and 1 <= h <= 6:
            h += 12                          # "mañana a las 5": por la tarde
        return datetime.combine(dia, time(h, minutos))

    # Sin decir el día: la próxima vez que sean esas horas ("a las 7" puede ser 7:00 o 19:00).
    horas = [h] if periodo or h == 0 or h > 12 else sorted({h % 12, h % 12 + 12})
    for dias in (0, 1):
        for hora in horas:
            momento = datetime.combine(ahora.date() + timedelta(days=dias), time(hora, minutos))
            if momento > ahora:
                return momento
    return None


def separar_cuando(texto, ahora):
    """'en 10 minutos que saque la ropa' -> (momento, 'que saque la ropa').
    Busca el cuándo al principio o al final de la frase. Si no hay, (None, texto)."""
    palabras = texto.split()
    for k in range(len(palabras), 0, -1):      # al principio (el trozo más largo que se entienda)
        momento = momento_de(" ".join(palabras[:k]), ahora)
        if momento:
            return momento, " ".join(palabras[k:])
    for k in range(1, len(palabras)):          # o al final
        momento = momento_de(" ".join(palabras[k:]), ahora)
        if momento:
            return momento, " ".join(palabras[:k])
    return None, texto


# --- Decirlo ----------------------------------------------------------------------

def duracion_hablada(segundos):
    """330 -> '5 minutos y 30 segundos'; 5400 -> 'una hora y 30 minutos'."""
    segundos = max(0, int(round(segundos)))
    horas, resto = divmod(segundos, 3600)
    minutos, segs = divmod(resto, 60)
    partes = []
    if horas:
        partes.append("una hora" if horas == 1 else f"{horas} horas")
    if minutos:
        partes.append("un minuto" if minutos == 1 else f"{minutos} minutos")
    if segs and not horas and minutos < 10:
        partes.append("un segundo" if segs == 1 else f"{segs} segundos")
    if not partes:
        return "unos segundos"
    return partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " y " + partes[-1]


def momento_hablado(momento, ahora):
    """'las siete y media de la tarde', 'mañana a las ocho de la mañana', 'el lunes a las...'."""
    hora = hora_en_palabras(momento)
    dias = (momento.date() - ahora.date()).days
    if dias == 0:
        return hora
    if dias == 1 and (momento.hour, momento.minute) == (0, 0):
        return "esta noche a las doce"                  # medianoche: mejor que "mañana a las doce"
    if dias == 1:
        return f"mañana a {hora}"
    if dias == 2:
        return f"pasado mañana a {hora}"
    return f"el {DIAS[momento.weekday()]} a {hora}"


def cuando_hablado(momento, ahora):
    """'dentro de 10 minutos', 'a las ocho de la tarde', 'mañana a las ocho de la mañana'."""
    falta = (momento - ahora).total_seconds()
    if falta < 3600:
        return f"dentro de {duracion_hablada(falta)}"
    texto = momento_hablado(momento, ahora)
    return f"a {texto}" if texto.startswith("la") else texto


def frase_recordatorio(texto):
    """Cómo recuerda algo: 'que saque la ropa', 'llamar a mamá', 'la reunión'."""
    if not texto:
        return "Me pidió que le avisara a esta hora."
    texto = texto[:1].lower() + texto[1:]
    palabras = normalizar(texto).split()
    if palabras[0] == "que":
        return f"Le recuerdo {texto}."
    if re.fullmatch(r"\w+(ar|er|ir)(lo|la|los|las|le|les|me|se|te|nos)?", palabras[0]):
        return f"Le recuerdo que tiene que {texto}."                 # "llamar a mamá"
    return f"Le recuerdo: {texto}."


# --- Los avisos ---------------------------------------------------------------------

@dataclass
class Aviso:
    tipo: str              # "temporizador", "alarma" o "recordatorio"
    cuando: datetime
    texto: str = ""        # recordatorio: qué recordar; alarma: para qué es (tal como se dijo, con tildes)
    duracion: int = 0      # temporizador: cuántos segundos se pidieron
    atrasado: bool = False  # venció con Nova apagada

    def frase(self, ahora):
        """Lo que dice Nova cuando llega la hora."""
        if self.tipo == "temporizador":
            return f"Disculpe. El temporizador de {duracion_hablada(self.duracion)} ha terminado."
        if self.tipo == "alarma":
            texto = hora_en_palabras(ahora)
            para = f" para {self.texto}" if self.texto else ""          # "para ir al gimnasio"
            return f"{'Es' if texto.startswith('la ') else 'Son'} {texto}. Es la hora de su alarma{para}."
        if self.atrasado:
            return "Mientras estaba desconectada venció un recordatorio. " + frase_recordatorio(self.texto)
        return "Disculpe la interrupción. " + frase_recordatorio(self.texto)

    def descripcion(self, ahora):
        """Cómo lo describe al preguntarle qué tiene pendiente."""
        if self.tipo == "temporizador":
            falta = duracion_hablada((self.cuando - ahora).total_seconds())
            return f"un temporizador de {duracion_hablada(self.duracion)}, al que le quedan {falta}"
        if self.tipo == "alarma":
            para = f", para {self.texto}" if self.texto else ""
            return f"una alarma para {momento_hablado(self.cuando, ahora)}{para}"
        que = f": {self.texto}" if self.texto else ""
        return f"un recordatorio {cuando_hablado(self.cuando, ahora)}{que}"

    def a_diccionario(self):
        return {"tipo": self.tipo, "cuando": self.cuando.isoformat(timespec="seconds"),
                "texto": self.texto, "duracion": self.duracion}


class Avisos:
    def __init__(self, archivo=None, ahora=None):
        """archivo: dónde se guardan (None: solo en memoria, para las pruebas)."""
        self._archivo = archivo
        self._lista = []
        if archivo is not None:
            self._cargar(ahora or datetime.now())

    def _cargar(self, ahora):
        try:
            datos = json.loads(self._archivo.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for d in datos:
            try:
                aviso = Aviso(d["tipo"], datetime.fromisoformat(d["cuando"]), d.get("texto", ""),
                              int(d.get("duracion", 0)))
            except (KeyError, ValueError, TypeError):
                continue
            if aviso.cuando <= ahora:
                if aviso.tipo != "recordatorio":
                    continue            # una alarma o un temporizador pasados ya no sirven
                aviso.atrasado = True   # un recordatorio sí: lo dice en cuanto arranca
            self._lista.append(aviso)
        self._guardar()

    def _guardar(self):
        if self._archivo is None:
            return
        try:
            self._archivo.write_text(json.dumps([a.a_diccionario() for a in self._lista],
                                                ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    def anadir(self, aviso):
        self._lista.append(aviso)
        self._guardar()

    def pendientes(self, tipo=None):
        """Los avisos que faltan, del más cercano al más lejano (solo de un tipo, si se dice)."""
        return sorted((a for a in self._lista if tipo in (None, a.tipo)), key=lambda a: a.cuando)

    def quitar(self, tipo=None):
        """Quita todos los avisos (o los de un tipo). Devuelve cuántos ha quitado."""
        antes = len(self._lista)
        self._lista = [a for a in self._lista if tipo not in (None, a.tipo)]
        self._guardar()
        return antes - len(self._lista)

    def vencidos(self, ahora=None):
        """Los avisos a los que ya les ha llegado la hora (y los quita de la lista)."""
        ahora = ahora or datetime.now()
        vencidos = [a for a in self._lista if a.cuando <= ahora]
        if vencidos:
            self._lista = [a for a in self._lista if a.cuando > ahora]
            self._guardar()
        return sorted(vencidos, key=lambda a: a.cuando)


def describir(lista, tipo, ahora):
    """Lo que tiene pendiente, para decirlo."""
    if not lista:
        if tipo:
            singular, _, ninguno, _ = NOMBRES[tipo]
            return f"No tiene {ninguno} {singular}."
        return "No tiene nada pendiente: ni alarmas, ni recordatorios, ni temporizadores."
    partes = [a.descripcion(ahora) for a in lista]
    if len(partes) == 1:
        return f"Tiene {partes[0]}."
    return f"Tiene {len(partes)} avisos: " + "; ".join(partes[:-1]) + "; y " + partes[-1] + "."

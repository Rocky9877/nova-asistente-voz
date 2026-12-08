"""Rutinas de voz que reúnen varias órdenes de Nova."""

import re
from datetime import datetime
from pathlib import Path
from threading import Event

from _util_modulos import DatosJson, Dictado, enumera
from comun import NoSePuede, Respuesta, normalizar

_ARCHIVO = Path(__file__).with_name("rutinas.json")
_PAUSA = 1.5
_ARTICULOS = {"el", "la", "los", "las", "un", "una", "unos", "unas"}
_VERBOS = (
    "abre abra abrir", "pon ponga poner", "ponme pongame ponerme", "cierra cierre cerrar", "baja baje bajar",
    "sube suba subir", "busca busque buscar", "enciende encienda encender", "apaga apague apagar",
    "inicia inicie iniciar", "empieza empiece empezar", "muestra muestre mostrar", "activa active activar",
    "desactiva desactive desactivar", "ejecuta ejecute ejecutar", "lanza lance lanzar", "cambia cambie cambiar",
    "ajusta ajuste ajustar", "configura configure configurar", "establece establezca establecer",
    "silencia silencie silenciar", "quita quite quitar", "reanuda reanude reanudar", "pausa pause pausar",
    "para pare parar", "continua continue continuar", "deten detenga detener", "reproduce reproduzca reproducir",
    "lee lea leer", "dime digame decirme", "di diga decir", "escribe escriba escribir", "anota anote anotar",
    "apunta apunte apuntar", "añade añada añadir", "crea cree crear", "recuerda recuerde recordar",
    "programa programe programar", "guarda guarde guardar", "borra borre borrar", "elimina elimine eliminar",
    "copia copie copiar", "pega pegue pegar", "corta corte cortar", "envia envie enviar", "imprime imprima imprimir",
    "minimiza minimice minimizar", "maximiza maximice maximizar", "mueve mueva mover", "pulsa pulse pulsar",
    "haz haga hacer", "selecciona seleccione seleccionar", "elige elija elegir", "marca marque marcar",
    "desmarca desmarque desmarcar", "actualiza actualice actualizar", "recarga recargue recargar",
    "reinicia reinicie reiniciar", "bloquea bloquee bloquear", "suspende suspenda suspender", "ve vaya ir",
    "entra entre entrar", "enseñame enseñeme enseñarme", "cuenta cuente contar", "traduce traduzca traducir",
    "describe describa describir", "resume resuma resumir", "esconde esconda esconder", "oculta oculte ocultar",
    "coloca coloque colocar", "limpia limpie limpiar", "vacia vacie vaciar", "abre abreme abrirme",
    "saca saque sacar", "toma tome tomar", "cancela cancele cancelar", "agarra agarre agarrar",
    "mira mire mirar", "revisa revise revisar", "comprueba compruebe comprobar", "consulta consulte consultar",
    "ordena ordene ordenar", "restablece restablezca restablecer", "vuelve vuelva volver", "navega navegue navegar",
    "carga cargue cargar", "archiva archive archivar", "prepara prepare preparar", "responde responda responder",
)
_IMPERATIVOS = {forma: grupo.split()[0] for grupo in _VERBOS for forma in grupo.split()}
_VERBO = rf"(?:{'|'.join(_IMPERATIVOS)})\b"
_SEPARA_ORDENES = re.compile(r"(?<!\d),|,(?!\d)|\s+y\s+", re.IGNORECASE)
_SIN_RESPUESTA = {"si", "no", "no se", "no lo se", "ni idea", "no me acuerdo"}


def _clave(nombre):
    return " ".join(palabra for palabra in normalizar(nombre).split() if palabra not in _ARTICULOS)


def _nombre(nombre):
    return re.sub(r"^(?:el|la|los|las|un|una|unos|unas) +", "", nombre.strip(), flags=re.IGNORECASE)


def _titulo(nombre):
    return nombre[:1].upper() + nombre[1:]


def _ordenes(texto):
    """Separa una serie de órdenes y conserva el resto del texto dictado."""
    if normalizar(texto) in _SIN_RESPUESTA:
        return []
    trozos = []
    inicio = 0
    for separador in _SEPARA_ORDENES.finditer(texto):
        if "," in separador[0] or re.match(rf"(?:que )?{_VERBO}", normalizar(texto[separador.end():])):
            trozos.append(texto[inicio:separador.start()])
            inicio = separador.end()
    trozos.append(texto[inicio:])
    ordenes = []
    for trozo in trozos:
        trozo = re.sub(r"^(?:y +)?(?:que +)?", "", trozo.strip(" \t:;."), flags=re.IGNORECASE)
        if not normalizar(trozo):
            continue
        primer_verbo = re.match(r"[^\W\d_]+", trozo)
        if primer_verbo:
            imperativo = _IMPERATIVOS.get(normalizar(primer_verbo[0]))
            if imperativo is not None:
                trozo = imperativo + trozo[primer_verbo.end():]
        ordenes.append(trozo)
    return ordenes


class Rutinas:
    """Guarda rutinas con nombre. El programa le proporciona cómo ejecutar una orden."""

    def __init__(self, archivo=_ARCHIVO, ejecutar=None):
        self._datos = DatosJson(archivo)
        self.ejecutar = ejecutar

    def buscar(self, nombre):
        return self._datos.leer().get(_clave(nombre))

    def responder(self, comando: str, original: str, ahora: datetime) -> Respuesta | None:
        dictado = Dictado(comando, original)
        if m := re.fullmatch(r"(?:crea|creame|programa|define) (?:una |la )?rutina"
                             r"(?: (?:llamada |con el nombre )?(?P<resto>.+))?", comando):
            if not m["resto"]:
                return self._preguntar_nombre()
            nombre, ordenes = self._separar(m, dictado)
            if not _clave(nombre):
                return self._preguntar_nombre()
            return self._crear(nombre, ordenes) if ordenes else self._preguntar_ordenes(nombre)
        if re.fullmatch(r"(?:que|cuales) rutinas tengo|(?:dime|lista) (?:mis|las) rutinas", comando):
            nombres = [rutina["nombre"] for rutina in self._datos.leer().values()]
            texto = f"Tiene estas rutinas: {enumera(nombres)}." if nombres else "Aún no tiene rutinas."
            return Respuesta(texto)
        if m := re.fullmatch(r"(?:que hace|en que consiste) la rutina (?P<nombre>.+)", comando):
            rutina = self._datos.leer().get(_clave(m["nombre"]))
            if not rutina:
                return Respuesta("No encuentro esa rutina.", fiable=False)
            return Respuesta(f"La rutina {rutina['nombre']} hará esto: {enumera(rutina['ordenes'])}.", fiable=False)
        if m := re.fullmatch(r"(?:borra|elimina|quita) la rutina (?P<nombre>.+)", comando):
            return self._borrar(_clave(m["nombre"]))
        if m := re.fullmatch(r"(?:a[ñn]ade|agrega|incorpora) a la rutina (?P<resto>.+)", comando):
            nombre, ordenes = self._separar(m, dictado)
            clave = _clave(nombre)
            if clave not in self._datos.leer():
                return Respuesta("No encuentro esa rutina.", fiable=False)
            if not ordenes:
                return Respuesta("¿Qué orden quiere añadir?", fiable=False, dictado=True,
                                 al_contestar=lambda texto: self._anadir(clave, _ordenes(texto)))
            return self._anadir(clave, ordenes)

        datos = self._datos.leer()
        if m := re.fullmatch(r"(?:activa|empieza|lanza|ejecuta|pon|inicia) (?:la rutina |rutina )?(?P<nombre>.+)", comando):
            rutina = datos.get(_clave(m["nombre"]))
        else:
            rutina = datos.get(_clave(comando))
        return self._activar(rutina) if rutina else None

    @staticmethod
    def _separar(m, dictado):
        """Encuentra el final del nombre en «modo trabajo: abre» o «modo trabajo que abra»."""
        original = dictado.grupo(m, "resto", signos=True)
        antes, dos_puntos, despues = original.partition(":")
        # Los dos puntos también pueden pertenecer a una orden, como «escribe: hola».
        con_que = re.search(rf" (?P<que>que) (?={_VERBO})", m["resto"])
        sin_que = re.search(rf" (?={_VERBO})", m["resto"])
        limite = con_que or sin_que
        if dos_puntos and (limite is None or limite.start() >= len(normalizar(antes))):
            return _nombre(antes), _ordenes(despues)
        if limite:
            inicio = m.start("resto")
            return (_nombre(dictado.trozo(inicio, inicio + limite.start())),
                    _ordenes(dictado.trozo(inicio + limite.end(), m.end(), signos=True)))
        return _nombre(dictado.grupo(m, "resto")), []

    def _preguntar_nombre(self, puede_repetir=True):
        def contestar(texto):
            nombre = _nombre(texto)
            if _clave(nombre) and normalizar(nombre) not in _SIN_RESPUESTA:
                return self._preguntar_ordenes(nombre)
            if puede_repetir:
                return self._preguntar_nombre(puede_repetir=False)
            return Respuesta("De acuerdo, dejamos la rutina para otra ocasión.", fiable=False)

        return Respuesta("¿Cómo quiere llamar a la rutina?", al_contestar=contestar, fiable=False, dictado=True)

    def _preguntar_ordenes(self, nombre, puede_repetir=True):
        def contestar(texto):
            ordenes = _ordenes(texto)
            if ordenes:
                return self._crear(nombre, ordenes)
            if puede_repetir:
                return self._preguntar_ordenes(nombre, puede_repetir=False)
            return Respuesta("De acuerdo, dejamos la rutina para otra ocasión.", fiable=False)

        return Respuesta("¿Qué quiere que haga la rutina?", al_contestar=contestar, fiable=False, dictado=True)

    def _crear(self, nombre, ordenes):
        clave = _clave(nombre)
        existente = "Ya tiene una rutina con ese nombre."
        if clave in self._datos.leer():
            return Respuesta(existente, fiable=False)

        def guardar(datos):
            if clave in datos:
                return existente
            datos[clave] = {"nombre": nombre, "ordenes": ordenes}
            return f"He guardado la rutina {nombre}."

        texto = f"La rutina {nombre} hará esto: {enumera(ordenes)}. ¿La guardo?"
        confirmada = Respuesta("Hecho.", accion=lambda: self._datos.cambiar(guardar))
        return Respuesta(texto, si_acepta=confirmada, fiable=False, dictado=True)

    def _borrar(self, clave):
        rutina = self._datos.leer().get(clave)
        if not rutina:
            return Respuesta("No encuentro esa rutina.", fiable=False)

        def borrar(datos):
            if datos.pop(clave, None) is None:
                return "Esa rutina ya no está guardada."
            return "He borrado la rutina."

        confirmada = Respuesta("Hecho.", accion=lambda: self._datos.cambiar(borrar))
        return Respuesta(f"¿Borro la rutina {rutina['nombre']}?", si_acepta=confirmada, fiable=False)

    def _anadir(self, clave, ordenes):
        if not ordenes:
            return Respuesta("No he entendido qué orden quiere añadir.", fiable=False)

        def anadir(datos):
            if clave not in datos:
                return "No encuentro esa rutina."
            datos[clave]["ordenes"].extend(ordenes)
            return f"He añadido {'la orden' if len(ordenes) == 1 else 'las órdenes'} a la rutina."

        return Respuesta("Hecho.", accion=lambda: self._datos.cambiar(anadir), fiable=False, dictado=True)

    def _activar(self, rutina):
        parada = Event()
        nombre, ordenes = rutina["nombre"], rutina["ordenes"]
        listo = f"{_titulo(nombre)} listo"

        def cortar():
            parada.set()
            return "Como desee."

        def activar():
            if self.ejecutar is None:
                raise NoSePuede("No puedo ejecutar la rutina ahora mismo.")
            fallos = []
            for i, orden in enumerate(ordenes):
                if parada.is_set() or (i and parada.wait(_PAUSA)):
                    return "Como desee."
                try:
                    self.ejecutar(orden)
                except Exception:
                    fallos.append(orden)
            if parada.is_set():
                return "Como desee."
            return f"{listo}, salvo: {enumera(fallos)}." if fallos else f"{listo}."

        articulo = "el" if normalizar(nombre).startswith("modo ") else "la rutina"
        return Respuesta(f"{listo}.", antes=f"Activando {articulo} {nombre}.", accion=activar,
                         al_cortar=cortar, fiable=False)

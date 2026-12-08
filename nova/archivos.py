"""Busca por nombre, carpeta y tema en los archivos personales."""

import collections
import difflib
import os
import re
import time
import urllib.parse
from pathlib import Path

import sistema
from acciones import TIPOS_DE_ARCHIVO
from comun import Respuesta, normalizar, numero_de, recuperar
from datos_archivos import DOCUMENTOS, texto_archivo

# Qué extensiones tiene cada cosa (None: cualquiera)
TIPOS = {**TIPOS_DE_ARCHIVO, "video": {".mp4", ".mov", ".avi", ".mkv", ".wmv", ".webm"},
         "archivo": None, "fichero": None, "apuntes": DOCUMENTOS}
# Cómo se dice cada tipo al preguntar el nombre: «¿Cómo se llama el PDF?»
NOMBRE_DEL_TIPO = {"pdf": "el PDF", "word": "el Word", "excel": "el Excel", "powerpoint": "la presentación",
                   "presentacion": "la presentación", "foto": "la foto", "imagen": "la imagen", "video": "el vídeo",
                   "documento": "el documento", "apuntes": "los apuntes"}
# Fotos y vídeos sin decir dónde ("busca fotos de gatos") suelen ser de internet: esos no son de este módulo
DE_INTERNET_SI_NO_SE_DICE = {"foto", "imagen", "video"}

BUSCAR = r"(?:busca|buscame|buscar|busque|busques|buscan|encuentra|encuentrame|encontrar|localiza|localizame)"
BUSCARLO = (r"(?:buscalo|buscala|buscalos|buscalas|buscamelo|buscamela|busca eso|buscame eso|busca esto|"
            r"encuentralo|encuentramelo|buscarlo|buscarla)")
# Sitios suyos: "en mis archivos", "en mis documentos", "en el escritorio", "en el explorador de archivos"...
MIS_COSAS = (r"(?:en|entre|dentro de|por) (?:mis|los|las|mi|tus|el|la|este|esta) ?"
             r"(?:archivos|ficheros|documentos|carpetas|cosas|descargas|escritorio|carpeta personal|"
             r"explorador(?: de archivos)?|equipo|ordenador|pc|portatil|computador|computadora)")
# ...o el ordenador entero (solo cuenta si además dice qué es: "busca un PDF en el ordenador"; sin eso,
# "busca X en el ordenador" abre el buscador de Windows, como siempre)
ORDENADOR = r"(?:en|dentro de|por) (?:el |mi |este )?(?:ordenador|equipo|pc|portatil|computador|computadora|disco)"
LUGAR = rf"(?:{MIS_COSAS}|{ORDENADOR})"
TIPO = r"(?P<tipo>apuntes|archivo|fichero|documento|pdf|word|excel|powerpoint|presentacion|foto|imagen|video)s?"
ARTICULO = r"(?:un|una|el|la|los|las|mi|mis|algun|alguna|unos|unas|ese|esa|este|esta|tu|tus|su|sus)"
LLAMADO = (r"(?:que se llama|que se llaman|llamado|llamada|llamados|llamadas|con el nombre(?: de)?|de nombre|"
           r"que pone|que es de|que va de|que trata (?:de|sobre)|que habl[ae] (?:de|del|sobre)|"
           r"relacionad[oa]s? con|sobre|del|de)")
# Al empezar: "no, ...", "pero ...", "oye ..."
DELANTE = r"^(?:(?:no|pero|oye|mira|vale|bueno|pues|venga|ahora|y|entonces|a ver|porfa|si)\s+)*"

CON_TIPO = re.compile(rf"^{BUSCAR}(?: (?P<lugar1>{LUGAR}))?(?: (?P<articulo>{ARTICULO}))? {TIPO}"
                      rf"(?: (?P<llamado>{LLAMADO}))?(?: (?P<nombre>.+?))??(?: (?P<lugar2>{LUGAR}))?$")
LUGAR_DELANTE = re.compile(rf"^{BUSCAR} {MIS_COSAS} (?P<nombre>.+)$")
LUGAR_DETRAS = re.compile(rf"^{BUSCAR} (?P<nombre>.+?) {MIS_COSAS}$")
LO_DE_ANTES = re.compile(rf"^(?:que )?(?:{BUSCARLO} |{BUSCAR} )?(?:mejor )?{LUGAR}$")
# Lo que viene detrás del nombre en una frase larga: "...de la restauración de España y mi asignatura..."
FIN_DEL_NOMBRE = re.compile(r"\b(?:y|que|tiene|tienes|pero|porque|para|esta|estaba|lo tengo|la tengo|buscalo|buscala|"
                            r"en mis|en el|en la|por ahi|creo|se que)\b")
SALIR = re.compile(r"^(no|mejor no|nada|da igual|olvidalo|cancela|cancelar|dejalo|ninguno)$")
# Una contestación que es otra orden y no un nombre ("abre el correo")
OTRA_ORDEN = re.compile(r"^(abre|abreme|pon|ponme|cierra|sube|baja|dime|apaga|para|callate|escribe|manda|envia|"
                        r"lee|llama|que hora|busca|buscame)\b")

VACIAS = {"de", "del", "la", "el", "los", "las", "lo", "y", "un", "una", "en", "con", "para", "por", "mi", "mis", "que",
          "se", "a", "al", "tu", "su", "sus", "o", "era", "es", "habla", "hablaba", "trata", "trataba",
          "sobre", "tema", "archivo", "documento", "algo", "mas", "menos"}
CARPETAS_QUE_NO = {"node_modules", "__pycache__", "site-packages", "appdata", "venv", ".venv", "env", "cache",
                   "temp", "tmp", "$recycle.bin"}
EXTENSIONES_QUE_NO = {".lnk", ".ini", ".tmp", ".pyc", ".dll", ".sys", ".dat", ".log"}
NOTA_MINIMA = 0.5        # parte de las palabras buscadas que tiene que tener un archivo para contar
LIMITE = 4.0             # segundos buscando como mucho
PROFUNDIDAD = 7          # carpetas dentro de carpetas


def palabras_importantes(texto):
    """'la Restauración de España' -> ['restauracion', 'españa'] (sin las palabras que no dicen nada)."""
    palabras = normalizar(texto).split()
    return [p for p in palabras if p not in VACIAS] or palabras


def _se_parecen(buscada, palabra):
    """True si dos palabras son la misma con otro final ("restauracion"/"restauraciones", "españa"/"española")."""
    if buscada == palabra:
        return True
    if len(buscada) >= 4 and len(palabra) >= 4:
        raiz = max(4, len(buscada) - 2)
        if palabra.startswith(buscada[:raiz]) or buscada.startswith(palabra[:max(4, len(palabra) - 2)]):
            return True
        return len(buscada) >= 6 and difflib.SequenceMatcher(None, buscada, palabra).ratio() >= 0.85
    return False


def nota(buscadas, nombre, carpetas=""):
    """De 0 a 1: qué parte de las palabras buscadas está en el nombre del archivo (o, valiendo menos, en el de las
    carpetas donde está). "restauracion" en "Tema 4 - La Restauración.pdf" -> 1."""
    del_nombre = normalizar(nombre).split()
    de_carpetas = normalizar(carpetas).split()
    puntos = 0.0
    for buscada in buscadas:
        if any(_se_parecen(buscada, p) for p in del_nombre):
            puntos += 1
        elif any(_se_parecen(buscada, p) for p in de_carpetas):
            puntos += 0.6
    puntos /= max(1, len(buscadas))
    # El nombre entero, tal cual, vale un poco más que tener las mismas palabras sueltas
    if " ".join(buscadas) in " ".join(p for p in del_nombre if p not in VACIAS):
        puntos += 0.05
    return min(puntos, 1.05)


def buscar_archivos(nombre, extensiones=None, carpetas=None, limite=LIMITE, contenido=False):
    """Los archivos de las carpetas personales que se parecen a `nombre`: [(nota, fecha, ruta)], los mejores
    primero (a igual nota, el más reciente). Deja de buscar a los `limite` segundos."""
    buscadas = palabras_importantes(nombre)
    if not buscadas:
        return []
    minima = 1.0 if len(buscadas) == 1 and not contenido else NOTA_MINIMA
    fin = time.monotonic() + limite
    encontrados = []
    candidatos = {}
    pendientes = collections.deque((Path(c), 0, "") for c in (
        sistema.carpetas_personales() if carpetas is None else carpetas))
    while pendientes and time.monotonic() < fin:
        carpeta, nivel, camino = pendientes.popleft()    # primero lo de arriba, luego lo de dentro
        try:
            entradas = list(os.scandir(carpeta))
        except OSError:
            continue
        for entrada in entradas:
            if time.monotonic() >= fin:
                break
            if entrada.name.startswith((".", "$", "~")):
                continue
            try:
                if entrada.is_dir(follow_symlinks=False):
                    if nivel < PROFUNDIDAD and entrada.name.lower() not in CARPETAS_QUE_NO:
                        # Solo cuentan las dos últimas carpetas ("Historia/Tema 4"), no todo el camino
                        dentro = " ".join((camino.split(" / ") + [entrada.name])[-2:])
                        pendientes.append((Path(entrada.path), nivel + 1, dentro))
                    continue
                raiz, extension = os.path.splitext(entrada.name)
                extension = extension.lower()
                if extension in EXTENSIONES_QUE_NO or (extensiones and extension not in extensiones):
                    continue
                puntos = nota(buscadas, raiz, camino)
                if puntos >= minima or (contenido and extension in DOCUMENTOS):
                    datos = entrada.stat(follow_symlinks=False)
                    ruta = Path(entrada.path)
                    if puntos >= minima:
                        encontrados.append((puntos, datos.st_mtime, ruta))
                    if (contenido and extension in DOCUMENTOS and datos.st_size <= 8_000_000
                            and not entrada.is_symlink()
                            and not (getattr(datos, "st_file_attributes", 0) & 0x441000)):
                        candidatos[ruta] = (puntos, datos.st_mtime)
            except OSError:
                continue
    if candidatos and not any(normalizar(r.stem) == normalizar(nombre) for _, _, r in encontrados):
        por_ruta = {r: (p, fecha, r) for p, fecha, r in encontrados}
        fin_contenido = time.monotonic() + 3.0
        recientes = sorted(candidatos, key=candidatos.get, reverse=True)[:80]
        for ruta in recientes:
            if time.monotonic() >= fin_contenido:
                break
            try:
                palabras = set(normalizar(texto_archivo(ruta)).split())
            except Exception:
                continue  # Un documento protegido, bloqueado o ilegible no detiene la búsqueda.
            puntos, fecha = candidatos[ruta]
            coincidencias = sum(p in palabras for p in buscadas)
            if coincidencias and coincidencias / len(buscadas) >= 0.5:
                por_ruta[ruta] = (max(puntos, 0.43 + 0.37 * coincidencias / len(buscadas)), fecha, ruta)
        encontrados = list(por_ruta.values())
    encontrados.sort(key=lambda e: (e[0], e[1]), reverse=True)
    return encontrados


def abrir(ruta):
    os.startfile(str(ruta))


def buscador_de_windows(nombre):
    """Abre el Explorador buscando `nombre` en la carpeta del usuario (también mira dentro de los documentos)."""
    consulta = urllib.parse.quote(nombre)
    sitio = urllib.parse.quote(str(Path.home()))
    os.startfile(f"search-ms:query={consulta}&crumb=location:{sitio}")


class Archivos:
    def __init__(self, ultimo_dicho=None, orden_nueva=None, carpetas=None, abrir=abrir,
                 buscador=buscador_de_windows):
        """ultimo_dicho(): lo último que dijo Nova (para "búscalo en mis archivos" después de "Buscando X en Google").
        orden_nueva(comando): entiende una contestación como una orden nueva (si al preguntar el nombre contestan
        otra cosa, como "abre el correo"). carpetas, abrir y buscador: para las pruebas."""
        self._ultimo_dicho = ultimo_dicho or (lambda: "")
        self._orden_nueva = orden_nueva
        self._carpetas = carpetas
        self._abrir = abrir
        self._buscador = buscador
        self._ultimo = None         # (nombre, tipo) de lo último que se buscó o se preguntó aquí
        self._resultados = []

    # --- Entender ---------------------------------------------------------------------------------------

    def responder(self, comando, original, ahora):
        comando = re.sub(DELANTE, "", comando).strip()
        # "busca tú los archivos...", "busca usted en mis documentos...": el pronombre no dice nada
        comando = re.sub(rf"^({BUSCAR}) (?:tu|usted|vos) ", r"\1 ", comando)
        if not comando:
            return None
        if re.search(r"\ben google\b", comando):
            return None
        elegir = re.fullmatch(r"abre (?:el )?resultado de archivo (.+)", comando)
        if elegir:
            return self._elegir(elegir.group(1)) or Respuesta("Diga el número del resultado de archivo.")

        m = CON_TIPO.match(comando)
        if m:
            tipo = m.group("tipo")
            lugar = m.group("lugar1") or m.group("lugar2")
            llamado = m.group("llamado")
            # "busca word" puede ser el programa; "busca fotos de gatos", de internet
            if not (lugar or llamado or m.group("articulo")):
                return None
            if tipo in DE_INTERNET_SI_NO_SE_DICE and not lugar and not (llamado or "").startswith(("que se", "llama")):
                return None
            nombre = self._nombre(m.group("nombre") or "", original)
            if not nombre:
                return self._preguntar_nombre(tipo)
            return self.buscar(nombre, tipo)

        if LO_DE_ANTES.match(comando):          # "búscalo en mis archivos", "busca eso en mis documentos"
            return self._lo_de_antes()

        for patron in (LUGAR_DELANTE, LUGAR_DETRAS):
            m = patron.match(comando)
            if m:
                nombre = self._nombre(m.group("nombre"), original)
                return self.buscar(nombre) if nombre else self._preguntar_nombre(None)

        # Una frase larga que lo cuenta todo: "...tengo un PDF que es de la restauración de España...
        # tiene que estar por ahí, búscalo en mis archivos"
        if len(comando.split()) > 6 and re.search(LUGAR, comando) and re.search(
                rf"\b({BUSCAR}|{BUSCARLO}|tiene que estar|debe estar|lo tengo|la tengo)\b", comando):
            nombre, tipo = self._de_una_frase_larga(comando, original)
            if nombre:
                return self.buscar(nombre, tipo)
            return self._lo_de_antes(tipo)
        # Guarda general: "busca ... en el explorador / en los archivos / en el equipo..." sin sitio web
        # dicho es siempre una búsqueda local, aunque la forma no encaje en los patrones de arriba
        # ("busca tú los archivos del proyecto", "busca en el explorador un pdf de historia"...).
        if (re.search(rf"\b{BUSCAR}\b", comando) and re.search(MIS_COSAS, comando)
                and not re.search(r"\ben (google|youtube|wikipedia|amazon|spotify|bing|duckduckgo)\b", comando)):
            resto = re.sub(rf"^.*?\b{BUSCAR}\b", "", comando)
            resto = re.sub(rf"\b{LUGAR}\b", " ", resto)
            resto = re.sub(rf"^(?:{ARTICULO}|{LLAMADO})\s+", "", resto.strip())
            nombre = self._nombre(resto, original)
            if nombre:
                return self.buscar(nombre)
        return None

    @staticmethod
    def _nombre(nombre, original):
        """El nombre buscado, sin artículos delante, y con sus tildes y mayúsculas si están en lo que se oyó."""
        nombre = re.sub(rf"^(?:{ARTICULO}|{LLAMADO})\s+", "", nombre.strip())
        nombre = re.sub(rf"^(?:{ARTICULO})\s+", "", nombre)
        if not palabras_importantes(nombre) or nombre in ("algo", "eso", "esto") or re.fullmatch(LUGAR, nombre):
            return ""
        return recuperar(original, nombre).strip(" .,;:¿?¡!«»\"'") if original else nombre

    def _de_una_frase_larga(self, comando, original):
        """(nombre, tipo) de una frase larga, o ("", tipo) si no se ve el nombre."""
        m = re.search(rf"\b{TIPO} (?:que es |que va |que trata |que habla )?(?:{LLAMADO}) (?P<resto>.+)$", comando)
        tipo = m.group("tipo") if m else None
        if not m:
            t = re.search(rf"\b{TIPO}\b", comando)
            return "", t.group("tipo") if t else None
        resto = re.sub(rf"^(?:{ARTICULO})\s+", "", m.group("resto"))
        corte = FIN_DEL_NOMBRE.search(resto)
        nombre = (resto[:corte.start()] if corte else resto).strip()
        return self._nombre(nombre, original), tipo

    # --- Preguntar ------------------------------------------------------------------------------------

    def _preguntar_nombre(self, tipo):
        que = NOMBRE_DEL_TIPO.get(tipo, "el archivo")

        def al_contestar(contestacion):
            contestacion = re.sub(DELANTE, "", contestacion).strip()
            if SALIR.match(contestacion):
                return Respuesta("Como desee.")
            if OTRA_ORDEN.match(contestacion) and self._orden_nueva is not None:
                return self._orden_nueva(contestacion)
            contestacion = re.sub(r"^(se llama|es|pues|el de|la de|uno que se llama|una que se llama)\s+", "",
                                  contestacion)
            nombre = self._nombre(contestacion, "")
            return self.buscar(nombre, tipo) if nombre else Respuesta("Como desee.")
        return Respuesta(f"¿Cómo se llama {que} o de qué trata?", al_contestar=al_contestar, fiable=False)

    def _lo_de_antes(self, tipo=None):
        """"Búscalo en mis archivos": lo último que se buscó (aquí o en Google), o pregunta cómo se llama."""
        nombre, tipo_antes = self._ultimo or ("", None)
        if not nombre:
            dicho = self._ultimo_dicho() or ""
            m = re.match(r"^Buscando (?:el archivo )?«?(?P<que>.+?)»? en (?:Google|YouTube|Wikipedia|Amazon|Spotify|"
                         r"Google Maps|Google Imágenes|sus archivos|su ordenador)\.?$", dicho.strip())
            if m:
                que = normalizar(m.group("que"))
                c = CON_TIPO.match(f"busca {que}")
                if c:
                    tipo_antes = c.group("tipo")
                    nombre = self._nombre(c.group("nombre") or "", m.group("que"))
                else:
                    nombre = m.group("que")
        tipo = tipo or tipo_antes
        return self.buscar(nombre, tipo) if nombre else self._preguntar_nombre(tipo)

    # --- Buscar ----------------------------------------------------------------------------------------

    def buscar(self, nombre, tipo=None):
        """Busca en segundo plano mientras Nova anuncia la búsqueda."""
        extensiones = TIPOS.get(tipo)
        que = f"{NOMBRE_DEL_TIPO[tipo]} «{nombre}»" if tipo in NOMBRE_DEL_TIPO else f"«{nombre}»"
        texto = f"Buscando {que} en sus archivos."

        def preparar():
            # Se apunta al buscar de verdad: responder() también se usa con frases a medias, sin hacer nada
            self._ultimo = (nombre, tipo)
            encontrados = buscar_archivos(nombre, extensiones, self._carpetas, contenido=True)
            return lambda: self._contar(nombre, encontrados)

        def accion():
            return preparar()()

        # fiable=False: el nombre es texto libre, mejor repasarlo con Whisper antes
        return Respuesta(texto, antes=texto, accion=accion, preparar_accion=preparar, fiable=False)

    def _contar(self, nombre, encontrados):
        rutas = list(dict.fromkeys(r for _, _, r in encontrados))
        exactas = [r for r in rutas if normalizar(r.stem) == normalizar(nombre)]
        if len(exactas) == 1:
            try:
                self._abrir(exactas[0])
            except OSError:
                pass  # Puede estar en la nube o haber cambiado de lugar.
            else:
                self._resultados = []
                return f"He encontrado «{exactas[0].stem}». Lo abro."
        self._resultados = (exactas or rutas)[:5]
        if not self._resultados:
            return Respuesta(f"No encontré coincidencias con «{nombre}» en los archivos revisados. "
                             "¿Quiere ampliar la búsqueda con el Explorador de Windows?", fiable=False,
                             si_acepta=Respuesta("Aquí tiene el buscador.",
                                                 accion=lambda: self._buscador(nombre)))
        lista = " ".join(f"{i}. {r.name}, en {r.parent.name}." for i, r in enumerate(self._resultados, 1))
        return Respuesta(f"Encontré estos archivos que podrían encajar. {lista} ¿Cuál quiere abrir?",
                         al_contestar=self._elegir, fiable=False)

    def _elegir(self, dicho):
        dicho = re.sub(r"^(?:(?:abre|el|la|numero|resultado) )+", "", dicho)
        indice = numero_de(dicho)
        if indice is None:
            return None
        if not 1 <= indice <= len(self._resultados):
            return Respuesta("No hay un resultado de archivo con ese número.")
        ruta = self._resultados[indice - 1]

        def abrir_elegido():
            try:
                self._abrir(ruta)
            except OSError:
                return "No pude abrir ese archivo. Puede que se haya movido o que no esté disponible."
        return Respuesta(f"Abriendo «{ruta.stem}».", accion=abrir_elegido)

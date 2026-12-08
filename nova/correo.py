"""Correos de verdad por voz, con Gmail: «manda un correo a Mohamed diciendo que llegaré tarde».

Nova busca la dirección en su agenda de contactos (si no la tiene, la pregunta y la apunta), prepara el correo en
Gmail con el destinatario, el asunto y el mensaje ya puestos, lo dice en voz alta y pregunta «¿Lo envío?». Solo lo
envía con un «sí» (o si se le dice «envíalo» con el correo delante).

- Con «diciendo que...», «que diga...», «dile que...» el mensaje es lo dicho, tal cual.
- Con «sobre...», «para pedirle...», «pidiéndole...» la IA gratis lo redacta (unos segundos más).
- Direcciones dictadas: «pepe punto garcía arroba gmail punto com», también letra a letra
  («eme, o, hache, a...»), con «guion», «guion bajo» y números. Nova la deletrea para comprobarla.
- Agenda: «el correo de Mohamed es ...», «¿cuál es el correo de Mohamed?», «borra el contacto Mohamed»,
  «¿qué contactos tienes?».
"""

import dataclasses
import difflib
import json
import os
import re
import tempfile
import time
import unicodedata
import urllib.parse
import webbrowser
from pathlib import Path

from comun import NoSePuede, Respuesta, normalizar, recuperar

ARCHIVO = Path(__file__).with_name("contactos.json")

# --- Direcciones dictadas ------------------------------------------------------------------------------

LETRAS = {
    "a": "a", "be": "b", "b": "b", "ce": "c", "c": "c", "de": "d", "d": "d", "e": "e", "efe": "f", "f": "f",
    "ge": "g", "g": "g", "hache": "h", "h": "h", "i": "i", "jota": "j", "j": "j", "ka": "k", "k": "k",
    "ele": "l", "l": "l", "eme": "m", "m": "m", "ene": "n", "n": "n", "o": "o", "pe": "p", "p": "p",
    "cu": "q", "q": "q", "erre": "r", "ere": "r", "r": "r", "ese": "s", "s": "s", "te": "t", "t": "t",
    "u": "u", "uve": "v", "v": "v", "w": "w", "equis": "x", "x": "x", "ye": "y", "y": "y", "zeta": "z",
    "ceta": "z", "z": "z",
}
VARIAS_PALABRAS = [("uve doble", "w"), ("doble uve", "w"), ("i griega", "y"), ("guion bajo", "_"),
                   ("barra baja", "_"), ("raya baja", "_"), ("todo junto", ""), ("todo seguido", ""),
                   ("sin espacios", ""), ("con tilde", "")]
CIFRAS = {"cero": "0", "uno": "1", "una": "1", "dos": "2", "tres": "3", "cuatro": "4", "cinco": "5",
          "seis": "6", "siete": "7", "ocho": "8", "nueve": "9"}
DOMINIOS = [  # cómo se oye -> cómo se escribe
    (r"\b(g ?mail|gemail|jmail|jemail|yimeil|gimeil|gmeil|gemeil|g meil|ge mail|ye mail|jeimeil)\b", "gmail"),
    (r"\b(hot ?mail|jotmail|hotmeil|jotmeil)\b", "hotmail"),
    (r"\b(out ?look|autluk|aut luk)\b", "outlook"),
    (r"\b(yahoo|yaju|yajoo)\b", "yahoo"),
    (r"\b(i ?cloud|aicloud|ai claud)\b", "icloud"),
]
SIN_TERMINACION = {"gmail": ".com", "hotmail": ".com", "outlook": ".com", "yahoo": ".com", "icloud": ".com"}
VALIDA = re.compile(r"^[a-z0-9][a-z0-9._%+\-]*@[a-z0-9\-]+(\.[a-z0-9\-]+)*\.[a-z]{2,}$")
ARROBA = re.compile(r"\s*\b(arroba|aroba|arrova|arrobas|at)\b\s*|\s*@\s*")


def _sin_tildes(texto):
    texto = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in texto if unicodedata.category(c) != "Mn")


def direccion_dictada(texto):
    """La dirección de correo que hay en lo dicho ("pepe punto garcia arroba gmail punto com" -> ejemplo1@example.invalid),
    o None si no se entiende una dirección."""
    t = _sin_tildes(texto or "").replace(",", " ").replace(";", " ")
    t = re.sub(r"(?<=[a-z0-9])\.(?=\s|$)", " ", t)              # puntos de final de frase
    # Whisper a veces lo junta todo y oye "arroba" pegado ("addarobajmail.com")
    if "@" not in t and not re.search(r"\b(arroba|aroba|arrova)\b", t):
        t = re.sub(r"a?r+o[bv]a", " arroba ", t, count=1)
    for dicho, escrito in DOMINIOS:
        t = re.sub(dicho, escrito, t)
    for dicho, escrito in VARIAS_PALABRAS:
        t = re.sub(rf"\b{dicho}\b", f" {escrito} " if escrito else " ", t)
    t = re.sub(r"\b(punto|dot)\b", " . ", t)
    t = re.sub(r"\b(guion medio|guion|menos)\b", " - ", t)
    t = ARROBA.sub(" @ ", t)
    if t.count("@") != 1:
        return None
    antes, _, despues = t.partition("@")
    avisos = list(re.finditer(r"\b(es|seria|sera|correo|email|mail|direccion|electronico)\b", antes))
    if avisos:                                                     # "su correo es ...": desde lo que va detrás
        t = antes[avisos[-1].end():] + "@" + despues
    partes = []
    for palabra in t.split():
        if palabra in ("@", ".", "-", "_"):
            partes.append(palabra)
        elif palabra in CIFRAS:
            partes.append(CIFRAS[palabra])
        elif palabra in LETRAS and palabra not in ("a", "e", "i", "o", "u", "y") or len(palabra) == 1:
            partes.append(LETRAS.get(palabra, palabra))
        else:
            partes.append(re.sub(r"[^a-z0-9._%+\-@]", "", palabra))
    direccion = "".join(partes).strip(".")
    usuario, _, dominio = direccion.partition("@")
    if dominio in SIN_TERMINACION:
        dominio += SIN_TERMINACION[dominio]
    direccion = f"{usuario}@{dominio}"
    return direccion if VALIDA.match(direccion) else None


LETRAS_HABLADAS = {"b": "be", "c": "ce", "d": "de", "f": "efe", "g": "ge", "h": "hache", "j": "jota", "k": "ka",
                   "l": "ele", "m": "eme", "n": "ene", "p": "pe", "q": "cu", "r": "erre", "s": "ese", "t": "te",
                   "v": "uve", "w": "uve doble", "x": "equis", "y": "i griega", "z": "zeta", ".": "punto",
                   "-": "guion", "_": "guion bajo"}
DOMINIOS_HABLADOS = {"gmail.com": "gmail punto com", "hotmail.com": "hotmail punto com",
                     "hotmail.es": "hotmail punto es", "outlook.com": "outlook punto com",
                     "outlook.es": "outlook punto es", "yahoo.com": "yahoo punto com", "yahoo.es": "yahoo punto es",
                     "icloud.com": "icloud punto com"}


def deletreada(direccion):
    """La dirección para decirla en voz alta y comprobarla: "ejemplo2@example.invalid" -> "pe, e, pe, e, 2, arroba gmail punto com"."""
    usuario, _, dominio = direccion.partition("@")
    letras = ", ".join(LETRAS_HABLADAS.get(c, c) for c in usuario)
    hablado = DOMINIOS_HABLADOS.get(dominio) or " punto ".join(dominio.split("."))
    return f"{letras}, arroba {hablado}"


# --- Agenda de contactos -------------------------------------------------------------------------------

class Agenda:
    """Nombre -> dirección de correo, guardado en contactos.json (archivo=None: solo en memoria, para pruebas)."""

    def __init__(self, archivo=ARCHIVO):
        self.archivo = archivo
        self._contactos = {}
        if archivo and Path(archivo).is_file():
            try:
                datos = json.loads(Path(archivo).read_text(encoding="utf-8"))
                if isinstance(datos, dict):
                    self._contactos = {normalizar(k): v for k, v in datos.items()
                                       if isinstance(v, dict) and v.get("correo") and v.get("nombre")}
            except (OSError, ValueError):
                self._contactos = {}

    def nombres(self):
        return [c["nombre"] for c in self._contactos.values()]

    def buscar(self, nombre):
        """(nombre bonito, dirección) del contacto que más se parece a `nombre`, o None.
        "Mohamed Cengari" encuentra a "Mohamed Zegari"; "mi jefe" encuentra "mi jefe"."""
        clave = _sin_mi(normalizar(nombre))
        if not clave:
            return None
        if clave in self._contactos:
            c = self._contactos[clave]
            return c["nombre"], c["correo"]
        claves = list(self._contactos)
        parecidas = difflib.get_close_matches(clave, claves, n=1, cutoff=0.72)
        if not parecidas:
            # Solo el nombre de pila: "Mohamed" -> "mohamed zegari", si no hay dos Mohamed
            primero = clave.split()[0]
            mismas = [k for k in claves if k.split()[0] == primero or difflib.SequenceMatcher(
                None, k.split()[0], primero).ratio() >= 0.85]
            parecidas = mismas if len(mismas) == 1 else []
        if not parecidas:
            return None
        c = self._contactos[parecidas[0]]
        return c["nombre"], c["correo"]

    def guardar(self, nombre, direccion):
        nombre = nombre.strip(" .,;:¿?¡!")
        self._contactos[_sin_mi(normalizar(nombre))] = {"nombre": nombre, "correo": direccion}
        self._escribir()

    def borrar(self, nombre):
        encontrado = self.buscar(nombre)
        if encontrado:
            self._contactos.pop(_sin_mi(normalizar(encontrado[0])), None)
            self._escribir()
        return encontrado

    def _escribir(self):
        if not self.archivo:
            return
        datos = {k: v for k, v in sorted(self._contactos.items())}
        carpeta = Path(self.archivo).parent
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=carpeta, delete=False, suffix=".tmp") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)
        os.replace(f.name, self.archivo)


def _sin_mi(nombre):
    return re.sub(r"^(a |al |a la |para )?(el |la )?", "", nombre).strip()


# --- Gmail ---------------------------------------------------------------------------------------------

def url_de_borrador(para, asunto, cuerpo):
    datos = urllib.parse.urlencode({"view": "cm", "fs": "1", "to": para, "su": asunto, "body": cuerpo},
                                   quote_via=urllib.parse.quote)
    return f"https://mail.google.com/mail/?{datos}"


def abrir_borrador(para, asunto, cuerpo):
    if webbrowser.open(url_de_borrador(para, asunto, cuerpo)) is False:
        raise NoSePuede("No he podido abrir el borrador en Gmail.")


def _gmail_delante():
    """True si la ventana de delante es Gmail (solo mira, no toca nada)."""
    try:
        import sistema
        hwnd = sistema.ventana_delante()
        return bool(hwnd) and "gmail" in normalizar(sistema.titulo(hwnd))
    except Exception:
        return False


def enviar_lo_abierto(para=None):
    """Envía el correo que hay delante en Gmail: pulsa su botón «Enviar» (o Ctrl+Intro). Solo si delante está Gmail."""
    import pantalla
    import sistema
    for _ in range(3):
        hwnd = sistema.ventana_delante()
        if hwnd and "gmail" in normalizar(sistema.titulo(hwnd)):
            break
        gmail = [v for v, _ in sistema.ventanas_de("gmail")]
        if gmail:
            sistema.traer_delante(gmail[0])
            time.sleep(0.6)
    else:
        raise NoSePuede("No veo el correo de Gmail abierto. Ábralo delante y dígame «envíalo».")
    boton = pantalla.encontrar("enviar", "boton")
    if boton.cosa is None:
        boton = pantalla.encontrar("send", "boton")
    if boton.cosa is None or boton.empatadas:
        raise NoSePuede("No encuentro el botón de enviar. Envíelo usted, por favor.")
    if para and para.lower() not in " ".join(pantalla.texto_de_la_pantalla()).lower().replace(" ", ""):
        raise NoSePuede(f"No veo delante el correo para {para}, así que no envío nada.")
    hwnd = sistema.ventana_delante()
    if not hwnd or "gmail" not in normalizar(sistema.titulo(hwnd)):
        raise NoSePuede("Ha cambiado la ventana de delante, así que no envío nada.")
    pantalla.tocar(boton.cosa)
    return "Enviado."


# --- Las frases ----------------------------------------------------------------------------------------

CORREO = r"(un |el |una |otro )?(correo|email|e mail|mail|gmail|emilio|correo electronico)( electronico)?( nuevo)?"
VERBO = (r"(manda|mandale|mande|mandar|envia|enviale|envie|enviar|escribe|escribele|escriba|escribir|redacta|"
         r"redactale|prepara|preparale|haz|hazle|hazme|quiero (mandar|enviar|escribir)|tengo que (mandar|enviar|escribir))")
LITERAL = r"(diciendo|diciendole|diciendoles|que diga|que ponga|que le diga|y dile|y le dices|y ponle|con el mensaje|poniendo)"
CON_IA = (r"(sobre|acerca de|hablando de|para (pedirle|decirle|avisarle|explicarle|preguntarle|invitarle|darle|"
          r"agradecerle|felicitarle|recordarle|contarle|informarle|disculparme|pedir|avisar|preguntar|invitar)|"
          r"pidiendole|pidiendo|explicandole|avisandole|preguntandole|invitandole|agradeciendole|felicitandole|"
          r"recordandole|contandole|informandole|disculpandome)")

# "Entra en mi correo y escribe un gmail a..." es lo mismo: ya se abre Gmail al prepararlo
NUEVO = re.compile(rf"^((entra|abre|ve|vete|accede)( a| en| al)? (mi|el) (correo|gmail|email|mail) y )?"
                   rf"{VERBO} {CORREO}( (a|para) (?P<para>.+?))?( (?P<modo>{LITERAL}|{CON_IA}) (?P<resto>.+))?$")
GUARDAR = re.compile(r"^((guarda|apunta|anota|recuerda|añade|agrega)( que)? )?el (correo|email|mail|e mail|gmail)"
                     r"( electronico)? de (?P<nombre>.+?) es (?P<dir>.+)$|"
                     r"^(guarda|apunta|anota|añade|agrega) (el )?(correo|email|mail)( electronico)? de (?P<nombre2>.+?) "
                     r"(que es|como) (?P<dir2>.+)$")
CUAL = re.compile(r"^(cual es|dime|me dices|sabes|tienes) (el )?(correo|email|mail)( electronico)? de (?P<nombre>.+)$")
BORRAR = re.compile(r"^(borra|elimina|quita) (el contacto|el correo|de (los|mis) contactos a) (de )?(?P<nombre>.+)$")
LISTA = re.compile(r"^(que|cuales) (contactos|correos) (tienes|hay|tengo)( guardados| apuntados)?$|"
                   r"^(dime|lee|leeme) (mis|los) contactos$")
ABRIR = re.compile(r"^(entra|entrar|abre|abreme|abrir|ve|vete|ir|accede|mira|mirame|revisa|revisame)( a| en| al)? "
                   r"(mi|mis|el|los) (correo|correos|email|emails|mail|gmail|bandeja de entrada|correo electronico)$")
ENVIALO = re.compile(r"^(envialo|enviamelo|mandalo|enviala|mandala|envia el correo|envia el email|manda el correo|"
                     r"enviar|envia|dale a enviar|pulsa enviar)( ya)?$")
SI_AL_CORREO = re.compile(r"^si(?: (?:envialo|envia el correo|mandalo|por favor))?$")
MULETILLAS = re.compile(r"^(ah|eh|em|mmm+|aj[aá]|vale|bueno|pues|ok|hola|no|si|da igual|no se|no lo se|no se quien)\b")
REEMPLAZAR = re.compile(r"^(?:cambia(?:lo|la)?|pon(?:lo)?|mejor)(?: el (?:texto|mensaje))?"
                        r"(?: por| a| que diga)? (?P<nuevo>.+)$")
AGREGAR_O_QUITAR = re.compile(r"^(?P<verbo>añade|agrega|quita|borra|elimina) (?P<texto>.+)$")
ORTOGRAFIA = re.compile(r"^(?:corrige(?:lo|la)?|arregla(?:lo|la)?)(?: (?:los errores|las faltas|la ortografia|"
                        r"el texto|el borrador))?$")
PIDE_CAMBIOS = re.compile(r"\b(?:esta mal escrito|esta mal redactado|va sin|reescribelo)\b|^(?:cambia|corrige|"
                          r"quita|añade|pon|mejor|arregla|borra|elimina)\b")


class Correo:
    """Las órdenes de correo. responder() decide sin hacer nada; lo que cambia algo va en Respuesta.accion.

    oido: función que devuelve la última frase tal como se oyó (con signos), para las direcciones dictadas
    que llegan como contestación (al_contestar solo recibe la frase normalizada).
    redactar: función (pedido, nombre) -> (asunto, cuerpo) con la IA, o None si no hay IA.
    abrir, enviar: para las pruebas.
    """

    def __init__(self, agenda=None, oido=None, redactar=None, abrir=None, enviar=None, gmail_delante=None):
        self.agenda = agenda if agenda is not None else Agenda()
        self._gmail_delante = gmail_delante or _gmail_delante
        self._oido = oido or (lambda: "")
        self._redactar = redactar
        self._abrir = abrir or abrir_borrador
        self._enviar = enviar or enviar_lo_abierto

    def responder(self, comando, original="", ahora=None):
        original = original or comando
        m = GUARDAR.match(comando)
        if m:
            nombre = recuperar(original, m.group("nombre") or m.group("nombre2"))
            dicho = recuperar(original, m.group("dir") or m.group("dir2"), hasta_el_final=True)
            return self._guardar(nombre, dicho)
        m = CUAL.match(comando)
        if m:
            encontrado = self.agenda.buscar(m.group("nombre"))
            if not encontrado:
                return Respuesta(f"No tengo el correo de {recuperar(original, m.group('nombre'))}.", fiable=False)
            return Respuesta(f"El correo de {encontrado[0]} es {deletreada(encontrado[1])}.", fiable=False)
        m = BORRAR.match(comando)
        if m and self.agenda.buscar(m.group("nombre")):
            nombre = self.agenda.buscar(m.group("nombre"))[0]
            return Respuesta(f"¿Borro el contacto de {nombre}?", fiable=False, si_acepta=Respuesta(
                f"Borrado el contacto de {nombre}.", accion=lambda: self.agenda.borrar(nombre) and None))
        if LISTA.match(comando):
            nombres = self.agenda.nombres()
            if not nombres:
                return Respuesta("Aún no tengo ningún contacto. Dígame, por ejemplo, «el correo de Ana es ana arroba "
                                 "gmail punto com».")
            lista = ", ".join(nombres[:-1]) + f" y {nombres[-1]}" if len(nombres) > 1 else nombres[0]
            return Respuesta(f"Tengo el correo de {lista}.")
        if ENVIALO.match(comando) and self._gmail_delante():
            enviar = Respuesta("Enviado.", accion=self._enviar)

            def confirmar(frase):
                return dataclasses.replace(enviar, fiable=True) if SI_AL_CORREO.fullmatch(frase) else None

            return Respuesta("¿Envío el correo que tiene abierto en Gmail?", fiable=False,
                             si_acepta=enviar, al_contestar=confirmar)
        if ABRIR.match(comando):
            return Respuesta("Abriendo Gmail.", accion=lambda: webbrowser.open("https://mail.google.com"))
        m = NUEVO.match(comando)
        if m:
            para = m.group("para")
            if para and re.match(r"^(una persona|esta persona|esa persona|alguien|un amigo|una amiga|el|ella|alguno)$", para):
                para = None
            resto = recuperar(original, m.group("resto"), hasta_el_final=True) if m.group("resto") else ""
            con_ia = bool(m.group("modo")) and re.fullmatch(CON_IA, m.group("modo")) is not None
            if con_ia:
                resto = f"{recuperar(original, m.group('modo'))} {resto}"
            return self._nuevo(recuperar(original, para) if para else None, para, resto.strip(), con_ia)
        return None

    def proponer_envio(self, nombre, texto):
        """Pasa una propuesta guardada por la agenda y la confirmación habitual de Gmail."""
        return self._nuevo(nombre, normalizar(nombre), texto, con_ia=False)

    def revisar_borrador(self, direccion, asunto, cuerpo):
        """Abre una respuesta preparada en segundo plano y pide el sí antes de enviarla."""
        return self._borrador(direccion, direccion, cuerpo, lambda texto: (asunto, texto))

    # --- Agenda ----------------------------------------------------------------------------------------

    def _guardar(self, nombre, dicho, despues=None):
        direccion = direccion_dictada(dicho)
        if direccion is None:
            return Respuesta(f"No he entendido bien la dirección. Dígamela despacio, por ejemplo «pepe arroba gmail "
                             f"punto com».", fiable=False, al_contestar=lambda c: self._guardar(nombre, self._oido() or c,
                                                                                              despues))
        guardar = Respuesta(f"Apuntado el correo de {nombre}.",
                            accion=lambda: self.agenda.guardar(nombre, direccion))
        if despues is not None:
            guardar = despues(direccion)
        return Respuesta(f"El correo de {nombre}: {deletreada(direccion)}. ¿Es correcto?", fiable=False,
                         dictado=True, si_acepta=guardar)

    # --- Correo nuevo ------------------------------------------------------------------------------------

    def _nuevo(self, nombre, para_normalizado, mensaje, con_ia, intento=0):
        direccion = direccion_dictada(nombre or "")
        para = normalizar(_sin_mi(para_normalizado or nombre or ""))
        if not direccion and (len(para) < 3 or len(para.split()) > 4 or MULETILLAS.search(para)):
            if intento >= 2:
                return Respuesta("No he entendido el destinatario. Lo dejamos aquí.", fiable=False)
            return Respuesta("¿A quién se lo mando?", fiable=False,
                             al_contestar=lambda c: self._nuevo(_dicho(self._oido(), c), c, mensaje, con_ia, intento + 1))
        if direccion:
            return self._mensaje(direccion, direccion, mensaje, con_ia, guardar=False)
        encontrado = self.agenda.buscar(para_normalizado or nombre)
        if encontrado:
            return self._mensaje(encontrado[0], encontrado[1], mensaje, con_ia, guardar=False)
        nombre = nombre.strip(" .,;:¿?¡!")

        def con_direccion(direccion):
            return self._mensaje(nombre, direccion, mensaje, con_ia, guardar=True)
        return Respuesta(f"No tengo el correo de {nombre}. Dígamelo, por ejemplo «pepe arroba gmail punto com».",
                         fiable=False, al_contestar=lambda c: self._direccion_contestada(nombre, c, con_direccion))

    def _direccion_contestada(self, nombre, comando, seguir, intento=1):
        direccion = direccion_dictada(self._oido() or comando) or direccion_dictada(comando)
        if direccion is None and intento >= 2:
            return Respuesta(f"No consigo entender la dirección, así que lo dejo. Cuando quiera, dígame «el correo de "
                             f"{nombre} es...» y la apunto.", fiable=False)
        if direccion is None:
            return Respuesta("No he entendido la dirección. Dígamela despacio, con «arroba» y «punto».", fiable=False,
                             al_contestar=lambda c: self._direccion_contestada(nombre, c, seguir, intento + 1))
        respuesta = seguir(direccion)
        if respuesta.antes:      # la IA lo redacta: lo deletrea mientras
            return dataclasses.replace(respuesta, antes=f"{deletreada(direccion)}. {respuesta.antes}")
        return dataclasses.replace(respuesta, texto=f"{deletreada(direccion)}. {respuesta.texto}")

    def _mensaje(self, nombre, direccion, mensaje, con_ia, guardar):
        if not mensaje:
            return Respuesta(f"¿Qué quiere que le diga a {nombre}?", fiable=False, dictado=True,
                             al_contestar=lambda c: self._mensaje(nombre, direccion, _dicho(self._oido(), c), False,
                                                                  guardar))
        guardar_antes = (lambda: self.agenda.guardar(nombre, direccion)) if guardar else (lambda: None)
        if con_ia and self._redactar is not None:
            cortado = []

            def preparar():
                redactado = self._redactar(mensaje, _nombre_de_pila(nombre))
                if cortado:
                    return None                       # «Nova, para» mientras redactaba: no se abre nada
                if not redactado:
                    raise NoSePuede("No he conseguido redactarlo. Dígame mejor qué quiere que ponga.")
                guardar_antes()
                asunto, cuerpo = redactado
                texto = (f"Le he preparado el correo para {nombre}, con el asunto «{asunto}». Revíselo en la "
                         f"pantalla. ¿Lo envío?")
                borrador = self._borrador(nombre, direccion, cuerpo, lambda t: (asunto, t), texto=texto)
                borrador.accion()
                return dataclasses.replace(borrador, accion=None)

            def cortar():
                cortado.append(True)
                return "Como desee."
            return Respuesta("Listo.", antes="Lo redacto. Deme unos segundos.", accion=preparar,
                             al_cortar=cortar, fiable=False, dictado=True)
        cuerpo_dicho = _como_mensaje(mensaje)
        pila = _nombre_de_pila(nombre)
        saludo = f"Hola, {pila}:" if pila else "Hola:"
        return self._borrador(nombre, direccion, cuerpo_dicho,
                              lambda texto: (_asunto(texto), f"{saludo}\n\n{texto}\n\nUn saludo."),
                              guardar=guardar_antes)

    def _borrador(self, nombre, direccion, mensaje, formatear, *, texto=None, guardar=None):
        asunto, cuerpo = formatear(mensaje)
        abierto = False

        def abrir():
            nonlocal abierto
            if guardar:
                guardar()
            self._abrir(direccion, asunto, cuerpo)
            abierto = True

        def enviar():
            if not abierto:
                raise NoSePuede("El borrador no se ha abierto. Dígame de nuevo qué quiere enviar.")
            return self._enviar(direccion)

        confirmada = Respuesta("Enviado.", accion=enviar)

        def cambiar(nuevo):
            return self._borrador(nombre, direccion, _como_mensaje(nuevo), formatear)

        def pedir_texto(texto="¿Qué le cambio? Dígame el texto nuevo."):
            def recibir(frase):
                edicion = revisar(frase)
                if edicion is not None and not SI_AL_CORREO.fullmatch(frase):
                    return edicion
                if SI_AL_CORREO.fullmatch(frase):
                    return pedir_texto()
                return cambiar(_dicho(self._oido(), frase))

            return Respuesta(texto, fiable=False, dictado=True, al_contestar=recibir)

        def revisar(comando):
            if SI_AL_CORREO.fullmatch(comando):
                return dataclasses.replace(confirmada, fiable=True)
            frase = re.sub(r"^(?:(?:ahora|pues|oye|por favor) )+", "", comando)
            if ENVIALO.fullmatch(frase):
                return Respuesta("¿Lo envío? Dígame «sí» para enviarlo.", fiable=False,
                                 al_contestar=revisar, si_acepta=confirmada)
            if ORTOGRAFIA.fullmatch(frase):
                corregido = _corregir_basico(mensaje)
                if corregido == mensaje:
                    return Respuesta(f"No veo errores. El texto dice «{mensaje}». ¿Lo envío?", fiable=False,
                                     al_contestar=revisar, si_acepta=confirmada)
                return cambiar(corregido)
            reemplazo = REEMPLAZAR.fullmatch(frase)
            if reemplazo and reemplazo["nuevo"] not in {"por", "a", "el texto", "el mensaje"}:
                return cambiar(recuperar(self._oido(), reemplazo["nuevo"], hasta_el_final=True) or reemplazo["nuevo"])
            ajuste = AGREGAR_O_QUITAR.fullmatch(frase)
            if ajuste:
                fragmento = recuperar(self._oido(), ajuste["texto"], hasta_el_final=True) or ajuste["texto"]
                fragmento = fragmento.strip(" «»\"")
                if ajuste["verbo"] in {"añade", "agrega"}:
                    return cambiar(f"{mensaje} {fragmento}")
                patron = rf"(?<!\w){re.escape(fragmento.strip(' .,;:!?'))}(?!\w)"
                nuevo, n = re.subn(patron, "", mensaje, count=1, flags=re.I)
                if n and normalizar(nuevo):
                    return cambiar(re.sub(r" +([.,;:!?])", r"\1", re.sub(r" {2,}", " ", nuevo)))
                return pedir_texto("No encuentro ese fragmento. Dígame el texto nuevo.")
            letra = re.fullmatch(r"al (?:inicio|principio) va sin (?:una |la )?([a-zñ])"
                                 r"(?: (?:del|de la) (texto|mensaje|direccion|destinatario))?", frase)
            if letra:
                inicial, campo = letra.groups()
                en_texto = normalizar(mensaje[:1]) == inicial and bool(normalizar(mensaje[1:]))
                en_direccion = direccion.startswith(inicial) and bool(VALIDA.fullmatch(direccion[1:]))

                def corregir(donde):
                    if donde in {"texto", "mensaje"} and en_texto:
                        return cambiar(mensaje[1:].lstrip())
                    if donde in {"direccion", "destinatario"} and en_direccion:
                        nueva = direccion[1:]
                        para = nueva if nombre == direccion else nombre
                        respuesta = self._borrador(para, nueva, mensaje, formatear)
                        return dataclasses.replace(respuesta, texto=f"La dirección queda {deletreada(nueva)}. "
                                                                     f"{respuesta.texto}")
                    if donde:
                        return Respuesta(f"No puedo quitar esa letra de ahí. El borrador dice «{mensaje}». ¿Lo envío?",
                                         fiable=False, al_contestar=revisar, si_acepta=confirmada)
                    return None

                if campo:
                    return corregir(campo)
                if en_texto != en_direccion:
                    return corregir("texto" if en_texto else "direccion")

                def elegir(dicho):
                    opcion = re.fullmatch(r"(?:en |de )?(?:el |la )?(texto|mensaje|direccion|destinatario)", dicho)
                    return corregir(opcion[1]) if opcion else aclarar

                if not en_texto:
                    return pedir_texto(f"No veo una «{inicial}» al principio del texto ni de la dirección. "
                                       "¿Qué le cambio? Dígame el texto nuevo.")
                aclarar = Respuesta("¿Se refiere al texto o a la dirección?", fiable=False, al_contestar=elegir)
                return aclarar
            if PIDE_CAMBIOS.search(frase):
                return pedir_texto()
            return None

        texto = texto or f"Correo para {nombre}: «{mensaje}». ¿Lo envío?"
        return Respuesta(texto, accion=abrir, fiable=False, dictado=True, si_acepta=confirmada, al_contestar=revisar)


def _dicho(original, comando):
    """Lo que contestó la persona, con sus tildes si se tiene la frase tal como se oyó."""
    return original.strip() if original and normalizar(original) == comando else comando


def _como_mensaje(texto):
    """"que llegaré tarde" -> "Llegaré tarde.": sin el "que" delante, con mayúscula y punto final."""
    texto = re.sub(r"^\s*(que|:)\s+", "", texto.strip(), flags=re.I).strip()
    if not texto:
        return texto
    texto = texto[0].upper() + texto[1:]
    return texto if texto[-1] in ".!?…" else texto + "."


def _corregir_basico(texto):
    """Corrige faltas comunes y claras, con reglas locales."""
    tildes = {"manana": "mañana", "tambien": "también", "despues": "después", "reunion": "reunión",
              "informacion": "información", "habitacion": "habitación", "dificil": "difícil",
              "facil": "fácil", "ultimamente": "últimamente", "miercoles": "miércoles", "sabado": "sábado"}

    def con_tilde(m):
        palabra = tildes[m[0].lower()]
        return palabra.upper() if m[0].isupper() else palabra.capitalize() if m[0][0].isupper() else palabra

    texto = re.sub(r"\b(?:" + "|".join(tildes) + r")\b", con_tilde, texto, flags=re.I)
    texto = re.sub(r"^ola(?=[,.!?]|$)", "Hola", texto, flags=re.I)
    texto = re.sub(r"[ \t]+([.,;:!?])", r"\1", texto)
    texto = re.sub(r"[ \t]{2,}", " ", texto)
    texto = re.sub(r"([.!?][ \t]+)([a-záéíóúñ])", lambda m: m[1] + m[2].upper(), texto)
    return _como_mensaje(texto)


def _asunto(cuerpo):
    """Un asunto corto con las primeras palabras del mensaje (Gmail pregunta si se envía sin asunto)."""
    primera = re.split(r"(?<=[.!?])\s", cuerpo, maxsplit=1)[0].rstrip(".!?…")
    palabras = primera.split()
    return " ".join(palabras[:7]) + ("…" if len(palabras) > 7 else "")


def _nombre_de_pila(nombre):
    """"Mohamed Zegari" -> "Mohamed" (para el saludo). "mi jefe" o una dirección: "" (se saluda sin nombre)."""
    nombre = nombre.strip()
    if not nombre or "@" in nombre or re.match(r"^(mi|mis|tu|su|el|la|los|las|al|a) ", nombre, flags=re.I):
        return ""
    return nombre.split()[0]

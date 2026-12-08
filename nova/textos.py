"""Nova trabaja con textos usando la IA gratis del ordenador (Ollama): para quien trabaja, estudia o programa.

- Con lo que hay seleccionado en la pantalla: «corrige esto», «mejóralo», «hazlo más formal», «acórtalo»,
  «tradúcelo al inglés» (lo cambia por el texto nuevo, como si lo pegara), y «resume esto», «explícame esto»,
  «¿qué hace este código?», «tradúcemelo» (al español: lo dice en voz alta).
- Redactar desde cero donde esté el cursor: «redacta una carta de presentación para un trabajo de camarero»,
  «escríbeme una redacción sobre el cambio climático», «redacta un mensaje para felicitar a mi madre».
- Estudiar: «hazme preguntas sobre esto» (con lo seleccionado o lo que se ve): Nova pregunta, la persona
  contesta y Nova le dice la respuesta buena.
- Programar: además de explicar código, «busca este error en Google» (lo seleccionado).

Todo se hace en otro hilo (se puede cortar con «Nova, para») y la IA tarda: unos segundos por frase.
"""

import json
import random
import re
import threading
import urllib.error

import nube
import pantalla
import sistema
from agente import CONTEXTO_AL_DESCRIBIR, MODELO, _pedir, contexto_cargado, preparar_ia, programa_ollama
from comun import NoSePuede, Respuesta, normalizar, para_hablar, recuperar

MAX_PALABRAS = 900          # de lo seleccionado, lo que se le pasa a la IA (más no cabe en su memoria)
PALABRAS_PARA_DECIR = 70    # un resultado más largo no se dice entero: se escribe o se resume

ESTILO = ("Escribes en español de España, claro y natural, salvo que se pida otro idioma. Contestas SOLO con lo "
          "que se pide, sin explicaciones antes ni después, sin comillas alrededor y sin markdown (nada de "
          "asteriscos ni almohadillas).")

# Lo que se puede hacer con un texto seleccionado: (qué se le pide a la IA, si se cambia el texto o se dice)
CAMBIAR, DECIR = "cambiar", "decir"
OPERACIONES = {
    "corregir": ("Corrige la ortografía, las tildes, la gramática y la puntuación de este texto. No cambies el "
                 "estilo, el tono ni el contenido. Si es código, corrige solo los errores evidentes.", CAMBIAR),
    "mejorar": ("Mejora la redacción de este texto para que se lea claro, correcto y natural, sin cambiar lo que "
                "dice ni alargarlo mucho.", CAMBIAR),
    "formal": ("Reescribe este texto con un tono formal y profesional, correcto para el trabajo.", CAMBIAR),
    "informal": ("Reescribe este texto con un tono cercano e informal, como para un amigo.", CAMBIAR),
    "acortar": ("Acorta este texto más o menos a la mitad, sin perder lo importante.", CAMBIAR),
    "alargar": ("Desarrolla este texto un poco más (más o menos el doble), con el mismo tono y sin inventar datos "
                "concretos.", CAMBIAR),
    "traducir": ("Traduce este texto al {idioma}. Solo la traducción.", CAMBIAR),
    "traducir_decir": ("Traduce este texto al español. Solo la traducción.", DECIR),
    "resumir": ("Resume este texto en dos o tres frases cortas, para decirlas en voz alta.", DECIR),
    "puntos": ("Di las tres ideas más importantes de este texto, en tres frases cortas seguidas (sin numerarlas), "
               "para decirlas en voz alta.", DECIR),
    "explicar": ("Explica de forma sencilla, en dos a cuatro frases cortas para decir en voz alta, qué dice este "
                 "texto. Si es código, explica qué hace y, si ves algún fallo claro, dilo al final. Habla de usted.",
                 DECIR),
}

# --- Las frases ----------------------------------------------------------------------------------------------

ESTO = r"(esto|eso|este texto|ese texto|el texto|lo seleccionado|lo que he seleccionado|lo que tengo seleccionado|la seleccion|este parrafo|este codigo|el codigo|este correo|este mensaje)"
LO = r"(lo|la|los|las)?"
IDIOMA = (r"(ingles|frances|aleman|italiano|portugues|chino|japones|coreano|ruso|arabe|catalan|euskera|vasco|gallego|"
          r"español|castellano|holandes|griego|turco|polaco|sueco|hindi)")
ESPAÑOL = ("español", "castellano")

FRASES = [
    ("corregir", rf"^(corrige|corrigeme|corregir|corrija|revisa|revisame|repasa)(me)?{LO} ({ESTO}|las faltas|la ortografia|las faltas de (esto|eso|ortografia))$|"
                 rf"^(corrigelo|corrigemelo|corrigela|revisalo|corrigeme esto|quitale las faltas( a esto)?)$"),
    ("mejorar", rf"^(mejora|mejorame|mejorar|mejore|reescribe|reescribeme|reformula|reformulame|redacta mejor)(me)?{LO} ({ESTO})$|"
                rf"^(mejoralo|mejoramelo|reescribelo|reformulalo|redactalo mejor)$"),
    ("formal", rf"^((ponlo|ponmelo|pon {ESTO}|haz{LO}|hazme{LO}|escribe{LO}|reescribe{LO}|pasa{LO}|pasame{LO}|"
               rf"haz {ESTO}|escribe {ESTO}|reescribe {ESTO}|pasa {ESTO}) (mas )?(formal|profesional|serio|educado)|"
               rf"hazlo mas formal|hazlo formal)$"),
    ("informal", rf"^((ponlo|ponmelo|pon {ESTO}|hazlo|hazmelo|escribelo|reescribelo|pasalo|haz {ESTO}|reescribe {ESTO}) "
                 rf"(mas )?(informal|cercano|coloquial|natural))$"),
    ("acortar", rf"^(acorta|acortame|resume en menos palabras|recorta|reduce)(me)?{LO} ({ESTO})$|"
                rf"^(acortalo|acortamelo|recortalo|hazlo mas corto|ponlo mas corto|hazlo mas breve)$"),
    ("alargar", rf"^(alarga|alargame|desarrolla|desarrollame|amplia|ampliame)(me)?{LO} ({ESTO})$|"
                rf"^(alargalo|desarrollalo|amplialo|hazlo mas largo|ponlo mas largo)$"),
    ("traducir", rf"^(traduce|traduceme|traducir|traduzca|pasa|pasame)(me)?{LO} ({ESTO} )?(al|a|en) (?P<idioma>{IDIOMA})$|"
                 rf"^(traducelo|traducemelo|traducela|pasalo|pasamelo) (al|a|en) (?P<idioma2>{IDIOMA})$"),
    ("traducir_decir", rf"^(traduce|traduceme|traducir|traduzca) ({ESTO})$|^(traducelo|traducemelo|traducemela|traducela)$|"
                       rf"^que (pone|dice) (aqui|esto) en (español|castellano)$"),
    ("resumir", rf"^(resume|resumeme|resumir) (lo seleccionado|lo que he seleccionado|lo que tengo seleccionado|"
                rf"la seleccion|este texto|el texto|este parrafo|este correo|este mensaje)$"),
    ("puntos", rf"^(dame|dime|cuales son|sacame|saca) (las )?(ideas|puntos) (clave|principales|importantes|mas importantes)"
               rf"( de {ESTO})?$"),
    ("explicar", rf"^(explicame|explica|explicamelo) ({ESTO}|este codigo|el codigo|que hace este codigo|lo seleccionado)$|"
                 rf"^que hace (este|el|ese) (codigo|programa|script|archivo|trozo de codigo|comando|funcion)$|"
                 rf"^(no entiendo|no lo entiendo) (este|el|ese) (codigo|texto|parrafo)$"),
]

REDACTAR = (r"^(?P<verbo>redacta|redactame|redactar|redacte|escribeme|escribe|hazme|haz|preparame|prepara|crea|"
            r"creame|genera|generame)( tu)? (?P<que>(un|una|unos|unas|el|la) "
            r"(?P<cosa>correo|email|mail|carta|redaccion|texto|parrafo|mensaje|discurso|poema|cuento|historia|"
            r"articulo|post|publicacion|tuit|comentario|descripcion|presentacion|introduccion|conclusion|"
            r"felicitacion|invitacion|queja|reclamacion|solicitud|curriculum|cv|carta de presentacion|"
            r"respuesta|anuncio|plan|esquema|guion|cancion|rap|email formal|correo formal|script|codigo|funcion)\b(?P<resto>.*))$")
# "Escribe un correo a Mohamed..." es para correo.py; esto es para textos sin destinatario de correo.
NO_ES_REDACTAR = re.compile(r"^(un|el) (correo|email|mail|e mail)( electronico)? (a|para) ")

PREGUNTAS = (r"^(hazme|haz|ponme|pon) (unas |algunas |tres |cinco )?preguntas (sobre|de) "
             r"(esto|eso|el texto|lo seleccionado|lo que (hay|pone|sale) en (la )?pantalla|la pagina|este tema|el tema)$|"
             r"^(preguntame|examiname|ponme a prueba) (sobre |de )?(esto|eso|el texto|lo seleccionado|la pagina|este tema)$|"
             r"^(quiero )?(estudiar|repasar) (esto|eso|lo seleccionado|lo que (hay|pone) en (la )?pantalla) contigo$")

BUSCAR_ERROR = (r"^(busca|buscame|busque) (este|ese|el) (error|fallo|mensaje de error|codigo de error)"
                r" en google$")


def _cuantas_palabras(texto):
    return len(texto.split())


def _quitar_envoltorio(texto):
    """Lo que escribe la IA sin "Aquí tiene...:" delante ni comillas alrededor."""
    texto = (texto or "").strip()
    texto = re.sub(r"^```[a-zA-Z]*\n|\n?```$", "", texto).strip()
    texto = re.sub(r"^(aqui|aquí) (tiene|tienes|está|esta)[^:\n]{0,60}:\s*", "", texto, flags=re.I)
    if len(texto) > 1 and texto[0] in "\"«“'" and texto[-1] in "\"»”'":
        texto = texto[1:-1].strip()
    return texto


def pedir_a_la_ia(instrucciones, contenido, esquema=None, maximo=500, temperatura=0.3, solo_local=False,
                 pensar=None, encargo=""):
    """Le pide algo a la IA gratis y devuelve lo que escribe (texto, o un dict si se da un esquema JSON).
    Usa la IA con la memoria con la que ya esté cargada, para no tener que volver a cargarla (de 10 a 40 s).
    Si la IA de pago está encendida, se le pide primero a ella (nube.py); si falla, a la gratis."""
    mensajes = [{"role": "system", "content": f"Eres Nova, la asistente de una persona. {ESTILO}\n{instrucciones}"},
                {"role": "user", "content": contenido}]
    escrito = None if solo_local else nube.intentar(mensajes, esquema, maximo=maximo, temperatura=temperatura,
                                                    espera=60, pensar=pensar, encargo=encargo)
    if escrito is None:
        escrito = _pedir_a_la_gratis(mensajes, esquema, maximo, temperatura)
    if esquema is None:
        return _quitar_envoltorio(escrito)
    try:
        datos = json.loads(escrito)
    except ValueError:
        datos = None
    return datos if isinstance(datos, dict) else {}


def _pedir_a_la_gratis(mensajes, esquema, maximo, temperatura):
    preparar_ia(MODELO, solo_local=True)
    cargada = contexto_cargado(MODELO)
    contexto = cargada if cargada and cargada >= CONTEXTO_AL_DESCRIBIR else CONTEXTO_AL_DESCRIBIR
    cuerpo = {
        "model": MODELO, "stream": False, "think": False, "messages": mensajes,
        # Si la tiene cargada Nova para entender frases (con su memoria de siempre), que siga cargada
        "keep_alive": -1 if cargada == CONTEXTO_AL_DESCRIBIR else "15m",
        "options": {"temperature": temperatura, "num_ctx": contexto, "num_predict": maximo},
    }
    if esquema is not None:
        cuerpo["format"] = esquema
    try:
        return _pedir("/api/chat", cuerpo, espera=240)["message"]["content"]
    except (urllib.error.URLError, OSError, KeyError, ValueError) as error:
        raise NoSePuede("La inteligencia artificial no me contesta.") from error
    if esquema is None:
        return _quitar_envoltorio(escrito)
    try:
        datos = json.loads(escrito)
    except ValueError:
        datos = None
    return datos if isinstance(datos, dict) else {}


def recortar(texto, maximo=MAX_PALABRAS):
    palabras = texto.split()
    if len(palabras) <= maximo:
        return texto
    return " ".join(palabras[:maximo]) + " …"


class Textos:
    """Las órdenes de textos con la IA. responder() decide sin hacer nada; lo que tarda va en Respuesta.accion.

    pensar: para las pruebas, una función (instrucciones, contenido, esquema) -> texto o dict, en vez de la IA.
    seleccion, pegar, escribir: para las pruebas (por defecto, las de la pantalla de verdad).
    describir: lo que hace «resume esto» si no hay nada seleccionado (contar la pantalla con la IA).
    """

    def __init__(self, pensar=None, seleccion=None, pegar=None, buscar=None, describir=None, hay_ia=None):
        self._pensar = pensar
        self._seleccion = seleccion or pantalla.texto_seleccionado
        self._pegar = pegar or _pegar
        self._buscar = buscar
        self._describir = describir
        self._hay_ia = hay_ia or (lambda: pensar is not None or nube.encendida() or programa_ollama() is not None)
        self._turno = 0
        self._sigue = lambda: True       # False si la han mandado parar mientras la IA pensaba
        self._cerrojo = threading.Lock()

    # --- Decidir -----------------------------------------------------------------------------------

    def responder(self, comando, original, ahora=None):
        for operacion, patron in FRASES:
            m = re.search(patron, comando)
            if m:
                idioma = (m.groupdict().get("idioma") or m.groupdict().get("idioma2") or "").strip()
                if operacion == "traducir" and idioma in ESPAÑOL:
                    operacion, idioma = "traducir_decir", ""
                return self._con_ia(lambda: self._con_seleccion(operacion, idioma), "Lo miro.")
        m = re.search(REDACTAR, comando)
        # "Escribe un mensaje" a secas será dictar; "escribe un mensaje para felicitar a mi madre", redactar
        corto = m and m.group("verbo").startswith("escrib") and len(m.group("resto").split()) < 2
        if m and not corto and not NO_ES_REDACTAR.match(m.group("que")):
            pedido = recuperar(original, comando, hasta_el_final=True) if original else comando
            return self._con_ia(lambda: self._redactar(pedido), random.choice(
                ["Ahora mismo lo redacto. Deme unos segundos.", "Lo redacto. Un momento.", "Enseguida lo escribo."]),
                dictado=True)
        if re.search(PREGUNTAS, comando):
            return self._con_ia(self._preparar_preguntas, "Preparo unas preguntas. Un momento.")
        if re.search(BUSCAR_ERROR, comando) and self._buscar is not None:
            return Respuesta("No hay nada seleccionado. Seleccione el error y dígamelo otra vez.",
                             accion=self._buscar_error, fiable=False)
        return None

    def _con_ia(self, hacer, antes, dictado=False):
        if not self._hay_ia():
            return Respuesta("Para esto necesito la inteligencia artificial gratis, Ollama, y no está instalada.")

        def accion():
            self._turno += 1
            turno = self._turno
            self._sigue = lambda: turno == self._turno
            resultado = hacer()
            return None if turno != self._turno else resultado      # la han mandado parar mientras pensaba

        def cortar():
            self._turno += 1
            return "Como desee."
        return Respuesta("Listo.", antes=antes, accion=accion, al_cortar=cortar, fiable=False, dictado=dictado)

    def _ia(self, instrucciones, contenido, esquema=None, maximo=500, temperatura=0.3, encargo=""):
        if self._pensar is not None:
            return self._pensar(instrucciones, contenido, esquema)
        return pedir_a_la_ia(instrucciones, contenido, esquema, maximo, temperatura, encargo=encargo)

    # --- Con lo seleccionado ------------------------------------------------------------------------

    def _con_seleccion(self, operacion, idioma=""):
        texto = (self._seleccion() or "").strip()
        instrucciones, que_hacer = OPERACIONES[operacion]
        if not texto:
            if que_hacer == DECIR and self._describir is not None:
                return self._describir(operacion)       # «resume esto» sin nada seleccionado: la pantalla
            raise NoSePuede("Primero seleccione el texto, y luego dígamelo otra vez.")
        instrucciones = instrucciones.format(idioma=idioma or "inglés")
        palabras = _cuantas_palabras(texto)
        if que_hacer == CAMBIAR and palabras > MAX_PALABRAS:
            raise NoSePuede(f"Es demasiado largo para cambiarlo de una vez: tiene {palabras} palabras y puedo con "
                            f"{MAX_PALABRAS}. Seleccione un trozo más corto.")
        maximo = 300 if que_hacer == DECIR else min(1200, int(palabras * 2.2) + 80)
        if operacion == "alargar":
            maximo = min(1500, palabras * 4 + 100)
        resultado = self._ia(instrucciones, f"El texto:\n{recortar(texto)}", maximo=maximo)
        if not resultado:
            raise NoSePuede("No me ha salido nada. Pruebe otra vez.")
        if que_hacer == DECIR:
            return para_hablar(resultado, maximo=700)
        if " ".join(resultado.split()) == " ".join(texto.split()):
            return "Está bien así: no hay nada que cambiar." if operacion == "corregir" else "Lo dejo igual."
        if not self._sigue():
            return None
        self._pegar(resultado)
        return {"corregir": "Corregido.", "traducir": f"Traducido al {idioma or 'inglés'}."}.get(operacion, "Hecho.")

    # --- Redactar -----------------------------------------------------------------------------------

    def _redactar(self, pedido):
        instrucciones = ("Redacta lo que te pide la persona, listo para usar tal cual. Si es un correo, una carta o un "
                         "mensaje, incluye saludo y despedida, pero NO pongas asunto ni datos inventados entre "
                         "corchetes: si falta un nombre, escribe el texto sin él. Extensión razonable: no más de "
                         "250 palabras salvo que pida algo largo.")
        instrucciones += (" Si pide código, escriba solo el código, sin explicaciones ni ``` alrededor, "
                          "con comentarios cortos en español.")
        texto = self._ia(instrucciones, f"La persona te pide: «{pedido}»", maximo=1200, temperatura=0.3,
                         encargo=pedido)
        if not texto:
            raise NoSePuede("No me ha salido nada. Pruebe otra vez.")
        if not self._sigue():
            return None
        self._pegar(texto)
        palabras = _cuantas_palabras(texto)
        if palabras <= 40:
            return f"Escrito: {para_hablar(texto, maximo=300)}"
        return f"Hecho, lo tiene escrito: unas {palabras} palabras. Si quiere, puedo mejorarlo, acortarlo o hacerlo más formal."

    # --- Estudiar: preguntas sobre un texto --------------------------------------------------------------

    def _preparar_preguntas(self):
        texto = (self._seleccion() or "").strip()
        if not texto:
            texto = pantalla.juntar_lineas(pantalla.lectura().lineas)
        if _cuantas_palabras(texto) < 25:
            raise NoSePuede("No veo bastante texto para hacerle preguntas. Seleccione lo que quiere estudiar.")
        esquema = {"type": "object", "properties": {"preguntas": {"type": "array", "items": {
            "type": "object", "properties": {"pregunta": {"type": "string"}, "respuesta": {"type": "string"}},
            "required": ["pregunta", "respuesta"]}}}, "required": ["preguntas"]}
        datos = self._ia("Eres una profesora. Haz 4 preguntas cortas para repasar este texto, de lo más importante, "
                         "cada una con su respuesta en una frase corta. Solo sobre lo que dice el texto. Habla de usted.",
                         f"El texto:\n{recortar(texto, 700)}", esquema=esquema, maximo=500)
        preguntas = [(para_hablar(p.get("pregunta"), 250), para_hablar(p.get("respuesta"), 300))
                     for p in (datos or {}).get("preguntas", []) if isinstance(p, dict)]
        preguntas = [(p, r) for p, r in preguntas if p and r][:5]
        if not preguntas:
            raise NoSePuede("No he conseguido preparar preguntas. Pruebe con otro trozo.")
        return self._preguntar(preguntas, 0, 0, "Vamos allá. ")

    def _preguntar(self, preguntas, i, aciertos, delante=""):
        pregunta, respuesta = preguntas[i]

        def al_contestar(comando):
            if re.search(r"^(para|basta|ya esta|se acabo|dejalo|terminar|termina|ya no quiero)\b", comando):
                return Respuesta(f"Lo dejamos aquí. Ha acertado {aciertos} de {i}." if i else "Lo dejamos aquí.")
            no_sabe = re.search(r"^(no (lo )?se|ni idea|paso|me rindo|no me acuerdo|dimelo)\b", comando)
            niega = re.search(r"\bno (es|son|era|fue)\b", comando)
            acierto = not no_sabe and not niega and _se_parece(comando, respuesta)
            nuevos = aciertos + (1 if acierto else 0)
            if acierto:
                comentario = random.choice(["¡Correcto!", "Muy bien.", "Exacto."]) + " "
            else:
                comentario = f"La respuesta es: {respuesta} "
            if i + 1 < len(preguntas):
                return self._preguntar(preguntas, i + 1, nuevos, comentario + "Siguiente: ")
            return Respuesta(f"{comentario}Ha acertado {nuevos} de {len(preguntas)}. "
                             + ("¡Muy bien estudiado!" if nuevos == len(preguntas) else "Siga repasando y lo tendrá."))
        return Respuesta(f"{delante}{pregunta}", al_contestar=al_contestar, fiable=False)

    # --- Programar: buscar el error seleccionado -------------------------------------------------------

    def _buscar_error(self):
        texto = " ".join((self._seleccion() or "").split())[:200]
        if not texto:
            return None          # dice "No hay nada seleccionado..."
        self._buscar(texto)
        return "Buscando el error en Google."


def _se_parece(contestacion, respuesta):
    """Si lo que contestó la persona se parece a la respuesta buena (comparten las palabras que importan)."""
    vacias = {"el", "la", "los", "las", "un", "una", "de", "del", "que", "y", "en", "es", "por", "a", "se", "lo",
              "con", "al", "son", "su", "sus", "para", "fue", "era"}
    dichas = {p for p in normalizar(contestacion).split() if p not in vacias}
    buenas = {p for p in normalizar(respuesta).split() if p not in vacias}
    if not dichas or not buenas:
        return False
    comunes = sum(1 for b in buenas if any(d == b or (len(b) > 4 and d[:5] == b[:5]) for d in dichas))
    return comunes >= max(1, round(len(buenas) * 0.4))


def _pegar(texto):
    """Pone el texto donde esté el cursor (cambiando lo seleccionado), pegándolo: es mucho más rápido que
    escribirlo letra a letra. Se queda también en el portapapeles, por si no se podía escribir ahí."""
    if sistema.delante_es_nova():
        raise NoSePuede("Primero haga clic en la ventana donde quiere que lo escriba.")
    pantalla.poner_en_portapapeles(texto)
    sistema.combinacion(sistema.CTRL, ord("V"))


def redactar_correo(pedido, nombre="", pensar=None):
    """(asunto, cuerpo) de un correo que redacta la IA: «sobre la reunión de mañana», «pidiéndole perdón por...».
    nombre: el nombre de pila de quien lo recibe, para el saludo ("" si no se sabe)."""
    esquema = {"type": "object", "properties": {"asunto": {"type": "string"}, "cuerpo": {"type": "string"}},
               "required": ["asunto", "cuerpo"]}
    instrucciones = ("Redacta un correo electrónico breve (entre 40 y 120 palabras) con lo que pide la persona, escrito "
                     "en primera persona como si lo escribiera ella. Tono cordial y correcto. Empieza con un saludo"
                     + (f" a {nombre}" if nombre else "") + " y acaba con «Un saludo.». No firmes con ningún nombre ni "
                     "pongas datos inventados entre corchetes. El asunto, de 2 a 6 palabras.")
    contenido = f"El correo tiene que ser {pedido}"
    datos = (pensar(instrucciones, contenido, esquema) if pensar is not None
             else pedir_a_la_ia(instrucciones, contenido, esquema, maximo=450, temperatura=0.5))
    asunto = " ".join(str((datos or {}).get("asunto") or "").split()).strip(" .\"«»")
    cuerpo = _quitar_envoltorio(str((datos or {}).get("cuerpo") or ""))
    if "\n" not in cuerpo:       # la IA pequeña lo escribe todo seguido: saludo y despedida en líneas aparte
        cuerpo = re.sub(r"^((?i:hola|buenos d[ií]as|buenas tardes|estimad[oa]|querid[oa])\b[^,.:\n]{0,40}[,:])\s+"
                        r"([a-záéíóúñ])", lambda m: f"{m.group(1)}\n\n{m.group(2).upper()}", cuerpo)
        cuerpo = re.sub(r"\s*((un )?(saludo|abrazo|saludos|atentamente)( cordial| cordiales| fuerte)?\.?)$", r"\n\n\1", cuerpo, flags=re.I)
    return (asunto or "Mensaje", cuerpo) if cuerpo else None

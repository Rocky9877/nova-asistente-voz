"""El cerebro de Nova: decide qué responder y qué hacer con lo que ha oído."""

import dataclasses
import os
import random
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from acciones import BUSCADORES, TECLA_ANTERIOR, TECLA_PLAY_PAUSA, TECLA_SIGUIENTE, Acciones, sin_articulo
from atajos import orden_habitual
from avisos import (NOMBRES, Aviso, Avisos, cuando_hablado, describir, duracion_de, duracion_hablada,
                    momento_de, momento_hablado, separar_cuando)
from comun import HORAS, NoSePuede, Respuesta, hora_hablada, normalizar, numero_de, para_hablar, recuperar
from agente import Agente, programa_ollama
import correo
import nube
import sistema
from correo import Agenda, Correo
from textos import Textos, redactar_correo
from control import Control
from interprete import Interprete, orden_de
from memoria import Memoria, a_usted
from oficina import Oficina
import niveles
from vista import Vista, numero_dicho, objetivo, separar_campo

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
SALUDOS_PREVIOS = {"oye", "hola", "ey", "hey", "eh", "vale", "venga"}

SI = re.compile(r"^(si|vale|claro|adelante|hazlo|venga|de acuerdo|ok|okay|perfecto|por favor|afirmativo)\b")
PERO_NO = re.compile(r"\b(no|pero|espera|todavia|aun|antes|mejor)\b")


def es_si(comando):
    """Un «sí» de verdad: "sí, pero no lo envíes" o "sí... espera" no lo son."""
    return bool(SI.match(comando)) and not PERO_NO.search(comando.split(" ", 1)[1] if " " in comando else "")


NO = re.compile(r"^(no|mejor no|dejalo|nada|olvidalo)\b|^(cancela|cancelalo|cancelar)$")  # "cancela la alarma" no es un "no"
CANCELAR = re.compile(r"^(no|mejor no|nada|da igual|olvidalo|cancela|cancelar|dejalo)$")
# "quiero escribir una carta" no se quita: es lo que quiere hacer, no que Nova escriba "una carta" donde esté el cursor.
CORTESIA = re.compile(r"^((por favor|(no )?puedes|(no )?podrias|(no )?me puedes|(no )?me podrias|quiero que|quiero(?! escribir\b)|"
                      r"necesito que|necesito(?! escribir\b))\s+)+")
# Si una frase no se entiende tal cual, se prueba sin palabras de relleno al empezar ("ahora busca...",
# "a ver, pon...").
MULETILLAS = re.compile(r"^((ahora|oye|venga|vale|pues|bueno|a ver|mira|eh|em|y|entonces|porfa)\s+)+")
# "..., por favor" al final no cuenta (al dictar no se pierde: se copia de la frase original).
CORTESIA_AL_FINAL = re.compile(r"(\s+(por favor|porfa|porfavor))+$")
# Preguntas que, si la llaman por su nombre, se buscan en Google ("Nova, ¿qué es un pez?")
PREGUNTA = re.compile(r"^(que|quien|quienes|como|cuando|donde|cuanto|cuanta|cuantos|cuantas|cual|cuales|por que)\b")
# Preguntas sobre cosas que Nova maneja: antes de buscarlas en Google, se le preguntan a la IA
DE_NOVA = re.compile(r"\b(bateria|carga|cargador|enchufar|enchufado|portatil|ordenador|pc|equipo|volumen|sonido|"
                     r"brillo|pantalla|musica|cancion|video|alarma|despertador|temporizador|ventana|ventanas)\b")
# Lo que a veces oye Vosk cuando se dice "Nova": cuenta como su nombre, pero sin estar seguro.
PARECIDAS_AL_NOMBRE = {"noah", "novak", "noba", "nobba"}
# Verbos que Whisper a veces oye con una letra cambiada ("baza el brillo" en vez de "baja el brillo").
# Solo los del volumen y el brillo: con otros ("busco", "cierro") se confundiría con lo que se dice a otros.
VERBOS_PARECIDOS = ("baja", "bajame", "sube", "subeme")
# Órdenes de una sola palabra que se reconocen aunque se oiga una letra mal ("apángate", "desconétate")
ORDENES_DE_UNA_PALABRA = ("apagate", "desconectate", "desactivate", "callate", "parate")


def una_letra_de_diferencia(a, b):
    """True si las dos palabras son iguales salvo una letra (cambiada, de más o de menos)."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    corta, larga = sorted((a, b), key=len)
    return any(larga[:i] + larga[i + 1:] == corta for i in range(len(larga)))
SITIOS = r"(google maps|google imagenes|google|youtube|wikipedia|amazon|spotify)"
# "entran" y "entres en": Whisper a veces junta "entra en" (como "busca en" -> "buscan"). Lo largo va antes.
ABRIR = (r"(abre|abreme|abrir|abra|abri|entra en|entra a|entrar en|entrar a|entran en|entran|entres en|entre en|"
         r"entre a|ve a|vete a|lanza|ejecuta|inicia|arranca|accede a)")
PERFIL_EN_PANTALLA = re.compile(
    r"^(?:(?:si )?mira (?:a )?la pantalla y )?"
    rf"(?:{ABRIR}|dale (?:a|al)(?: mi a)?|(?:pulsa|selecciona|elige)(?: en)?) "
    r"(?:(?:el|mi) )?perfil (?:de |del |que se llama )?(?P<perfil>.+)$"
)
# "buscan": Whisper a veces junta "busca en" en una sola palabra.
BUSCAR = r"(busca|buscame|buscar|busque|buscan|googlea)"
# "quiero ver X" y "quiero escuchar X" llegan como "ver X" y "escuchar X" (se quita el "quiero").
PONER = r"(pon|ponme|pone|poner|reproduce|reproduceme|reproducir|ver|escuchar)"
PRONOMBRE_MUSICAL = {"lo", "la", "eso", "esa", "ese"}
MUSICA_GENERICA = {"musica", "la musica", "cancion", "la cancion"}
# Dos órdenes en una frase ("abre el correo y sube el volumen"): cada una tiene que empezar por uno de estos
# (escribir, apagar y borrar no: escribiría en la ventana que aún no se ha abierto, o es delicado)
HACER = (r"(abre|abreme|entra en|entra a|cierra|pon|ponme|reproduce|sube|subeme|baja|bajame|pausa|silencia|quita|"
         r"activa|desactiva|minimiza|maximiza|siguiente|pasa)")
Y_OTRA = re.compile(rf" y (?:(?:luego|despues|tambien|ademas|ahora) )?(?=(?:{HACER}|busca|buscame|dime)\b)")
# Lo segundo no puede ir a «la ventana de delante»: la que abre lo primero quizá aún no esté
DE_DELANTE = re.compile(r"\b(pestaña|ventana|pagina|pantalla completa|esto|eso)\b")
# Lo que va detrás se escribe tal cual (dictado).
ESCRIBIR =r"(escribe|escribeme|escribir|escriba|teclea)"
RECORDAR = (r"(recuerdame|recuerda me|me recuerdas|me recuerdes|recordarme|recordar|avisame|avisa me|"
            r"me avisas|me avises|(pon|ponme|crea|añade|haz) un recordatorio|nuevo recordatorio|recordatorio)")
ORDENADOR = r"(el |este |mi )?(ordenador|equipo|pc|portatil|computador|computadora|sistema)"
# "escribe hola, ¿qué tal? y envíalo": lo de "y envíalo" no se escribe, se pulsa Intro
# Frases que, sin decir «Nova», parecen una orden para ella (imperativos y "que escribas...")
PARA_NOVA = re.compile(
    r"^(pero |no |si )?(escribe|escribelo|escribela|escribeselo|rescribelo|reescribelo|escribeme|redacta|dale|"
    r"pulsa|presiona|haz|hazlo|pon|ponlo|ponme|abre|abrelo|entra|cierra|busca|buscalo|envia|envialo|enviaselo|"
    r"mandalo|mandaselo|borra|borralo|quita|quitalo|sube|baja|lee|leelo|dime|repite|repitelo|sigue|vuelve|"
    r"cambia|selecciona|copia|pega|guarda|guardalo|corrige|corrigelo|traduce|traducelo|resume|resumelo|explica|"
    r"explicamelo|contesta|responde|apunta|anota|dejalo|intentalo)\b|"
    r"^(pero )?(que )?(escribas|pongas|abras|busques|mandes|envies|hagas|le des|des|pulses|entres|cierres|leas|"
    r"borres|quites|redactes|corrijas|traduzcas|me digas|lo escribas|lo envies|lo mandes)\b|"
    r"^(por que|porque) (no )?(escribes|estas escribiendo|has escrito|haces|lo haces|abres|pones|funciona|me haces caso)\b")
# En un juego, lo que seguro que no es una respuesta del juego sino una orden ("qué hora es", "cuéntame un chiste")
ORDEN_EN_UN_JUEGO = re.compile(r"^(que hora es|que dia es|cuentame|recuerdame|despiertame|silencia|apagate|"
                               r"(quiero|necesito) (que|abrir|poner|buscar))\b")
# Lo que tras "escribe..." parece una petición y no un texto para escribir tal cual
DICTADO_DUDOSO = re.compile(
    r"^(un|una|el|la|este|esta|ese|esa|mi|otro|otra|lo|los)( \w+)? (correo|correos|email|mail|gmail|mensaje|carta|"
    r"direccion|contraseña|contrasena|asunto|respuesta)\b|"
    r"\b(a|para) (esta|esa|una|otra|la) persona\b|"
    r"^(lo|la|le|eso|esto|algo|nada|bien|mejor|otra vez|de nuevo|lo mismo|lo que (te )?(he )?dicho|ahi|aqui)$")
ENVIAR_AL_FINAL = re.compile(r"[\s,]*\by\s+(env[ií]alo|env[ií]a|enviar|m[aá]ndalo|manda|dale a enviar)\W*$",
                             re.IGNORECASE)
AVISOS = r"(temporizador|temporizadores|alarma|alarmas|recordatorio|recordatorios|avisos)"
CORREGIR_DURACION = re.compile(r"\b(?:perdon|corrijo|quiero decir|mejor)(?: (?:de|que sean))? ")
# Ver y tocar la pantalla: "haz clic en aceptar", "doble clic en fotos", "lee la pantalla"
HAZ = r"((haz|has|as|hazme|hace|dale|da|pega|dame) )?(un |una )?"
CLIC = r"(clic|click|clik|clip)"
LEER = r"(lee|leeme|leer|lea|leelo|leemelo)"
EQUIPO = r"(el |mi |este )?(ordenador|equipo|pc|portatil|computador|computadora)"
# Programas para hablar con gente: "quiero hablar por WhatsApp" lo abre (no dicta "por whatsapp")
MENSAJERIA = (r"(whatsapp|whats app|guasap|telegram|discord|messenger|instagram|teams|skype|signal|slack|gmail|outlook|"
              r"el correo|correo)")
# Memoria: "recuerda que mi hermano se llama Adam", "apunta que...", "no olvides que..."
MEMORIZAR = (r"(recuerda|recuerde|recuerdes|acuerdate de|acuerdese de|acuerdate|no (te )?olvides( de)?|no se te olvide|"
             r"apunta|apuntate|anota|anotate|memoriza|guarda en (tu|la) memoria|toma nota( de)?|ten en cuenta|que sepas)")
# Lo que sale en la pantalla y se puede explicar (y quizá arreglar): "¿qué es este error?"
PROBLEMA = r"(error|errores|fallo|aviso|mensaje|problema|alerta|cartel|ventana|ventanita|codigo de error)"
# Lo que se describe con la IA: "¿qué ves en la pantalla?", "¿de qué va este vídeo?", "resúmeme el artículo"
PANTALLA = r"(la |esta |mi )?(pantalla|ventana|pagina|web)"
CONTENIDO = (r"pagina|web|articulo|noticia|video|correo|email|mensaje|documento|texto|conversacion|chat|pelicula|"
             r"serie|libro|receta|cancion|foto|imagen")
IDIOMAS = (r"(ingles|frances|aleman|italiano|portugues|chino|japones|coreano|ruso|arabe|catalan|euskera|vasco|gallego|"
           r"español|castellano|holandes|griego|turco|polaco|sueco|hindi)")
# Cuentas: "cuánto es 15 por 3", "dos más dos", "el 20 por ciento de 80"
OPERADOR = re.compile(r"\b(multiplicado por|dividido entre|dividido por|dividido|mas|menos|por|entre|veces)\b")
OPERACIONES = {"multiplicado por": "*", "dividido entre": "/", "dividido por": "/", "dividido": "/", "mas": "+",
               "menos": "-", "por": "*", "entre": "/", "veces": "*"}


def numero_de_cuenta(texto):
    """'15', 'quince', 'treinta y cinco', 'dos coma cinco', '1000' -> número (o None)."""
    texto = re.sub(r"^(el|la|los|las)\s+", "", texto.strip())
    if re.fullmatch(r"\d+", texto):
        return int(texto)
    coma = re.fullmatch(r"(?P<e>.+?) (coma|con|punto) (?P<d>\d+|[a-z ]+)", texto)
    if coma:
        entero, decimales = numero_de_cuenta(coma["e"]), coma["d"]
        decimales = decimales if decimales.isdigit() else str(numero_de(decimales) or "")
        return entero + int(decimales) / 10 ** len(decimales) if entero is not None and decimales else None
    return numero_de(texto) if texto not in ("un", "una") else None


def hacer_cuenta(texto):
    """'15 por 3' -> 45; 'dos mas dos por tres' -> 8 (primero por y entre); '20 por ciento de 80' -> 16;
    'raiz cuadrada de 16' -> 4; '5 al cuadrado' -> 25. None si no es una cuenta que sepa hacer.
    Lanza ZeroDivisionError si hay que dividir entre cero."""
    texto = re.sub(r"^(el|la|lo)\s+", "", texto.strip())
    if (m := re.fullmatch(r"(?P<p>.+?) por ?cien(to)? (de|del) (?P<n>.+)", texto)):
        p, n = numero_de_cuenta(m["p"]), numero_de_cuenta(m["n"])
        return p * n / 100 if None not in (p, n) else None
    if (m := re.fullmatch(r"raiz cuadrada (de|del) (?P<n>.+)", texto)):
        n = numero_de_cuenta(m["n"])
        return n ** 0.5 if n is not None and n >= 0 else None
    if (m := re.fullmatch(r"(?P<n>.+?) (al|elevado al) (?P<e>cuadrado|cubo)", texto)):
        n = numero_de_cuenta(m["n"])
        return n ** (2 if m["e"] == "cuadrado" else 3) if n is not None else None
    partes = OPERADOR.split(texto)
    if len(partes) < 3:
        return None
    numeros = [numero_de_cuenta(p) for p in partes[0::2]]
    if None in numeros:
        return None
    signos = [OPERACIONES[o] for o in partes[1::2]]
    # Primero multiplicar y dividir, luego sumar y restar
    sumandos, signos_suma = [numeros[0]], []
    for signo, n in zip(signos, numeros[1:]):
        if signo == "*":
            sumandos[-1] *= n
        elif signo == "/":
            sumandos[-1] /= n
        else:
            sumandos.append(n)
            signos_suma.append(signo)
    total = sumandos[0]
    for signo, n in zip(signos_suma, sumandos[1:]):
        total = total + n if signo == "+" else total - n
    return total


def numero_hablado(n):
    """45.0 -> '45'; 7.5 -> '7,5'; 3.3333 -> '3,33'."""
    if abs(n - round(n)) < 1e-9:
        return str(int(round(n)))
    return f"{n:.2f}".rstrip("0").replace(".", ",")


def saludo_segun_hora(ahora):
    if 6 <= ahora.hour < 13:
        return "Buenos días"
    if 13 <= ahora.hour < 21:
        return "Buenas tardes"
    return "Buenas noches"


def fecha_hablada(ahora):
    return f"Hoy es {DIAS[ahora.weekday()]}, {ahora.day} de {MESES[ahora.month - 1]} de {ahora.year}."


def tipo_de_aviso(texto):
    """'cancela las alarmas' -> 'alarma'; 'qué avisos tengo' -> None (todos)."""
    for tipo in NOMBRES:
        if tipo in texto:
            return tipo
    return None


@dataclass
class Activacion:
    comando: str   # lo que pide, ya normalizado ("" si solo le ha llamado)
    seguro: bool   # True si ha oído "nova" tal cual
    al_final: bool = False   # el nombre iba detrás de lo que pide ("apágate, Nova")


# Pide poner, buscar o abrir algo sin decir qué ("ponme otra de él", "pon la de antes", "y busca lo mismo")
SIN_DECIR_QUE = re.compile(
    r"^(y |ahora |venga |vale )*(pon|ponme|poneme|reproduce|busca|buscame|abre|abreme) "
    r"(otra|otro|otra igual|(el|la|lo) (de antes|mismo|misma)|"
    r"(otra|otro|otra cancion|otro video|algo|mas) (de|como) (el|ella|ellos|ese|esa|eso))"
    r"( en (youtube|spotify|google))?$")


class Cerebro:
    def __init__(self, nombre="Nova", palabra="nova", variantes_al_empezar=("no va", "nueva"), acciones=None,
                 avisos=None, control=None, vista=None, agente=None, interprete=None, memoria=None,
                 con_archivos=False, oficina=None):
        self.nombre = nombre
        self.palabra = normalizar(palabra)
        self.variantes = [normalizar(v) for v in variantes_al_empezar]
        self.acciones = acciones if acciones is not None else Acciones(apps=[])
        self.avisos = avisos if avisos is not None else Avisos()
        self.control = control if control is not None else Control()
        self.vista = vista if vista is not None else Vista()
        self.contexto_pantalla = None
        # Lo que le piden recordar ("recuerda que..."). La de por defecto solo dura mientras Nova está abierta.
        self.memoria = memoria if memoria is not None else Memoria()
        # Para tareas enteras con la IA gratis ("encárgate de..."). Usa las mismas órdenes con otro cerebro.
        self.agente = agente if agente is not None else Agente(
            self._otro_cerebro, original=lambda comando: self._texto_original(comando, hasta_el_final=True),
            recuerdos=self.memoria.textos)
        # Para frases dichas a su manera ("la pantalla me deja ciego"), con la IA gratis, y las que ya aprendió.
        # La de por defecto no hace nada hasta que main.py la pone en marcha (en las pruebas, nunca).
        self.interprete = interprete if interprete is not None else Interprete()
        # Lo que va en módulos aparte (correo, textos con la IA, notas, juegos, el tiempo, rutinas). Cada uno
        # decide con responder(comando, original, ahora) -> Respuesta o None. con_archivos: guardan lo suyo en
        # disco (contactos, notas, rutinas...); si no (en las pruebas), solo mientras Nova está abierta.
        self._con_archivos = con_archivos
        self.oficina = oficina
        self.modulos = self._crear_modulos(con_archivos)
        # Charlar con la IA cuando no se pide ninguna orden (config.json: "conversacion")
        self.conversacion = True
        self._ultima_charla = ""  # lo último de lo que se charló (para "búscalo")
        self._ultima_aprendida = ""  # lo último que contestó de memoria o aprendió (para "olvida esa respuesta")
        self._sin_entender = ""   # lo último que no supo hacer (para "hazlo tú")
        self._pendiente = None  # lo que hará si le dicen "sí"
        self._rechazo = None   # respuesta alternativa si le dicen "no"
        self._esperando = None  # si ha preguntado algo ("¿Qué busco?"): qué hacer con la contestación
        self._ultimo_pedido_musical = None
        self._spotify_desde = None
        self._classroom_desde = None
        self._original = ""     # la frase tal como se oyó (con tildes y signos), para dictar y recordar
        self._ultimo_ajuste = None  # (qué, dirección, puntos, cuándo): para entender "más" u "otro poco"
        self._sonado = None         # (aviso, cuándo sonó): para "pospón la alarma" o "cinco minutos más"
        c = self.control
        v = self.vista
        # (patrón, función que responde). Se prueban en orden; la función recibe (coincidencia, ahora).
        self._intenciones = [
            # "Quiero hablar por WhatsApp", "escribir un correo": abre el programa (no es dictar "por whatsapp")
            (rf"^((quiero|necesito|tengo que|voy a) )?(hablar|chatear|escribir|escribirle|mandar|enviar|mandarle|enviarle)"
             rf"( (un|unos) mensajes?| mensajes?| algo)? (por|en|a traves de) (?P<que>{MENSAJERIA})$",
             lambda m, a: self.acciones.abrir(m.group("que"))),
            (r"^((quiero|necesito|tengo que|voy a) )?(mandar|enviar|escribir|redactar|contestar|responder) (un |el |unos )?"
             r"(correo|correos|email|emails|mail|mails|e mail)( electronico)?$", lambda m, a: self.acciones.abrir("correo")),
            # Primero lo que lleva texto libre detrás, para que "escribe ya está" no se tome como "ya está".
            (rf"^{ESCRIBIR} (?P<texto>.+)$", self._escribir),
            (rf"^{ESCRIBIR}$", self._preguntar_que_escribir),
            (rf"^{RECORDAR}( (?P<resto>.+))?$", self._recordatorio),
            # Memoria: "recuerda que mi hermano se llama Adam", "¿qué sabes de mí?", "olvida que..."
            (rf"^{MEMORIZAR} (que|esto|esto que) (?P<dato>.+)$", self._memorizar),
            (rf"^{MEMORIZAR} (esto|una cosa|algo)$", self._preguntar_recuerdo),
            (r"^que (recuerdas|sabes|te acuerdas|tienes apuntado|tienes guardado|has apuntado|te he contado|te he dicho)"
             r"( de mi| sobre mi)?$|^que (hay|tienes) en (tu|la) memoria$|^(dime )?(lo que|que) (sabes|recuerdas) de mi$",
             self._lo_que_recuerda),
            # ("Borra todo" a secas no: al dictar será borrar el texto)
            (r"^(olvida|olvidate de|olvidalo|borra|borrame|elimina)( tu memoria| la memoria| todos tus recuerdos|"
             r"( todo)? lo que (sabes|recuerdas|tienes apuntado|te he contado|te he dicho)( de mi| sobre mi)?)$|"
             r"^(olvida|olvidate de|olvidalo) todo$", self._olvidar_todo),
            (r"^(olvida|olvidate de) (eso|esto|lo ultimo|lo que te acabo de decir|lo que acabo de decir)$|"
             r"^(borra|quita) eso de (tu|la) memoria$", self._olvidar_ultimo),
            (r"^(olvida|olvidate de|olvidese de) (que|lo de) (?P<que>.+)$|"
             r"^(borra|elimina|quita) de (tu|la) memoria (que |lo de )?(?P<que2>.+)$", self._olvidar),
            # Una respuesta guardada o aprendida que no era: "esa respuesta está mal", "olvida esa respuesta"
            (r"^(esa respuesta (esta|es) (mal|incorrecta)|esta mal esa respuesta|"
             r"(olvida|olvidate de|borra) (esa|la ultima) respuesta)$", self._olvidar_respuesta),
            # Tareas enteras, ella sola mirando la pantalla (con la IA gratis): "encárgate de rellenar el formulario"
            (r"^(encargate|encargarte|ocupate|ocuparte|hazte cargo|hacerte cargo) (de|del) (?P<tarea>.+)$",
             self._encargar),
            (r"^(encargate|encargarte|ocupate|ocuparte)( tu)?( de esto| de ello)?$", self._preguntar_tarea),
            (r"^(hazlo|intentalo|pruebalo) (tu|tu misma|tu sola)$|^intentalo$", self._hazlo_tu),
            # Dormir a Nova ("duerme", "duérmete", "a dormir"...): anclado al inicio y sin sujeto de
            # ordenador, para no confundirlo con "pon el ordenador a dormir" (suspender, más abajo).
            (r"^(duerme|duermete|duerma|duerme ya|echate a dormir|vete a dormir|a dormir|acuestate|acuestate ya)"
             r"(,? (ya|ahora|por favor))?[.!?]?$", self._desconectar),
            # A veces oye "desconecta" o "apaga te" en vez de "desconéctate" o "apágate", y Whisper lo escribe
            # a la inglesa: "disconnectate", "Disconnecta 10".
            (r"\b(d[ei]scon+ecta|d[ei]scon+ectate|desconectarte|apagate|apaga te|desactivate|cierrate"
             r"|vete a dormir)\b", self._desconectar),
            (r"^(nada|da igual|olvidalo|cancela|cancelar|dejalo)$",
             lambda m, a: Respuesta("Como desee.", fin_conversacion=True, accion=v.olvidar_numeros)),
            (r"\b(eso es todo|nada mas|ya esta|ya no necesito nada|puedes descansar|descansa)\b", self._terminar),
            (r"\b(adios|hasta luego|hasta pronto|nos vemos|hasta mañana|hasta otra|chao|chau)\b", self._terminar),
            # "Párate", "cállate" cuando no está hablando: deja de escuchar (Vosk a veces oye "para te").
            (r"^(para|parate|para te|para ya|callate|calla te|calla|basta|basta ya)$",
             lambda m, a: Respuesta("Como desee.", fin_conversacion=True)),
            # Con los números puestos en la pantalla, un número a secas lo pulsa ("el 5", "doce")
            (r"^(el |la )?(numero )?[a-z0-9]+( y [a-z]+)?$", self._numero_en_pantalla),
            # «Búscalo en Google» busca el último tema de conversación.
            (r"^(buscalo|busca eso|buscame eso|miralo)( en (google|internet))?$|^mira en (google|internet)$",
             self._buscar_lo_charlado),
            # Buscar dentro de la página o en el ordenador (antes que "busca X", que es en Google)
            (rf"^{BUSCAR} en (la |esta )?(pagina|web)( actual)? (?P<que>.+)$",
             lambda m, a: v.buscar_en_pagina(self._texto_original(m.group("que")))),
            (rf"^{BUSCAR} (?P<que>.+?) en (la |esta )?pagina$",
             lambda m, a: v.buscar_en_pagina(self._texto_original(m.group("que")))),
            (rf"^{BUSCAR} en {EQUIPO} (?P<que>.+)$", lambda m, a: v.buscar_en_el_ordenador(self._texto_original(m.group("que")))),
            (rf"^{BUSCAR} (?P<que>.+?) en {EQUIPO}$", lambda m, a: v.buscar_en_el_ordenador(self._texto_original(m.group("que")))),
            # Buscar: "busca X en YouTube", "busca en Google X", "busca X".
            # También sin el "en", que Whisper a veces se come: "buscan google animales".
            (rf"^{BUSCAR} (en )?(?P<sitio>{SITIOS}) (?P<que>.+)$", self._buscar),
            (rf"^{BUSCAR} (?P<que>.+?) en (?P<sitio>{SITIOS})$", self._buscar),
            # "busca en YouTube" o solo "en YouTube": pregunta qué buscar.
            (rf"^({BUSCAR} )?en (?P<sitio>{SITIOS})$", self._preguntar_busqueda),
            (rf"^{BUSCAR} (?P<que>.+)$", self._buscar),
            (rf"^{BUSCAR}$", self._preguntar_busqueda),
            # Música y volumen, con las teclas multimedia (sirven para Spotify, YouTube...).
            # Van antes que "pon X" para que "pon pausa" no busque "pausa" en YouTube.
            (r"^((pon )?pausa|pausar|(pausa|para|deten) (la musica|el video|la cancion))$",
             lambda m, a: self.acciones.tecla(TECLA_PLAY_PAUSA, "Hecho.")),
            (r"^(continua|continuar|reanuda|reanudar|play|dale al play|quita la pausa|"
             r"(continua|reanuda|sigue con|vuelve a poner) (la musica|el video|la cancion))$",
             lambda m, a: self.acciones.tecla(TECLA_PLAY_PAUSA, "Hecho.", fin_conversacion=True)),
            (r"^((pon |pasa a )?(la )?siguiente( cancion| video)?|pasa (de |la )?cancion|"
             r"salta (la |esta )?cancion|otra cancion|cambia de cancion)$",
             lambda m, a: self.acciones.tecla(TECLA_SIGUIENTE, "Siguiente.", fin_conversacion=True)),
            (r"^((pon |vuelve a )?(la )?anterior|(cancion|video) anterior)$",
             lambda m, a: self.acciones.tecla(TECLA_ANTERIOR, "Anterior.", fin_conversacion=True)),
            # "Pasa de esta canción", "quita esta canción", "la canción de antes"
            (r"^(pasa|pasate|salta|saltate|quita|quitame|cambia|cambiame)( de)? (la |esta |esa )?(cancion|tema)$",
             lambda m, a: self.acciones.tecla(TECLA_SIGUIENTE, "Siguiente.", fin_conversacion=True)),
            (r"^((esta|esa|la) )?cancion no me gusta( nada)?$|^no me gusta (nada )?(esta|esa|la) cancion$|"
             r"^(odio|vaya) (esta|esa) cancion$|^que cancion mas (mala|fea|aburrida|horrible)$",
             self._contando(lambda m, a: self.acciones.tecla(TECLA_SIGUIENTE, "Siguiente.", fin_conversacion=True))),
            (r"^((vuelve a|pon|ponme) )?la (cancion|tema) (de antes|anterior)$",
             lambda m, a: self.acciones.tecla(TECLA_ANTERIOR, "Anterior.", fin_conversacion=True)),
            # Volumen y brillo, al número exacto: "bájamelo al 30", "sube un poco el brillo", "más"...
            (r"^(silencio|silencia|silencialo|silenciame|mutea|mutealo|pon(lo| el ordenador| el portatil| el pc| todo)? "
             r"en silencio|sin sonido|"
             r"(quita|quitame|apaga|apagame|corta) el (sonido|volumen|audio)|"
             r"silencia (el ordenador|el sonido|el volumen|el audio|todo))$", lambda m, a: c.silenciar(True)),
            (r"^(quita(le)? el silencio|quita el mute|desilencia|desmutea|desmutealo|"
             r"(activa|enciende|pon|devuelveme|vuelve a poner)( el)? (sonido|audio))$", lambda m, a: c.silenciar(False)),
            (niveles.PARECE, self._ajustar),

            # --- Todo esto va antes que "pon X" y "abre X", que se quedarían con "pon una alarma"... ---
            # Temporizadores, alarmas y recordatorios
            (r"^((pon|ponme|crea|activa|inicia|empieza|programa) )?(un |una )?(temporizador|cuenta atras)"
             r"( (de |para |por )?(?P<tiempo>.+))?$", self._temporizador),
            (r"^((pon|ponme|crea|activa|programa) )?(una |la |mi |el )?(alarma|despertador)( (?P<cuando>.+))?$",
             self._alarma),
            # "Cuenta diez minutos", "cronométrame media hora" (solo si lo de detrás es un tiempo)
            (r"^(cuenta|cuentame|cronometra|cronometrame) (?P<tiempo>.+)$", self._contar_tiempo),
            (r"^(despiertame|despierta me|levantame)( (?P<cuando>.+))?$", self._alarma),
            (rf"^(cancela|cancelar|quita|quitar|borra|borrar|elimina|eliminar|para|parar|apaga|desactiva) "
             rf"(el |la |los |las |mi |mis |todos |todas |tus )*{AVISOS}\b", self._cancelar_avisos),
            (rf"^(que|cuales|cuantos|cuantas|tengo|hay|dime|mis|lista|enseñame|muestrame)\b.*"
             rf"\b({AVISOS}|pendiente|pendientes)\b", self._listar_avisos),
            (r"^cuanto (tiempo )?(le )?(falta|queda)", self._cuanto_falta),
            # Después de sonar: "pospón la alarma", "pospónla 10 minutos", "cinco minutos más"
            (r"^(pospon|posponla|posponlo|pospone|posponer|aplaza|aplazala|aplazalo|retrasa|retrasala|retrasalo)"
             r"( (la|el) (alarma|temporizador|recordatorio|aviso))?( (?P<tiempo>.+))?$", self._posponer),
            (r"^(dame |dejame )?((otros|unos) )?(?P<tiempo>\S+ minutos?|un rato|un ratito) mas$", self._posponer),
            # Apagar, reiniciar, suspender, bloquear (lo que no tiene vuelta atrás, preguntando antes)
            (rf"^(apaga|apagar|apague|apagame) {ORDENADOR}( (?P<cuando>.+))?$", self._apagar),
            (rf"^(reinicia|reiniciar|reinicie|reiniciame)( {ORDENADOR})?$", lambda m, a: c.reiniciar()),
            (rf"^(suspende|suspender|suspenda|hiberna)( {ORDENADOR})?$|"
             rf"^(pon|poner|manda) {ORDENADOR} (en|a) (suspension|reposo|dormir|hibernar)$|^modo (suspension|reposo)$",
             lambda m, a: c.suspender()),
            (rf"^((me voy|ahora vuelvo|ahora vengo|vuelvo enseguida|vuelvo ahora|me ausento)( \w+){{0,5}} )?"
             rf"(bloquea|bloquear|bloquee|bloquealo|bloqueame)( {ORDENADOR}| la pantalla| la sesion)?$",
             lambda m, a: c.bloquear()),
            (r"^(cierra|cerrar|cierre) (la |mi )?sesion$", lambda m, a: c.cerrar_sesion()),
            (r"^((cancela|cancelar|anula|anular|para|deten)( el)? (apagado|reinicio))$|^no apagues( el ordenador)?$",
             lambda m, a: c.cancelar_apagado()),
            (r"^(vacia|vaciar|vacie|limpia|limpiar|borra|borrar)( la)? papelera( de reciclaje)?$",
             lambda m, a: c.vaciar_papelera()),
            # Pantalla (el brillo va con el volumen, más arriba)
            (r"^((activa|pon|ponme|cambia a|usa|quiero|pasa a)( el)? )?(modo|tema) (oscuro|noche|nocturno)$",
             lambda m, a: c.modo_oscuro(True)),
            (r"^((activa|pon|ponme|cambia a|usa|pasa a)( el)? )?(modo|tema) (claro|dia|normal)$|"
             r"^(quita|desactiva)( el)? (modo|tema) (oscuro|noche|nocturno)$", lambda m, a: c.modo_oscuro(False)),
            (r"\b(captura de pantalla|captura la pantalla|pantallazo|screenshot|haz una captura|hazme una captura|"
             r"saca una captura)\b|^captura$|^(haz|hazme|hazle|saca|sacame|toma) una (foto|imagen) (a|de) "
             r"(la |esta |lo que (hay|sale) en la )?pantalla$", lambda m, a: c.captura()),
            # Gestionar aplicaciones (antes que "selecciona X", que si no lo tomaría como un clic):
            # nunca desinstala nada por su cuenta; solo abre los ajustes de Windows
            (r"^(?:(?:quiero|necesito) )?(?:desinstala|desinstale|quita|quitale|elimina|eliminea|borra|borrame) "
             r"(?:el |la |los |las |mi )?(?:programa|programas|aplicacion|aplicaciones|app|apps)\b.*$|"
             r"^(?:(?:quiero|necesito|quiero saber) .*)?(?:desinstalar|quitar|eliminar|borrar) "
             r"(?:un |una |el |la |mi )?(?:programa|aplicacion|app)\b.*$|"
             r"^(?:abre|abreme|muestra|muestrame|enséñame|enseñame|vamos a|selecciona|elige) (?:los |las |mis )?"
             r"(?:programas|aplicaciones|apps) (?:instalados|instaladas)\b.*$|"
             r"^(?:selecciona|elige|escoge) (?:los |las |estos |estas )?archivos que (?:podria|puedo) desinstalar\b.*$|",
             r"^(?:abre|abreme|muestra|muestrame) (?:la )?(?:lista de )?(?:agregar o quitar|anadir o quitar) programas$",
             lambda m, a: self.acciones.aplicaciones_instaladas()),
            # --- Ver y tocar la pantalla (vista.py y pantalla.py) ---
            # Explicar lo que sale y ofrecer arreglarlo (con la IA): "¿qué es este error?", "arregla este fallo"
            (rf"^(que|que es|que significa|que quiere decir|que pasa con|que le pasa a|que hago con|"
             rf"como (arreglo|soluciono|quito|resuelvo)|por que (sale|me sale|aparece|me aparece|ha salido)|"
             rf"explicame|explica|ayudame con|ayudame a (arreglar|entender|quitar)|arregla|arreglame|soluciona|"
             rf"solucioname|resuelve|repara)( (este|esta|ese|esa|el|la|lo de este|lo del|un|una))? {PROBLEMA}"
             rf"( que (me )?(sale|aparece|ha salido|salio))?( en (la )?pantalla| aqui)?$", self._explicar_pantalla),
            # Las mismas, sin decir de qué: solo si la llaman por su nombre (si no, será una charla con otra persona)
            (r"^(arreglalo|arreglamelo|solucionalo|solucionamelo|(arregla|soluciona) (esto|eso)|explicamelo|"
             r"explicame (esto|eso|lo que (hay|sale|pone|pasa) en (la )?pantalla|la pantalla|lo que pasa)|"
             r"que (pasa|ocurre|sucede|ha pasado) (aqui|con esto|en (la )?pantalla|con (el|este|mi) (ordenador|programa))|"
             r"por que no (funciona|va|carga|me deja|arranca|abre)( esto| el ordenador| la pagina| el programa| aqui)?|"
             r"que es esto|que significa esto|que quiere decir esto|que me (pide|dice) (esto|la pantalla|el ordenador))$",
             self._contando(self._explicar_pantalla)),
            # Números encima de todo lo que se puede pulsar: "muestra los números" ... "el 5"
            (r"^((muestra|muestrame|enseña|enseñame|pon|ponme|activa|saca|sacame)( los)? )?numeros$|"
             r"^(numera|numerame) (todo|la pantalla|los botones)$", lambda m, a: v.mostrar_numeros()),
            (r"^(quita|quitame|oculta|esconde|borra|desactiva)( los)? numeros$", lambda m, a: v.ocultar_numeros()),
            # Clic: "haz clic en aceptar", "doble clic en fotos", "clic derecho en el escritorio", "pincha en enviar"
            (rf"^{HAZ}doble {CLIC}( (en|sobre|a|al) (?P<que>.+))?$", lambda m, a: self._clic(m, "doble")),
            (rf"^{HAZ}{CLIC} (derecho|con el (boton )?derecho)( (en|sobre|a|al) (?P<que>.+))?$",
             lambda m, a: self._clic(m, "derecho")),
            (r"^(boton derecho|menu contextual)( (en|sobre) (?P<que>.+))?$", lambda m, a: self._clic(m, "derecho")),
            (rf"^{HAZ}{CLIC}( aqui| ahi| ya)?$", lambda m, a: v.clic_aqui("clic")),
            (rf"^{HAZ}{CLIC} (en|sobre|a|al) (?P<que>.+)$", lambda m, a: self._clic(m, "clic")),
            (r"^(pincha|pinchale|pinchame|clica|clicka|cliquea|clickea|pulsa en|pulsa sobre|presiona en|toca en|dale en)"
             r" (en |sobre )?(?P<que>.+)$", lambda m, a: self._clic(m, "clic")),
            # Cosas de Windows (antes que "abre X" y "selecciona X")
            (r"^(abre|abreme|muestra|muestrame|enseña|enseñame|ve a|mira)( las| mis)? notificaciones$",
             lambda m, a: v.atajo("notificaciones")),
            (r"^(abre|abreme|muestra|muestrame)( el| los)? (ajustes rapidos|centro de (control|actividades)|panel rapido)$",
             lambda m, a: v.atajo("ajustes rapidos")),
            (r"^(abre|abreme|muestra|muestrame|enseñame)( el)? (historial del )?portapapeles$",
             lambda m, a: v.atajo("historial del portapapeles")),
            (r"^((abre|abreme|muestra|muestrame|enseñame)( el)? )?menu (de )?inicio$", lambda m, a: v.atajo("menu inicio")),
            (r"^((muestra|muestrame|enseña|enseñame) )?(todas (las|mis) ventanas|la vista de tareas|vista de tareas)$",
             lambda m, a: v.atajo("vista de tareas")),
            (r"^(abre|abreme|muestra|muestrame|pon|ponme|saca|sacame|quiero)( el panel de| los| un)? (emojis?|emoticonos?)$",
             lambda m, a: v.atajo("emojis")),
            (r"^(ve|vete|ir|pasa|salta|selecciona|pon el cursor en)( a)? la barra de (direcciones|direccion)$",
             lambda m, a: v.atajo("barra de direcciones")),
            # "Entra en la clase de literatura": es algo que se ve, no un programa
            (r"^(?:entra|entrame|metete|ve) (?:en|a) (?:la|el) (?:clase|asignatura|curso|tema|apartado|seccion) "
             r"(?:de |del )?(?P<cosa>.+)$", lambda m, a: self.interpretar("haz clic en " + m.group("cosa"),
                                                                          original="haz clic en " + m.group("cosa"))),
            # Lo que se ve: "abre el enlace de contacto", "pulsa el botón enviar", "selecciona la casilla..."
            (r"^(abre|abreme|entra en|entra a|ve a|pulsa|presiona|toca|dale al|dale a) (el |la )?"
             r"(?P<que>(enlace|link|vinculo|menu|pestaña|opcion|apartado|seccion|boton|icono|casilla) .+)$",
             self._clic_con_tipo),
            (r"^(activa|desactiva|marca|desmarca) (?P<que>(la )?casilla .+)$", lambda m, a: self._clic(m, "clic")),
            (r"^(selecciona|seleccioname|elige|escoge|marca|desmarca) (?P<que>.+)$", lambda m, a: self._clic(m, "clic")),
            # El ratón: "mueve el ratón a la derecha", "pon el ratón encima de ajustes", "arrastra fotos a la papelera"
            (r"^(mueve|mueva|pon|lleva|desplaza|pasa) (el |la )?(raton|cursor|puntero|flecha)"
             r"( (?P<c1>un poquito|un poco|poco|mucho|bastante))?( (a la|hacia la|hacia el|hacia|para|a|al|en el|en la))?"
             r" (?P<dir>izquierda|derecha|arriba|abajo|centro|medio)( (?P<c2>un poquito|un poco|mucho|bastante))?$",
             lambda m, a: v.mover_raton(m.group("dir"), m.group("c1") or m.group("c2"))),
            (r"^(mueve|mueva|pon|lleva|pasa|coloca) (el |la )?(raton|cursor|puntero|flecha) "
             r"(a|al|en|sobre|encima de|encima del|por encima de|por encima del|por|hasta) (?P<que>.+)$",
             lambda m, a: self._clic(m, "encima")),
            (r"^(arrastra|arrastrame|arrastralo|arrastrala) (?P<origen>.+?) (a|al|hasta|hacia|sobre|en|dentro de) (?P<destino>.+)$",
             lambda m, a: v.arrastrar(m.group("origen"), m.group("destino"))),
            (r"^(donde esta|donde estan|donde se encuentra|señala|señalame|enseñame donde esta|muestrame donde esta)"
             rf" (?P<que>(?!.* en {SITIOS}$).+?)( en (la )?pantalla)?$", lambda m, a: self._clic(m, "encima")),
            (r"^((gira|mueve|usa)( la)? )?rueda( del raton)?( (?P<c>un poquito|un poco|mucho|bastante))?( hacia| para)? "
             r"(?P<dir>arriba|abajo)$|^(haz )?scroll( (?P<c2>un poquito|un poco|mucho|bastante))?( hacia| para)? "
             r"(?P<dir2>arriba|abajo)$", lambda m, a: v.rueda(m.group("dir") or m.group("dir2"), m.group("c") or m.group("c2"))),
            # Describir la pantalla con la IA (lo principal, en pocas frases): "¿qué ves en la pantalla?", "¿qué dice la
            # pantalla?", "describe la pantalla", "¿de qué va esta página?", "resúmeme el artículo"
            (rf"^(que|que es lo que) (ves|hay|tengo|sale|aparece|pone|dice)( ahora)? (en|dentro de) {PANTALLA}$|"
             rf"^que (dice|pone|enseña|muestra) {PANTALLA}$|^que (ves|hay|tengo|sale) (ahora )?en pantalla$|"
             rf"^(describe|describeme|describemela|cuentame) (que hay en |lo que (hay|sale|ves) en )?{PANTALLA}$|"
             rf"^(mira|mirame|echa un vistazo a|echale un vistazo a) {PANTALLA}( y (dime|cuentame) (que (hay|ves|pone)|lo que (hay|ves|pone)))?$|"
             rf"^(de que (va|trata)|que es) (esta|la|este|el) ({CONTENIDO})$|"
             rf"^(resume|resumeme|resumemelo|resumela|resumelo|(haz|hazme|dame) un resumen|un resumen)( de| del)? "
             rf"(esto|eso|lo que (pone|hay|sale)( en {PANTALLA})?|{PANTALLA}|((el|la|este|esta) )?({CONTENIDO}))$",
             lambda m, a: self._describir_pantalla(m, a)),
            # Preguntas sobre algo que se ve: "¿cuánto cuesta en esta página?", "¿quién sale en la pantalla?"
            (rf"^(?P<pregunta>(que|quien|quienes|cuanto|cuanta|cuantos|cuantas|cuando|donde|cual|cuales|como|a que|"
             rf"de que|por que|para que) .+?) (en|de) (la|esta|mi) (pantalla|pagina|ventana|web)$",
             lambda m, a: self._describir_pantalla(m, a, generica=False)),
            # Las mismas, sin decir dónde: solo si la llaman por su nombre (si no, será una charla con otra persona)
            (r"^(que ves|que estas viendo|que estoy viendo|que tengo delante|de que va esto|de que trata esto|"
             r"resumemelo|resume esto|hazme un resumen|que cancion (es esta|es|suena|esta sonando)|"
             r"(cuanto|que) (cuesta|vale|precio tiene) (esto|eso|este|esta|esto de aqui)|"
             r"quien me (ha escrito|escribe|ha mandado (esto|un mensaje)|esta escribiendo)|que me (han|ha) (escrito|dicho|mandado))$",
             self._contando(lambda m, a: self._describir_pantalla(m, a, generica=m.group(0).startswith(
                 ("que ves", "que estas", "que estoy", "que tengo"))))),
            # Leer: "lee la pantalla", "qué pone", "lee lo seleccionado", "lee el portapapeles", "sigue leyendo"
            (rf"^{LEER} (lo que esta |lo que he |el texto |lo )?(seleccionado|selecionado|marcado|la seleccion)$|"
             rf"^{LEER} lo que he (seleccionado|marcado)$", lambda m, a: v.leer_seleccion()),
            (rf"^{LEER}( el| lo que hay en el| lo que tengo en el)? portapapeles$|^{LEER} lo que (he|tengo) copiado$|"
             r"^que (he copiado|tengo copiado|hay en el portapapeles|tengo en el portapapeles)$",
             lambda m, a: v.leer_portapapeles()),
            (rf"^{LEER}( esto| eso| aqui)?$", lambda m, a: v.leer_seleccion(si_no_la_pantalla=True)),
            (rf"^{LEER}( toda)? (la |esta )?(pantalla|ventana|pagina|web)( entera| completa)?$|"
             rf"^{LEER} (todo )?lo que (hay|pone|sale|aparece|dice|veo)( en (la |esta )?(pantalla|ventana|pagina))?$|"
             r"^que (pone|dice|sale|aparece)( aqui| ahi)?$",
             lambda m, a: v.leer_pantalla()),
            (r"^(sigue|sigue leyendo|continua leyendo|lee mas|leeme mas|lee el resto|sigue con la lectura|y que mas)$",
             self._seguir_leyendo),
            (r"^(deja de leer|para de leer|no sigas leyendo)$", lambda m, a: Respuesta("Como desee.", accion=v.parar_lectura)),
            (r"^(donde estoy|en que (ventana|programa|pagina) estoy|que (ventana|programa|pagina) es (esta|este)|"
             r"que (ventana|programa) tengo delante|(lee|leeme|dime) el titulo( de la ventana)?)$",
             lambda m, a: v.donde_estoy()),
            (r"^(que|cuales|cuantas|cuantos|dime( las| los| que)?|lee( las| los)?) (ventanas|programas)\b.*\babiert(as|os)$|"
             r"^que (tengo|hay) abierto$", lambda m, a: v.ventanas_abiertas()),
            (r"^que (puedo|se puede) (pulsar|tocar|hacer clic|clicar|pinchar)( aqui| en esta ventana| en (la )?pantalla)?$|"
             r"^que (botones|opciones) (hay|tengo|veo|ves)( aqui| en (la |esta )?(pantalla|ventana))?$|"
             r"^(lee|leeme|dime) (los botones|las opciones)$", lambda m, a: v.que_se_puede_pulsar()),
            (r"^(copia|copiame) (el texto|lo que pone|todo lo que pone|lo que hay|todo el texto) (de|en) (la |esta )?"
             r"(pantalla|ventana|pagina)$", lambda m, a: v.copiar_pantalla()),
            # Ventanas
            (r"^(cierra|cerrar|cierre)( la| esta)? pestaña$", lambda m, a: c.atajo("cerrar pestana")),
            (r"^(cierra|cerrar|cierre)( la| esta)? ventana$|^(cierra|cerrar|cierralo|cierra esto|cierra eso)$",
             lambda m, a: c.cerrar_ventana()),
            (r"^(cierra|cerrar|cierre) (todo|todas las ventanas|todos los programas)$",
             lambda m, a: "Por seguridad, cierro los programas de uno en uno. Dígame cuál quiere cerrar."),
            (r"^(cierra|cerrar|cierre|cierrame|sal de|salir de) (?P<que>.+)$", self._cerrar),
            (r"^(minimiza|minimizar|esconde|oculta)( todas)? (todo|las ventanas)$|"
             r"^(quita|quitame|aparta|apartame)( de en medio| de delante)?( todas)? las ventanas( de en medio| de delante)?$",
             lambda m, a: c.atajo("minimizar todo")),
            (r"^(muestra|muestrame|enseña|enseñame|ve al|vete al|ir al|llevame al)( el)? escritorio$",
             lambda m, a: c.atajo("escritorio")),
            (r"^(minimiza|minimizar|minimizala|minimizalo)( la| esta)?( ventana)?$", lambda m, a: c.ventana(False)),
            (r"^(maximiza|maximizar|maximizala|maximizalo)( la| esta)?( ventana)?$|^(agranda|amplia)( la| esta)? ventana$",
             lambda m, a: c.ventana(True)),
            (r"^(cambia|cambiar|pasa|salta) (de|a la otra|a otra) ventana$|^(siguiente|otra) ventana$",
             lambda m, a: c.atajo("cambiar de ventana")),
            (r"^((pon|mueve|manda|coloca|lleva)( la| esta)? )?ventana (a la )?(?P<lado>izquierda|derecha)$",
             lambda m, a: c.atajo(f"ventana a la {m.group('lado')}")),
            # La ventana de un programa por su nombre: "minimiza Chrome", "cambia a Spotify", "pon Word delante"
            (r"^(minimiza|minimizame|esconde|escondeme|oculta) (la ventana de |la ventana del )?(?P<que>.+)$",
             lambda m, a: self._ventana_de(m, "minimizar")),
            (r"^(maximiza|maximizame) (la ventana de |la ventana del )?(?P<que>.+)$",
             lambda m, a: self._ventana_de(m, "maximizar")),
            (r"^((cambia|cambiate|cambiame|pasa|pasate|salta) a|trae|traeme|traete) (la ventana de |la ventana del )?"
             r"(?P<que>.+)$|^(pon|ponme) (la ventana de |la ventana del )?(?P<que2>.+) (delante|al frente|"
             r"en primer plano|encima)$", lambda m, a: self._ventana_de(m, "delante")),
            # Teclado: atajos de los programas y del navegador
            (r"^(copia|copiar|copialo|copiala)( esto| eso| el texto| lo seleccionado)?$", lambda m, a: c.atajo("copiar")),
            (r"^(pega|pegar|pegalo|pegala)( aqui| esto| eso| el texto)?$", lambda m, a: c.atajo("pegar")),
            (r"^(corta|cortar|cortalo|cortala)( esto| eso| el texto)?$", lambda m, a: c.atajo("cortar")),
            (r"^(deshaz|deshacer|deshazlo|deshaga)( eso| lo ultimo| el ultimo cambio)?$", lambda m, a: c.atajo("deshacer")),
            (r"^(rehaz|rehacer|rehazlo)( eso)?$", lambda m, a: c.atajo("rehacer")),
            (r"^(selecciona|seleccionar|seleccioname) todo( el texto)?$", lambda m, a: c.atajo("seleccionar todo")),
            (r"^(guarda|guardar|guardalo|guardala)( el archivo| el documento| los cambios| esto)?$",
             lambda m, a: c.atajo("guardar")),
            (r"^(imprime|imprimir|imprimelo|imprimela)( el archivo| el documento| esto| la pagina)?$",
             lambda m, a: c.atajo("imprimir")),
            (r"^((abre|abreme|abrir|pon) )?(una )?(nueva pestaña|pestaña nueva)$", lambda m, a: c.atajo("nueva pestana")),
            (r"^(vuelve a abrir|recupera|reabre)( la)? (pestaña|ultima pestaña|pestaña cerrada)$",
             lambda m, a: c.atajo("recuperar pestana")),
            (r"^(siguiente pestaña|pestaña siguiente|cambia de pestaña|pasa de pestaña|otra pestaña)$",
             lambda m, a: c.atajo("siguiente pestana")),
            (r"^(pestaña anterior|anterior pestaña)$", lambda m, a: c.atajo("pestana anterior")),
            (r"^(recarga|recargar|refresca|refrescar|actualiza|actualizar)( la pagina| la web| esto)?$",
             lambda m, a: c.atajo("recargar")),
            (r"^((vuelve|ve|ir|volver) )?(hacia )?atras$|^(vuelve a la )?pagina anterior$", lambda m, a: c.atajo("atras")),
            (r"^((ve|ir) )?(hacia )?adelante$|^pagina siguiente$", lambda m, a: c.atajo("adelante")),
            (r"^((pon|ponlo|ponla|activa|quita|sal de)( en| la| de)? )?pantalla completa$",
             lambda m, a: c.atajo("pantalla completa")),
            (r"^(zoom normal|tamaño normal|quita el zoom|restablece el zoom)$", lambda m, a: c.atajo("zoom normal")),
            (r"^(acerca|acercar|amplia|ampliar|aumenta el zoom|mas zoom|haz zoom|zoom)( la pagina| el texto)?$|"
             r"^((hazlo|ponlo|haz la letra|pon la letra|letra) )?mas grande$", lambda m, a: c.atajo("acercar")),
            (r"^(aleja|alejar|reduce|reducir|disminuye el zoom|menos zoom|quita zoom)( la pagina| el texto)?$|"
             r"^((hazlo|ponlo|haz la letra|pon la letra|letra) )?mas pequeñ(o|a)$", lambda m, a: c.atajo("alejar")),
            (r"^((baja|bajar|desplaza|desplazate|muevete)( la pagina)?( hacia)? abajo|baja la pagina|mas abajo)$",
             lambda m, a: c.atajo("bajar pagina")),
            (r"^((sube|subir|desplaza|desplazate|muevete)( la pagina)?( hacia)? arriba|sube la pagina|mas arriba)$",
             lambda m, a: c.atajo("subir pagina")),
            (r"^((ve|vete|ir|sube|vuelve) )?al (principio|inicio)( de la pagina| del todo)?$", lambda m, a: c.atajo("al principio")),
            (r"^((ve|vete|ir|baja) )?al final( de la pagina| del todo)?$", lambda m, a: c.atajo("al final")),
            # Al dictar
            (r"^(nueva linea|linea nueva|salto de linea|otra linea|baja de linea|baja una linea|cambia de linea)$",
             lambda m, a: c.atajo("nueva linea")),
            (r"^(nuevo parrafo|parrafo nuevo|otro parrafo)$", lambda m, a: c.atajo("nuevo parrafo")),
            (r"^punto y aparte$", lambda m, a: c.punto_y_aparte()),
            (r"^(envialo|enviar|envia|envialo ya|envia el mensaje|enviar el mensaje|manda el mensaje|mandalo|"
             r"dale a enviar)$", lambda m, a: self._confirmar_envio(c.atajo("enviar"))),
            (r"^(borra|borrar|borrame|quita) (la ultima palabra|esa palabra|la palabra|una palabra)$",
             lambda m, a: c.atajo("borrar palabra")),
            (r"^(borra|borrar|borrame|quita) (la ultima letra|esa letra|la letra|una letra)$",
             lambda m, a: c.atajo("borrar letra")),
            (r"^(pulsa|presiona|aprieta|dale a|dale al|toca)( la tecla)? (?P<tecla>.+)$", self._pulsar),
            (r"^(intro|enter)$", lambda m, a: c.pulsar("intro")),
            # Información del equipo
            (r"^(cuanta|cuanto|que|como|nivel|dime|tengo|queda|me queda|porcentaje)\b.*\bbateria\b|^(la )?bateria$",
             lambda m, a: c.bateria()),
            # "¿Cuánto me aguanta el portátil?", "se me está acabando la batería", "¿estoy enchufado?"
            (rf"^cuanto (me |le |nos )?(aguanta|dura|durara|va a durar)( todavia| aun)?( {EQUIPO}| esto)?"
             rf"( sin (enchufar|cargar|cargador))?$|^(cuanta|que) carga( me| le)?( queda| tengo| tiene| hay)?$|"
             r"\bnivel de (carga|bateria)\b|\b(se (me |le )?(esta )?(acabando|agotando|gastando)|me (estoy )?quedando sin)"
             r" (la )?bateria\b|\bbateria\b.*\b(acabando|agotando|muy baja|poca)\b|"
             r"^(esta|estoy|esta el portatil|el portatil esta)( ya)? (enchufado|cargando|conectado)$|^se esta cargando$",
             self._contando(lambda m, a: c.bateria())),
            (r"\b(espacio libre|espacio en el disco|espacio en disco|espacio me queda|espacio queda|espacio tengo|"
             r"espacio hay|cuanto espacio|almacenamiento libre)\b", lambda m, a: c.espacio()),
            (r"^(como|que tal) (va|esta|anda|funciona)( el| mi)? (ordenador|equipo|pc|portatil|procesador|sistema)\b|"
             r"\b(uso|consumo) (de |del )?(la )?(cpu|procesador|memoria|ram)\b|^cuanta (memoria|ram)\b",
             lambda m, a: c.uso()),
            (rf"^({EQUIPO}|esto|todo) (va|esta|funciona|anda) (muy |super |demasiado |un poco |tan )?"
             r"(lento|lenta|fatal|a pedales|regular)$|^por ?que (va|esta) (tan |muy )?lento\b",
             self._contando(lambda m, a: c.uso())),

            # "Necesito mirar mi correo", "quiero ver el correo" (antes que "ver X", que lo pondría en YouTube)
            (r"^(mira|mirar|mirame|revisa|revisar|ver|consulta|consultar|comprueba|comprobar|lee|leer)( el| mi| los| mis)? "
             r"(correo|correos|email|emails|mail|mails|bandeja de entrada)( electronico| electronicos)?$",
             lambda m, a: self.acciones.abrir("correo")),
            # "Traduce hola al inglés"
            (rf"^(traduce|traduceme|traducir|traduzca) (?P<que>.+?) (al|en|a) (?P<idioma>{IDIOMAS})$", self._traducir),
            # Preguntar si Nova puede ver la pantalla no es pedir un vídeo.
            (r"^(?:que ves ahora(?: en la pantalla)?|mira la pantalla)$", self._mirada_actual),
            (r"^(?:mira )?(?:(?:me )?(?:puedes|podrias|sabes|eres capaz de) (?:me )?)?"
             r"ver(?:me)? (?:en )?(?:(?:la|mi|esta) )?pantalla\b.*$|"
             r"^(?:mira |veo |ves |que (?:es lo que )?ves?|que estoy viendo|que estamos viendo|se ve)"
             r".*\bpantalla\b.*$|"
             r"^(?:mira |echale un vistazo a |dime que (?:hay|ves|pone|sale) en )"
             r"(?:lo que (?:hay|sale|pone) en )?(?:la |esta |mi )?pantalla\b.*$|"
             r"^(?:mira )?ves (?:(?:el|mi) )?(?:puntero|cursor)\b",
             lambda m, a: "Sí, puedo mirar su pantalla. Dígame qué necesita."),
            # "Qué ves en la pantalla de mi ordenador", "mira lo que hay en la pantalla": describir, no un vídeo
            (rf"^(que (ves|hay|pone|sale|aparece|dice)|(?:de que (va|trata))|mira lo que (hay|sale|pone)|"
             rf"(?:que estoy|que estamos) viendo) .*{PANTALLA}.*$",
             lambda m, a: self._describir_pantalla(m, a)),
            # Poner vídeos y música: "pon despacito", "ponme lofi en YouTube", "quiero ver un vídeo de gatos".
            (r"^(?:pon(?:me)?|reproduce(?:me)?)(?P<que>la|lo)(?: en (?P<sitio>spotify|youtube))?$", self._poner_musica),
            (r"^(?P<que>esa|ese)(?: en (?P<sitio>spotify|youtube))?$", self._poner_musica),
            (rf"^{PONER} en (?P<sitio>spotify|youtube) (?P<que>.+)$", self._poner_musica),
            (rf"^{PONER}( en (?P<sitio>youtube|spotify))?$", self._preguntar_que_poner),
            # "ver la pantalla..." nunca es un vídeo: la guarda excluye cualquier mención de la pantalla
            (rf"^{PONER} (?!.*\b(?:pantalla|monitor|display)\b)(?P<que>.+?)( en (?P<sitio>spotify|youtube))?$",
             self._poner_musica),
            # Abrir programas, webs y carpetas
            (r"^la (?:web|pagina) es (?:el |la )?(?:google )?classroom$", self._aclaracion_de_classroom),
            (rf"^(?:{ABRIR}|(?:que |te |me )?abras) (?:el |mi )?(?:google )?(?:chrome|cromo)"
             r" (?:con|en) (?:mi |la |el )?(?:cuenta|perfil) (?:de |del )?(?P<perfil>.+)$|"
             rf"^{ABRIR} (?:mi |la |el )?(?:cuenta|perfil) (?:de |del )?(?:google )?(?:chrome|cromo)"
             r" (?:de |del )?(?P<otro_perfil>.+)$", self._abrir_perfil_chrome),
            (PERFIL_EN_PANTALLA, self._perfil_en_pantalla),
            # "Entra a YouTube y ponme una canción de...": lo segundo, en ese sitio
            (rf"^{ABRIR} (?P<sitio>youtube|spotify|google|wikipedia) y (?P<resto>.+)$", self._abrir_y),
            (rf"^{ABRIR} (.+)$", lambda m, a: self.acciones.abrir(m.group(2))),
            (r"\b(que hora|la hora|hora es)\b|^(tienes|tiene) hora$", lambda m, a: hora_hablada(a)),
            # "¿Qué día es mañana?", "¿qué día fue ayer?" (antes que "qué día es", que es hoy)
            (r"^((y )?(que dia|que fecha) (es|sera|cae|tenemos|fue|era) (pasado mañana|mañana|antes de ayer|anteayer|ayer)|"
             r"(y )?(pasado mañana|mañana|antes de ayer|anteayer|ayer) que dia (es|sera|fue|era))$", self._fecha_otro_dia),
            (r"^en que (mes|año) (estamos|vivimos)$", self._mes_y_año),
            (r"\b(que dia|que fecha|la fecha|dia es hoy|a que estamos|a cuantos estamos)\b", lambda m, a: fecha_hablada(a)),
            (r"\bquien te (ha )?(creado|hecho|programado)\b|\btu creador\b", lambda m, a: "Me ha creado usted. Y debo decir que con muy buen gusto."),
            (r"\b(quien eres|como te llamas|que eres|tu nombre|presentate)\b", lambda m, a: f"Soy {self.nombre}, su asistente personal."),
            (r"\b(que (sabes|puedes) hacer|que haces|ayuda|ayudame)\b", self._capacidades),
            (r"\b(como estas|que tal|como te encuentras|estas bien)\b",
             lambda m, a: "Funcionando a la perfección, gracias por preguntar."),
            (r"\b(chiste|chistes|algo gracioso|algo divertido|hazme reir)\b", self._chiste),
            # Charla: solo si la llaman por su nombre (se le podría decir a otra persona)
            (r"^(te quiero|te amo|te adoro)( mucho)?$",
             self._contando(lambda m, a: "Yo también le tengo mucho aprecio. A mi manera, claro.")),
            (r"^(eres (la mejor|genial|muy lista|increible|un sol|una maquina)|buen trabajo|bien hecho|muy bien hecho|"
             r"que lista eres|eres muy util)$", self._contando(lambda m, a: "Muchas gracias. Es un placer ayudarle.")),
            (r"^(cuantos años tienes|que edad tienes)$",
             self._contando(lambda m, a: "Soy muy joven: me terminaron de crear hace muy poco.")),
            (r"^(de donde eres|donde vives)$",
             self._contando(lambda m, a: "Vivo en su ordenador. Es un sitio muy acogedor.")),
            # Charla muy común: se contesta al momento, sin esperar a la IA (5 a 10 s)
            (r"^(eres|que) (muy |tan |super )?(guap[oa]|bonit[oa]|preciosa|maj[oa]|simpatic[oa]|graciosa|encantadora|"
             r"list[oa]|inteligente)( eres)?$",
             self._contando(lambda m, a: random.choice(["Me va a sonrojar. Muchas gracias.",
                                                        "Es usted muy amable. Gracias."]))),
            (r"^(eres (muy )?(tonta|inutil|lenta|mala|pesada)|no sirves para nada|que (tonta|inutil|lenta|pesada) eres|"
             r"lo has hecho fatal|lo has hecho mal)$",
             self._contando(lambda m, a: "Lo siento. Dígame qué ha fallado y lo intentaré hacer mejor.")),
            (r"^(tu que sabes|que sabes tu|y tu que sabes)$",
             self._contando(lambda m, a: "Algo sé, aunque siempre estoy aprendiendo. Pregúnteme lo que quiera.")),
            (r"^(eres (una )?(persona|humana|real|de verdad|un robot|una maquina|una ia|una inteligencia artificial)|"
             r"eres humana o (una )?(maquina|robot))$",
             self._contando(lambda m, a: "Soy una inteligencia artificial, aunque intento tener buenos modales.")),
            (r"^(me voy a (dormir|la cama|acostar)|me acuesto|me voy a echar la siesta)$",
             self._contando(lambda m, a: "Que descanse. Aquí estaré cuando me necesite.")),
            (r"^(ahora vuelvo|vuelvo (enseguida|ahora|en un momento|en un rato)|ahora mismo vuelvo|espera(me)? un momento)$",
             self._contando(lambda m, a: "Aquí le espero.")),
            (r"^(ya (estoy aqui|he vuelto|estoy de vuelta|estoy en casa)|he vuelto|estoy de vuelta|ya llegue|he llegado)$",
             self._contando(lambda m, a: "Me alegra tenerle de vuelta. ¿En qué puedo ayudarle?")),
            (r"^(me aburro|me estoy aburriendo|estoy (muy )?aburrid[oa]|que aburrimiento)$",
             self._contando(lambda m, a: "Puedo contarle un chiste o proponerle una adivinanza, si le apetece.")),
            (r"^(estoy (muy )?(cansad[oa]|agotad[oa]|reventad[oa])|que cansancio|estoy muerto de sueño|tengo (mucho )?sueño)$",
             self._contando(lambda m, a: "Quizá le venga bien un descanso. Aunque sea cinco minutos.")),
            (r"^(lo siento|perdon|perdona|perdoname|disculpa|disculpame)$",
             self._contando(lambda m, a: "No se preocupe, no pasa nada.")),
            (r"^(de nada|no hay de que)$", self._contando(lambda m, a: "Muy amable.")),
            # "Repite", "¿qué has dicho?": lo último que dijo
            (r"^(repite|repitelo|repitemelo|repetir|repite eso|repitelo otra vez|dilo otra vez|vuelve a decirlo)$",
             self._repetir),
            (r"^(que has dicho|que dijiste|que me has dicho|no te he oido|no te he entendido|no te entendi|"
             r"no te he escuchado)$", self._contando(self._repetir, solo_a_veces=True)),
            # Cuentas: "cuánto es 15 por 3", "dos más dos", "el 20 por ciento de 80"
            (r"^((cuanto|cuantos|que) (es|son|da|dan|sale|salen|hacen)|calcula|calculame|haz la cuenta( de)?|resuelve)"
             r" (?P<cuenta>.+)$|^(?P<cuenta2>.+ (mas|menos|por|entre|dividido|multiplicado|al cuadrado|al cubo)( .+)?)$|"
             r"^(?P<cuenta3>(la )?raiz cuadrada de .+)$", self._calcular),
            # Preguntas que se buscan en internet: "¿qué significa chihuahua?", "¿quién es Ibai en Google?",
            # "¿qué tiempo hace mañana?". Con "eso" o "esto" no: será una charla con otra persona.
            # "¿Qué significa X?" la contesta antes la IA, si está lista (ver _buscar_saber).
            (rf"^(?P<que>(que significa|que quiere decir|como se dice|como se escribe) "
             rf"(?!(eso|esto|aquello|lo que)\b).+?)( en (?P<sitio>{SITIOS}))?$", self._buscar_saber),
            (rf"^(?P<que>(que|quien|quienes|como|cuando|donde|cuanto|cuanta|cuantos|cuantas|cual|cuales|por que) .+)"
             rf" en (?P<sitio>{SITIOS})$", self._buscar),
            (r"^(?P<que>(que tiempo|que temperatura|cuantos grados|va a llover|llovera)\b.*)$", self._buscar),
            (r"\bgracias\b", lambda m, a: random.choice(["Es un placer.", "Para eso estoy.", "No hay de qué."])),
            (r"^(hola|buenas|buenos dias|buenas tardes|buenas noches|hey|ey)\b", lambda m, a: f"{saludo_segun_hora(a)}. ¿En qué puedo ayudarle?"),
            # Solo el nombre de un programa o una web: "Nova, Spotify", "Nova, la calculadora"
            (r"^(?P<que>[a-zñ0-9 ]{3,40})$", self._solo_nombre),
        ]
        # Intenciones que solo valen a veces: devuelven None si al final no era eso (ver entiende())
        self._solo_a_veces = (self._numero_en_pantalla, self._seguir_leyendo, self._contar_tiempo, self._calcular,
                              self._repetir, self._solo_nombre, self._olvidar_ultimo)
        self.ultimo_dicho = ""      # lo último que dijo Nova (main.py lo apunta), para "repite"

    # --- Activación -------------------------------------------------------

    def detectar_activacion(self, texto):
        """Mira si en la frase le han llamado. Devuelve Activacion o None."""
        palabras = normalizar(texto).split()
        nombre = self.palabra if self.palabra in palabras else next(
            (p for p in palabras if p in PARECIDAS_AL_NOMBRE), None)
        if nombre:
            seguro = nombre == self.palabra
            i = palabras.index(nombre)
            despues = " ".join(palabras[i + 1:])
            antes = " ".join(palabras[:i])
            # "hola nova", "apágate nova": lo de antes también cuenta (salvo un "oye" o un "eh").
            antes = re.sub(r"( (de|a|en|y|la|el|por))+$", "", antes)   # "cierra la pestaña de, Nova"
            if not despues and antes and MULETILLAS.sub("", antes + " ").strip():
                return Activacion(antes, seguro, al_final=True)
            return Activacion(despues, seguro)

        # El reconocedor a veces oye "no va" o "nueva" cuando se dice "Nova, ...".
        # Solo cuenta al empezar la frase y si después pide algo.
        inicio = 1 if palabras and palabras[0] in SALUDOS_PREVIOS else 0
        resto = " ".join(palabras[inicio:])
        for variante in self.variantes:
            if resto.startswith(variante + " "):
                return Activacion(resto[len(variante) + 1:], False)
        return None

    def quizas_llamada(self, texto):
        """True si en la frase podría estar su nombre (para repasarla con más cuidado)."""
        palabras = normalizar(texto).split()
        if self.palabra in palabras or PARECIDAS_AL_NOMBRE.intersection(palabras):
            return True
        principio = " ".join(palabras[:4])
        return any(re.search(rf"\b{v}\b", principio) for v in self.variantes)

    # --- Respuestas -------------------------------------------------------

    def entiende(self, comando):
        comando = CORTESIA_AL_FINAL.sub("", CORTESIA.sub("", normalizar(comando)))
        if self._de_modulos(comando, datetime.now(), original=comando) is not None:
            return True
        for patron, funcion in self._intenciones:
            if re.search(patron, comando):
                # El volumen y el brillo solo "parecen" por el patrón: hay que entender la frase entera
                if funcion == self._ajustar and niveles.entender(comando) is None:
                    continue
                # Las que solo valen a veces (un número a secas con números en la pantalla, "sigue" con algo a
                # medio leer, una cuenta que se pueda hacer, el nombre de un programa...): hay que preguntarles
                if ((funcion in self._solo_a_veces or getattr(funcion, "solo_a_veces", False))
                        and funcion(re.search(patron, comando), None) is None):
                    continue
                return True
        if (self._aprendida(comando) or self._ya_sabida(comando) or self.memoria.buscar(comando)
                or self._dos_ordenes(comando, datetime.now())):
            return True
        otra = self._otra_forma(comando)
        return otra is not None and self.entiende(otra)

    @staticmethod
    def _otra_forma(comando):
        """Otra forma de decir una frase que no se entiende tal cual, o None si no hay otra:
        sin muletillas al empezar ("ahora busca...") y con el verbo bien oído ("baza el brillo" -> "baja el brillo")."""
        nuevo = MULETILLAS.sub("", comando + " ").strip()
        palabras = nuevo.split()
        if len(palabras) == 1 and len(nuevo) >= 6:         # "apángate" -> "apágate"
            parecida = next((o for o in ORDENES_DE_UNA_PALABRA if una_letra_de_diferencia(nuevo, o)), None)
            if parecida:
                return parecida
        if palabras and palabras[0] not in VERBOS_PARECIDOS:
            parecido = next((v for v in VERBOS_PARECIDOS if una_letra_de_diferencia(palabras[0], v)), None)
            if parecido and len(palabras[0]) >= 4:
                nuevo = " ".join([parecido] + palabras[1:])
        return nuevo if nuevo and nuevo != comando else None

    def interpretar(self, comando, ahora=None, original=None):
        """Decide la respuesta sin hacer nada ni cambiar nada.

        original: la frase tal como se oyó, con tildes y signos (para dictar y para los recordatorios).
        """
        ahora = ahora or datetime.now()
        entero = normalizar(comando)       # con "quiero", "necesito"...: los atajos los necesitan
        comando = CORTESIA_AL_FINAL.sub("", CORTESIA.sub("", entero))
        self._original = original or comando
        modo = re.fullmatch(r"(?:(?:activa|pon|cambia a)(?: el)? )?modo (rapido|automatico|profundo)", comando)
        if modo:
            elegido = {"rapido": "Rápido", "automatico": "Automático", "profundo": "Profundo"}[modo[1]]
            nube.modo_nemotron(elegido)
            return Respuesta(f"De acuerdo. Modo {elegido.lower()} para Nemotron.")
        if comando in ("que modo usa nemotron", "en que modo estas", "que modo de nemotron esta activo"):
            return Respuesta(f"Nemotron está en modo {nube.modo_nemotron().lower()}.")
        # «Sí, mira la pantalla y dale al perfil…» trae un encargo propio.
        if comando.startswith("si mira ") and (perfil := PERFIL_EN_PANTALLA.fullmatch(comando)):
            return self._perfil_en_pantalla(perfil, ahora) or Respuesta("Ponga Chrome delante e inténtelo de nuevo.")
        if self._esperando is not None and comando:
            if CANCELAR.match(comando):
                return Respuesta("Como desee.")
            contestada = self._esperando(comando)
            if contestada is not None:
                return contestada
            return self._como_orden_nueva(entero, ahora)
        if self._pendiente is not None:
            if es_si(comando):
                return dataclasses.replace(self._pendiente, fiable=True)
            if NO.match(comando):
                return self._rechazo or Respuesta("Como desee.")
        # Los módulos van antes que las reglas generales: sus frases son muy concretas ("crea una rutina que abra chrome y ponga
        # música" no son dos órdenes; "¿qué tiempo hace?" ya no se busca en Google)
        propia = self._de_modulos(comando, ahora)
        if propia is not None:
            return propia
        magpie = re.fullmatch(r"(?:lee|lea) con magpie (.+)", comando)
        if magpie and self.agente is not False:
            if not nube.magpie_habilitado():
                return Respuesta("Magpie está desactivado. Puede activarlo en la configuración de voz.")
            texto = self._texto_original(magpie[1], hasta_el_final=True).strip()
            return Respuesta("¿Me autoriza a enviar a NVIDIA solo el texto que acaba de dictar para leerlo con Magpie?",
                             si_acepta=Respuesta(texto, leer_con_magpie=True, privada=True),
                             fiable=False, dictado=True, privada=True)
        habitual = orden_habitual(entero) or orden_habitual(comando)
        if habitual:
            return self.interpretar(habitual, ahora, original=habitual)
        if SIN_DECIR_QUE.match(comando):
            # "Ponme otra de él": tal cual, pondría «otra de el». Con lo hablado antes lo resuelve la IA; sin ella,
            # se pregunta.
            return Respuesta("Perdone, ¿a qué se refiere?", fiable=False, entendida=False)
        juntas = self._dos_ordenes(comando, ahora)    # antes que nada: "pon ..." se lo quedaría todo
        if juntas is not None:
            return juntas
        # Lo escrito en la libreta va antes que las órdenes que se parecen: "¿dónde está la torre Eiffel?" no es
        # buscar en la pantalla, ni "¿qué es el sonido?" mirar el volumen. Solo si la pregunta es esa tal cual.
        if self.interprete and self.interprete.respuestas.libreta.respuesta(comando):
            escrita = self._ya_sabida(comando)
            if escrita:
                return escrita
        for patron, funcion in self._intenciones:
            coincidencia = re.search(patron, comando)
            if coincidencia:
                resultado = funcion(coincidencia, ahora)
                if resultado is None:
                    continue          # al final no era esto ("baja la página" no es el volumen)
                if not isinstance(resultado, Respuesta):
                    return Respuesta(resultado)
                if resultado.saber:
                    # "¿Qué significa especial?" que ya se preguntó: la respuesta guardada, sin la IA
                    guardada = self._ya_sabida(comando)
                    if guardada:
                        return guardada
                    if self._se_busca(comando):
                        return dataclasses.replace(resultado, saber=False)
                return resultado
        otra = self._otra_forma(comando)
        if otra is not None:
            respuesta = self.interpretar(otra, ahora, original)
            if respuesta.entendida:
                return respuesta
        aprendida = self._aprendida(comando) or self._atajo(entero) or self._atajo(comando)
        if aprendida:
            # Una frase que no entendía y que le enseñaron: "la pantalla me deja ciego" -> "baja el brillo"
            respuesta = self.interpretar(aprendida, ahora, aprendida)
            if respuesta.entendida:
                return dataclasses.replace(self._al_hacer(respuesta, lambda: self._apuntar_ultima(comando)),
                                           indirecta=True)
        guardada = self._ya_sabida(comando)
        if guardada:
            return guardada
        recuerdo = self.memoria.buscar(comando)
        if recuerdo:
            # "¿Cómo se llama mi hermano?" y le habían dicho "recuerda que mi hermano se llama Adam"
            return Respuesta(f"Según me dijo, {a_usted(recuerdo)}.", fiable=False)
        return Respuesta("Disculpe, todavía no sé hacer eso.", fiable=False, entendida=False)

    def _aprendida(self, comando):
        orden = self.interprete.aprendidas.orden(comando) if self.interprete else None
        if orden and re.search(r"\ben google\b", orden) and not re.search(r"\bgoogle\b", comando):
            return None
        return orden

    @staticmethod
    def _atajo(comando):
        """Formas indirectas muy comunes de pedir algo ("no oigo nada" -> "sube el volumen"), con reglas de
        atajos.py: se entienden al momento, sin preguntar a la IA. Si atajos.py falta o falla, None."""
        try:
            import atajos
            return atajos.traducir(comando)
        except Exception:
            return None

    def _ya_sabida(self, comando):
        """La Respuesta a una pregunta que la IA ya contestó otra vez (al momento, sin «Un momento»), o None."""
        if not self.conversacion or not self.interprete:
            return None
        texto = self.interprete.respuestas.respuesta(comando)
        if not texto:
            return None

        def decirla():
            self._apuntar_ultima(comando)
            self._ultima_charla = comando
            if self.puede_pensar():          # para que la IA sepa de qué se habla si siguen charlando
                self.interprete.anotar(f"La persona preguntó «{comando}» y Nova contestó «{texto}»")
        return Respuesta(texto, accion=decirla, charla=True, fiable=False)

    def _se_busca(self, comando):
        """True si ya se vio que esta pregunta de saber no la sabe la IA: a Google sin preguntarle."""
        return bool(self.interprete) and self.interprete.respuestas.respuesta(comando) == ""

    def _apuntar_ultima(self, frase):
        self._ultima_aprendida = frase

    def _olvidar_respuesta(self, m, ahora):
        """"Esa respuesta está mal": la quita, para que la próxima vez la piense de nuevo."""
        frase = self._ultima_aprendida
        if not frase:
            return "No acabo de contestarle nada que tenga guardado."

        def accion():
            self.interprete.respuestas.olvidar(frase)
            self.interprete.aprendidas.olvidar(frase)
            self._ultima_aprendida = ""
        return Respuesta("De acuerdo, la olvido. La próxima vez lo pienso de nuevo.", accion=accion)

    def responder(self, comando, ahora=None, original=None):
        """Decide la respuesta y recuerda si queda algo pendiente de un "sí" o de una contestación."""
        ahora = ahora or datetime.now()
        respuesta = self.interpretar(comando, ahora, original)
        # Lo que se acaba de hablar, para que la IA entienda luego «eso» u «otra». Lo que se dicta no se apunta,
        # ni lo que aún va a decidir la IA (se apunta en resolver_eleccion_ia).
        if (self.interprete and respuesta.entendida
                and not (respuesta.dictado or respuesta.saber or respuesta.privada)):
            self.interprete.apuntar(original or comando, respuesta.texto)
        if respuesta.texto == "Abriendo Google Classroom." and respuesta.accion:
            respuesta = self._al_hacer(respuesta, lambda: setattr(self, "_classroom_desde", ahora))
        self._pendiente = respuesta.si_acepta
        self._rechazo = respuesta.si_rechaza
        self._esperando = respuesta.al_contestar
        if respuesta.pedido_musical:
            self._ultimo_pedido_musical = (respuesta.pedido_musical, ahora)
        if respuesta.sitio_musical == "spotify":
            self._spotify_desde = ahora
        elif respuesta.sitio_musical == "youtube":
            self._spotify_desde = None
        if respuesta.ajuste:
            self._ultimo_ajuste = (*respuesta.ajuste, ahora)
        elif respuesta.entendida:
            self._ultimo_ajuste = None   # ha pedido otra cosa: "más" ya no se refiere al volumen
        return respuesta

    def olvidar_pendiente(self):
        self._pendiente = None
        self._rechazo = None
        self._esperando = None

    def espera_algo(self):
        """True si ha preguntado algo y espera un "sí" o una contestación."""
        return self._pendiente is not None or self._esperando is not None

    def queda_pendiente(self, respuesta):
        """Una acción ha terminado preguntando algo ("¿Lo pulso?"): su "sí" o su contestación quedan pendientes."""
        self._pendiente = respuesta.si_acepta
        self._rechazo = respuesta.si_rechaza
        self._esperando = respuesta.al_contestar

    def ofrecer_tarea(self, comando):
        """Algo que no sabe hacer directamente (dicho llamándola por su nombre): ofrece intentarlo ella sola
        mirando la pantalla, con la IA gratis. Devuelve la Respuesta (y deja pendiente el "sí"), o None."""
        if not comando or not self.agente or not self.agente.hay_ia():
            return None
        tarea = self._texto_original(comando, hasta_el_final=True).strip(" .,;:")
        self._sin_entender = tarea
        respuesta = self._aclarar("No sé si le he entendido bien. ¿Me lo explica de otra forma? O, si quiere, diga "
                                  "«sí» y lo intento yo mirando la pantalla.", si_dice_que_si=self.agente.encargar(tarea))
        respuesta = dataclasses.replace(respuesta, si_acepta=respuesta.si_acepta, entendida=False)
        self.queda_pendiente(respuesta)
        return respuesta

    def preguntar_que_quiere(self, comando):
        """Lo último, cuando no ha entendido nada (ni con la IA): pregunta en vez de contestar cualquier cosa."""
        dicho = self._texto_original(comando, hasta_el_final=True).strip(" .,;:¿?¡!")
        if not dicho or len(dicho) > 60:
            texto = "Perdone, no estoy segura de lo que quiere. ¿Me lo dice de otra forma?"
        else:
            texto = f"Perdone, no estoy segura de lo que quiere decir con «{dicho}». ¿Me lo dice de otra forma?"
        respuesta = self._aclarar(texto)
        self._esperando = respuesta.al_contestar
        return dataclasses.replace(respuesta, entendida=False)

    def _como_orden_nueva(self, comando, ahora=None):
        """La contestación entendida como una orden nueva. Lo pendiente se aparta solo mientras se mira y luego se
        deja como estaba: interpretar() también se usa para frases a medias, y responder() ya lo cambia al final."""
        guardado = self._esperando, self._pendiente, self._rechazo
        self._esperando = self._pendiente = self._rechazo = None
        try:
            return self.interpretar(comando, ahora, original=self._original)
        finally:
            self._esperando, self._pendiente, self._rechazo = guardado

    @staticmethod
    def parece_para_nova(comando):
        """True si la frase, aunque no diga «Nova», parece una orden para ella ("escríbelo", "dale a redactar",
        "que escribas un correo"): en mitad de una conversación con ella, mejor preguntar que callarse."""
        comando = MULETILLAS.sub("", comando + " ").strip()
        return bool(PARA_NOVA.match(comando) or orden_habitual(comando)
                    or orden_habitual(CORTESIA_AL_FINAL.sub("", CORTESIA.sub("", comando))))

    def _aclarar(self, pregunta, si_dice_que_si=None):
        """Una pregunta para saber qué quiere exactamente, en vez de hacer cualquier cosa. Lo que conteste se
        entiende como una orden nueva; si hay algo para el «sí» (si_dice_que_si), «sí» lo hace."""
        def al_contestar(comando):
            if si_dice_que_si is not None and es_si(comando) and len(comando.split()) <= 3:
                return dataclasses.replace(si_dice_que_si, fiable=True)
            return self._como_orden_nueva(comando)
        return Respuesta(pregunta, al_contestar=al_contestar, si_acepta=si_dice_que_si, fiable=False)

    def puede_pensar(self):
        """True si la IA gratis está lista para entender una frase difícil (contesta en unos 4 s)."""
        return bool(self.interprete) and self.interprete.lista()

    def entender_con_ia(self, comando, solo_charla=False):
        """Una frase que no ha entendido, dicha llamándola por su nombre ("la pantalla me deja ciego"): la IA gratis
        elige cuál de sus órdenes sencillas la resuelve. Devuelve una Respuesta que pregunta antes de hacerlo
        ("¿Quiere que baje el brillo?"; el "sí" va en si_acepta y main.py lo deja pendiente), o None si la IA no
        ve nada que hacer. Si le dicen que sí, aprende la frase para la próxima vez. Tarda unos 4 s.
        Si no se pide ninguna orden ("hoy he ido al gimnasio", "¿qué me recomiendas para cenar?"), la Respuesta es
        lo que contesta la IA al charlar (con charla=True), salvo que la charla esté apagada.

        solo_charla=True: para las preguntas de saber ("¿qué significa especial?", que sí se entienden: se buscarían
        en Google). Solo vale lo que conteste la IA charlando; si elige otra cosa, None (y se busca como siempre).

        Hay que llamarla justo después de responder() con esa frase (usa la frase tal como se oyó)."""
        if not comando or not self.puede_pensar():
            return None
        frase = self.frase_para_ia(comando)
        elegida = self.interprete.entender(frase)
        return self.resolver_eleccion_ia(comando, frase, elegida, solo_charla)

    def frase_para_ia(self, comando):
        return self._texto_original(comando, hasta_el_final=True).strip(" .,;:")

    def resolver_eleccion_ia(self, comando, frase, elegida, solo_charla):
        respuesta = self._segun_la_ia(comando, frase, elegida, solo_charla)
        if respuesta is not None and self.interprete:
            self.interprete.apuntar(frase, respuesta.texto)
        return respuesta

    def _segun_la_ia(self, comando, frase, elegida, solo_charla):
        clave = CORTESIA_AL_FINAL.sub("", CORTESIA.sub("", normalizar(comando)))
        if elegida and elegida[0] == "aclarar":
            # No está claro lo que pide: en vez de hacer cualquier cosa, pregunta qué quiere exactamente. Lo que
            # conteste sigue la conversación con la IA (que recuerda la pregunta), aunque no diga «Nova».
            pregunta = para_hablar(elegida[1], maximo=200)
            if solo_charla or not pregunta:
                return None
            if not pregunta.endswith("?"):
                pregunta = "Perdone, no le he entendido bien. ¿Qué quiere exactamente?"
            self._ultima_charla = frase
            return Respuesta(pregunta, charla=True, fiable=False)
        if elegida and elegida[0] == "mirar_pantalla":
            if not self.agente or not self.agente.hay_ia():
                return self.vista.leer_pantalla()
            return self.agente.describir(frase, leer=self.vista.leer_pantalla())
        if elegida and elegida[0] == "charlar":
            respuesta = self._charlar(frase, elegida[1])
            if respuesta is None:
                return None
            # Si es una pregunta de saber, se guarda para contestarla al momento la próxima vez
            return self._al_hacer(respuesta, lambda: self._guardar_respuesta(clave, respuesta.texto))
        if solo_charla:
            if elegida:     # la IA prefiere buscarlo: la próxima vez, a Google sin pensarlo
                self.interprete.respuestas.guardar(clave, "")
            return None
        orden = orden_de(*elegida) if elegida else None
        if orden is None:
            return None
        orden, pregunta = orden
        if elegida[0] == "buscar" and not re.search(r"\bgoogle\b", clave):
            return self._pedir_google(re.sub(r"\s+en google$", "", elegida[1], flags=re.I))
        if elegida[0] == "buscar" and PREGUNTA.match(clave):
            pregunta = None         # "¿cuál es la capital de Australia?": buscarla es lo que se pide, sin preguntar
        respuesta = self.interpretar(orden, original=orden)
        # Si tampoco así sabe hacerlo, o tendría que preguntar otra cosa ("No encuentro «una carta»... ¿Lo busco?"),
        # la IA no ha acertado
        if (not respuesta.entendida or respuesta.si_acepta is not None or respuesta.al_contestar is not None
                or (elegida[0] == "abrir" and respuesta.accion is None)):
            return None
        self._sin_entender = frase
        if pregunta is None:
            # Solo mira algo (la batería, la hora, una búsqueda): lo hace sin preguntar y se lo aprende
            return self._aprender_al_hacer(respuesta, frase, orden)
        return Respuesta(pregunta, si_acepta=self._aprender_al_hacer(respuesta, frase, orden), fiable=False)

    def _charlar(self, frase, contestacion):
        """Lo que contesta la IA al charlar, listo para decirlo (o None si la charla está apagada o no dijo nada)."""
        contestacion = para_hablar(contestacion, maximo=400)
        if not self.conversacion or not contestacion:
            return None
        self._ultima_charla = frase
        return Respuesta(contestacion, charla=True)

    def _buscar_lo_charlado(self, m, ahora):
        """Busca el último tema si se ha indicado Google."""
        explicito = re.search(r"\bgoogle\b", m.string)
        if not self._ultima_charla:
            if explicito:
                return Respuesta("¿Qué quiere que busque en Google?", fiable=False,
                                 al_contestar=lambda que: self._buscar_en_sitio(que, "google"))
            return self._preguntar_busqueda(m, ahora)
        if not explicito:
            return self._pedir_google(self._ultima_charla)
        return self.acciones.buscar(self._ultima_charla.strip(" ¿?¡!."), "google")

    def _pedir_google(self, consulta):
        consulta = consulta.strip(" ¿?¡!.")

        def contestar(dicho):
            if re.fullmatch(r"(?:en )?google", dicho):
                return self._buscar_en_sitio(consulta, "google")
            return None
        return Respuesta("Para buscarlo en la web, diga «Google».", fiable=False, al_contestar=contestar)

    def _aprender_al_hacer(self, respuesta, frase, orden):
        """La misma respuesta, pero que al hacerse aprende la frase."""
        frase = normalizar(frase)

        def aprender():
            if self.interprete.aprendidas.aprender(frase, orden):
                self._apuntar_ultima(frase)
        return self._al_hacer(respuesta, aprender)

    def _guardar_respuesta(self, frase, texto):
        self.interprete.respuestas.guardar(frase, texto)
        if self.interprete.respuestas.respuesta(frase):
            self._apuntar_ultima(frase)

    @staticmethod
    def _al_hacer(respuesta, despues):
        """La misma respuesta, pero que al completarse llama a despues()."""
        def envolver(hacer):
            def accion():
                resultado = hacer() if hacer else None
                if resultado is not False and not isinstance(resultado, Respuesta):
                    despues()
                return resultado
            return accion

        preparar = respuesta.preparar_accion
        return dataclasses.replace(respuesta, accion=envolver(respuesta.accion),
                                   preparar_accion=(lambda: envolver(preparar())) if preparar else None)

    # --- Módulos: correo, textos con la IA, notas, juegos, el tiempo y rutinas --------------------------

    def _crear_modulos(self, con_archivos):
        def guardado(ruta):
            return ruta if con_archivos else None

        hay_ia = lambda: nube.encendida() or programa_ollama() is not None
        self.correo = Correo(Agenda(guardado(correo.ARCHIVO)), oido=lambda: self._original,
                             redactar=lambda pedido, nombre: redactar_correo(pedido, nombre) if hay_ia() else None)
        self.textos = Textos(buscar=lambda texto: self.acciones.buscar(texto, "google").accion(),
                             describir=self._describir_para_textos, hay_ia=hay_ia)
        if self.oficina is None:
            carpeta = sistema.carpeta_del_usuario("Personal", "Documents") / "Nova" if con_archivos else None
            base = Path(os.environ["LOCALAPPDATA"]) / "Nova" / "oficina.sqlite3" if con_archivos else None
            self.oficina = Oficina(carpeta, base, self.correo, oido=lambda: self._original,
                                   buscar_rutina=lambda n: self.rutinas.buscar(n) if hasattr(self, "rutinas") else None)
        self.oficina.avisos = self.avisos
        modulos = [self.oficina, self.correo, self.textos]
        # Los de Codex (notas, juegos, el tiempo, rutinas): si alguno falta o falla al cargar, Nova sigue sin él
        en_disco = {} if con_archivos else {"archivo": None}     # sin archivo: cada uno usa el suyo, junto al módulo
        for nombre, crear in (("delegacion", lambda m: m.Delegacion()),
                              ("vision", lambda m: m.Vision()),
                              ("ocr_nvidia", lambda m: m.OCR(self.vista)),
                              ("memoria_nvidia", lambda m: m.BusquedaRecuerdos(self.memoria)),
                              ("gestor_archivos", lambda m: m.GestorArchivos(self.oficina)),
                              ("notas", lambda m: m.Notas(**en_disco)),
                              ("juegos", lambda m: m.Juegos()),
                              ("descargas", lambda m: m.Descargas()),
                              ("formularios", lambda m: m.Campos(lambda: self._original)),
                              ("tesoro", lambda m: m.Tesoro(self.oficina.carpeta if con_archivos else None)),
                              ("recuerdos_video", lambda m: m.RecuerdosVideo(
                                  lambda: getattr(self, "oido_para_video", lambda: None)(),
                                  self.oficina.carpeta if con_archivos else None)),
                              ("rendimiento", lambda m: m.Rendimiento(
                                  Path(os.environ["LOCALAPPDATA"]) / "Nova" / "rendimiento.json"
                                  if con_archivos else None)),
                              ("tiempo", lambda m: m.Tiempo(**en_disco)),
                              ("rutinas", lambda m: m.Rutinas(ejecutar=self._hacer_orden, **en_disco)),
                              # Buscar archivos del ordenador ("busca en mis archivos un PDF que se llama...")
                              ("archivos", lambda m: m.Archivos(ultimo_dicho=lambda: getattr(self, "ultimo_dicho", ""),
                                                                orden_nueva=self._como_orden_nueva))):
            if nombre in ("vision", "delegacion", "ocr_nvidia", "memoria_nvidia") and self.agente is False:
                continue    # Las rutinas y el agente usan un cerebro auxiliar sin estos envíos.
            try:
                modulo = crear(__import__(nombre))
            except Exception:
                continue
            setattr(self, nombre, modulo)
            modulos.append(modulo)
        return modulos

    def _de_modulos(self, comando, ahora, original=None):
        """La Respuesta del módulo que entiende la frase, o None."""
        for modulo in getattr(self, "modulos", ()):
            try:
                respuesta = modulo.responder(comando, original or self._original or comando, ahora)
            except Exception:
                continue          # un fallo de un módulo no puede dejar a Nova sin entender lo demás
            if respuesta is not None:
                respuesta = respuesta if isinstance(respuesta, Respuesta) else Respuesta(str(respuesta))
                return self._sin_atrapar(respuesta) if modulo is getattr(self, "juegos", None) else respuesta
        return None

    def _sin_atrapar(self, respuesta):
        """En mitad de un juego, una orden clara para Nova ("pon una alarma a las siete", "busca recetas en google",
        "qué hora es") deja el juego y se hace, en vez de tomarla como respuesta del juego."""
        if respuesta.al_contestar is None:
            return respuesta
        seguir = respuesta.al_contestar

        def al_contestar(comando):
            limpio = MULETILLAS.sub("", comando + " ").strip()
            if PARA_NOVA.match(limpio) or ORDEN_EN_UN_JUEGO.match(limpio):
                otra = self._como_orden_nueva(comando)
                if otra.entendida:
                    return otra
            return self._sin_atrapar(seguir(comando))
        return dataclasses.replace(respuesta, al_contestar=al_contestar)

    def _describir_para_textos(self, operacion):
        """«Resume esto» sin nada seleccionado: cuenta la pantalla con la IA (como «resúmeme la página»)."""
        preguntas = {"resumir": "Resúmeme lo que hay en la pantalla",
                     "explicar": "Explícame lo que hay en la pantalla",
                     "puntos": "¿Cuáles son las ideas clave de lo que hay en la pantalla?",
                     "traducir_decir": "Tradúceme al español lo que pone en la pantalla"}
        if not self.agente:
            raise NoSePuede("Primero seleccione el texto, y luego dígamelo otra vez.")
        return self.agente._describir_pantalla(preguntas.get(operacion, "¿Qué hay en la pantalla?"))

    def _hacer_orden(self, orden):
        """Hace una orden de Nova («abre chrome», «pon el volumen al 30») con un cerebro aparte, para las rutinas.
        Devuelve lo que diría Nova. Si la orden no se entiende o necesita preguntar algo, NoSePuede."""
        respuesta = self._otro_cerebro().responder(orden, original=orden)
        if not respuesta.entendida:
            raise NoSePuede(f"no sé hacer «{orden}»")
        if respuesta.salir or respuesta.dormir or respuesta.si_acepta or respuesta.al_contestar:
            raise NoSePuede(f"«{orden}» necesita preguntarle algo")
        accion = respuesta.preparar_accion() if respuesta.preparar_accion else respuesta.accion
        resultado = accion() if accion else None
        if isinstance(resultado, Respuesta):
            resultado = resultado.texto
        return resultado if isinstance(resultado, str) else respuesta.texto

    def _otro_cerebro(self):
        """Otro cerebro con las mismas manos (para que el agente use las órdenes de Nova sin liar
        lo que este tenga pendiente)."""
        return Cerebro(self.nombre, self.palabra, self.variantes, self.acciones, self.avisos, self.control,
                       self.vista, agente=False, interprete=False, con_archivos=self._con_archivos,
                       oficina=self.oficina)

    def _encargar(self, m, ahora):
        return self._encargar_esto(self._texto_original(m.group("tarea"), hasta_el_final=True))

    def _encargar_esto(self, tarea):
        """La tarea (tal como se dijo, con tildes y signos), hecha por ella sola con la IA gratis."""
        if not self.agente or not self.agente.hay_ia():
            return Respuesta("Para hacer tareas yo sola necesito la inteligencia artificial gratis, Ollama, "
                             "y no está instalada.")
        return self.agente.encargar(tarea)

    def _preguntar_tarea(self, m, ahora):
        return Respuesta("¿De qué quiere que me encargue?", al_contestar=lambda comando: self._encargar_esto(
            self._texto_original(comando, hasta_el_final=True)))

    def _hazlo_tu(self, m, ahora):
        """"Hazlo tú": lo último que no supo hacer directamente."""
        if self._sin_entender:
            return self._encargar_esto(self._sin_entender)
        return self._preguntar_tarea(m, ahora)

    def _explicar_pantalla(self, m, ahora):
        """"¿Qué es este error?": lo explica mirando la pantalla con la IA y, si se puede arreglar, pregunta si lo
        arregla. Sin la IA, ofrece leer lo que pone."""
        if not self.agente or not self.agente.hay_ia():
            return Respuesta("Para entender la pantalla necesito la inteligencia artificial gratis, Ollama, y no está "
                             "instalada. Si quiere, le leo lo que pone.", si_acepta=self.vista.leer_pantalla())
        return self.agente.explicar(self._texto_original(m.group(0), hasta_el_final=True).strip(" .,;:"))

    def _describir_pantalla(self, m, ahora, generica=True):
        """"¿Qué ves en la pantalla?", "resúmeme la página", "¿cuánto cuesta esto?": la IA mira el contenido de la
        pantalla (sin botones ni menús) y lo cuenta en pocas frases. generica: "¿qué ves?" (y no una pregunta
        concreta): si hay mucho texto, ofrece leerlo entero. Sin la IA, lee lo que pone."""
        if not self.agente or not self.agente.hay_ia():
            return self.vista.leer_pantalla()
        pregunta = self._texto_original(m.group(0), hasta_el_final=True).strip(" .,;:")
        return self.agente.describir(pregunta, leer=self.vista.leer_pantalla() if generica else None)

    # --- Memoria ("recuerda que...") ----------------------------------------------------------

    def _memorizar(self, m, ahora):
        """"Recuerda que mi hermano se llama Adam": lo apunta (al hacerlo, no al mirar la frase)."""
        dato = self._texto_original(m.group("dato"), hasta_el_final=True).strip(" .,;:¿?¡!")
        if len(normalizar(dato).split()) < 2:
            return self._preguntar_recuerdo(m, ahora)
        return self._apuntar(dato, ahora)

    def _preguntar_recuerdo(self, m, ahora):
        return Respuesta("¿Qué quiere que recuerde?", fiable=False, al_contestar=lambda comando: self._apuntar(
            self._texto_original(comando, hasta_el_final=True).strip(" .,;:¿?¡!")))

    def _apuntar(self, dato, ahora=None):
        # dictado: el texto exacto importa (los nombres), así que siempre se repasa con Whisper
        def accion():
            viejo = self.memoria.guardar(dato, ahora)
            if viejo:
                self._avisar_ia(f"Esto ya no es cierto: «{viejo}»")
            self._avisar_ia(f"La persona te pide que recuerdes: «{dato}»")
            return f"{'Actualizado' if viejo else 'Lo recordaré'}: {a_usted(dato)}."
        return Respuesta(f"Lo recordaré: {a_usted(dato)}.", accion=accion, fiable=False, dictado=True)

    def _lo_que_recuerda(self, m, ahora):
        """"¿Qué sabes de mí?": lo último que le pidieron recordar."""
        textos = [a_usted(t) for t in reversed(self.memoria.textos())]
        if not textos:
            return "Aún no me ha pedido que recuerde nada. Dígame «recuerda que...» y lo apuntaré."
        if len(textos) == 1:
            return f"Recuerdo que {textos[0]}."
        mas = f" Y {len(textos) - 5} cosas más." if len(textos) > 5 else ""
        primeros = textos[:5]
        return f"Recuerdo que {', que '.join(primeros[:-1])} y que {primeros[-1]}.{mas}"

    def _olvidar(self, m, ahora):
        """"Olvida que mi hermano se llama Adam": borra el recuerdo que más se parece."""
        recuerdo = self.memoria.parecido(m.group("que") or m.group("que2"))
        if recuerdo is None:
            return "No tenía nada apuntado sobre eso."
        return Respuesta(f"Olvidado: {a_usted(recuerdo)}.", accion=lambda: self._borrar_recuerdo(recuerdo), fiable=False)

    def _olvidar_ultimo(self, m, ahora):
        """"Olvida eso", justo después de apuntar algo. Si no acaba de apuntar nada, no es esto (None)."""
        recuerdo = self.memoria.ultimo_reciente(ahora)
        if recuerdo is None:
            return None
        return Respuesta(f"Olvidado: {a_usted(recuerdo)}.", accion=lambda: self._borrar_recuerdo(recuerdo))

    def _borrar_recuerdo(self, recuerdo):
        self.memoria.olvidar(recuerdo)
        self._avisar_ia(f"Olvida esto, ya no es cierto: «{recuerdo}»")

    def _olvidar_todo(self, m, ahora):
        """"Olvida todo lo que sabes de mí": pregunta antes (no se puede deshacer)."""
        cuantos = len(self.memoria)
        if not cuantos:
            return "No tengo nada apuntado."
        cosas = "lo único que me ha contado" if cuantos == 1 else f"las {cuantos} cosas que me ha contado"

        def accion():
            self.memoria.olvidar_todo()
            self._avisar_ia("Olvida todo lo que la persona te había pedido que recordaras.")
        return Respuesta(f"¿Seguro que quiere que olvide {cosas}? No se puede deshacer.",
                         si_acepta=Respuesta("Hecho. Ya no recuerdo nada de lo que me contó.", accion=accion))

    def _avisar_ia(self, nota):
        """La IA tiene presente la memoria: se le cuenta lo que cambia."""
        if self.interprete:
            self.interprete.anotar(nota)

    def _nota(self, comando):
        """Cuánto entiende una frase: 0 nada, 1 a medias (tiene que preguntar algo), 2 del todo."""
        if not comando:
            return 0
        respuesta = self.interpretar(comando)
        if not respuesta.entendida:
            return 0
        return 1 if respuesta.al_contestar else 2

    def prefiere_rapido(self, preciso, rapido):
        """Whisper suele oír mejor que Vosk, pero a veces junta palabras ("busca en" -> "buscan")
        o se come un trozo. True si lo que oyó Vosk se entiende mejor que lo de Whisper."""
        return self._nota(rapido) > self._nota(preciso)

    def buscar_pregunta(self, comando, original=None, tambien_de_nova=True):
        """Atiende una pregunta sin respuesta y abre Google solo si se indicó."""
        comando = CORTESIA_AL_FINAL.sub("", normalizar(comando))
        if not PREGUNTA.match(comando) or len(comando.split()) < 3:
            return None
        if not tambien_de_nova and DE_NOVA.search(comando):
            return None
        if comando.endswith(" en google"):
            return self.responder(f"busca {comando}", original=original)
        respuesta = self._pedir_google(comando)
        self.queda_pendiente(respuesta)
        return respuesta

    def _dos_ordenes(self, comando, ahora):
        """"Abre el correo y sube el volumen": las dos, una detrás de otra. None si no son dos órdenes claras
        (entonces la frase se mira entera, como siempre: "pon rock y roll")."""
        entera = self._original
        try:
            for corte in Y_OTRA.finditer(comando):
                primera, segunda = comando[:corte.start()], comando[corte.end():]
                if (not re.match(rf"{HACER}\b", primera) or re.match(rf"{RECORDAR}\b", primera)
                        or DE_DELANTE.search(segunda)):
                    continue
                # "Entra en YouTube y ponme X" es una sola cosa: X en YouTube (ver _abrir_y)
                if (re.fullmatch(rf"{ABRIR} (youtube|spotify|google|wikipedia)", primera)
                        and re.match(rf"({PONER}|{BUSCAR}) ", segunda) and niveles.entender(segunda) is None):
                    continue
                partes = [self.interpretar(parte, ahora, recuperar(entera, parte)) for parte in (primera, segunda)]
                # Las que preguntan antes o son largas no se juntan: se perdería la pregunta
                if all(r.entendida and r.si_acepta is None and r.al_contestar is None and r.al_cortar is None
                       and not (r.salir or r.dormir or r.dictado or r.saber or r.indirecta) for r in partes):
                    return self._juntar(*partes)
            return None
        finally:
            self._original = entera

    @staticmethod
    def _juntar(primera, segunda):
        """Una Respuesta que hace las dos y dice lo de las dos."""
        if primera.texto == segunda.texto:        # "entra en el correo y abre el correo": una vez basta
            return primera

        partes = (primera, segunda)

        def hacer(acciones, textos):
            dicho = []
            for accion, texto in zip(acciones, textos):
                resultado = accion() if accion else None
                if isinstance(resultado, Respuesta):          # ha terminado preguntando algo
                    return dataclasses.replace(resultado, texto=" ".join(dicho + [resultado.texto]))
                texto = resultado if isinstance(resultado, str) else texto
                if texto:
                    dicho.append(texto)
            return " ".join(dicho)

        def preparar():
            acciones = [r.preparar_accion() if r.preparar_accion else r.accion for r in partes]
            textos = ["" if r.preparar_accion else r.texto for r in partes]
            return lambda: hacer(acciones, textos)

        antes = " ".join(r.antes for r in partes if r.preparar_accion)
        return dataclasses.replace(segunda, texto=f"{primera.texto} {segunda.texto}", fiable=False,
                                   accion=lambda: hacer([r.accion for r in partes], [r.texto for r in partes]),
                                   antes=antes or segunda.antes, preparar_accion=preparar if antes else None,
                                   puede_seguir=False, ajuste=segunda.ajuste or primera.ajuste,
                                   pedido_musical=segunda.pedido_musical or primera.pedido_musical,
                                   sitio_musical=segunda.sitio_musical or primera.sitio_musical,
                                   # si algo se pone a sonar, que no lo confunda con órdenes
                                   fin_conversacion=primera.fin_conversacion or segunda.fin_conversacion,
                                   fin_si_suena=primera.fin_si_suena or segunda.fin_si_suena)

    def _abrir_y(self, m, ahora):
        """"Entra a YouTube y ponme X" -> "ponme X en YouTube". Si lo segundo no se entiende, solo abre el sitio."""
        respuesta = self.interpretar(f"{m.group('resto')} en {m.group('sitio')}", ahora, self._original)
        return respuesta if respuesta.entendida else self.acciones.abrir(m.group("sitio"))

    def _abrir_perfil_chrome(self, m, ahora):
        return self.acciones.abrir_perfil_chrome(m.group("perfil") or m.group("otro_perfil"))

    def _perfil_en_pantalla(self, m, ahora):
        if self.contexto_pantalla is None or self.contexto_pantalla.programa_actual() != "chrome":
            return None
        nombre = m.group("perfil").split(" que tiene etiqueta", 1)[0]
        return self.acciones.abrir_perfil_chrome(nombre)

    def _mirada_actual(self, m, ahora):
        if self.contexto_pantalla is None:
            return self.vista.leer_pantalla()
        mirada = self.contexto_pantalla.mirada()
        if mirada is None or not mirada.texto:
            return self.vista.leer_pantalla()
        texto = para_hablar(mirada.texto, maximo=300)
        encabezado = f"Está viendo {mirada.titulo}. " if mirada.titulo else ""
        return Respuesta("Déjeme ver.", accion=lambda: encabezado + texto)

    def _aclaracion_de_classroom(self, m, ahora):
        if self._classroom_desde and timedelta(0) <= ahora - self._classroom_desde <= timedelta(minutes=1):
            return "Google Classroom ya está abierto."
        return "Se refiere a Google Classroom. Dígame «abre Classroom» si quiere abrirlo."

    def saludo_inicial(self, ahora=None):
        ahora = ahora or datetime.now()
        return f"{saludo_segun_hora(ahora)}. {self.nombre} en línea y a su servicio."

    def atento(self):
        return random.choice(["Dígame.", "A su servicio.", "¿En qué puedo ayudarle?"])

    def _desconectar(self, m, ahora):
        # "Apágate": se duerme. Cerrada del todo no podría oír su nombre para volver, así que eso solo
        # con "del todo" ("ciérrate del todo"); después hay que volver a abrirla o reiniciar el ordenador.
        if re.search(r"\b(del todo|por completo|completamente|de verdad)\b", m.string):
            return Respuesta("Cerrando del todo. Que tenga un buen día.", salir=True)
        return Respuesta(f"Entendido. Me retiro. Diga «{self.nombre}» cuando me necesite.", dormir=True)

    def _terminar(self, m, ahora):
        return Respuesta(random.choice(["Como desee. Aquí estaré si me necesita.",
                                        "Muy bien. Llámeme cuando me necesite."]),
                         fin_conversacion=True)

    def _buscar(self, m, ahora):
        que = re.sub(r"^de\s+", "", m.group("que"))   # "busca imágenes de gatos" -> gatos
        sitio = m.groupdict().get("sitio")
        if not sitio:
            # "busca X en los archivos / en el explorador / en mis documentos...": es local, no web
            # ("en el ordenador" entero sigue yendo al buscador de Windows, como siempre)
            if re.search(r"\b(archivos|ficheros|explorador|documentos|carpetas)\b", que):
                modulo = getattr(self, "archivos", None)
                if modulo is not None:
                    r = modulo.responder(f"busca {que}", self._texto_original(que) or que, ahora)
                    if r is not None:
                        return r
            return self._pedir_google(self._texto_original(que))
        if re.search(r"\b(que se llama|que se llaman|llamado|llamada|que se titula|titulado|titulada)$", que):
            # "Busca un efe que se llama..." y no dijo el nombre: buscar eso no sirve, mejor preguntar
            # (el 6 de diciembre buscó en Google «un pdf que se llama»)
            return self._preguntar_busqueda(m, ahora)
        return self._buscar_en_sitio(que, sitio)

    def _buscar_en_sitio(self, que, sitio):
        respuesta = self.acciones.buscar(que, sitio)
        if sitio in {"spotify", "youtube"}:
            return dataclasses.replace(respuesta, sitio_musical=sitio)
        return respuesta

    def _buscar_saber(self, m, ahora):
        """Las preguntas de saber se pasan a la IA, salvo que indiquen un sitio."""
        respuesta = self._buscar(m, ahora)
        return respuesta if m.groupdict().get("sitio") else dataclasses.replace(respuesta, saber=True)

    def _preguntar_busqueda(self, m, ahora):
        sitio = m.groupdict().get("sitio")
        if not sitio:
            return Respuesta("Dígame qué quiere buscar y dónde. Por ejemplo, «en Google, recetas de pasta».",
                             fiable=False,
                             al_contestar=lambda que: self._como_orden_nueva("busca " + que))
        donde = f" en {BUSCADORES[sitio][0]}"
        # fiable=False: si Vosk solo oyó "en YouTube", Whisper puede haber oído la frase entera.
        return Respuesta(f"¿Qué quiere que busque{donde}?", fiable=False,
                         al_contestar=lambda que: self._buscar_en_sitio(que, sitio))

    def _preguntar_que_poner(self, m, ahora):
        sitio = m.group("sitio") or self._sitio_musical(ahora)
        donde = " en Spotify" if m.group("sitio") == "spotify" else ""
        return Respuesta(f"¿Qué quiere que ponga{donde}?", fiable=False, sitio_musical=sitio,
                         al_contestar=lambda que: self._poner_pedido(que, sitio, ahora))

    def _sitio_musical(self, ahora):
        if self._spotify_desde and timedelta(0) <= ahora - self._spotify_desde <= timedelta(minutes=2):
            return "spotify"
        return "youtube"

    def _poner_musica(self, m, ahora):
        que = m.group("que")
        sitio = m.group("sitio")
        if not sitio and re.match(r"^(ver |(?:pon\w*|reprodu\w*) (?:un |el )?video\b)", m.string):
            sitio = "youtube"
        return self._poner_pedido(que, sitio or self._sitio_musical(ahora), ahora)

    def _poner_pedido(self, que, sitio, ahora):
        if que in PRONOMBRE_MUSICAL:
            ultimo = self._ultimo_pedido_musical
            if ultimo and timedelta(0) <= ahora - ultimo[1] <= timedelta(minutes=2):
                que = ultimo[0]
            else:
                return Respuesta("¿Qué quiere que ponga?", fiable=False, sitio_musical=sitio,
                                 al_contestar=lambda pedido: self._poner_pedido(pedido, sitio, ahora))
        if sitio == "spotify" and que in MUSICA_GENERICA:
            respuesta = self.acciones.tecla(TECLA_PLAY_PAUSA, "Hecho.", fin_conversacion=True)
            return dataclasses.replace(respuesta, sitio_musical=sitio)
        respuesta = self.acciones.buscar(que, sitio) if sitio == "spotify" else self.acciones.poner(que)
        return dataclasses.replace(respuesta, pedido_musical=que, sitio_musical=sitio)

    # --- Volumen y brillo ---------------------------------------------------------

    def _ajuste_reciente(self, ahora):
        """El último cambio de volumen o brillo, si fue hace poco (para "más", "otro poco", "al 30")."""
        if self._ultimo_ajuste and timedelta(0) <= ahora - self._ultimo_ajuste[3] <= timedelta(minutes=2):
            return self._ultimo_ajuste
        return None

    def _ajustar(self, m, ahora):
        respuesta = self._ajustar_sin_mas(m, ahora)
        if respuesta is not None and niveles.indirecta(m.string):
            # "La pantalla me deja ciego": solo si la han llamado por su nombre (ver Respuesta.indirecta)
            respuesta = Respuesta(respuesta) if isinstance(respuesta, str) else respuesta
            return dataclasses.replace(respuesta, indirecta=True)
        return respuesta

    def _ajustar_sin_mas(self, m, ahora):
        ajuste = niveles.entender(m.string)
        if ajuste is None:
            return None
        reciente = self._ajuste_reciente(ahora)
        if ajuste.necesita_contexto and reciente is None:
            return None
        que = ajuste.que or (reciente[0] if reciente else "volumen")
        if ajuste.modo == "consultar":
            return self.control.consultar(que)
        if ajuste.modo == "no_entendido":
            # fiable=False: Whisper escribe los números con cifras y suele entenderlos mejor.
            return Respuesta(f"Disculpe, no he entendido a qué {que}.", fiable=False)
        if ajuste.modo == "preguntar":
            return Respuesta(f"¿A cuánto pongo el {que}?", fiable=False,
                             al_contestar=lambda contestacion: self._contestar_nivel(que, contestacion))
        if ajuste.modo == "seguir":
            _, direccion, puntos, _ = reciente
            direccion = ajuste.direccion or direccion or 1
            puntos = ajuste.valor or puntos or 10
            return self.control.nivel(que, "cambiar", direccion * puntos, direccion)
        return self.control.nivel(que, ajuste.modo, ajuste.valor, ajuste.direccion)

    def _contestar_nivel(self, que, contestacion):
        """Ha preguntado "¿A cuánto pongo el volumen?" y le contestan "al 30", "a tope", "más alto"..."""
        ajuste = niveles.entender(f"pon el {que} {contestacion}")
        if ajuste is None or ajuste.modo not in ("poner", "cambiar", "hasta"):
            return Respuesta(f"Disculpe, no he entendido a qué {que}.", fiable=False)
        return self.control.nivel(que, ajuste.modo, ajuste.valor, ajuste.direccion)

    # --- Escribir lo dictado ---------------------------------------------------

    def _texto_original(self, fragmento, hasta_el_final=False):
        """El trozo de la frase tal como se oyó (con tildes, mayúsculas y signos)."""
        texto = recuperar(self._original, fragmento, hasta_el_final)
        return texto if hasta_el_final else texto.strip(" .,;:¿?¡!")

    def _escribir(self, m, ahora):
        texto = m.group("texto")
        # "Escribe pepe arroba gmail punto com": la dirección de correo, bien escrita
        if re.search(r"\b(arroba|aroba)\b", texto):
            direccion = correo.direccion_dictada(self._texto_original(texto, hasta_el_final=True))
            if direccion:
                return self.control.escribir(direccion)
        # "Escribe un correo a una persona", "escribe el correo": parece que pide algo, no que lo escriba tal cual.
        # Mejor preguntar que escribir cualquier cosa.
        if DICTADO_DUDOSO.search(texto) and not re.search(r"^\W*\w+\s*:", self._original or ""):
            dicho = self._texto_original(texto, hasta_el_final=True).strip(" .,;:")
            return self._aclarar(f"¿Quiere que escriba «{dicho}» tal cual, o se refiere a otra cosa?",
                                 si_dice_que_si=self._dictar(texto))
        return self._dictar(texto)

    def _preguntar_que_escribir(self, m, ahora):
        return Respuesta("¿Qué quiere que escriba?", fiable=False, al_contestar=self._dictar)

    def _dictar(self, fragmento):
        """Escribe lo dictado tal como se oyó; "... y envíalo" al final pulsa Intro después."""
        texto = self._texto_original(fragmento, hasta_el_final=True)
        enviar = ENVIAR_AL_FINAL.search(texto)
        if enviar:
            texto = texto[:enviar.start()]
        # "escribe gatos en el buscador": primero pulsa en el buscador
        en_sitio = separar_campo(texto, self.vista.es_campo)
        if en_sitio:
            texto = en_sitio[1]
            escritura = self.vista.escribir_en(en_sitio[0], normalizar(texto), texto, bool(enviar),
                                               self.control.escribir)
        else:
            escritura = self.control.escribir(texto, enviar=bool(enviar))
        if not enviar:
            return escritura
        # Enviar no se puede deshacer: como el correo, solo con un "sí".
        return self._confirmar_envio(escritura, f"¿Escribo «{texto.strip(' ,.')}» y lo envío?", dictado=True)

    @staticmethod
    def _confirmar_envio(respuesta, pregunta="¿Quiere que envíe el mensaje de la ventana activa?", dictado=False):
        ventana = sistema.user32.GetForegroundWindow()
        accion_original = respuesta.accion

        def accion():
            if sistema.user32.GetForegroundWindow() != ventana:
                return "Cambió la ventana activa. Si quiere enviar el mensaje, pídalo de nuevo."
            return accion_original()

        return Respuesta(pregunta, si_acepta=dataclasses.replace(respuesta, accion=accion),
                         fiable=False, dictado=dictado)

    def _ventana_de(self, m, como):
        grupos = m.groupdict()
        que = sin_articulo(grupos.get("que") or grupos.get("que2") or "")
        # "cambia a la pestaña siguiente", "pasa a pantalla completa"... no son programas
        if not que or que == self.palabra or re.search(
                r"\b(pestaña|ventana|ventanas|modo|tema|cancion|video|siguiente|anterior|pantalla|todo)\b", que):
            return None
        abrir = (lambda: self.acciones.abrir(que)) if como == "delante" else None
        return self.control.ventana_de(que, como, abrir)

    # --- Ver y tocar la pantalla --------------------------------------------------

    def _clic(self, m, como):
        que = m.groupdict().get("que")
        if not que:
            return self.vista.clic_aqui(como)
        return self.vista.clic(que, como, dicho=self._texto_original(que))

    def _clic_con_tipo(self, m, ahora):
        nombre, _ = objetivo(m.group("que"))
        if nombre in ("nueva", "cerrada", "anterior", "siguiente", "ultima", "ultima cerrada"):
            return None          # "abre la pestaña nueva", "pestaña anterior": son atajos de teclado
        return self._clic(m, "clic")

    def _pulsar(self, m, ahora):
        """"Pulsa intro" pulsa la tecla; "pulsa aceptar" pulsa lo que se llame así en la pantalla."""
        respuesta = self.control.pulsar(m.group("tecla"))
        if respuesta.accion or m.group(2):          # es una tecla (o han dicho "la tecla")
            return respuesta
        que = m.group("tecla")
        return self.vista.clic(que, "clic", dicho=self._texto_original(que))

    def _numero_en_pantalla(self, m, ahora):
        n = numero_dicho(m.group(0))
        return self.vista.numero(n) if n else None

    def _seguir_leyendo(self, m, ahora):
        return self.vista.seguir_leyendo() if self.vista.leyendo() else None

    # --- Temporizadores, alarmas y recordatorios -------------------------------

    def _temporizador(self, m, ahora):
        if not m.group("tiempo"):
            return Respuesta("¿De cuánto tiempo?", fiable=False,
                             al_contestar=lambda tiempo: self._crear_temporizador(tiempo, datetime.now()))
        return self._crear_temporizador(m.group("tiempo"), ahora)

    def _crear_temporizador(self, tiempo, ahora):
        # «Doce minutos, perdón, de diecisiete minutos»: el último valor corrige al anterior.
        partes = CORREGIR_DURACION.split(tiempo)
        if len(partes) > 1 and (duracion_de(partes[0]) or numero_de(partes[0])):
            tiempo = partes[-1]
        segundos = duracion_de(tiempo)
        if segundos is None and numero_de(tiempo):
            segundos = numero_de(tiempo) * 60                 # "de cinco": minutos
        if not segundos:
            return Respuesta("Disculpe, no he entendido de cuánto tiempo.", fiable=False)
        aviso = Aviso("temporizador", ahora + timedelta(seconds=segundos), duracion=segundos)
        return Respuesta(f"Temporizador de {duracion_hablada(segundos)} en marcha.",
                         accion=lambda: self.avisos.anadir(aviso), puede_seguir=True)

    def _alarma(self, m, ahora):
        cuando = re.sub(r"^para\s+", "", m.group("cuando") or "")
        # "despiértame a las 7", "pon el despertador a las 7": por la mañana
        despertar = bool(re.search(r"^(despiert|levant)|\bdespertador\b", m.group(0)))
        if not cuando:
            return Respuesta("¿A qué hora?", fiable=False,
                             al_contestar=lambda hora: self._crear_alarma(hora, datetime.now(), despertar))
        return self._crear_alarma(cuando, ahora, despertar)

    @staticmethod
    def _momento_alarma(cuando, ahora, despertar=False):
        intentos = [cuando, "a las " + cuando]
        if despertar and not re.search(r"\b(mañana|tarde|noche|madrugada|mediodia)$|^(en|dentro de) ", cuando):
            intentos = [f"{intento} de la mañana" for intento in intentos] + intentos
        return next(filter(None, (momento_de(intento, ahora) for intento in intentos)), None)

    def _crear_alarma(self, cuando, ahora, despertar=False):
        # "para las 7" -> "a las 7" (pero "para las clases" se queda como está)
        cuando = re.sub(rf"\bpara (las|la) (?=(\d|{'|'.join(HORAS)})\b)", r"a \1 ", cuando)
        momento, para = self._momento_alarma(cuando, ahora, despertar), ""
        if momento is None:
            # Con para qué es: "a las 7 para ir al gimnasio" o "para ir al gimnasio a las 7"
            partes = (re.match(r"^(?P<cuando>.+?) (que es |y es )?para (?P<para>.+)$", cuando)
                      or re.match(r"^(?P<para>.+?) (?P<cuando>(a las|a la|mañana|pasado mañana|esta|en|dentro de|"
                                  r"a medianoche|a mediodia|el)\b.*)$", cuando))
            if partes:
                momento = self._momento_alarma(partes.group("cuando"), ahora, despertar)
                para = re.sub(r"^(para|de)\s+", "", partes.group("para")) if momento else ""
        if momento is None:
            return Respuesta("Disculpe, no he entendido a qué hora.", fiable=False)
        para = self._texto_original(para) if para else ""
        aviso = Aviso("alarma", momento, para)
        # fiable=False: así espera a que acabe la frase ("a las siete... y media") y repasa la hora con Whisper.
        return Respuesta(f"Alarma puesta para {momento_hablado(momento, ahora)}{', para ' + para if para else ''}.",
                         accion=lambda: self.avisos.anadir(aviso), fiable=False)

    def ha_sonado(self, aviso, ahora=None):
        """main.py avisa de que acaba de sonar una alarma, un temporizador o un recordatorio
        (para poder posponerlo: "pospón la alarma", "cinco minutos más")."""
        self._sonado = (aviso, ahora or datetime.now())

    def _sonado_hace_poco(self, ahora, minutos=30):
        if self._sonado and timedelta(0) <= ahora - self._sonado[1] <= timedelta(minutes=minutos):
            return self._sonado[0]
        return None

    def _posponer(self, m, ahora):
        aviso = self._sonado_hace_poco(ahora)
        if aviso is None:
            if m.group(0).startswith(("pospon", "aplaz", "retras")):
                return "No ha sonado nada hace poco que pueda posponer."
            return None                                    # "cinco minutos más" sin que haya sonado nada
        tiempo = re.sub(r"^(otros|unos|durante|por|hasta dentro de|dentro de|en)\s+", "", m.group("tiempo") or "")
        segundos = {"": 300, "un rato": 600, "un ratito": 300}.get(tiempo)
        if segundos is None:
            segundos = duracion_de(tiempo) or (numero_de(tiempo) or 0) * 60
        if not segundos and (momento := momento_de(tiempo, ahora)):
            segundos = (momento - ahora).total_seconds()  # "pospón la alarma a las 8"
        if not segundos:
            return Respuesta("Disculpe, no he entendido cuánto tiempo.", fiable=False)
        nuevo = Aviso(aviso.tipo, ahora + timedelta(seconds=segundos), aviso.texto,
                      duracion=int(segundos) if aviso.tipo == "temporizador" else aviso.duracion)
        return Respuesta(f"De acuerdo. Le vuelvo a avisar {cuando_hablado(nuevo.cuando, ahora)}.",
                         accion=lambda: self.avisos.anadir(nuevo))

    def _recordatorio(self, m, ahora):
        """"Recuérdame en 10 minutos que saque la ropa", "recuérdame llamar a mamá a las 8"..."""
        momento, tarea = separar_cuando(m.group("resto") or "", ahora)
        tarea = re.sub(r"^(de|para)\s+", "", tarea)          # "un recordatorio para las 8 de llamar..."
        if not tarea and momento and m.group(1).startswith(("avis", "me avis")):
            return self._crear_recordatorio(momento, "", ahora)   # "avísame en 10 minutos"
        if not tarea:
            return Respuesta("¿Qué quiere que le recuerde?", fiable=False,
                             al_contestar=lambda que: self._recordar_esto(self._texto_original(que), momento))
        return self._recordar_esto(self._texto_original(tarea), momento, ahora)

    def _recordar_esto(self, tarea, momento, ahora=None):
        if momento is None:
            return Respuesta("¿Cuándo quiere que se lo recuerde?", fiable=False,
                             al_contestar=lambda cuando: self._recordar_cuando(tarea, cuando))
        return self._crear_recordatorio(momento, tarea, ahora or datetime.now())

    def _recordar_cuando(self, tarea, cuando):
        ahora = datetime.now()
        momento = momento_de(cuando, ahora) or momento_de("a las " + cuando, ahora)
        if momento is None:
            return Respuesta("Disculpe, no he entendido cuándo.", fiable=False)
        return self._crear_recordatorio(momento, tarea, ahora)

    def _crear_recordatorio(self, momento, tarea, ahora):
        aviso = Aviso("recordatorio", momento, tarea)
        texto = "Le avisaré" if not tarea else "Se lo recordaré"
        # fiable=False: es texto libre, mejor repasarlo con Whisper.
        return Respuesta(f"De acuerdo. {texto} {cuando_hablado(momento, ahora)}.",
                         accion=lambda: self.avisos.anadir(aviso), fiable=False)

    def _listar_avisos(self, m, ahora):
        tipo = tipo_de_aviso(m.group(0))
        return describir(self.avisos.pendientes(tipo), tipo, ahora)

    def _cuanto_falta(self, m, ahora):
        lista = self.avisos.pendientes("temporizador") or self.avisos.pendientes()
        if not lista:
            return "No tiene nada en marcha: ni temporizadores, ni alarmas, ni recordatorios."
        aviso, falta = lista[0], duracion_hablada((lista[0].cuando - ahora).total_seconds())
        if aviso.tipo == "temporizador":
            return f"Al temporizador le quedan {falta}."
        return f"Faltan {falta} para su {aviso.tipo}."

    def _cancelar_avisos(self, m, ahora):
        tipo = tipo_de_aviso(m.group(0))
        lista = self.avisos.pendientes(tipo)
        sonado = self._sonado_hace_poco(ahora, minutos=5)
        if not lista and sonado and tipo in (None, sonado.tipo):
            return "Hecho. Ya no suena."                    # "apaga la alarma" justo después de sonar
        if not lista:
            return describir([], tipo, ahora)
        if len(lista) == 1:
            singular, _, _, cancelado = NOMBRES[lista[0].tipo]
            texto = f"{singular.capitalize()} {cancelado}."           # "Alarma cancelada."
        else:
            texto = f"He cancelado sus {len(lista)} {NOMBRES[tipo][1] if tipo else 'avisos'}."
        return Respuesta(texto, accion=lambda: self.avisos.quitar(tipo))

    # --- Controlar el ordenador ---------------------------------------------------

    def _apagar(self, m, ahora):
        cuando = m.group("cuando")
        if not cuando:
            return self.control.apagar()
        momento = momento_de(cuando, ahora)
        if momento is None:
            return Respuesta("Disculpe, no he entendido cuándo quiere que lo apague.", fiable=False)
        return self.control.apagar(momento, ahora)

    def _cerrar(self, m, ahora):
        que = sin_articulo(m.group("que"))
        que = re.sub(r"^carpeta (de |del )?", "", que)   # "cierra la carpeta de descargas" -> descargas
        if que == self.palabra:                          # "cierra Nova"
            return self._desconectar(m, ahora)
        return self.control.cerrar(que)

    def _capacidades(self, m, ahora):
        return ("Para trabajar y estudiar: mandar correos por Gmail, redactar textos, corregir, resumir o traducir lo "
                "que seleccione, explicarle código, hacerle preguntas para repasar y llevar sus notas y listas. "
                "Con el ordenador: abrir programas y webs, manejar ventanas, el volumen y el brillo, leer la pantalla "
                "y hacer clic o escribir por usted. Para el día a día: la hora, el tiempo, alarmas, recordatorios y "
                "rutinas como «modo trabajo». Para entretenerle: música, vídeos, juegos como el trivial o las "
                "adivinanzas, y charlar de lo que quiera. Y si algo no sé hacerlo directamente, puedo intentarlo yo "
                "sola mirando la pantalla.")

    def _chiste(self, m, ahora):
        return random.choice([
            "Le contaría un chiste sobre la memoria, pero lo he olvidado.",
            "¿Por qué el libro de matemáticas estaba triste? Porque tenía demasiados problemas.",
            "Un ordenador entra en un bar. El camarero le pregunta qué quiere. Él responde: un byte.",
        ])

    # --- Más formas de pedir las cosas ----------------------------------------------

    @staticmethod
    def _contando(funcion, solo_a_veces=False):
        """La misma intención, para frases que cuentan algo en vez de pedirlo ("esta canción no me gusta"):
        solo se hacen si la han llamado por su nombre (ver Respuesta.indirecta)."""
        def contando(m, ahora):
            respuesta = funcion(m, ahora)
            if respuesta is None:
                return None
            respuesta = Respuesta(respuesta) if isinstance(respuesta, str) else respuesta
            return dataclasses.replace(respuesta, indirecta=True)
        contando.solo_a_veces = solo_a_veces
        return contando

    def _contar_tiempo(self, m, ahora):
        """"Cuenta diez minutos": un temporizador, si lo de detrás es un tiempo ("cuéntame un chiste" no)."""
        tiempo = m.group("tiempo")
        if not duracion_de(tiempo):
            return None
        return self._crear_temporizador(tiempo, ahora or datetime.now())

    @staticmethod
    def _fecha_otro_dia(m, ahora):
        """"¿Qué día es mañana?" -> "Mañana será sábado, 5 de diciembre." """
        ahora = ahora or datetime.now()
        frase = m.group(0)
        if "pasado mañana" in frase:
            dias, cuando, verbo = 2, "Pasado mañana", "será"
        elif "mañana" in frase:
            dias, cuando, verbo = 1, "Mañana", "será"
        elif "antes de ayer" in frase or "anteayer" in frase:
            dias, cuando, verbo = -2, "Anteayer", "fue"
        else:
            dias, cuando, verbo = -1, "Ayer", "fue"
        dia = ahora + timedelta(days=dias)
        return f"{cuando} {verbo} {DIAS[dia.weekday()]}, {dia.day} de {MESES[dia.month - 1]}."

    @staticmethod
    def _mes_y_año(m, ahora):
        ahora = ahora or datetime.now()
        if m.group(1) == "mes":
            return f"Estamos en {MESES[ahora.month - 1]}."
        return f"Estamos en {ahora.year}."

    def _traducir(self, m, ahora):
        que, idioma = self._texto_original(m.group("que")), self._texto_original(m.group("idioma")).lower()
        return dataclasses.replace(self._pedir_google(f"traducir {que} al {idioma}"), saber=True)

    def _repetir(self, m, ahora):
        """"Repite", "¿qué has dicho?": vuelve a decir lo último que dijo."""
        if not self.ultimo_dicho:
            return None
        return Respuesta(self.ultimo_dicho)

    def _calcular(self, m, ahora):
        """"¿Cuánto es 15 por 3?" -> "Son 45." Si no es una cuenta que sepa hacer, None (se buscará en Google)."""
        cuenta = m.group("cuenta") or m.group("cuenta2") or m.group("cuenta3")
        try:
            resultado = hacer_cuenta(cuenta)
        except ZeroDivisionError:
            return "No se puede dividir entre cero."
        except (OverflowError, ValueError):
            return None
        if resultado is None:
            return None
        numero = numero_hablado(resultado)
        respuesta = Respuesta(f"{'Es' if numero in ('1', '-1') else 'Son'} {numero}.")
        # "Dos más dos" a secas puede ser una charla con otra persona; "¿cuánto es dos más dos?" no
        return dataclasses.replace(respuesta, indirecta=not m.group("cuenta"))

    def _solo_nombre(self, m, ahora):
        """"Nova, Spotify", "Nova, la calculadora": si es justo el nombre de un programa o una web, lo abre."""
        que = m.group("que")
        if not self.acciones.conoce(que):
            return None
        if ahora is None:
            return True     # entiende() solo quiere saber si vale (abrir() podría esperar a la lista de programas)
        return self._contando(lambda m, a: self.acciones.abrir(que))(m, ahora)

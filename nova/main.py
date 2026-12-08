"""Nova, asistente por voz.

Se llama una vez con «Nova» y, mientras se le siga hablando, ya no hace falta
volver a llamarla. Si pasa un rato en silencio, vuelve a esperar su nombre.

Mientras habla sigue escuchando: «Nova, para» (o un clic en la esfera) la calla.
"""

import ctypes
import json
import queue
import re
import sys
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import numpy as np

import pantalla
from contexto_pantalla import ContextoPantalla
import sistema
import sonidos
from acciones import WEBS, Acciones
from altavoz import TASA as TASA_ALTAVOZ, Altavoz, Remuestreo, wav_a_muestras
from avisos import Avisos
from cerebro import SALUDOS_PREVIOS, Cerebro
from comun import NoSePuede, Respuesta, normalizar
from conversacion import a_quien
from idiomas import Traductor
from interprete import CONTEXTO, Interprete
from interrupcion import DetectorDeParar
from memoria import Memoria
from oido import Frase, Oido
from voz import Voz, partir_en_frases

CARPETA = Path(__file__).resolve().parent
MODELOS = CARPETA / "modelos"
MODELO_VOSK = MODELOS / "vosk-model-small-es-0.42"
REGISTRO = CARPETA / "registro.txt"
SALIDA = CARPETA / "salida.txt"           # lo que sale en la ventana negra, al encender el ordenador
AVISOS = CARPETA / "avisos.json"
APRENDIDAS = CARPETA / "aprendidas.json"  # frases que entendió con la IA y le confirmaron (ver interprete.py)
MEMORIA = CARPETA / "memoria.json"        # lo que le piden recordar: "recuerda que..." (ver memoria.py)
TRADUCCIONES = CARPETA / "traducciones.json"  # lo que ya ha dicho Nova en otros idiomas (ver idiomas.py)
ESPERA_VOZ_INGLESA = 30   # segundos tras cargar la voz española
FRASES_OIDAS = CARPETA / "frases_oidas"   # el audio de las últimas frases, para ajustar Nova a tu voz
MAX_FRASES_GUARDADAS = 100

# Si Vosk está así de seguro de cada palabra de una búsqueda, no hace falta repasarla con Whisper.
CONFIANZA_VOSK = 0.95
SILENCIO_SI_PUEDE_SEGUIR = 6   # trozos de 0,1 s en silencio antes de dar por terminado "baja el volumen..."
# "Nova" a secas: sin esto se esperaba el cierre de Vosk (1,3 s). Con 0,6 s aún da tiempo a seguir
# ("Nova... pon música"), y las tres contestaciones ("Dígame"...) ya están guardadas y suenan al momento.
SILENCIO_SOLO_EL_NOMBRE = 6
# "Nova" a secas oído por Vosk como "nueva": antes se repasaba con Whisper (2 a 3 s, y más si Windows lo había sacado
# de la RAM) y en las frases guardadas siempre era "Nova" (8 de 8). Ahora se contesta al momento, como "Nova".
# "No va" no, que es una frase corriente ("¿no va?").
NOMBRE_MAL_OIDO = ("nueva",)
# Mientras espera, cada tanto usa un momento Whisper y la voz (unas 0,4 s en total, sin que suene nada): si no,
# Windows, cuando le falta memoria, los saca de la RAM y la primera frase después de un rato tarda varios segundos
# más en traerlos de vuelta del disco. Medido el 6 de diciembre tras un rato sin llamarla: del programa de Nova solo
# seguía en la RAM el 6 %, y de sus datos el 41 %. Se apaga con "mantener_en_memoria" en config.json.
EJERCICIO_CADA = 60   # segundos sin usarlos
# En la conversación se le sigue hablando sin decir "Nova" (ver contestar_sin_nombre). Lo que seguro que va para
# ella ("¿cómo te sientes?", "búscalo") se contesta siempre; lo dudoso ("hoy he ido al gimnasio"), solo unas frases
# seguidas, y el total también tiene un tope: si no, una tele encendida la tendría contestando sin parar.
MAX_DUDAS_SIN_NOMBRE = 4
MAX_SIN_NOMBRE = 15
# Si la frase se queda a medias ("Nova, busca un PDF que se llama..."), quien habla se ha parado a pensar: se le dan
# estos segundos más (además de 1,3 s que ya espera Vosk) para que siga, y lo que diga se junta con lo anterior.
# El 6 de diciembre Nova contestó «Buscando un pdf que se llama en Google» mientras pensaba el nombre.
ESPERA_SI_QUEDA_A_MEDIAS = 2.5
# Cómo acaba una frase que se ha quedado a medias
A_MEDIAS = re.compile(r"\b(que se llama|que se llaman|llamado|llamada|llamados|que|de|del|el|la|los|las|un|una|unos|"
                      r"unas|y|o|en|con|sin|para|por|a|al|sobre|mi|mis|tu|tus|su|sus|este|esta|ese|esa|como|cual|se)$")
NEGACIONES = re.compile(r"\b(?:no|nunca|jamas|tampoco|sin)\b")
PAUSA_ENTRE_FRASES = 0.15   # segundos
# La voz suena según se va creando. Antes de empezar se espera a tener un poquito (segundos de voz), para
# que no se quede a medias si justo en ese momento el ordenador va cargado.
VOZ_POR_DELANTE = 0.15
AVISO_DE_CARGA = "Aún me estoy preparando. Dígame."
AUDIO_DE_CARGA = CARPETA / "aviso_carga.wav"
# Cómo termina si no llega a escuchar (lo mira arrancar_al_encender.pyw para reintentarlo o no).
NO_PUDO_ARRANCAR = 2
YA_ENCENDIDA = 3


def cargar_config():
    with open(CARPETA / "config.json", encoding="utf-8") as f:
        return json.load(f)


class _TambienEnArchivo:
    """Lo que Nova escribe en su ventana negra, copiado también en salida.txt por si algo falla: al encender
    el ordenador la ventana está escondida hasta que la llaman, y si Nova no arranca se cierra con ella."""

    def __init__(self, ventana, archivo):
        self.ventana, self.archivo = ventana, archivo

    def write(self, texto):
        self.ventana.write(texto)
        try:
            self.archivo.write(texto)
            self.archivo.flush()
        except (OSError, ValueError):
            pass
        return len(texto)

    def flush(self):
        self.ventana.flush()

    def __getattr__(self, nombre):
        return getattr(self.ventana, nombre)


def copiar_en_salida():
    archivo = open(SALIDA, "a", encoding="utf-8")   # arrancar_al_encender.pyw la vacía al empezar
    sys.stdout = _TambienEnArchivo(sys.stdout, archivo)
    sys.stderr = _TambienEnArchivo(sys.stderr, archivo)


_ultimo_parcial = None


def mostrar_parcial(texto):
    """Enseña en una sola línea lo que va oyendo mientras se habla."""
    global _ultimo_parcial
    if texto == _ultimo_parcial or not sys.stdout.isatty():
        return   # sin ventana negra no hace falta
    _ultimo_parcial = texto
    texto = f"  ... {texto}" if texto else ""
    ventana = getattr(sys.stdout, "ventana", sys.stdout)   # solo en la ventana: en salida.txt la llenaría
    print("\r" + texto[:78].ljust(78), end="", flush=True, file=ventana)


def juntar_frases(primera, segunda, tasa):
    """Una frase que se quedó a medias y lo que se dijo después, como si fuera una sola."""
    pausa = bytes(int(0.3 * tasa) * 2)       # un silencio corto entre las dos, para Whisper
    return Frase(f"{primera.texto} {segunda.texto}".strip(), primera.audio + pausa + segunda.audio,
                 primera.confianzas + segunda.confianzas, segunda.habla, segunda.voz)


def negaciones(texto):
    return NEGACIONES.findall(normalizar(texto))


def pista_para_transcriptor(acciones):
    from transcriptor import crear_pista

    try:
        aprendidas = tuple(o for o in json.loads(APRENDIDAS.read_text(encoding="utf-8")).values() if isinstance(o, str))
    except (OSError, ValueError, AttributeError):
        aprendidas = ()
    principales = ("classroom", "google meet", "google drive", "google docs", "gmail")
    webs = tuple(WEBS[sitio][0] for sitio in principales) + tuple(nombre for nombre, _ in WEBS.values())

    def pista():
        return crear_pista(acciones.nombres_instalados() if acciones is not None else (), webs, aprendidas)

    return pista


def cargar_oido_nvidia(config):
    """El oído de NVIDIA (Parakeet, por internet), si se ha encendido en config.json y hay clave; si no, None."""
    if not config.get("oido_de_nvidia"):
        return None
    import nube
    from oido_nvidia import OidoNvidia

    clave = nube.clave_de("nvidia")
    if not clave:
        print("  (Oído de NVIDIA: falta la variable de entorno NVIDIA_API_KEY. Uso Whisper.)")
        return None
    modelo = config.get("modelo_oido_nvidia", "parakeet_tdt_0_6b")
    if modelo == "parakeet_1_1b_rnnt":
        from oido_parakeet import OidoParakeet
        return OidoParakeet(clave)
    if modelo == "parakeet_tdt_0_6b":
        return OidoNvidia(clave)
    print("  (Modelo de oído NVIDIA desconocido. Uso Whisper.)")
    return None


def cargar_transcriptor(config, clave="transcriptor_preciso", acciones=None):
    """Whisper, si está instalado; si no, Nova se apaña solo con Vosk."""
    nombre = config.get(clave)
    if not nombre or not (MODELOS / nombre).exists():
        return None
    try:
        from transcriptor import Transcriptor
        # El modelo "base" es rápido: comparar 5 versiones de la frase le hace acertar más
        # casi sin tardar (0,8 -> 0,9 s). Con "small" tardaría demasiado, así que compara 1.
        alternativas = 5 if "base" in nombre or "tiny" in nombre else 1
        return Transcriptor(MODELOS / nombre, hilos=config.get("hilos_transcriptor", 8),
                            alternativas=alternativas, idiomas=config.get("idiomas", ["es"]),
                            pista=pista_para_transcriptor(acciones))
    except Exception as error:
        print(f"\n  (No he podido cargar el transcriptor {nombre}: {error})")
        return None


class TranscriptorDeDictado:
    """El Whisper más preciso, solo para dictar (donde importa cada palabra).

    Se carga en segundo plano para no retrasar el arranque; si aún no está listo, no se usa.
    """

    def __init__(self, config, acciones=None):
        self.modelo = None
        nombre = config.get("transcriptor_dictado")
        if nombre and nombre != config.get("transcriptor_preciso"):
            threading.Thread(target=self._cargar, args=(config, acciones), daemon=True).start()

    def _cargar(self, config, acciones):
        self.modelo = cargar_transcriptor(config, "transcriptor_dictado", acciones)


def variante_suelta(cerebro, texto):
    """Una variante configurada, sola o con un artículo como «una nueva»."""
    dicho = normalizar(texto)
    if not 1 <= len(dicho.split()) <= 2:
        return False
    return dicho in cerebro.variantes or re.sub(r"^(un|una) ", "", dicho) in cerebro.variantes


def nombre_en_medio(cerebro, texto):
    """Una mención larga necesita confirmación si Nova no está al principio ni al final."""
    palabras = normalizar(texto).split()
    if len(palabras) <= 8 or cerebro.palabra not in palabras[1:-1]:
        return False
    if palabras[0] == cerebro.palabra or palabras[-1] == cerebro.palabra:
        return False
    return not (palabras[0] in SALUDOS_PREVIOS and palabras[1] == cerebro.palabra)


class Nova:
    oido_nvidia = None    # el oído de NVIDIA, si se enciende (ver cargar_oido_nvidia)
    _de_nvidia = False    # la última frase la escribió NVIDIA
    contexto_pantalla = None

    def __init__(self, config):
        self.config = config
        self.nombre = config["nombre"]
        # La voz es lo que más tarda en cargar (unos 13 s): se prepara a la vez que todo lo demás.
        self._voz = None
        self._voz_lista = threading.Event()
        self.acciones = Acciones()
        self.acciones.cargar_en_segundo_plano()
        self.avisos = Avisos(AVISOS)
        self.memoria = Memoria(MEMORIA)
        # La IA gratis, para las frases que no entiende ("la pantalla me deja ciego" -> "¿Bajo el brillo?") y para
        # charlar. Se prepara en segundo plano cuando ya está la voz (tarda unos 20 a 30 s y ocupa unos 3 GB de memoria).
        # Con "ia_de_pago" en config.json usa la de pago (Gemini, Groq...: nube.py), y la gratis solo si esa falla.
        self.interprete = Interprete(APRENDIDAS, memoria=self.memoria,
                                     nube_permitida=config.get("ia_para_entender", True))
        if config.get("ia_para_entender", True):
            threading.Thread(target=lambda: self._voz_lista.wait() and self.interprete.preparar(),
                             daemon=True).start()
        self.cerebro = Cerebro(self.nombre, config["palabra_activacion"],
                               config["variantes_al_empezar"], self.acciones, self.avisos,
                               interprete=self.interprete, memoria=self.memoria, con_archivos=True)
        self.cerebro.conversacion = config.get("conversacion", True)
        self.contexto_pantalla = ContextoPantalla(lambda: not self.dormida) if config.get("mirar_pantalla", True) else None
        self.cerebro.contexto_pantalla = self.contexto_pantalla
        self._charlando = False   # lo último fue una charla con la IA (no dice "Un momento" cada vez)
        self._seguidas_sin_nombre = 0   # frases que ha contestado sin que digan "Nova" desde la última vez que lo dijeron
        self._dudas_sin_nombre = 0      # cuántas frases dudosas seguidas ha contestado
        threading.Thread(target=sistema.comprobar_brillo, daemon=True).start()
        pantalla.preparar()   # la accesibilidad y el OCR, listos para cuando se pida algo de la pantalla
        self.altavoz = Altavoz()
        self.sonidos = sonidos.crear() if config.get("sonidos", True) else {}
        self.oido = Oido(MODELO_VOSK, config["microfono"])
        self.oido.basta_con = self.orden_completa
        self.detector = (DetectorDeParar(self.oido.modelo, self.oido.tasa)
                         if config.get("cortar_con_la_voz", True) else None)
        self.transcriptor = None
        self.oido_nvidia = cargar_oido_nvidia(config)
        self.cerebro.oido_para_video = lambda: self.transcriptor
        self._transcriptor_listo = threading.Event()
        self.dictado = TranscriptorDeDictado(config, self.acciones)
        self.esfera = cargar_esfera(config, self)
        self.conversando_hasta = 0.0
        self.dormida = False  # "Nova, apágate": como apagada hasta que la llamen (ver dormir())
        self._preciso = None  # lo que oyó Whisper en la última frase (None si no se usó)
        self._audio = None    # el audio de la última frase (para guardarlo con el registro)
        self._avisada = False  # si ya sonó el aviso de que la han oído en esta frase
        self._pulsada = False  # si han hecho clic en la esfera
        self._especulado = None         # repaso con Whisper adelantado, mientras aún se habla
        self._especulado_actual = None  # el de arriba, ya cerrado para la frase que se está mirando
        self._a_medias = None           # (frase que se quedó a medias, hasta cuándo se espera a que siga)
        self._ya_esperada = None        # la frase a medias que ya esperó y no siguió: se atiende tal cual
        # Otros idiomas (idiomas.py): Nova piensa en español; si le hablan en otro idioma, traduce lo que oye al
        # español y lo que dice al idioma de quien habla, y lo dice con su voz en ese idioma.
        self.idioma = "es"              # en el que le han hablado la última vez: contesta en ese
        self._idioma_oido = "es"        # el de la última frase repasada con Whisper
        self._oido_original = ""        # lo que oyó Whisper, sin traducir (para el registro)
        self.traductor = Traductor(TRADUCCIONES, contexto=CONTEXTO)
        self._ultimo_uso = time.monotonic()   # la última vez que se usó Whisper o la voz (ver EJERCICIO_CADA)
        self._desde = time.monotonic()        # cuándo acabó de hablar quien le habla (para el registro)
        try:
            REGISTRO.write_text("", encoding="utf-8")
        except OSError:
            pass

    def _cargar_voz(self):
        c = self.config
        try:
            self._voz = Voz(c["voz"], c["velocidad"], c["tono"], c.get("imitar_voz"))
        except Exception as error:
            print(f"\n  (No he podido cargar la voz {c['voz']}: {error}. Uso una de Windows.)")
            self._voz = Voz("Pablo")
        finally:
            self._voz_lista.set()
        print(f"\r  Voz: {self._voz.nombre}", flush=True)
        # La voz inglesa (el idioma que va primero después del español) se prepara ya, para que la primera
        # respuesta en inglés no espere unos 5 s. Un poco después, para no frenar el arranque de la IA.
        if "en" in c.get("idiomas", ["es"]):
            time.sleep(ESPERA_VOZ_INGLESA)
            self._voz.preparar_idioma("en")

    def _cargar_oido_preciso(self):
        try:
            self.transcriptor = cargar_transcriptor(self.config, acciones=self.acciones)
            print(f"\r  Transcriptor preciso: {'Whisper' if self.transcriptor else 'no (solo Vosk)'}", flush=True)
        finally:
            self._transcriptor_listo.set()
        if self.config.get("mantener_en_memoria", True):
            threading.Thread(target=self._mantener_en_memoria, name="mantener en memoria", daemon=True).start()

    def _cargar_modelos(self):
        threading.Thread(target=self._cargar_voz, name="voz", daemon=True).start()
        threading.Thread(target=self._cargar_oido_preciso, name="oído preciso", daemon=True).start()

    def _arranque_listo(self):
        return self._voz_lista.is_set() and self._transcriptor_listo.is_set()

    @property
    def voz(self):
        """Usa la voz de respaldo de Piper mientras se carga la habitual."""
        return self._voz if self._voz_lista.is_set() and self._voz is not None else Voz("davefx")

    def _mantener_en_memoria(self):
        """Ver EJERCICIO_CADA. La primera vez, nada más cargar: así la primera frase no estrena Whisper.
        Mientras la usan no hace falta (ya están en la RAM); y si alguien está hablando, espera, para que
        Whisper esté libre para esa frase."""
        primera = True
        while True:
            if not primera:
                time.sleep(EJERCICIO_CADA / 4)
                if time.monotonic() - self._ultimo_uso < EJERCICIO_CADA or self.conversando_hasta:
                    continue
                sonido = self.oido.voz
                time.sleep(0.3)
                if self.oido.voz != sonido:
                    continue
            primera = False
            try:
                for transcriptor in (self.transcriptor, self.dictado.modelo):
                    if transcriptor is not None:
                        transcriptor.mantener()
                if self._voz_lista.is_set():
                    self._voz.mantener()
            except Exception:
                pass
            self._ultimo_uso = time.monotonic()

    # --- Esfera y sonidos --------------------------------------------------

    def poner_estado(self, estado):
        if self.esfera is not None:
            self.esfera.estado = estado

    def estado_tranquilo(self):
        """Escuchando si está en una conversación; en reposo si espera su nombre."""
        self.poner_estado("escuchando" if self.conversando_hasta else "reposo")

    def sonar(self, nombre):
        if nombre in self.sonidos:
            self.altavoz.reproducir(self.sonidos[nombre])

    def al_pulsar_esfera(self):
        # Llega desde el hilo de la esfera: solo se apunta y lo atiende el bucle principal.
        self._pulsada = True

    def sacar_ventana(self):
        """La han llamado: pone delante la ventana negra, para ver que lo ha oído (se quita con
        «ventana_negra_al_llamarla» en config.json). En otro hilo, para que Nova no espere ni un momento."""
        if self.config.get("ventana_negra_al_llamarla", True):
            threading.Thread(target=sistema.sacar_ventana_de_nova, name="sacar ventana", daemon=True).start()

    def mostrar_llamada(self):
        self.poner_estado("escuchando")
        self.sacar_ventana()
        self.sonar("escucho")

    # --- Hablar -----------------------------------------------------------

    def decir(self, texto, gestionar_detector=True, *, leer_con_magpie=False):
        """Habla sin dejar de escuchar. Devuelve True si la han mandado callar.

        Prepara la voz en otro hilo y la va diciendo según sale, a trozos: no espera a tener la frase entera
        (con la voz clonada, crear una frase nueva tarda de 1 a 4 s; el primer trozo sale en unos 0,2 s).
        """
        mostrar_parcial("")
        self._ultimo_uso = time.monotonic()
        if texto != "Un momento.":
            self.cerebro.ultimo_dicho = texto     # para "repite" o "¿qué has dicho?" (en español: así piensa)
        idioma = self.idioma
        if idioma != "es":
            # Le han hablado en otro idioma: lo dice en ese (si no se puede traducir, mejor en español que callarse)
            traducido = self.traductor.desde_espanol(texto, idioma)
            texto, idioma = (traducido, idioma) if traducido else (texto, "es")
        print(f"\r  {self.nombre}: {texto}", flush=True)
        listas = queue.Queue()
        callar = threading.Event()
        pausa = np.zeros(int(PAUSA_ENTRE_FRASES * TASA_ALTAVOZ), dtype=np.float32)

        def preparar():
            if texto == AVISO_DE_CARGA and idioma == "es":
                try:
                    listas.put(wav_a_muestras(AUDIO_DE_CARGA.read_bytes()))
                except (OSError, EOFError, ValueError, wave.Error):
                    pass  # si falta el aviso grabado, lo lee con la voz disponible
                else:
                    listas.put(None)
                    return
            try:
                voz = self.voz
            except Exception as error:
                print(f"\r  (No he podido abrir la voz: {error})", flush=True)
                listas.put(None)
                return
            if leer_con_magpie:
                try:
                    for muestras, tasa in voz.trozos_respuesta(texto, parar=callar, idioma=idioma,
                                                               permitir_nube=True):
                        listas.put(muestras)
                except Exception:
                    print("\r  (No se pudo completar la lectura con Magpie.)", flush=True)
                finally:
                    listas.put(None)
                return
            for indice, frase in enumerate(partir_en_frases(texto) or [texto]):
                if callar.is_set():
                    break
                if indice:
                    listas.put(pausa)
                remuestreo = None
                try:
                    for muestras, tasa in voz.trozos(frase, parar=callar, idioma=idioma):
                        remuestreo = remuestreo or Remuestreo(tasa)
                        listas.put(remuestreo(muestras))
                except Exception as error:
                    print(f"\r  (No he podido decir «{frase}»: {error})", flush=True)
            listas.put(None)

        self.oido.reanudar()  # empieza un turno limpio antes de hablar
        threading.Thread(target=preparar, daemon=True).start()
        if gestionar_detector and self.detector is not None:
            self.detector.empezar(idioma)       # en inglés también entiende "Nova, stop"
        if gestionar_detector:
            self._pulsada = False
        self.poner_estado("hablando")
        cortada = self._hablar_hasta_el_final(listas)
        callar.set()
        if gestionar_detector and self.detector is not None:
            self.detector.terminar()
        if cortada:
            print("\r  (Interrumpida. Le escucho)", flush=True)
            self.sonar("corte")
        self.estado_tranquilo()
        return cortada

    def _hablar_hasta_el_final(self, listas):
        """Va poniendo la voz según llega (toda en una misma pista, que va creciendo) y vigila si le piden
        que se calle."""
        pista = None
        pendiente = True            # queda voz por llegar
        guardada = []               # la que ha llegado antes de empezar a sonar
        while pendiente or (pista is not None and not pista.terminada.is_set()):
            while pendiente:
                try:
                    audio = listas.get_nowait()
                except queue.Empty:
                    break
                if audio is None:
                    pendiente = False
                elif pista is None:
                    guardada.append(audio)
                else:
                    self.altavoz.alargar(pista, audio)
            if pista is None and guardada and (
                    not pendiente or sum(map(len, guardada)) >= VOZ_POR_DELANTE * TASA_ALTAVOZ):
                pista = self.altavoz.reproducir(np.concatenate(guardada), es_voz=True, abierta=True)
                guardada = []
            if pista is not None and not pendiente:
                self.altavoz.cerrar_pista(pista)
            # Mientras aún no suena nada, se mira más a menudo si ha llegado la voz
            bloque = self.oido.bloque(0.05 if pista is not None else 0.01)
            if bloque is not None and pista is not None and pista.terminada.is_set() and not self._pulsada:
                # La voz terminó mientras esperábamos al micrófono. Puede ser ya su respuesta.
                self.oido.devolver_bloque(bloque)
                break
            cortada = self._pulsada
            if not cortada and bloque is not None and self.detector is not None:
                cortada = self.detector.oir(bloque, self.altavoz.nivel_reciente())
            if cortada:
                self._pulsada = False
                self.altavoz.cortar_voz()
                if pista is not None:
                    pista.terminada.wait(0.5)
                return True
        return False

    # --- Entender ---------------------------------------------------------

    def repasar(self, frase):
        """Pasa la frase por el transcriptor preciso. Devuelve el texto o "".

        Si ya se había adelantado el repaso mientras aún se hablaba (ver _adelantar_repaso)
        y desde entonces no se dijo nada más, se queda con ese resultado en vez de repetirlo.
        (Antes se miraba que Vosk acabara con el mismo texto, pero al cerrar la frase Vosk a menudo
        la retoca: 1 de cada 4 veces se repetía el repaso sin hacer falta, casi 1 s más de espera.)
        """
        if self.transcriptor is None:
            return frase.texto
        mostrar_parcial("(un momento...)")
        self.poner_estado("pensando")
        especulado = self._especulado_actual
        confirmar_nombre = nombre_en_medio(self.cerebro, frase.texto)
        vosk, confianzas = ("", ()) if confirmar_nombre else (frase.texto, frase.confianzas)
        # Solo vale si no se dijo nada más después: aunque Vosk acabe con el mismo texto, si se siguió hablando
        # ("busca trenes"... "a Vigo") el audio del adelanto no lo tiene todo. Se mira si sonó algo (voz), no si
        # Vosk retocó el texto: Vosk escribe la última palabra con retraso, ya en silencio, y con el Whisper
        # turbo (2 s) eso tiraba 11 de cada 36 adelantos que sí tenían la frase entera.
        if (especulado is not None and especulado["voz"] == frase.voz
                and (not confirmar_nombre or nombre_en_medio(self.cerebro, especulado["parcial"]))):
            especulado["listo"].wait()
            oido = especulado["resultado"]
            original, idioma = oido.get("original", ""), oido.get("idioma", "es")
            if not original or (vosk and negaciones(original) != negaciones(vosk)):
                # El Vosk final puede recuperar una negación ausente del audio adelantado.
                oido = self._oir_con_whisper(frase.audio, vosk, confianzas, usar_nvidia=False)
                original, idioma = oido.get("original", ""), oido.get("idioma", "es")
            elif idioma != "es":
                from transcriptor import revisar_idioma
                if revisar_idioma(original, idioma, self.idioma, vosk, confianzas):
                    oido = self._oir_con_whisper(frase.audio, vosk, confianzas, usar_nvidia=False)
                    original, idioma = oido.get("original", ""), oido.get("idioma", "es")
            if idioma == "es" and original and not oido.get("nvidia"):
                from transcriptor import ajustar_espanol
                original = ajustar_espanol(original, vosk, confianzas)
        else:
            oido = self._oir_con_whisper(frase.audio, vosk, confianzas,
                                         usar_nvidia=self._permite_oido_nvidia(frase.texto))
            original, idioma = oido.get("original", ""), oido.get("idioma", "es")
        self._de_nvidia = bool(oido.get("nvidia"))
        self._oido_original = original
        self._idioma_oido = idioma
        self._preciso = original
        if original and idioma != "es" and (not confirmar_nombre or self.cerebro.palabra in normalizar(original).split()):
            if self._voz_lista.is_set():
                self.voz.preparar_idioma(idioma)
            self._preciso = self.traductor.a_espanol(original, idioma) or original
        self.estado_tranquilo()
        return self._preciso

    def _oir_con_whisper(self, audio, vosk="", confianzas=(), *, usar_nvidia=False):
        """Repasa el audio. La traducción se hace cuando se usa lo oído."""
        texto = self._oir_con_nvidia(audio) if usar_nvidia else None
        if texto and (not vosk or negaciones(texto) == negaciones(vosk)):
            return {"texto": texto, "idioma": "es", "original": texto, "nvidia": True}
        self._ultimo_uso = time.monotonic()
        original, idioma = self.transcriptor.transcribir_con_idioma(
            audio, self.oido.tasa, actual=self.idioma, vosk=vosk, confianzas=confianzas)
        return {"texto": original, "idioma": idioma, "original": original}

    def _oir_con_nvidia(self, audio):
        """Lo que oye NVIDIA (unas décimas), o None para que lo haga Whisper. Dormida o hablando en otro idioma no
        se manda nada. Si aún no la han llamado y NVIDIA no oye su nombre, Whisper da una segunda opinión: así no
        se pierde un "Nova" que NVIDIA escribe de otra forma."""
        if self.oido_nvidia is None or self.dormida or self.idioma != "es":
            return None
        texto = self.oido_nvidia.transcribir(audio, self.oido.tasa)
        if texto and not self.conversando_hasta:
            llamada = self.cerebro.detectar_activacion(texto)
            if llamada is None or not llamada.seguro:
                return None
        return texto

    def _permite_oido_nvidia(self, texto):
        if (self.oido_nvidia is None or self.dormida or self.idioma != "es"
                or not self.oido_nvidia.activo()):
            return False
        llamada = self.cerebro.detectar_activacion(texto)
        return bool(self.conversando_hasta or (llamada and llamada.seguro))

    def _merece_adelantar(self, parcial):
        """Si esta frase a medias pinta tal que comando_de acabará llamando a repasar():
        que vaya dirigida a Nova y que Vosk no la tenga ya clara. Así no se gasta CPU de
        más repasando con Whisper órdenes que de todos modos no iban a necesitarlo."""
        if nombre_en_medio(self.cerebro, parcial):
            return True
        activacion = self.cerebro.detectar_activacion(parcial)
        if activacion is not None:
            comando = activacion.comando
        elif self.conversando_hasta:
            comando = normalizar(parcial)
        else:
            # "nueva" a secas no hace falta repasarlo (ver NOMBRE_MAL_OIDO)
            return self.cerebro.quizas_llamada(parcial) and normalizar(parcial) not in NOMBRE_MAL_OIDO
        return bool(comando) and not self.cerebro.interpretar(comando).fiable

    def _adelantar_repaso(self, parcial):
        """En cuanto hay un silencio corto en una frase que puede ir para Nova, empieza ya
        a repasarla con Whisper en segundo plano, sin esperar a que Vosk la cierre del todo.

        Vosk solo cierra la frase tras 1 a 1,5 s de silencio; el repaso con Whisper tarda
        0,8 a 0,9 s más. Empezándolo en el silencio corto (0,3 s) suele terminar antes de
        que Vosk cierre, así que ahorra hasta 1 s en búsquedas y demás órdenes que Vosk
        no entiende solo (ver "Ideas para que sea más rápida" en Tecnología.md).

        Si después de esa pausa se sigue hablando, en la siguiente pausa se vuelve a adelantar con todo lo
        dicho (cuando haya terminado el anterior, para no repasar dos a la vez).
        """
        anterior = self._especulado
        if anterior is not None and (anterior["voz"] == self.oido.voz or not anterior["listo"].is_set()):
            return
        if self.transcriptor is None or not self.oido.pausada or not self._merece_adelantar(parcial):
            return
        if self._permite_oido_nvidia(parcial):
            return  # El oído remoto solo recibe la frase al cerrarse; evita repasar dos veces.
        audio = self.oido.audio_parcial()
        if len(audio) < int(0.3 * self.oido.tasa) * 2:
            return
        resultado = {}
        listo = threading.Event()

        def trabajar():
            try:
                testigo = "" if nombre_en_medio(self.cerebro, parcial) else parcial
                resultado.update(self._oir_con_whisper(audio, testigo, usar_nvidia=False))
            except Exception:
                resultado["texto"] = ""
            listo.set()

        self._especulado = {"parcial": normalizar(parcial), "voz": self.oido.voz,
                            "listo": listo, "resultado": resultado}
        threading.Thread(target=trabajar, daemon=True).start()

    def vosk_seguro(self, frase, comando):
        """True si Vosk ha oído con mucha seguridad todas las palabras de una orden
        que entiende (por ejemplo, una búsqueda), así que no hace falta repasarla."""
        palabras = comando.split()
        if not palabras or len(frase.confianzas) < len(palabras):
            return False
        respuesta = self.cerebro.interpretar(comando)
        if not respuesta.entendida or respuesta.al_contestar is not None or respuesta.dictado:
            return False      # al dictar hacen falta los signos y las mayúsculas de Whisper
        return min(frase.confianzas[-len(palabras):]) >= CONFIANZA_VOSK

    def orden_completa(self, parcial):
        """Para el oído: True si lo que lleva oído ya es una orden clara y completa,
        así que no hace falta esperar a que pase más rato en silencio."""
        if A_MEDIAS.search(normalizar(parcial)):
            return False
        if nombre_en_medio(self.cerebro, parcial) or A_MEDIAS.search(normalizar(parcial)):
            return False
        activacion = self.cerebro.detectar_activacion(parcial)
        if activacion is not None:
            comando = activacion.comando
        elif self.conversando_hasta:
            comando = normalizar(parcial)
        elif normalizar(parcial) in NOMBRE_MAL_OIDO and variante_suelta(self.cerebro, parcial):
            return SILENCIO_SOLO_EL_NOMBRE      # "nueva" a secas: es "Nova" (ver NOMBRE_MAL_OIDO)
        else:
            return False
        if not comando:
            # "Nova" a secas, oído con claridad: puede que siga hablando, así que pide algo más de silencio
            return SILENCIO_SOLO_EL_NOMBRE if activacion is not None and activacion.seguro else False
        respuesta = self.cerebro.interpretar(comando)
        if not (respuesta.fiable and respuesta.entendida and respuesta.al_contestar is None):
            return False
        # "baja el volumen..." puede seguir con "...al 30": entonces pide algo más de silencio
        return SILENCIO_SI_PUEDE_SEGUIR if respuesta.puede_seguir else True

    def la_llaman(self, parcial):
        """True si en lo que va oyendo ya se nota que la están llamando."""
        if nombre_en_medio(self.cerebro, parcial):
            return False
        if normalizar(parcial) in NOMBRE_MAL_OIDO and variante_suelta(self.cerebro, parcial):
            return True
        activacion = self.cerebro.detectar_activacion(parcial)
        return activacion is not None and (activacion.seguro or self.cerebro.entiende(activacion.comando))

    def queda_a_medias(self, frase, conversando):
        """True si la frase va para Nova pero se ha quedado a medias: "Nova, busca un PDF que se llama..." (quien
        habla se ha parado a pensar). Si ya es una orden clara tal cual ("Nova, para"), no: se atiende ya."""
        if nombre_en_medio(self.cerebro, frase.texto):
            return False
        oido = frase.texto
        especulado = self._especulado_actual
        repaso = ""
        if especulado is not None and especulado["voz"] == frase.voz and especulado["listo"].is_set():
            repaso = especulado["resultado"].get("texto") or ""
            if not A_MEDIAS.search(normalizar(oido)):
                oido = repaso or oido
        if not (oido.rstrip().endswith(("...", "…")) or A_MEDIAS.search(normalizar(oido))):
            return False
        activacion = self.cerebro.detectar_activacion(oido)
        if activacion is None and (llamada := self.cerebro.detectar_activacion(repaso)) and llamada.seguro:
            activacion = llamada
        activacion = activacion or self.cerebro.detectar_activacion(frase.texto)
        if activacion is not None:
            comando = activacion.comando
        elif conversando or self.cerebro.quizas_llamada(oido):
            comando = normalizar(oido)
            if conversando and self.a_quien_va(oido, comando) != "nova":
                return False
        else:
            return False
        if not comando:
            return False
        respuesta = self.cerebro.interpretar(comando)
        return not (respuesta.fiable and respuesta.entendida)

    def _a_medias_vencida(self):
        """La frase que se quedó a medias, si ya pasó el rato de esperar a que siguiera (o None)."""
        if self._a_medias is None or time.monotonic() < self._a_medias[1]:
            return None
        frase, self._a_medias = self._a_medias[0], None
        self._ya_esperada = frase
        return frase

    def repasar_dictado(self, frase, oido, comando):
        """Al dictar importa cada palabra: si la frase se repasó con el Whisper rápido,
        la vuelve a pasar por el más preciso. Devuelve (texto oído, comando)."""
        # Si la frase la escribió NVIDIA, al dictar la repite Whisper, que pone mejor los signos y las mayúsculas
        modelo = self.dictado.modelo or (self.transcriptor if self._de_nvidia else None)
        if modelo is None or not self.cerebro.interpretar(comando).dictado:
            return oido, comando
        mostrar_parcial("(escribiendo con cuidado...)")
        self.poner_estado("pensando")
        texto, _ = modelo.transcribir_con_idioma(frase.audio, self.oido.tasa, actual="es",
                                                 vosk=frase.texto, confianzas=frase.confianzas)
        self.estado_tranquilo()
        if not texto:
            return oido, comando
        activacion = self.cerebro.detectar_activacion(texto)
        nuevo = activacion.comando if activacion else normalizar(texto)
        if not self.cerebro.interpretar(nuevo).dictado:
            return oido, comando        # el preciso ha entendido otra cosa: mejor no fiarse
        self._preciso = texto
        self._de_nvidia = False
        return texto, nuevo

    def elegir(self, texto, comando, preciso, comando_preciso):
        """Permite rescatar una orden de Vosk cuando el repaso local no la haya entendido."""
        if (not self._de_nvidia and negaciones(comando_preciso) == negaciones(comando)
                and self.cerebro.prefiere_rapido(comando_preciso, comando)):
            return texto, comando
        return preciso, comando_preciso

    def comando_de(self, frase, conversando):
        """Decide si la frase va dirigida a Nova. Devuelve (texto oído, comando) o None."""
        texto = frase.texto
        if nombre_en_medio(self.cerebro, texto):
            if self.transcriptor is None:
                return None
            preciso = self.repasar(frase)
            if self.cerebro.palabra not in normalizar(self._oido_original).split():
                return None
            confirmada = self.cerebro.detectar_activacion(preciso)
            return (preciso, confirmada.comando) if confirmada else None
        if variante_suelta(self.cerebro, texto):
            if normalizar(texto) in NOMBRE_MAL_OIDO:
                return texto, ""
            if self.transcriptor is not None:
                preciso = self.repasar(frase)
                if not preciso:
                    return texto, ""
                confirmada = self.cerebro.detectar_activacion(preciso)
                if confirmada:
                    return preciso, confirmada.comando
                return (preciso, normalizar(preciso)) if conversando else None
        if conversando:
            activacion = self.cerebro.detectar_activacion(texto)
            comando = activacion.comando if activacion else normalizar(texto)
            if not comando or self.cerebro.interpretar(comando).fiable or self.vosk_seguro(frase, comando):
                return texto, comando
            preciso = self.repasar(frase)
            if not preciso:
                return None  # solo era ruido
            repasada = self.cerebro.detectar_activacion(preciso)
            return self.elegir(texto, comando, preciso,
                               repasada.comando if repasada else normalizar(preciso))

        # Esperando a que la llamen
        activacion = self.cerebro.detectar_activacion(texto)
        if activacion and activacion.seguro and not activacion.comando:
            return texto, ""                                   # "Nova" a secas
        if activacion and activacion.comando and self.cerebro.interpretar(activacion.comando).fiable:
            return texto, activacion.comando                   # orden clara: respuesta rápida
        if activacion and activacion.seguro and self.vosk_seguro(frase, activacion.comando):
            return texto, activacion.comando                   # búsqueda oída con claridad
        if not (activacion or self.cerebro.quizas_llamada(texto)):
            return None                                        # no hablaban con Nova
        preciso = self.repasar(frase)
        repasada = self.cerebro.detectar_activacion(preciso) if preciso else None
        if repasada:
            if activacion:
                return self.elegir(texto, activacion.comando, preciso, repasada.comando)
            return preciso, repasada.comando
        if activacion and activacion.seguro:                   # Vosk oyó "nova" con claridad
            if not preciso:
                return texto, activacion.comando
            return self.elegir(texto, activacion.comando, preciso, normalizar(preciso))
        return None

    def a_quien_va(self, oido, comando):
        """A quién va una frase dicha sin «Nova» en mitad de la conversación (ver conversacion.py):
        "nova" (seguro que a ella: "¿cómo te sientes?", "búscalo", la contestación a un "Dígame"), "otro" (a otra
        persona, "Mamá, ¿vienes?", o un "vale" suelto) o "duda" ("hoy he ido al gimnasio")."""
        destino = a_quien(oido, self.cerebro.ultimo_dicho)
        if destino == "duda" and self.cerebro.parece_para_nova(comando):
            return "nova"                   # "dale a redactar"
        return destino

    def contestar_sin_nombre(self, frase, comando, destino):
        """Comprueba los límites de la conversación antes de responder o ejecutar una orden."""
        motivo = None
        if destino == "otro":
            motivo = "va para otra persona"
        elif self._seguidas_sin_nombre >= MAX_SIN_NOMBRE:
            motivo = "ya van muchas frases seguidas sin decirlo"
        elif destino == "duda" and self._dudas_sin_nombre >= MAX_DUDAS_SIN_NOMBRE:
            motivo = "ya van muchas frases dudosas seguidas"
        elif destino == "duda" and sistema.suena_algo(0.25):
            motivo = "suena algo en el ordenador"
        if motivo is None:
            return True
        self.anotar(frase.texto, f"-> «{comando}» sin «Nova» y {motivo}: se calla")
        if motivo == "suena algo en el ordenador":
            self.estado_tranquilo()          # sigue escuchando: si le hablan a ella, contestará
        else:
            self.terminar_conversacion()     # habla con otro, o puede ser una tele: deja de escuchar (suena "fin")
        return False

    def pensar_con_ia(self, comando, solo_charla=False):
        """Una frase que no entiende: se la pregunta a la IA gratis (unos 4 s) mientras dice «Un momento».
        Devuelve la Respuesta ("¿Quiere que baje el brillo?", con su "sí" pendiente) o None.
        solo_charla=True: solo vale si la IA contesta ella misma ("¿qué significa especial?")."""
        if not self.cerebro.puede_pensar():
            return None
        resultado = {}
        cancelar = threading.Event()
        frase = self.cerebro.frase_para_ia(comando)

        def pensar():
            try:
                resultado["eleccion"] = self.interprete.entender(frase, cancelar)
            except Exception:
                resultado["eleccion"] = None
        hilo = threading.Thread(target=pensar, name="pensar", daemon=True)
        hilo.start()
        mostrar_parcial("(pensando...)")
        # En mitad de una charla, decir "Un momento" cada vez cansa: basta con la esfera pensando
        if self.detector is not None:
            self.detector.empezar(self.idioma)
        try:
            if not self._charlando and self.decir("Un momento.", gestionar_detector=False):
                cancelar.set()
                return Respuesta("Como desee.")
            self.poner_estado("pensando")
            while hilo.is_alive() and not self._pulsada:
                bloque = self.oido.bloque(0.05)
                if bloque is not None and self.detector is not None and self.detector.oir(bloque, self.altavoz.nivel_reciente()):
                    cancelar.set()
                    break
            if self._pulsada or cancelar.is_set():
                cancelar.set()
                self._pulsada = False
                return Respuesta("Como desee.")
        finally:
            if self.detector is not None:
                self.detector.terminar()
            self.estado_tranquilo()
        respuesta = self.cerebro.resolver_eleccion_ia(comando, frase, resultado.get("eleccion"), solo_charla)
        if respuesta is not None and respuesta.si_acepta is not None:
            self.cerebro.queda_pendiente(respuesta)
        return respuesta

    # --- Registro ---------------------------------------------------------

    def anotar(self, vosk, que_paso):
        """Apunta en registro.txt lo que oyó cada parte, para ver por qué no entendió algo.

        Solo lo que va dirigido a Nova (o lo que se repasó por si lo era). Se borra al arrancar.
        """
        repaso = "-" if self._preciso is None else f"«{self._preciso}»"
        if self._preciso is not None and self._idioma_oido != "es":
            repaso = f"[{self._idioma_oido}] «{self._oido_original}» = {repaso}"
        motor = "Parakeet" if self._preciso is not None and self._de_nvidia else "Whisper"
        # Cuánto pasó desde que se cerró la frase hasta tener la respuesta (Whisper, la IA, hacer la orden...)
        tardo = f"  ({time.monotonic() - self._desde:.1f} s)".replace(".", ",")
        linea = f"{time.strftime('%H:%M:%S')}  Vosk: «{vosk}»  {motor}: {repaso}  {que_paso}{tardo}\n"
        try:
            with open(REGISTRO, "a", encoding="utf-8") as f:
                f.write(linea)
        except OSError:
            pass
        self.guardar_frase(linea)

    def guardar_frase(self, linea):
        """Guarda el audio de la frase y lo que pasó en nova/frases_oidas (solo las últimas 100),
        para poder ajustar Nova a la voz real de quien la usa. Se desactiva en config.json."""
        if not self.config.get("guardar_frases") or not self._audio:
            return
        try:
            FRASES_OIDAS.mkdir(exist_ok=True)
            nombre = FRASES_OIDAS / f"{time.strftime('%Y-%m-%d_%H-%M-%S')}_{int(time.time() * 1000) % 1000:03d}"
            with wave.open(str(nombre.with_suffix(".wav")), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(self.oido.tasa)
                w.writeframes(self._audio)
            nombre.with_suffix(".txt").write_text(linea, encoding="utf-8")
            for vieja in sorted(FRASES_OIDAS.glob("*.wav"))[:-MAX_FRASES_GUARDADAS]:
                vieja.unlink(missing_ok=True)
                vieja.with_suffix(".txt").unlink(missing_ok=True)
        except OSError:
            pass

    # --- Bucle principal --------------------------------------------------

    def seguir_conversando(self):
        self.conversando_hasta = time.monotonic() + self.config["segundos_de_conversacion"]
        self.estado_tranquilo()

    def terminar_conversacion(self, aviso=True):
        self.conversando_hasta = 0.0
        self._charlando = False
        self._seguidas_sin_nombre = self._dudas_sin_nombre = 0
        self._a_medias = self._ya_esperada = None
        self.cerebro.olvidar_pendiente()
        self.estado_tranquilo()
        if aviso:
            self.sonar("fin")
            mostrar_parcial("")
            print(f"\r  (Diga «{self.nombre}» para volver a llamarme)")

    def dormir(self):
        """«Nova, apágate»: no se cierra (si no, no podría oír su nombre), pero se queda como apagada:
        sin esfera, sin la IA cargada (devuelve unos 3 GB de memoria) y esperando solo a que digan «Nova».
        Las alarmas y los recordatorios siguen sonando."""
        self.terminar_conversacion(aviso=False)
        self.dormida = True
        if self.contexto_pantalla is not None:
            self.contexto_pantalla.olvidar()
        threading.Thread(target=self.interprete.soltar, name="soltar ia", daemon=True).start()
        print(f"\r  (Dormida: diga «{self.nombre}» para despertarla)", flush=True)

    def despertar(self):
        """La han llamado mientras dormía: vuelve a preparar la IA (tarda unos 20 a 30 s; mientras,
        las órdenes de siempre funcionan igual)."""
        self.dormida = False
        print("\r  (Despierta)", flush=True)
        if self.config.get("ia_para_entender", True):
            self.interprete.preparar()

    def avisar(self, aviso):
        """Ha llegado la hora de una alarma, un temporizador o un recordatorio."""
        mostrar_parcial("")
        if "aviso" in self.sonidos:
            self.poner_estado("escuchando")
            self.altavoz.reproducir(self.sonidos["aviso"]).terminada.wait(4)
        self.decir(aviso.frase(datetime.now()))
        self.cerebro.ha_sonado(aviso)  # para poder posponerlo: "pospón la alarma", "cinco minutos más"
        self.seguir_conversando()     # para poder contestarle ("gracias", "pon otro de 5 minutos"...)

    def hacer(self, respuesta):
        """Hace lo que pide la respuesta. Devuelve lo que hay que decir."""
        if not respuesta.accion:
            return respuesta.texto
        self.poner_estado("pensando")
        try:
            resultado = self._hacer_largo(respuesta) if respuesta.al_cortar else respuesta.accion()
        except NoSePuede as motivo:
            return str(motivo)
        except Exception:
            return "Lo siento, no he podido hacerlo."
        finally:
            self.estado_tranquilo()
        if isinstance(resultado, Respuesta):
            # Ha terminado preguntando algo ("¿Lo pulso?"): queda pendiente el "sí" o la contestación
            self.cerebro.queda_pendiente(resultado)
            return resultado.texto
        return resultado if isinstance(resultado, str) else respuesta.texto

    def _hacer_mientras_habla(self, respuesta):
        """Prepara la acción (buscar el vídeo) mientras dice `antes`, y la hace al acabar de decirlo.
        Si la cortan mientras lo dice («Nova, para»), no la hace ni espera a que acabe la preparación."""
        ejecutor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="preparar accion")
        preparacion = ejecutor.submit(respuesta.preparar_accion)
        ejecutor.shutdown(wait=False)
        if self.decir(respuesta.antes):
            return "", True
        return self.hacer(replace(respuesta, texto="", accion=lambda: preparacion.result()())), False

    def _hacer_largo(self, respuesta):
        """Una acción que tarda (una tarea entera): va en otro hilo y, mientras, se puede cortar con
        «Nova, para» o con un clic en la esfera. Devuelve lo que devuelva la acción."""
        final = {}

        def hacer():
            try:
                final["resultado"] = respuesta.accion()
            except Exception as error:
                final["error"] = error

        hilo = threading.Thread(target=hacer, name="tarea", daemon=True)
        hilo.start()
        if respuesta.antes and self.decir(respuesta.antes):
            return respuesta.al_cortar()          # la han mandado callar mientras lo decía: lo deja
        self.poner_estado("pensando")
        if self.detector is not None:
            self.detector.empezar(self.idioma)
        self._pulsada = False
        try:
            while hilo.is_alive():
                bloque = self.oido.bloque(0.05)
                if self._pulsada or (bloque is not None and self.detector is not None
                                     and self.detector.oir(bloque, self.altavoz.nivel_reciente())):
                    self._pulsada = False
                    mostrar_parcial("")
                    print("\r  (Tarea cortada)", flush=True)
                    self.sonar("corte")
                    return respuesta.al_cortar()   # el hilo se entera y no hace nada más
        finally:
            if self.detector is not None:
                self.detector.terminar()
            self.oido.reanudar()
        if "error" in final:
            raise final["error"]
        return final.get("resultado")

    def atender_clic(self):
        """Clic en la esfera sin que esté hablando: empieza o termina la conversación."""
        self._pulsada = False
        if self.conversando_hasta:
            self.terminar_conversacion()
        else:
            self.sonar("escucho")
            self.sacar_ventana()
            mostrar_parcial("")
            print("\r  (Le escucho)", flush=True)
            self.seguir_conversando()

    def ejecutar(self):
        try:
            self.oido.iniciar()
        except Exception as error:
            print(f"\n  No he podido abrir el micrófono: {error}")
            return NO_PUDO_ARRANCAR
        if self.esfera is not None:
            self.esfera.iniciar(esperar=False)
        if self.contexto_pantalla is not None:
            self.contexto_pantalla.iniciar()
        self._cargar_modelos()
        if self.cerebro.oficina is not None:
            threading.Thread(target=self.cerebro.oficina.vigilar, name="horarios de oficina", daemon=True).start()
        saludo_pendiente = True
        silencio_desde = None
        margen_para_reconocer = 0.0
        while True:
            for aviso in self.avisos.vencidos():
                self.avisar(aviso)
            if self._pulsada:
                self.atender_clic()
            antes_del_bloque = time.monotonic()
            vencida = self._a_medias_vencida()
            evento = ("final", vencida) if vencida is not None else self.oido.escuchar()
            ahora = time.monotonic()
            if self.conversando_hasta:
                # Vosk puede tardar en escribir la primera palabra. Un sonido dentro del
                # plazo da margen para reconocerla; después solo las palabras lo prolongan.
                a_tiempo = antes_del_bloque <= self.conversando_hasta
                if evento is not None and evento[0] == "parcial":
                    if ((a_tiempo and self.oido.nivel >= 0.03)
                            or (evento[1] and (a_tiempo or antes_del_bloque <= margen_para_reconocer))):
                        margen_para_reconocer = ahora + 1.5
                if antes_del_bloque > max(self.conversando_hasta, margen_para_reconocer):
                    self.terminar_conversacion()
            if not self.conversando_hasta or (evento is not None and evento[0] == "final"):
                margen_para_reconocer = 0.0
            if evento is None:
                continue
            tipo, dato = evento
            if tipo == "parcial":
                if dato and self._a_medias is not None:
                    # Sigue hablando tras quedarse a medias: se espera a que acabe
                    self._a_medias = (self._a_medias[0], time.monotonic() + ESPERA_SI_QUEDA_A_MEDIAS)
                mostrar_parcial(dato)
                # Un sonido suave en cuanto oye su nombre, sin esperar a que acabe la frase.
                if dato and not self._avisada and not self.conversando_hasta and self.la_llaman(dato):
                    self._avisada = True
                    saludo_pendiente = False
                    self.mostrar_llamada()
                if saludo_pendiente:
                    if dato or self.oido.nivel >= 0.03 or self._a_medias or self.conversando_hasta:
                        silencio_desde = None
                    else:
                        ahora = time.monotonic()
                        silencio_desde = silencio_desde or ahora
                        if ahora - silencio_desde >= 0.5 and self._arranque_listo():
                            saludo_pendiente = False
                            self.decir(self.cerebro.saludo_inicial())
                            self.estado_tranquilo()
                self._adelantar_repaso(dato)
                continue
            self._desde = time.monotonic()
            avisada, self._avisada = self._avisada, False
            avisada = avisada or vencida is not None    # la esfera se quedó escuchando mientras esperaba
            if vencida is None:
                self._especulado_actual, self._especulado = self._especulado, None
            if not dato.texto:
                if avisada:
                    self.estado_tranquilo()
                continue

            self._preciso = None
            conversando = bool(self.conversando_hasta)
            if not conversando and not avisada and self.la_llaman(dato.texto):
                avisada = True
                saludo_pendiente = False
                self.mostrar_llamada()
            if self._a_medias is not None:
                # Si empieza una llamada nueva o habla con otra persona, la frase anterior queda sin acabar.
                if (not self.cerebro.detectar_activacion(dato.texto)
                        and a_quien(dato.texto) != "otro"):
                    dato = juntar_frases(self._a_medias[0], dato, self.oido.tasa)
                    self._especulado_actual = None   # el adelanto solo tiene la última parte
                else:
                    self.estado_tranquilo()
                self._a_medias = None
            if dato is not self._ya_esperada and self.queda_a_medias(dato, conversando):
                self._a_medias = (dato, time.monotonic() + ESPERA_SI_QUEDA_A_MEDIAS)
                if self.conversando_hasta:      # que la conversación no se acabe mientras termina la frase
                    self.conversando_hasta = max(self.conversando_hasta, time.monotonic() + 2 * ESPERA_SI_QUEDA_A_MEDIAS)
                mostrar_parcial(f"{dato.texto}...")
                self.poner_estado("escuchando")
                continue
            self._ya_esperada = None
            self._audio = dato.audio
            resultado = self.comando_de(dato, conversando)
            mostrar_parcial("")
            if resultado is None:
                if self._preciso is not None:
                    self.anotar(dato.texto, "-> ignorada")
                if avisada:
                    self.estado_tranquilo()
                continue
            oido, comando = resultado
            llamada = self.cerebro.detectar_activacion(oido) or self.cerebro.detectar_activacion(dato.texto)
            destino = None
            if not comando or llamada is not None:
                self._seguidas_sin_nombre = self._dudas_sin_nombre = 0
            elif conversando:
                destino = self.a_quien_va(oido, comando)
                if not self.contestar_sin_nombre(dato, comando, destino):
                    continue
            if not conversando and not avisada:
                self.mostrar_llamada()  # solo Whisper ha confirmado su nombre
            saludo_pendiente = False
            if self.dormida:
                self.despertar()
            # Contesta en el idioma en que le han hablado. Si se quedó con lo que oyó Vosk (que solo sabe español)
            # o no hizo falta Whisper, es español.
            otro_idioma = self._preciso is not None and oido == self._preciso and self._idioma_oido != "es"
            self.idioma = self._idioma_oido if otro_idioma else "es"
            if comando and self._preciso is not None and not otro_idioma:
                oido, comando = self.repasar_dictado(dato, oido, comando)
                mostrar_parcial("")
            print(f"\r  Usted: {self._oido_original} ({oido})" if otro_idioma else f"\r  Usted: {oido}", flush=True)

            if not comando:
                self.anotar(dato.texto, "-> solo la han llamado")
                self.decir(self.cerebro.atento() if self._arranque_listo() else AVISO_DE_CARGA)
                self.seguir_conversando()
                continue

            if not conversando and not self._arranque_listo():
                self.decir(AVISO_DE_CARGA)
            respuesta = self.cerebro.responder(comando, original=oido)
            if respuesta.indirecta and destino == "duda":
                # "Esta canción no me gusta", sin decir "Nova", en mitad de una conversación: se lo dicen a otro.
                # (Si se lo dicen a ella, "no te oigo", sí lo hace.)
                self.cerebro.olvidar_pendiente()
                self.anotar(dato.texto, f"-> «{comando}» cuenta algo y no dijo «Nova»: se calla")
                self.estado_tranquilo()
                continue
            if not respuesta.entendida and destino is None and (llamada is None or llamada.al_final):
                self.anotar(dato.texto, f"-> solo la han llamado («{comando}» no se entiende)")
                self.decir(self.cerebro.atento())
                self.seguir_conversando()
                continue
            charla = self.cerebro.conversacion and self.cerebro.puede_pensar()
            if respuesta.saber and charla:
                # La IA contesta si puede. Para buscar en Google, la persona debe pedirlo.
                respuesta = self.pensar_con_ia(comando, solo_charla=True) or respuesta
            if not respuesta.entendida and not charla:
                # Sin charla, indica cómo buscar la pregunta en la web. Las preguntas sobre Nova van primero a la IA.
                respuesta = self.cerebro.buscar_pregunta(
                    comando, original=oido, tambien_de_nova=not self.cerebro.puede_pensar()) or respuesta
            if not respuesta.entendida:
                # "Nova, la pantalla me deja ciego": la IA gratis elige la orden ("¿Quiere que baje el brillo?")
                # "Nova, ¿qué me recomiendas para cenar?": la IA contesta ella misma (charla)
                respuesta = self.pensar_con_ia(comando) or respuesta
            if not respuesta.entendida and destino == "duda":
                # Seguían charlando sin decir "Nova", no estaba claro que fuera para ella y la IA no ha contestado:
                # mejor callarse. (Si era para ella, sigue: lo busca o le pregunta qué quiere.)
                self.anotar(dato.texto, f"-> «{comando}» en mitad de una charla y la IA no contesta: se calla")
                self.estado_tranquilo()
                continue
            if not respuesta.entendida:
                respuesta = self.cerebro.buscar_pregunta(comando, original=oido) or respuesta
            if not respuesta.entendida:
                # "Nova, haz X" y no sabe: pregunta qué quiere exactamente, y ofrece intentarlo ella sola mirando la
                # pantalla (con la IA gratis). Sin la IA, solo pregunta: nunca contesta cualquier cosa.
                respuesta = self.cerebro.ofrecer_tarea(comando) or self.cerebro.preguntar_que_quiere(comando)
            if destino is not None:
                self._seguidas_sin_nombre += 1
                self._dudas_sin_nombre = self._dudas_sin_nombre + 1 if destino == "duda" else 0
            cortada = False
            antes = ""
            if respuesta.preparar_accion:
                texto, cortada = self._hacer_mientras_habla(respuesta)
                antes = respuesta.antes
            else:
                texto = self.hacer(respuesta)
            self._charlando = respuesta.charla
            if (respuesta.al_cortar and not self.cerebro.espera_algo()
                    and self.config.get("ia_para_entender", True)):
                # Una tarea entera ha usado la IA con más memoria: que vuelva a prepararse para entender frases
                self.interprete.preparar()
            dicho = " ".join(filter(None, (antes, texto)))
            self.anotar(dato.texto, f"-> orden: «{comando}»  -> Nova: «{dicho}»")
            if respuesta.leer_con_magpie:
                cortada = self.decir(texto, leer_con_magpie=True) or cortada
            elif texto or not respuesta.preparar_accion:
                cortada = self.decir(texto) or cortada

            if respuesta.salir:
                return
            if respuesta.dormir:
                self.dormir()
            elif respuesta.fin_conversacion and not cortada:
                self.terminar_conversacion(aviso=False)
            elif respuesta.fin_si_suena and not cortada and sistema.suena_algo():
                self.terminar_conversacion(aviso=False)   # hay música: que no la confunda con órdenes
            else:
                self.seguir_conversando()


def cargar_esfera(config, nova):
    """La esfera animada, si está activada en config.json."""
    if not config.get("esfera", True):
        return None
    try:
        from esfera import Esfera
        return Esfera(nivel_microfono=lambda: nova.oido.nivel, nivel_voz=lambda: nova.altavoz.nivel,
                      al_pulsar=nova.al_pulsar_esfera, aura=config.get("aura", True),
                      ocultar_en_reposo=config.get("esfera_solo_al_llamarla", True))
    except Exception as error:
        print(f"\n  (No he podido preparar la esfera: {error})")
        return None


def ya_esta_encendida():
    """True si ya hay otra Nova encendida (por ejemplo, la que arrancó sola al encender el ordenador):
    dos a la vez contestarían las dos a cada orden."""
    global _cerrojo
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    _cerrojo = kernel32.CreateMutexW(None, False, "Local\\NovaAsistenteVoz")   # se suelta solo al cerrarse
    return ctypes.get_last_error() == 183   # ERROR_ALREADY_EXISTS


def main():
    # Con --al-encender la arranca Windows al encender el ordenador (arrancar_al_encender.pyw): con la ventana
    # negra escondida hasta que la llaman, o sin ventana ("ventana_negra_al_llamarla" en config.json).
    al_encender = "--al-encender" in sys.argv
    if al_encender and sys.stdout.isatty():
        copiar_en_salida()
    config = cargar_config()
    nombre = config["nombre"]
    if ya_esta_encendida():
        print(f"\n  {nombre} ya está encendida y escuchando. Diga «{nombre}» para llamarla.")
        print(f"  Para cerrarla del todo: «{nombre}, ciérrate del todo».\n")
        sys.exit(YA_ENCENDIDA)
    sistema.poner_titulo_de_nova()   # para reconocer su ventana y no cerrarla ni escribir en ella
    print(f"\n  {nombre.upper()} · asistente por voz")
    print("  Cargando...", end="", flush=True)
    try:
        nova = Nova(config)
    except Exception as error:
        print(f"\n\n  No he podido arrancar: {error}")
        sys.exit(NO_PUDO_ARRANCAR)   # "Iniciar Nova.bat" se para para que se lea; al encender, se reintenta

    print("\r" + " " * 20 + "\r", end="")
    print(f"  Micrófono: {nova.oido.nombre_microfono}")
    print(f"  Diga «{nombre}» para llamarme; después puede seguir hablándome sin repetirlo.")
    print(f"  Para callarla mientras habla: «{nombre}, para» o un clic en la esfera.")
    print(f"  Para apagarla: «{nombre}, apágate» (se queda dormida y vuelve al llamarla).")
    print(f"  Para cerrarla del todo: «{nombre}, ciérrate del todo» o Ctrl+C.\n")
    try:
        return nova.ejecutar()
    except KeyboardInterrupt:
        print("\r  Hasta luego.")
    finally:
        if nova.contexto_pantalla is not None:
            nova.contexto_pantalla.detener()
        nova.interprete.soltar()          # devuelve la memoria de la IA gratis (unos 3 GB)
        nova.oido.detener()
        nova.altavoz.cerrar()
        if nova.esfera is not None:
            nova.esfera.cerrar()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())

"""Controlar el ordenador: ventanas, teclado, energía, pantalla, papelera e información del equipo.

Cada función decide qué decir y prepara la acción, sin hacer nada todavía: la acción la lanza
main.py después (así las pruebas pueden comprobar las respuestas sin tocar el ordenador).
"""

import re
import time

from avisos import cuando_hablado
from comun import NoSePuede, Respuesta, numero_de
from niveles import calcular
import sistema
from sistema import ALT, CTRL, MAYUS, WIN

# Atajos de teclado: nombre -> (teclas, lo que dice Nova)
ATAJOS = {
    "copiar": ((CTRL, ord("C")), "Copiado."),
    "pegar": ((CTRL, ord("V")), "Pegado."),
    "cortar": ((CTRL, ord("X")), "Cortado."),
    "deshacer": ((CTRL, ord("Z")), "Deshecho."),
    "rehacer": ((CTRL, ord("Y")), "Rehecho."),
    "seleccionar todo": ((CTRL, ord("A")), "Todo seleccionado."),
    "guardar": ((CTRL, ord("S")), "Guardando."),
    "imprimir": ((CTRL, ord("P")), "Aquí tiene la ventana para imprimir."),
    "nueva pestana": ((CTRL, ord("T")), "Nueva pestaña."),
    "cerrar pestana": ((CTRL, ord("W")), "Pestaña cerrada."),
    "recuperar pestana": ((CTRL, MAYUS, ord("T")), "Pestaña recuperada."),
    "siguiente pestana": ((CTRL, sistema.TAB), "Siguiente pestaña."),
    "pestana anterior": ((CTRL, MAYUS, sistema.TAB), "Pestaña anterior."),
    "recargar": ((sistema.F5,), "Recargando."),
    "atras": ((ALT, sistema.IZQUIERDA), "Atrás."),
    "adelante": ((ALT, sistema.DERECHA), "Adelante."),
    "pantalla completa": ((sistema.F11,), "Hecho."),
    "acercar": ((CTRL, sistema.MAS), "Más grande."),
    "alejar": ((CTRL, sistema.MENOS), "Más pequeño."),
    "zoom normal": ((CTRL, ord("0")), "Tamaño normal."),
    "bajar pagina": ((sistema.AV_PAG,), "Bajando."),
    "subir pagina": ((sistema.RE_PAG,), "Subiendo."),
    "al principio": ((CTRL, sistema.INICIO), "Al principio."),
    "al final": ((CTRL, sistema.FIN), "Al final."),
    "cambiar de ventana": ((ALT, sistema.TAB), "Hecho."),
    "minimizar todo": ((WIN, ord("M")), "Ventanas minimizadas."),
    "escritorio": ((WIN, ord("D")), "Aquí tiene el escritorio."),
    "ventana a la izquierda": ((WIN, sistema.IZQUIERDA), "Hecho."),
    "ventana a la derecha": ((WIN, sistema.DERECHA), "Hecho."),
    # Al dictar
    "nueva linea": ((MAYUS, sistema.INTRO), "Nueva línea."),   # Mayús+Intro: en los chats no envía
    "nuevo parrafo": ((sistema.INTRO,), "Nuevo párrafo."),
    "enviar": ((sistema.INTRO,), "Enviado."),
    "borrar palabra": ((CTRL, sistema.RETROCESO), "Borrada."),
    "borrar letra": ((sistema.RETROCESO,), "Borrada."),
}
# Estos no dependen de qué ventana esté delante (son de Windows, no del programa)
DE_WINDOWS = {"minimizar todo", "escritorio"}
GB = 2 ** 30


def primera_mayuscula(texto):
    for i, caracter in enumerate(texto):
        if caracter.isalpha():
            return texto[:i] + caracter.upper() + texto[i + 1:]
    return texto


def _no_en_nova(que_hacer="lo haga"):
    """Las teclas van a la ventana que está delante. Si es la de Nova, no sirve (y Ctrl+C la cerraría)."""
    if sistema.delante_es_nova():
        raise NoSePuede(f"Primero haga clic en la ventana donde quiere que {que_hacer}.")


# --- Textos para la información del equipo ------------------------------------------------

def aproximado(segundos):
    """'unas 2 horas y 10 minutos', 'una hora', 'unos 40 minutos'."""
    minutos = int(segundos // 60)
    if minutos >= 60:
        minutos = round(minutos / 10) * 10
    horas, minutos = divmod(minutos, 60)
    if not horas:
        return f"unos {minutos} minutos" if minutos > 1 else "un minuto"
    texto = "una hora" if horas == 1 else f"unas {horas} horas"
    return texto + (f" y {minutos} minutos" if minutos else "")


def texto_bateria(datos):
    if datos is None:
        return "Este ordenador no tiene batería: funciona enchufado."
    porcentaje, enchufado, segundos = datos
    if enchufado:
        if porcentaje >= 100:
            return "La batería está completa y el ordenador está enchufado."
        return f"La batería está al {porcentaje} por ciento y se está cargando."
    texto = f"Le queda un {porcentaje} por ciento de batería"
    if segundos:
        texto += f", que dan para {aproximado(segundos)}"
    if porcentaje <= 20:
        texto += ". Le recomiendo enchufarlo pronto"
    return texto + "."


def texto_espacio(lista):
    if not lista:
        return "No he podido mirar el espacio de los discos."
    partes = [f"en el disco {letra} le quedan {round(libre / GB)} gigas libres de {round(total / GB)}"
              for letra, libre, total in lista]
    texto = partes[0] if len(partes) == 1 else "; ".join(partes[:-1]) + "; y " + partes[-1]
    return primera_mayuscula(texto) + "."


def texto_nivel(que, antes, ahora, direccion=0):
    """'Volumen al 40 por ciento.', 'El volumen ya está al máximo.' (None si no se sabe a cuánto ha quedado)."""
    if ahora is None:
        return None
    if direccion and antes == ahora:
        return f"El {que} ya está al {'máximo' if direccion > 0 else 'mínimo'}."
    return f"{que.capitalize()} al {ahora} por ciento."


def texto_uso(procesador, memoria):
    texto = f"El procesador va al {procesador} por ciento y la memoria al {memoria} por ciento."
    if procesador >= 80 or memoria >= 85:
        return texto + " Va bastante cargado: si nota que va lento, cierre algún programa."
    return texto + " Todo en orden."


class Control:

    # --- Teclado -----------------------------------------------------------------

    @staticmethod
    def atajo(nombre, fin_conversacion=False):
        teclas, texto = ATAJOS[nombre]

        def accion():
            if nombre not in DE_WINDOWS:
                _no_en_nova()
            sistema.combinacion(*teclas)
        return Respuesta(texto, accion=accion, fin_conversacion=fin_conversacion)

    @staticmethod
    def pulsar(tecla):
        funcion = re.fullmatch(r"(f|efe) ?(\w+)", tecla)     # "f5", "f 5" o "efe cinco"
        if funcion and numero_de(funcion.group(2)):
            tecla = f"f{numero_de(funcion.group(2))}"
        if tecla not in sistema.TECLAS:
            return Respuesta(f"Disculpe, no conozco la tecla {tecla}.", fiable=False)
        codigo = sistema.TECLAS[tecla]

        def accion():
            _no_en_nova()
            sistema.combinacion(codigo)
        return Respuesta("Hecho.", accion=accion)

    @staticmethod
    def escribir(texto, enviar=False):
        """Escribe lo dictado donde esté el cursor (y pulsa Intro si se pide: "... y envíalo")."""
        texto = primera_mayuscula(texto.strip())

        def accion():
            _no_en_nova("escriba")
            sistema.escribir(texto)
            if enviar:
                time.sleep(0.1)
                sistema.combinacion(sistema.INTRO)
        return Respuesta("Escrito y enviado." if enviar else "Escrito.", accion=accion, fiable=False, dictado=True)

    @staticmethod
    def punto_y_aparte():
        def accion():
            _no_en_nova("escriba")
            sistema.escribir(".")
            sistema.combinacion(sistema.INTRO)
        return Respuesta("Punto y aparte.", accion=accion)

    # --- Ventanas -------------------------------------------------------------------

    @staticmethod
    def cerrar(que):
        """Cierra un programa por su nombre ("cierra Chrome")."""
        def accion():
            cerradas, en_pestana = sistema.cerrar_programa(que)
            if cerradas:
                return f"Cerrando {que}."
            if en_pestana:
                return f"{primera_mayuscula(que)} está en una pestaña del navegador. Póngala delante y dígame «cierra la pestaña»."
            raise NoSePuede(f"No veo {que} abierto.")
        # Si es un programa conocido, responde enseguida; si no, mejor repasar el nombre con Whisper.
        return Respuesta(f"Cerrando {que}.", accion=accion, fiable=que in sistema.PROGRAMAS)

    @staticmethod
    def cerrar_ventana():
        """Cierra la ventana que está delante, como con su X."""
        def accion():
            ventana = sistema.ventana_delante()
            if ventana is None:
                raise NoSePuede("No hay ninguna ventana delante que pueda cerrar.")
            sistema.cerrar_ventana(ventana)
        return Respuesta("Ventana cerrada.", accion=accion)

    @staticmethod
    def ventana_de(que, como, abrir=None):
        """La ventana de un programa por su nombre: "minimiza Chrome", "maximiza Word", "cambia a Spotify".
        como: "delante", "minimizar" o "maximizar". abrir: qué hacer si no está abierto (solo con "delante")."""
        nombre = primera_mayuscula(que)
        textos = {"delante": f"Aquí tiene {que}.", "minimizar": f"{nombre} minimizado.",
                  "maximizar": f"{nombre} maximizado."}

        def accion():
            encontradas = [hwnd for hwnd, _ in sistema.ventanas_de(que)]
            if not encontradas:
                if abrir is None:
                    raise NoSePuede(f"No veo {que} abierto.")
                respuesta = abrir()                      # no estaba abierto: lo abre
                resultado = respuesta.accion() if respuesta.accion else None
                return resultado if isinstance(resultado, str) else respuesta.texto
            if como == "minimizar":
                for hwnd in encontradas:
                    sistema.mostrar_ventana(hwnd, sistema.SW_MINIMIZAR)
                return None
            if not sistema.traer_delante(encontradas[0]):
                raise NoSePuede(f"Windows no me ha dejado poner {que} delante. Haga clic en él en la barra de tareas.")
            if como == "maximizar":
                sistema.mostrar_ventana(encontradas[0], sistema.SW_MAXIMIZAR)
        # Si es un programa conocido, responde enseguida; si no, mejor repasar el nombre con Whisper.
        return Respuesta(textos[como], accion=accion, fiable=que in sistema.PROGRAMAS)

    @staticmethod
    def ventana(maximizar):
        def accion():
            ventana = sistema.ventana_delante(tambien_nova=True)
            if ventana is None:
                raise NoSePuede("No hay ninguna ventana delante.")
            sistema.mostrar_ventana(ventana, sistema.SW_MAXIMIZAR if maximizar else sistema.SW_MINIMIZAR)
        return Respuesta("Ventana maximizada." if maximizar else "Ventana minimizada.", accion=accion)

    # --- Energía --------------------------------------------------------------------

    @staticmethod
    def apagar(momento=None, ahora=None):
        """Apagar ahora o más tarde. Siempre pregunta antes."""
        if momento is None:
            return Respuesta(
                "¿Seguro que quiere apagar el ordenador ahora?", fiable=False,
                si_acepta=Respuesta("Apagando el ordenador. Hasta pronto.",
                                    accion=lambda: sistema.en_unos_segundos(sistema.apagar)))
        cuando = cuando_hablado(momento, ahora)
        segundos = max(1, int((momento - ahora).total_seconds()))
        return Respuesta(
            f"¿Quiere que apague el ordenador {cuando}? A esa hora se cerrará todo, "
            "aunque haya algo sin guardar.", fiable=False,
            si_acepta=Respuesta(f"De acuerdo. El ordenador se apagará {cuando}. "
                                "Si cambia de idea, dígame «cancela el apagado».",
                                accion=lambda: sistema.apagar(segundos)))

    @staticmethod
    def reiniciar():
        return Respuesta("¿Seguro que quiere reiniciar el ordenador?", fiable=False,
                         si_acepta=Respuesta("Reiniciando el ordenador. Enseguida vuelvo.",
                                             accion=lambda: sistema.en_unos_segundos(sistema.reiniciar)))

    @staticmethod
    def cerrar_sesion():
        return Respuesta("¿Seguro que quiere cerrar la sesión? Se cerrarán todos sus programas.", fiable=False,
                         si_acepta=Respuesta("Cerrando la sesión. Hasta pronto.",
                                             accion=lambda: sistema.en_unos_segundos(sistema.cerrar_sesion)))

    @staticmethod
    def cancelar_apagado():
        return Respuesta("Apagado cancelado.",
                         accion=lambda: None if sistema.cancelar_apagado() else "No había ningún apagado programado.")

    @staticmethod
    def suspender():
        return Respuesta("Suspendiendo el ordenador.", fin_conversacion=True,
                         accion=lambda: sistema.en_unos_segundos(sistema.suspender, 2.5))

    @staticmethod
    def bloquear():
        return Respuesta("Bloqueando el ordenador.", accion=sistema.bloquear, fin_conversacion=True)

    # --- Volumen y brillo ---------------------------------------------------------------

    @staticmethod
    def nivel(que, modo, valor=0, direccion=0):
        """Sube, baja o pone el volumen o el brillo ("volumen"/"brillo").
        modo: "poner" (al valor), "cambiar" (valor puntos, con signo) o "hasta" (ver niveles.py)."""
        if modo == "poner":
            valor = max(0, min(100, valor))
            texto = f"{que.capitalize()} al {valor} por ciento."
        else:
            texto = f"{'Subo' if direccion > 0 else 'Bajo'} el {que}."

        def accion():
            nuevo = lambda actual: calcular(modo, valor, direccion, actual)
            if que == "volumen":
                antes, ahora, _ = sistema.cambiar_volumen(nuevo)
            else:
                antes, ahora = sistema.cambiar_brillo(nuevo, cambio=valor if modo == "cambiar" else 0)
            return texto_nivel(que, antes, ahora, 0 if modo == "poner" else direccion)
        return Respuesta(texto, accion=accion,
                         # Con música sonando, mejor esperar a que la llamen (no confundir la música con órdenes)
                         fin_si_suena=que == "volumen",
                         # "baja el volumen..." puede seguir con "...al 30": esperar un poco más de silencio
                         puede_seguir=modo == "cambiar",
                         ajuste=(que, direccion or 1, abs(valor) if modo == "cambiar" else 10))

    @staticmethod
    def brillo(nivel=None, cambio=0):
        if nivel is not None:
            return Control.nivel("brillo", "poner", nivel)
        return Control.nivel("brillo", "cambiar", cambio, 1 if cambio > 0 else -1)

    @staticmethod
    def consultar(que):
        """'¿A cuánto está el volumen?'"""
        def accion():
            if que == "volumen":
                nivel, silenciado = sistema.volumen()
                if silenciado:
                    return f"El sonido está silenciado. El volumen está puesto al {nivel} por ciento."
                return f"El volumen está al {nivel} por ciento."
            nivel = sistema.brillo_actual()
            if nivel is None:
                raise NoSePuede(sistema.SIN_BRILLO)
            return f"El brillo está al {nivel} por ciento."
        return Respuesta(f"Miro el {que}.", accion=accion, puede_seguir=True, ajuste=(que, 0, 10))

    @staticmethod
    def silenciar(silencio):
        def accion():
            nivel, estaba = sistema.volumen()
            if silencio:
                if estaba:
                    return "El sonido ya estaba silenciado."
                sistema.cambiar_volumen(silenciar=True)
                return None
            if not estaba and nivel > 0:
                return f"El sonido ya estaba activado, al {nivel} por ciento."
            _, ahora, _ = sistema.cambiar_volumen(nivel if nivel > 0 else 30, silenciar=False)
            return f"Sonido activado, al {ahora} por ciento."
        return Respuesta("Silenciado." if silencio else "Sonido activado.", accion=accion,
                         fin_si_suena=not silencio)

    # --- Pantalla ---------------------------------------------------------------------

    @staticmethod
    def modo_oscuro(activar):
        nombre = "oscuro" if activar else "claro"

        def accion():
            if sistema.modo_oscuro_activado() == activar:
                return f"El modo {nombre} ya estaba puesto."
            sistema.poner_modo_oscuro(activar)
        return Respuesta(f"Modo {nombre} activado.", accion=accion)

    @staticmethod
    def captura():
        def accion():
            sistema.captura_de_pantalla()
        return Respuesta("Captura guardada en sus imágenes, en la carpeta de capturas de pantalla.", accion=accion)

    # --- Papelera ---------------------------------------------------------------------

    @staticmethod
    def vaciar_papelera():
        def accion():
            if sistema.cosas_en_la_papelera() == 0:
                return "La papelera ya estaba vacía."
            sistema.vaciar_papelera()
        return Respuesta("¿Seguro que quiere vaciar la papelera? Lo que hay dentro se borrará para siempre.",
                         fiable=False, si_acepta=Respuesta("Papelera vaciada.", accion=accion))

    # --- Información --------------------------------------------------------------------

    @staticmethod
    def bateria():
        return Respuesta("Miro la batería.", accion=lambda: texto_bateria(sistema.bateria()))

    @staticmethod
    def espacio():
        return Respuesta("Miro el espacio libre.", accion=lambda: texto_espacio(sistema.discos()))

    @staticmethod
    def uso():
        return Respuesta("Miro cómo va el ordenador.", accion=lambda: texto_uso(*sistema.uso_del_equipo()))


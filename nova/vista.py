"""Ver y tocar la pantalla: decide qué decir y prepara la acción (como control.py).

Las acciones miran la pantalla y pulsan cuando main.py las lanza, no al entender la frase:
así las pruebas pueden comprobar las respuestas sin tocar nada.
"""

import re
import time

import pantalla
import sistema
from comun import NUMEROS, NoSePuede, Respuesta, normalizar, recuperar
from sistema import CTRL, TAB, WIN

TIPOS = r"(boton|enlace|link|vinculo|opcion|pestaña|menu|casilla|icono|campo|cuadro|carpeta|archivo|imagen|apartado|seccion)"
CAMPO = re.compile(r"^(el |la )?(campo|casilla|cuadro|caja|recuadro|hueco|buscador|barra)\b")
PALABRAS_POR_TROZO = 45
SEGUNDOS_CON_NUMEROS = 90
TEXTOS = {"clic": "Hecho.", "doble": "Hecho.", "derecho": "Hecho.",
          "encima": "Aquí lo tiene: le he puesto el ratón encima."}
DISTANCIAS = {"un poquito": 30, "poquito": 30, "un poco": 70, "poco": 70, "bastante": 300, "mucho": 450}
DIRECCIONES = {"izquierda": (-1, 0), "derecha": (1, 0), "arriba": (0, -1), "abajo": (0, 1)}

# Atajos de Windows para ver cosas del sistema: nombre -> (teclas, lo que dice Nova, ¿hace falta una ventana?)
ATAJOS = {
    "notificaciones": ((WIN, ord("N")), "Aquí tiene sus notificaciones.", False),
    "ajustes rapidos": ((WIN, ord("A")), "Aquí tiene los ajustes rápidos.", False),
    "historial del portapapeles": ((WIN, ord("V")), "Aquí tiene el historial del portapapeles.", False),
    "menu inicio": ((WIN,), "Aquí tiene el menú Inicio.", False),
    "vista de tareas": ((WIN, TAB), "Aquí tiene todas sus ventanas.", False),
    "emojis": ((WIN, 0xBE), "Aquí tiene los emojis.", True),                   # Win + punto
    "barra de direcciones": ((CTRL, ord("L")), "Listo. Dígame qué escribo.", True),
}


def numero_dicho(que):
    """'el 5', 'cinco', 'el número doce', 'veintitrés' -> 5, 12, 23; si no es un número, None."""
    m = re.fullmatch(r"(el |la )?(numero |num )?(?P<n>[a-zñ0-9 ]+)", que.strip())
    if not m:
        return None
    n = m.group("n").strip()
    if re.fullmatch(r"\d{1,3}", n):
        return int(n) or None
    palabras = [p for p in n.split() if p != "y"]
    if not palabras or any(p not in NUMEROS for p in palabras):
        return None
    return sum(NUMEROS[p] for p in palabras) or None


def objetivo(que):
    """'el botón de aceptar' -> ('aceptar', 'boton'); 'la pestaña de youtube' -> ('youtube', 'pestaña');
    'nueva carpeta' -> ('nueva carpeta', None)."""
    que = re.sub(r"^(el|la|los|las|un|una|sobre|encima de)\s+", "", que.strip())
    m = re.match(rf"^{TIPOS}( (de|del|que pone|que dice|llamado|llamada))? (?P<nombre>.+)$", que)
    if m:
        return re.sub(r"^(el|la|los|las)\s+", "", m.group("nombre")), m.group(1)
    return que, None


def trocear(texto, palabras=PALABRAS_POR_TROZO):
    """Parte un texto largo en trozos para leerlo poco a poco (cortando en un final de frase si se puede)."""
    frases = re.split(r"(?<=[.!?…])\s+", " ".join(texto.split()))
    trozos, actual = [], []
    for frase in frases:
        partes = frase.split()
        while len(partes) > palabras:                    # una frase larguísima: se corta igualmente
            if actual:
                trozos.append(" ".join(actual))
                actual = []
            trozos.append(" ".join(partes[:palabras]))
            partes = partes[palabras:]
        if actual and len(actual) + len(partes) > palabras:
            trozos.append(" ".join(actual))
            actual = []
        actual += partes
    if actual:
        trozos.append(" ".join(actual))
    return [t for t in trozos if t.strip()]


def acortar(titulo, palabras=7):
    partes = titulo.split()
    return titulo if len(partes) <= palabras else " ".join(partes[:palabras]) + "…"


def lista_hablada(cosas, y="y"):
    cosas = list(cosas)
    if len(cosas) <= 1:
        return "".join(cosas)
    return ", ".join(cosas[:-1]) + f" {y} " + cosas[-1]


def texto_para_leer(lectura):
    """Lo que se lee en voz alta de la pantalla (pantalla.Lectura): el contenido, sin botones ni menús. En un aviso
    (una ventana pequeña) con pocos botones, se dicen al final: «Puede pulsar Guardar, No guardar o Cancelar»."""
    texto = pantalla.juntar_lineas(lectura.lineas)
    if texto and lectura.aviso and 0 < len(lectura.botones) <= pantalla.BOTONES_DE_UN_AVISO:
        botones = [b for b in lectura.botones if normalizar(b) not in ("cerrar", "close")] or lectura.botones
        texto += (" " if texto[-1] in ".?!…" else ". ") + f"Puede pulsar {lista_hablada(botones, 'o')}."
    return texto


def _no_en_nova(que_hacer="lo haga"):
    if sistema.delante_es_nova():
        raise NoSePuede(f"Primero haga clic en la ventana donde quiere que {que_hacer}.")


class Vista:
    def __init__(self, marcas=None):
        self._marcas = marcas
        self.numeradas = []          # lo que tiene número en la pantalla ("muestra los números")
        self.numeros_hasta = 0.0
        self.como_con_numero = "clic"  # qué hacer al decir un número (si se preguntó "¿cuál?" tras un doble clic...)
        self.lectura = []            # los trozos que quedan por leer
        seguir = Respuesta("No queda nada más por leer.", accion=self._siguiente_trozo)
        seguir.si_acepta = seguir    # "¿Sigo leyendo?" "Sí" ... "¿Sigo leyendo?" "Sí"...
        self._seguir = seguir

    @property
    def marcas(self):
        if self._marcas is None:
            from marcas import Marcas
            self._marcas = Marcas()
        return self._marcas

    # --- Números en la pantalla -------------------------------------------------------------

    def numeros_a_la_vista(self):
        return bool(self.numeradas) and time.monotonic() < self.numeros_hasta

    def _numerar(self, cosas, como="clic"):
        self.numeradas = list(cosas)
        self.numeros_hasta = time.monotonic() + SEGUNDOS_CON_NUMEROS
        self.como_con_numero = como
        self.marcas.mostrar([(i + 1, c.izquierda, c.arriba, c.derecha, c.abajo) for i, c in enumerate(cosas)],
                            SEGUNDOS_CON_NUMEROS)

    def olvidar_numeros(self):
        if self.numeradas:
            self.numeradas = []
            self.numeros_hasta = 0.0
            self.como_con_numero = "clic"
            self.marcas.ocultar()

    def mostrar_numeros(self):
        def accion():
            cosas = pantalla.pulsables()
            if not cosas:
                raise NoSePuede("No encuentro nada que se pueda pulsar en esta ventana.")
            self._numerar(cosas)
            return "Aquí los tiene. Dígame un número."
        return Respuesta("Aquí los tiene. Dígame un número.", accion=accion)

    def ocultar_numeros(self):
        return Respuesta("Números quitados.", accion=self.olvidar_numeros)

    def numero(self, n, como=None):
        """Han dicho un número a secas ("el 5") con los números a la vista. None si no viene a cuento."""
        if not self.numeros_a_la_vista() or not 1 <= n <= len(self.numeradas):
            return None
        return self._con_numero(n, como or self.como_con_numero)

    def _con_numero(self, n, como):
        if not 1 <= n <= len(self.numeradas):
            return Respuesta(f"No hay ningún {n}. Van del 1 al {len(self.numeradas)}.")

        def accion():
            cosa = self.numeradas[n - 1]
            self.olvidar_numeros()
            pantalla.tocar(cosa, como)
        # "treinta..." puede seguir con "...y dos": esperar algo más de silencio antes de pulsar
        return Respuesta(TEXTOS[como], accion=accion, puede_seguir=n >= 30 and n % 10 == 0)

    # --- Pulsar -------------------------------------------------------------------------------

    def clic(self, que, como="clic", dicho=None):
        """Pulsa algo de la pantalla por su nombre ("aceptar", "el botón de enviar") o su número ("el 5").
        como: "clic", "doble", "derecho" o "encima" (solo poner el ratón). dicho: tal como se oyó."""
        n = numero_dicho(que)
        if n is not None and self.numeros_a_la_vista():
            return self._con_numero(n, como)
        nombre, tipo = objetivo(que)
        if nombre in ("todo", "todo el texto"):
            return None                       # "selecciona todo" es Ctrl+A
        if nombre in ("eso", "esto", "esa", "esta", "ese", "este", "aquello", "algo", "lo", "la", "nada"):
            return None                       # "selecciona eso": seguramente se lo dicen a otra persona
        visible = recuperar(dicho, nombre).strip(" .,;:¿?¡!") if dicho else nombre

        def accion():
            encontrado = pantalla.encontrar(nombre, tipo)
            if encontrado.cosa is None:
                raise NoSePuede(f"No veo «{visible}» en la pantalla.")
            if encontrado.empatadas:
                self._numerar(encontrado.empatadas, como)
                return f"Veo {len(encontrado.empatadas)} «{visible}». ¿Cuál de ellos? Dígame el número."
            self.olvidar_numeros()
            pantalla.tocar(encontrado.cosa, como)
        # fiable=False: el nombre es texto libre, mejor repasarlo con Whisper.
        return Respuesta(TEXTOS[como], accion=accion, fiable=False)

    def clic_aqui(self, como="clic"):
        """Clic donde está el ratón."""
        def accion():
            self.olvidar_numeros()
            if como == "doble":
                pantalla.clic(veces=2)
            else:
                pantalla.clic(boton="derecho" if como == "derecho" else "izquierdo")
        # fiable=False: "haz clic..." puede seguir con "...en aceptar"; mejor esperar a que acabe la frase
        return Respuesta("Hecho.", accion=accion, fiable=False)

    def _una(self, que):
        """La cosa de la pantalla que se llama así (o tiene ese número). Si no está, NoSePuede."""
        n = numero_dicho(que)
        if n is not None and self.numeros_a_la_vista() and 1 <= n <= len(self.numeradas):
            return self.numeradas[n - 1]
        nombre, tipo = objetivo(que)
        encontrado = pantalla.encontrar(nombre, tipo)
        if encontrado.cosa is None:
            raise NoSePuede(f"No veo «{nombre}» en la pantalla.")
        return encontrado.cosa

    def arrastrar(self, origen, destino):
        def accion():
            cosa_origen, cosa_destino = self._una(origen), self._una(destino)
            self.olvidar_numeros()
            pantalla.arrastrar_cosa(cosa_origen, cosa_destino)
        return Respuesta("Hecho.", accion=accion, fiable=False)

    # --- Ratón ----------------------------------------------------------------------------------

    def mover_raton(self, direccion, cuanto=None):
        distancia = DISTANCIAS.get(cuanto or "", 150)

        def accion():
            if direccion in ("centro", "medio"):
                ventana = pantalla.ventana_principal()
                if ventana:
                    izquierda, arriba, derecha, abajo = pantalla.rectangulo(ventana)
                else:
                    x, y, ancho, alto = pantalla.escritorio()
                    izquierda, arriba, derecha, abajo = x, y, x + ancho, y + alto
                pantalla.mover((izquierda + derecha) // 2, (arriba + abajo) // 2)
                return
            x, y = pantalla.posicion()
            dx, dy = DIRECCIONES[direccion]
            pantalla.mover(x + dx * distancia, y + dy * distancia)
        return Respuesta("Hecho.", accion=accion)

    def rueda(self, direccion, cuanto=None):
        clics = {"un poquito": 1, "poquito": 1, "un poco": 2, "poco": 2, "bastante": 8, "mucho": 12}.get(cuanto or "", 4)
        return Respuesta("Hecho.", accion=lambda: pantalla.rueda(clics if direccion == "arriba" else -clics))

    # --- Leer -------------------------------------------------------------------------------------

    def _empezar_lectura(self, texto, si_no_hay):
        trozos = trocear(texto)
        if not trozos:
            self.lectura = []
            return si_no_hay
        self.lectura = trozos[1:]
        return trozos[0] + (" ¿Sigo leyendo?" if self.lectura else "")

    def _siguiente_trozo(self):
        if not self.lectura:
            return "No queda nada más por leer."
        trozo = self.lectura.pop(0)
        return trozo + (" ¿Sigo leyendo?" if self.lectura else "")

    def leyendo(self):
        return bool(self.lectura)

    def leer_pantalla(self):
        """Lee el contenido de la ventana, sin los botones ni los menús (en un aviso, dice al final sus botones)."""
        def accion():
            return self._empezar_lectura(texto_para_leer(pantalla.lectura()), "No veo ningún texto en la pantalla.")
        return Respuesta("Leyendo.", accion=accion, si_acepta=self._seguir)

    def leer_seleccion(self, si_no_la_pantalla=False):
        """Lee el texto seleccionado ("lee lo seleccionado"); con si_no_la_pantalla, si no hay nada
        seleccionado lee la pantalla ("lee esto")."""
        def accion():
            texto = pantalla.texto_seleccionado()
            if texto:
                return self._empezar_lectura(texto, "")
            if si_no_la_pantalla:
                return self._empezar_lectura(texto_para_leer(pantalla.lectura()), "No veo ningún texto en la pantalla.")
            raise NoSePuede("No hay ningún texto seleccionado.")
        # "lee..." puede seguir con "...la pantalla": esperar algo más de silencio
        return Respuesta("Leyendo.", accion=accion, si_acepta=self._seguir, puede_seguir=si_no_la_pantalla)

    def leer_portapapeles(self):
        def accion():
            texto = pantalla.leer_portapapeles()
            if not texto or not texto.strip():
                raise NoSePuede("En el portapapeles no hay ningún texto.")
            return self._empezar_lectura("Tiene copiado: " + texto, "")
        return Respuesta("Leyendo.", accion=accion, si_acepta=self._seguir)

    def seguir_leyendo(self):
        return Respuesta("Leyendo.", accion=self._siguiente_trozo, si_acepta=self._seguir)

    def parar_lectura(self):
        self.lectura = []

    # --- Saber qué hay ----------------------------------------------------------------------------

    @staticmethod
    def donde_estoy():
        def accion():
            ventana = pantalla.titulo_principal()
            if not ventana or ventana[0] in ("", "Program Manager"):
                return "Está en el escritorio."
            return f"Está en «{acortar(ventana[0], 12)}»."
        return Respuesta("Miro.", accion=accion)

    @staticmethod
    def ventanas_abiertas():
        def accion():
            lista = pantalla.ventanas_abiertas()
            if not lista:
                return "No tiene ninguna ventana abierta."
            nombres = [f"«{acortar(titulo)}»" for titulo, _ in lista[:8]]
            if len(lista) > 8:
                nombres.append(f"{len(lista) - 8} más")
            if len(lista) == 1:
                return f"Solo tiene abierta {nombres[0]}."
            return f"Tiene {len(lista)} ventanas abiertas: {lista_hablada(nombres)}."
        return Respuesta("Miro.", accion=accion)

    @staticmethod
    def que_se_puede_pulsar():
        def accion():
            nombres = []
            for cosa in pantalla.pulsables():
                nombre = " ".join(cosa.nombre.split())
                if nombre and len(nombre) <= 40 and nombre.lower() not in (n.lower() for n in nombres):
                    nombres.append(nombre)
            if not nombres:
                return "No veo nada con nombre que se pueda pulsar. Si quiere, le pongo números."
            resto = len(nombres) - 10
            texto = "Puede pulsar " + lista_hablada(nombres[:10] + ([f"{resto} cosas más"] if resto > 0 else []))
            return texto + ". Si quiere, le pongo números."
        return Respuesta("Miro.", accion=accion)

    @staticmethod
    def copiar_pantalla():
        def accion():
            lineas = pantalla.texto_visible()
            if not lineas:
                raise NoSePuede("No veo ningún texto en la pantalla.")
            pantalla.poner_en_portapapeles("\n".join(lineas))
        return Respuesta("He copiado el texto de la pantalla. Ya puede pegarlo.", accion=accion)

    # --- Atajos y búsquedas de Windows ----------------------------------------------------------------

    @staticmethod
    def atajo(nombre):
        teclas, texto, en_ventana = ATAJOS[nombre]

        def accion():
            if en_ventana:
                _no_en_nova()
            sistema.combinacion(*teclas)
        return Respuesta(texto, accion=accion)

    @staticmethod
    def buscar_en_pagina(texto):
        def accion():
            _no_en_nova("busque")
            sistema.combinacion(CTRL, ord("F"))
            time.sleep(0.35)
            sistema.escribir(texto)
        return Respuesta(f"Buscando «{texto}» en la página.", accion=accion, fiable=False)

    @staticmethod
    def buscar_en_el_ordenador(texto):
        def accion():
            antes = sistema.user32.GetForegroundWindow()
            sistema.combinacion(WIN, ord("S"))
            limite = time.monotonic() + 2.5          # que se abra el buscador antes de escribir
            while sistema.user32.GetForegroundWindow() == antes and time.monotonic() < limite:
                time.sleep(0.05)
            time.sleep(0.35)
            sistema.escribir(texto)
        return Respuesta(f"Buscando «{texto}» en su ordenador.", accion=accion, fiable=False)

    # --- Escribir en un sitio concreto ------------------------------------------------------------------

    def es_campo(self, campo):
        """True si "en ..." es un sitio donde escribir: "el buscador", "el campo de correo", "el 3"..."""
        if CAMPO.match(campo):
            return True
        return self.numeros_a_la_vista() and numero_dicho(campo) is not None

    def escribir_en(self, texto, campo, campo_dicho, enviar, escribir):
        """"Escribe hola en el buscador": pulsa en el sitio y escribe. escribir: Control.escribir."""
        n = numero_dicho(campo) if self.numeros_a_la_vista() else None
        direcciones = re.search(r"\bbarra de (direcciones|direccion)\b", campo)
        nombre = re.sub(r"^(el |la )?(campo|casilla|cuadro|caja|recuadro|hueco)( de| del| para)?( el| la)?\s*",
                        "", campo).strip()
        if re.match(r"^(el |la )?(buscador|barra de (busqueda|buscar)|cuadro de (busqueda|buscar))$", campo):
            nombre = "buscador"
        nombre = nombre or campo
        visible = (campo_dicho or campo).strip(" .,;:¿?¡!")

        def accion():
            if direcciones:
                _no_en_nova()
                sistema.combinacion(CTRL, ord("L"))
            elif n is not None:
                if not 1 <= n <= len(self.numeradas):
                    raise NoSePuede(f"No hay ningún {n}.")
                cosa = self.numeradas[n - 1]
                self.olvidar_numeros()
                pantalla.tocar(cosa)
            else:
                encontrado = pantalla.encontrar(nombre, solo_editables=True)
                if encontrado.cosa is None:
                    encontrado = pantalla.encontrar(nombre)
                if encontrado.cosa is None:
                    raise NoSePuede(f"No veo {visible} en la pantalla.")
                pantalla.tocar(encontrado.cosa)
            time.sleep(0.3)
            return escribir(texto, enviar=enviar).accion()
        return Respuesta("Escrito y enviado." if enviar else "Escrito.", accion=accion, fiable=False, dictado=True)


def separar_campo(texto, es_campo):
    """'hola en el buscador' -> ('hola', 'el buscador') si "el buscador" es un sitio donde escribir
    (según es_campo, que recibe el sitio ya normalizado). Si no, None."""
    from comun import normalizar
    for m in reversed(list(re.finditer(r"\s+en\s+", texto, flags=re.IGNORECASE))):
        antes, campo = texto[:m.start()].strip(), texto[m.end():].strip(" .,;:¿?¡!")
        if antes and len(campo.split()) <= 6 and es_campo(normalizar(campo)):
            return antes, campo
    return None

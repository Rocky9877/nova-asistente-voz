"""La IA de pago (por internet): entiende y contesta mejor y más rápido que la gratis, a cambio de unos céntimos.

Sirve cualquiera que hable «al estilo OpenAI», que son casi todas: NVIDIA (Nemotron), Gemini (Google), Groq,
DeepSeek, OpenAI, OpenRouter (con una sola clave, cientos de modelos)...

Cómo se enciende (en config.json):
  1. "ia_de_pago": true (con false, Nova usa solo la gratis, como siempre).
  2. "proveedor_de_pago": cuál ("nvidia", "gemini", "groq", "deepseek", "openai" u "openrouter").
  3. La clave de ese proveedor en el archivo clave_ia.txt, al lado de este. La clave es como una contraseña:
     clave_ia.txt está fuera de git y no se sube a ningún sitio. (También vale la variable de entorno de cada
     proveedor, como GEMINI_API_KEY.) La de NVIDIA va solo en la variable de entorno NVIDIA_API_KEY.
  4. Opcional: "modelo_de_pago" para otro modelo de ese proveedor, y "url_de_pago" para uno que no esté en la lista.

Si no hay clave, no hay internet o la IA de pago falla, Nova usa la gratis (Ollama) como siempre, y no vuelve a
probar la de pago hasta pasados unos minutos, para no hacer esperar en cada frase.

Lo que se le manda a la IA de pago sale del ordenador: la frase dicha, lo que se le pidió recordar a Nova y,
en las tareas con la pantalla, el texto que se ve en ella.
"""

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import nemotron

CARPETA = Path(__file__).resolve().parent
CONFIG = CARPETA / "config.json"
ARCHIVO_CLAVE = CARPETA / "clave_ia.txt"

# nombre: (nombre para los avisos, dirección, modelo de partida, variable de entorno con la clave,
#          esfuerzo: cuánto "piensa" antes de contestar; lo mínimo que admite, para que conteste antes)
PROVEEDORES = {
    # API oficial de NVIDIA (build.nvidia.com): gratis para desarrollar y probar, con límite de peticiones.
    # "none": sin pensar antes de contestar, para que tarde poco.
    "nvidia": ("NVIDIA", nemotron.URL, nemotron.SUPER, "NVIDIA_API_KEY", "none"),
    "gemini": ("Gemini", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
               # Probado (2026-12-06, uso gratis): el lite contesta en 0,7-1,9 s y acierta; los «flash» iban
               # saturados (30-50 s o error 503) y con solo 5 peticiones por minuto. El lite no piensa: sin esfuerzo.
               "gemini-3.5-flash-lite", "GEMINI_API_KEY", None),
    "groq": ("Groq", "https://api.groq.com/openai/v1/chat/completions",
             "openai/gpt-oss-120b", "GROQ_API_KEY", "low"),
    "deepseek": ("DeepSeek", "https://api.deepseek.com/chat/completions",
                 "deepseek-chat", "DEEPSEEK_API_KEY", None),
    "openai": ("OpenAI", "https://api.openai.com/v1/chat/completions",
               "gpt-5.4-mini", "OPENAI_API_KEY", "none"),
    "openrouter": ("OpenRouter", "https://openrouter.ai/api/v1/chat/completions",
                   "openai/gpt-5.4-mini", "OPENROUTER_API_KEY", None),
}
PROVEEDOR = "gemini"
PAUSA_TRAS_FALLO = 300       # segundos sin probar la de pago después de un fallo (mientras, la gratis)
PAUSA_SIN_PERMISO = 3600     # si la clave no vale o el modelo no existe, una hora
PAUSA_SATURADA = 30          # si sus servidores están saturados (error 503 y parecidos)
# Lo que un proveedor no admite y ya se sabe (documentación oficial): así no se pierde una petición en descubrirlo
NO_ADMITE = {"nvidia": {"json_schema", "response_format", "max_completion_tokens"}}
# Peticiones por minuto, como mucho. NVIDIA no publica la cifra; en sus foros dicen 40: se deja margen
LIMITE_POR_MINUTO = {"nvidia": nemotron.LIMITE_POR_MINUTO}
# El modelo para lo que merece pensarlo (programar, planear), aunque tarde
PARA_PENSAR = {"nvidia": nemotron.ULTRA}
ESPERA_REINTENTO = 3         # segundos, como mucho, que se espera para volver a probar tras un 429 o un 5xx

_cerrojo = threading.Lock()
_estado = {
    "config": None,          # lo de config.json (se lee una vez); las pruebas lo pueden cambiar con configurar()
    "clave": None,
    "pausa_hasta": 0.0,
    "sin": None,             # lo que este proveedor no admite (se quita o se cambia, y se recuerda)
    "ultimo_fallo": "",
    "nemotron": nemotron.CONTROL,
}


def configurar(encendida=None, clave=None, modelo=None, proveedor=None, url=None):
    """Para las pruebas (y para cambiarla sin reiniciar): enciende o apaga la de pago y cambia clave, modelo o
    proveedor."""
    config = dict(_config())
    for nombre, valor in (("ia_de_pago", encendida), ("modelo_de_pago", modelo),
                          ("proveedor_de_pago", proveedor), ("url_de_pago", url)):
        if valor is not None:
            config[nombre] = valor
    _estado["config"] = config
    if clave is not None:
        _estado["clave"] = clave
    elif proveedor is not None:
        _estado["clave"] = None          # otra vez a leerla (puede ser otra variable de entorno)
    _estado["pausa_hasta"] = 0.0
    _estado["sin"] = None
    _estado["ultimo_fallo"] = ""
    _estado["nemotron"] = nemotron.Control()


def _config():
    if _estado["config"] is None:
        try:
            _estado["config"] = json.loads(CONFIG.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _estado["config"] = {}
    return _estado["config"]


def _elegido():
    return str(_config().get("proveedor_de_pago") or PROVEEDOR).lower().strip()


def _sin():
    if _estado["sin"] is None:
        _estado["sin"] = set(NO_ADMITE.get(_elegido(), ()))
    return _estado["sin"]


def _del_registro(variable):
    """La variable de entorno tal como está guardada en Windows: Nova puede haberse abierto antes de crearla."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as carpeta:
            return str(winreg.QueryValueEx(carpeta, variable)[0]).strip()
    except (ImportError, OSError):
        return ""


def _proveedor():
    nombre = _elegido()
    return PROVEEDORES.get(nombre) or (nombre.capitalize(), None, None, None, None)


def nombre():
    """Cómo se llama la IA de pago elegida (para los avisos)."""
    return _proveedor()[0]


def _url():
    return _config().get("url_de_pago") or _proveedor()[1]


def modelo():
    return _config().get("modelo_de_pago") or _proveedor()[2]


def ajuste_nvidia(nombre):
    return _config().get(nombre) is True


def magpie_habilitado():
    return str(_config().get("voz", "")).lower() == "magpie"


def _clave():
    if _estado["clave"] is None:
        variable = _proveedor()[3]
        clave = os.environ.get(variable, "").strip() if variable else ""
        if not clave and variable == "NVIDIA_API_KEY":
            clave = _del_registro(variable)
        # clave_ia.txt es de otro proveedor (Gemini...): nunca se le manda a NVIDIA
        elif not clave:
            try:
                clave = ARCHIVO_CLAVE.read_text(encoding="utf-8").strip()
            except OSError:
                clave = ""
        _estado["clave"] = clave
    return _estado["clave"]


def clave_de(proveedor):
    """La clave de un proveedor concreto sacada de su variable de entorno ("" si no hay), aunque no sea el elegido."""
    variable = PROVEEDORES[proveedor][3]
    return os.environ.get(variable, "").strip() or _del_registro(variable)


def encendida():
    """True si la IA de pago está encendida en config.json, se sabe a dónde llamar y hay clave (aunque ahora esté
    en pausa por un fallo)."""
    return bool(_config().get("ia_de_pago")) and bool(_url()) and bool(modelo()) and bool(_clave())


def activa():
    """True si ahora se usa la de pago (encendida y sin un fallo reciente)."""
    if not encendida():
        return False
    if _elegido() == "nvidia":
        control = _estado["nemotron"]
        return control.disponible(modelo()) or control.disponible(nemotron.ULTRA)
    return time.monotonic() >= _estado["pausa_hasta"]


def modo_nemotron(modo=None):
    """Modo de la Nova por voz. Los cambios por voz duran hasta cerrar Nova."""
    config = _config()
    if modo in nemotron.MODOS:
        config["modo_nemotron"] = modo
    guardado = config.get("modo_nemotron")
    return guardado if guardado in nemotron.MODOS else "Automático"


def ultimo_fallo():
    return _estado["ultimo_fallo"]


def _fallo(motivo, pausa=PAUSA_TRAS_FALLO):
    _estado["ultimo_fallo"] = motivo
    _estado["pausa_hasta"] = time.monotonic() + pausa
    cuanto = f"{round(pausa / 60)} minutos" if pausa >= 90 else f"{round(pausa)} segundos"
    print(f"\r  (IA de pago: {motivo}. Uso la gratis durante {cuanto}.)", flush=True)


def _cuerpo(mensajes, esquema, maximo, temperatura):
    sin = _sin()
    if esquema is not None and "json_schema" in sin:
        # Este proveedor no admite el esquema: se le explica con palabras (y se le pide JSON, si lo admite)
        aviso = ("Contesta solo con un objeto JSON, sin nada más, que siga este esquema: "
                 + json.dumps(esquema, ensure_ascii=False))
        mensajes = list(mensajes)
        if _elegido() == "nvidia" and mensajes and mensajes[0]["role"] == "system":
            mensajes[0] = {"role": "system", "content": mensajes[0]["content"] + "\n" + aviso}   # todo al principio
        else:
            mensajes.append({"role": "system", "content": aviso})
    cuerpo = {"model": modelo(), "messages": mensajes}
    cuerpo["max_tokens" if "max_completion_tokens" in sin else "max_completion_tokens"] = maximo
    esfuerzo = _config().get("esfuerzo_de_pago") or _proveedor()[4]
    if esfuerzo and "reasoning_effort" not in sin:
        cuerpo["reasoning_effort"] = esfuerzo
    if temperatura is not None and "temperature" not in sin:
        cuerpo["temperature"] = temperatura
    if esquema is not None and "response_format" not in sin:
        cuerpo["response_format"] = ({"type": "json_object"} if "json_schema" in sin else
                                     _formato_json(esquema))
    return cuerpo


def _formato_json(esquema):
    return {"type": "json_schema", "json_schema": {"name": "respuesta", "schema": esquema}}


def _que_quitar(cuerpo, detalle):
    """Si el proveedor se queja de un ajuste que no admite (error 400), cuál quitar o cambiar; None si no es eso."""
    if "response_format" in cuerpo and ("json_schema" in detalle or "response_format" in detalle
                                        or "json_object" in detalle):
        return "response_format" if "json_schema" in _sin() else "json_schema"
    for ajuste in ("reasoning_effort", "temperature", "max_completion_tokens"):
        if ajuste in cuerpo and ajuste in detalle:
            return ajuste
    # El error no dice cuál (Gemini: «invalid argument»): se prueba quitando lo que menos falta hace. Probado: los
    # Gemini «lite» no admiten reasoning_effort.
    if "reasoning_effort" in cuerpo:
        return "reasoning_effort"
    return None


def _enviar(cuerpo, espera):
    peticion = urllib.request.Request(
        _url(), data=json.dumps(cuerpo).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {_clave()}"})
    abrir = urllib.request.urlopen
    if _elegido() == "nvidia":
        from nvidia_json import abrir_sin_redirigir as abrir
    with abrir(peticion, timeout=espera) as respuesta:
        return json.load(respuesta)


def intentar(mensajes, esquema=None, maximo=300, temperatura=None, espera=20, pensar=None,
             *, encargo="", cancelar=None, modo=None, formato_super=False):
    """Responde por internet. Si no puede, devuelve None para que el llamador use Ollama."""
    if _elegido() == "nvidia":
        if not activa():
            return None
        modo = modo or modo_nemotron()
        hondo = nemotron.profundo(modo, encargo, bool(pensar))
        return _intentar_nemotron(mensajes, esquema, maximo, temperatura, espera, hondo, modo, cancelar, formato_super)
    return _intentar(mensajes, esquema, maximo, temperatura, espera)


def _intentar_nemotron(mensajes, esquema, maximo, temperatura, espera, profundo, modo, cancelar, formato_super):
    control = _estado["nemotron"]
    rapido = modelo()
    ruta = (nemotron.ULTRA, rapido) if profundo and rapido != nemotron.ULTRA else (rapido,)
    if ajuste_nvidia("nemotron_lightning") and rapido == nemotron.SUPER and not _config().get("modelo_de_pago"):
        if not profundo and not formato_super and _url() == nemotron.URL:
            ruta = (nemotron.LIGHTNING, rapido)
    for elegido in ruta:
        ultra = elegido == nemotron.ULTRA
        reserva = profundo and elegido == nemotron.SUPER
        tokens = maximo
        limite = min(espera, nemotron.espera_super(maximo))
        ajustes = {"reasoning_effort": "none"}
        if ultra:
            ajustes = nemotron.ajuste_ultra(modo)
            tokens = max(maximo, ajustes.pop("max_tokens"))
            limite = nemotron.ESPERA_ULTRA if modo == "Profundo" else nemotron.ESPERA_ULTRA_AUTO
        elif elegido == nemotron.LIGHTNING:
            limite = min(espera, nemotron.ESPERA_LIGHTNING)
        elif reserva:
            tokens = maximo + 768
            limite = nemotron.espera_super(tokens)
            ajustes["reasoning_effort"] = "low"
        cuerpo = _cuerpo(mensajes, esquema, tokens,
                         0.6 if temperatura is None and (ultra or reserva) else temperatura)
        cuerpo.update(ajustes, model=elegido, stream=False)
        if formato_super and elegido == nemotron.SUPER and esquema is not None:
            cuerpo["response_format"] = _formato_json(esquema)

        def enviar(_stream, restante, _publicar):
            texto = nemotron.contenido_json(_enviar(cuerpo, restante))
            if esquema is None:
                return texto
            texto = _sin_envoltorio(texto)
            try:
                objeto = json.loads(texto)
            except ValueError:
                objeto = None
            if not isinstance(objeto, dict) or not objeto.keys() >= set(esquema.get("required", ())):
                raise nemotron.Fallo("NVIDIA no devolvió el objeto esperado.")
            return texto

        try:
            escrito = control.ejecutar(elegido, limite, enviar, cancelar=cancelar)
        except nemotron.Cancelado:
            return None
        except nemotron.Fallo as error:
            _estado["ultimo_fallo"] = str(error)
            if error.general:
                break
        else:
            _estado["ultimo_fallo"] = ""
            return escrito
    print(f"\r  (IA de pago: {ultimo_fallo()} Uso la gratis si está disponible.)", flush=True)
    return None


def _intentar(mensajes, esquema=None, maximo=300, temperatura=None, espera=20):
    """Lo que escribe la IA de pago (texto; si se da un esquema, JSON escrito como texto), o None si no está activa
    o ha fallado: entonces hay que usar la gratis. mensajes: como los de Ollama ([{"role": ..., "content": ...}])."""
    if not activa():
        return None
    reintentado = False
    for _ in range(6):        # si el proveedor no admite un ajuste, se quita y se vuelve a probar
        cuerpo = _cuerpo(mensajes, esquema, maximo, temperatura)
        try:
            datos = _enviar(cuerpo, espera)
        except urllib.error.HTTPError as error:
            try:
                detalle = error.read().decode("utf-8", "replace")
            except OSError:
                detalle = ""
            if error.code in (400, 422):
                quitar = _que_quitar(cuerpo, detalle)
                if quitar:
                    with _cerrojo:
                        _sin().add(quitar)
                    continue
            if not reintentado and (error.code == 429 or error.code >= 500):
                pedida = str((error.headers or {}).get("Retry-After") or "")
                pausa = float(pedida) if pedida.isdigit() else 1.0
                if pausa <= ESPERA_REINTENTO:
                    reintentado = True
                    time.sleep(pausa)
                    continue
            if error.code in (401, 403):
                _fallo(f"la clave de {nombre()} no vale", PAUSA_SIN_PERMISO)
            elif error.code == 402:
                _fallo(f"no queda saldo en la cuenta de {nombre()}", PAUSA_SIN_PERMISO)
            elif error.code == 429:
                # Si dice cuánto esperar (el uso gratis de Gemini: 5 peticiones por minuto), solo eso
                espera_pedida = re.search(r"retry in (\d+(?:\.\d+)?)\s*s", detalle, re.I)
                segundos = float(espera_pedida.group(1)) if espera_pedida else PAUSA_TRAS_FALLO
                _fallo(f"se ha llegado al límite de uso de {nombre()}",
                       min(max(segundos + 1, 5), PAUSA_TRAS_FALLO))
            elif error.code == 404:
                _fallo(f"{nombre()} no conoce el modelo {modelo()}", PAUSA_SIN_PERMISO)
            elif error.code >= 500:           # sus servidores, saturados un momento: se vuelve a probar enseguida
                _fallo(f"{nombre()} está saturada ahora ({error.code})", PAUSA_SATURADA)
            else:
                _fallo(f"{nombre()} ha dado un error ({error.code})")
            return None
        except (urllib.error.URLError, OSError, ValueError) as error:
            _fallo(f"{nombre()} no contesta (¿hay internet?)" if not isinstance(error, ValueError)
                   else "respuesta rara")
            return None
        try:
            contenido = datos["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            contenido = None
        if not contenido:
            _fallo("no ha escrito nada")
            return None
        return _sin_envoltorio(contenido) if esquema is not None else contenido
    _fallo("no admite los ajustes que le mando")
    return None


def _sin_envoltorio(texto):
    """Algunas IA rodean el JSON con ```json ... ```: se quita."""
    texto = texto.strip()
    if texto.startswith("```"):
        texto = texto.split("\n", 1)[1] if "\n" in texto else ""
        texto = texto.rsplit("```", 1)[0]
    texto = texto.strip()
    if not texto.startswith("{") and "{" in texto and "}" in texto:     # con una frase delante o detrás
        texto = texto[texto.index("{"):texto.rindex("}") + 1]
    return texto

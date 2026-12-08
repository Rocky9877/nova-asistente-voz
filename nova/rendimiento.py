"""Mide la lentitud de Windows y prueba un ajuste reversible."""

import base64
import ctypes
import json
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from pathlib import Path

from _util_modulos import DatosJson
from comun import NoSePuede, Respuesta


OCULTO = getattr(subprocess, "CREATE_NO_WINDOW", 0)
GUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
ALTO_RENDIMIENTO = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
MEDICION = """
try {
    $disco = Get-CimInstance Win32_PerfFormattedData_PerfDisk_PhysicalDisk -Filter "Name='_Total'" -ErrorAction Stop
} catch { $disco = $null }
$procesos = Get-Process | Where-Object { $_.Id -ne 0 }
$incompleto = $false
try {
    $cambios = @(Get-HotFix -ErrorAction Stop | Where-Object {
        $_.InstalledOn -ge (Get-Date).AddDays(-7)
    } | Sort-Object InstalledOn -Descending | Select-Object -First 4 -ExpandProperty HotFixID)
} catch {
    try {
        $cambios = @(Get-WinEvent -FilterHashtable @{
            LogName='System'; ProviderName='Microsoft-Windows-WindowsUpdateClient'
            Id=19; StartTime=(Get-Date).AddDays(-7)
        } -MaxEvents 4 -ErrorAction Stop | ForEach-Object {
            $datos = ([xml]$_.ToXml()).Event.EventData.Data
            if ($datos) { [string]$datos[0].'#text' }
        } | Where-Object { $_ })
    } catch { $incompleto = $true; $cambios = @() }
}
$instalaciones = @(Get-WinEvent -FilterHashtable @{
    LogName='Application'; ProviderName='MsiInstaller'; Id=11707; StartTime=(Get-Date).AddDays(-7)
} -MaxEvents 3 -ErrorAction SilentlyContinue | ForEach-Object {
    $datos = ([xml]$_.ToXml()).Event.EventData.Data
    if ($datos) { [string]$datos[0] }
})
[pscustomobject]@{
    cola = if ($null -ne $disco) { [int]$disco.CurrentDiskQueueLength }
    procesos = @($procesos | Sort-Object WorkingSet64 -Descending |
        Select-Object -First 3 -ExpandProperty ProcessName)
    cambios = $cambios
    instalaciones = $instalaciones
    contexto_incompleto = $incompleto
} | ConvertTo-Json -Compress
"""


def _ejecutar(argumentos, tiempo=12):
    try:
        proceso = subprocess.run(argumentos, check=True, capture_output=True, timeout=tiempo,
                                 creationflags=OCULTO)
        return proceso.stdout
    except (OSError, subprocess.SubprocessError) as error:
        raise NoSePuede("Windows no pudo completar esa comprobación o cambio.") from error


def _contexto():
    programa = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
                "$ErrorActionPreference = 'Stop'; " + MEDICION)
    codificado = base64.b64encode(programa.encode("utf-16-le")).decode("ascii")
    try:
        salida = _ejecutar(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", codificado], 20)
        return json.loads(salida.decode("utf-8-sig"))
    except (NoSePuede, UnicodeError, ValueError):
        return {"cola": None, "procesos": [], "cambios": [], "instalaciones": [],
                "contexto_incompleto": True}


class MemoriaWindows(ctypes.Structure):
    _fields_ = [("longitud", wintypes.DWORD), ("carga", wintypes.DWORD)] + [
        (campo, ctypes.c_ulonglong) for campo in
        ("fisica", "libre", "paginacion", "paginacion_libre", "virtual", "virtual_libre", "extendida")]


def _tiempos_cpu():
    tiempos = [wintypes.FILETIME() for _ in range(3)]
    if not ctypes.windll.kernel32.GetSystemTimes(*(ctypes.byref(t) for t in tiempos)):
        raise NoSePuede("Windows no proporcionó los tiempos del procesador.")
    ocio, sistema, usuario = ((t.dwHighDateTime << 32) + t.dwLowDateTime for t in tiempos)
    return ocio, sistema + usuario


def medir():
    with ThreadPoolExecutor(max_workers=1) as ejecutor:
        contexto = ejecutor.submit(_contexto)
        anterior_ocio, anterior_total = _tiempos_cpu()
        muestras = []
        for _ in range(8):
            time.sleep(1)
            ocio, total = _tiempos_cpu()
            if total > anterior_total:
                muestras.append(round(100 * (1 - (ocio - anterior_ocio) / (total - anterior_total))))
            anterior_ocio, anterior_total = ocio, total
        if not muestras:
            raise NoSePuede("No pude medir la carga del procesador.")
        memoria = MemoriaWindows()
        memoria.longitud = ctypes.sizeof(memoria)
        porcentaje = memoria.carga if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memoria)) else None
        return dict(contexto.result(), cpu=round(sum(muestras) / len(muestras)), pico=max(muestras),
                    memoria=porcentaje)


def _planes(orden):
    salida = _ejecutar(["powercfg.exe", orden]).decode("ascii", errors="ignore").lower()
    return re.findall(GUID, salida)


def _activo():
    planes = _planes("/getactivescheme")
    if not planes:
        raise NoSePuede("No pude identificar el plan de energía actual.")
    return planes[0]


def _activar(plan):
    if not re.fullmatch(GUID, plan):
        raise NoSePuede("El plan de energía guardado no es válido.")
    _ejecutar(["powercfg.exe", "/setactive", plan])
    if _activo() != plan:
        raise NoSePuede("Windows no confirmó el cambio de plan de energía.")


def resumir(datos):
    texto = f"Procesador al {datos['cpu']} por ciento de media y pico del {datos['pico']}."
    if datos["memoria"] is not None:
        texto += f" Memoria al {datos['memoria']} por ciento."
    if datos["cola"] is not None:
        texto += f" Cola de disco al consultar: {datos['cola']}."
    return texto


class Rendimiento:
    def __init__(self, archivo=None):
        self.datos = DatosJson(archivo)
        self.antes = None

    def responder(self, comando, original, ahora):
        if (comando in ("diagnostica la lentitud", "diagnostica el rendimiento",
                        "averigua por que el ordenador va lento", "mide el rendimiento")
                or re.match(r"^(?=.*\b(?:va lento|va fatal|tirones)\b)(?=.*\b(?:averigua|diagnostica)\b)", comando)):
            return Respuesta("Abra el juego o la aplicación y reproduzca el problema. "
                             "Cuando esté listo, diga «mide la lentitud ahora».")
        if comando == "mide la lentitud ahora":
            return Respuesta("", antes="Midiendo. Siga reproduciendo el problema.",
                             preparar_accion=lambda: self._primera)
        if comando == "prueba un ajuste de rendimiento":
            return Respuesta("", accion=self._ofrecer)
        if comando == "compara el rendimiento":
            return Respuesta("", antes="Repita la misma acción. Estoy midiendo otra vez.",
                             preparar_accion=lambda: self._comparar)
        if comando in ("deshaz el ajuste de rendimiento", "el rendimiento no mejoro",
                       "empeoro el rendimiento"):
            return Respuesta("", accion=self._restaurar)
        return None

    def _primera(self):
        datos = medir()
        self.antes = datos
        cambios = ", ".join(datos["cambios"] + datos["instalaciones"])
        procesos = ", ".join(datos["procesos"])
        texto = resumir(datos)
        if procesos:
            texto += f" Entre los procesos con más memoria están {procesos}."
        if cambios:
            texto += f" Cambios recientes que registró Windows: {cambios}. Pueden coincidir con el fallo."
        elif datos.get("contexto_incompleto"):
            texto += " Windows no me dejó consultar los cambios recientes."
        else:
            texto += " Los registros consultados no devolvieron actualizaciones ni instalaciones MSI recientes."
        return texto + " Si quiere probar otro plan de energía, diga «prueba un ajuste de rendimiento»."

    def _ofrecer(self):
        if self.antes is None:
            return "Necesito la medición inicial. Diga «mide la lentitud ahora»."
        if self.datos.leer().get("anterior"):
            return "Hay una prueba pendiente. Diga «compara el rendimiento» o «deshaz el ajuste de rendimiento»."
        anterior = _activo()
        if anterior == ALTO_RENDIMIENTO or ALTO_RENDIMIENTO not in _planes("/list"):
            return "Windows no ofrece un plan de alto rendimiento distinto del actual para esta prueba."
        return Respuesta("Puedo activar temporalmente el plan de alto rendimiento. Puede consumir más "
                         "batería. ¿Quiere que lo pruebe?",
                         si_acepta=Respuesta("", accion=lambda: self._aplicar(anterior)))

    def _guardar(self, cambios):
        if self.datos.archivo:
            Path(self.datos.archivo).parent.mkdir(parents=True, exist_ok=True)
        self.datos.cambiar(cambios)

    def _aplicar(self, anterior):
        if _activo() != anterior or self.datos.leer().get("anterior"):
            return "El estado del plan cambió. Vuelva a solicitar la prueba."
        self._guardar(lambda datos: datos.update(anterior=anterior, antes=self.antes))
        try:
            _activar(ALTO_RENDIMIENTO)
        except NoSePuede:
            if _activo() == anterior:
                self._guardar(dict.clear)
            raise
        return "Activé el plan de alto rendimiento. Repita la misma acción y diga «compara el rendimiento»."

    def _comparar(self):
        registro = self.datos.leer()
        antes = registro.get("antes")
        if not antes or _activo() != ALTO_RENDIMIENTO:
            return "No tengo una prueba de rendimiento activa para comparar."
        despues = medir()
        return Respuesta("Antes: " + resumir(antes) + " Durante la prueba: " + resumir(despues)
                         + " ¿Notó que mejoraba? Si dice que no, restauro el plan anterior.",
                         si_acepta=Respuesta("Puede mantener el plan. Si cambia de idea, diga "
                                             "«deshaz el ajuste de rendimiento»."),
                         si_rechaza=Respuesta("", accion=self._restaurar))

    def _restaurar(self):
        anterior = self.datos.leer().get("anterior")
        if not anterior:
            return "No hay un plan de energía de Nova pendiente de restaurar."
        activo = _activo()
        if activo not in (anterior, ALTO_RENDIMIENTO):
            self._guardar(dict.clear)
            return "Windows tiene otro plan seleccionado. He conservado ese plan."
        if activo != anterior:
            _activar(anterior)
        self._guardar(dict.clear)
        return "El plan de energía original está activo."

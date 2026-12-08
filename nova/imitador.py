"""Imitador de voz: cambia el timbre de una voz por el de una grabación (OpenVoice V2, sin internet).

Se usa así: una voz normal (Piper o Windows) dice la frase y el imitador la
convierte para que suene con el timbre de la grabación de referencia.
"""

import io
import wave
from pathlib import Path

import av
import numpy as np
import torch

from openvoice import utils
from openvoice.mel_processing import spectrogram_torch
from openvoice.models import SynthesizerTrn


def leer_audio(ruta, tasa):
    """Lee cualquier archivo de audio (mp3, wav...) como float32 mono a la tasa pedida."""
    contenedor = av.open(str(ruta))
    remuestreo = av.AudioResampler(format="flt", layout="mono", rate=tasa)
    trozos = []
    for cuadro in contenedor.decode(audio=0):
        for r in remuestreo.resample(cuadro):
            trozos.append(r.to_ndarray().reshape(-1))
    for r in remuestreo.resample(None):
        trozos.append(r.to_ndarray().reshape(-1))
    contenedor.close()
    return np.concatenate(trozos).astype(np.float32)


def wav_a_float(datos_wav, tasa):
    """WAV en memoria (int16) -> float32 mono a la tasa pedida."""
    with wave.open(io.BytesIO(datos_wav)) as w:
        origen = w.getframerate()
        canales = w.getnchannels()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    if canales > 1:
        x = x.reshape(-1, canales).mean(axis=1)
    if origen != tasa and len(x):
        x = np.interp(np.arange(0, len(x), origen / tasa), np.arange(len(x)), x).astype(np.float32)
    return x


def float_a_wav(x, tasa):
    pcm = (np.clip(x, -1.0, 1.0) * 32767).astype(np.int16)
    memoria = io.BytesIO()
    with wave.open(memoria, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(tasa)
        w.writeframes(pcm.tobytes())
    return memoria.getvalue()


def volumen_hablado(x):
    """Volumen medio (RMS) de los trozos donde se habla, sin contar los silencios."""
    x = x[np.abs(x) > 0.02]
    return float(np.sqrt(np.mean(x * x))) if len(x) else 1.0


def quitar_silencios(x, umbral=0.01):
    """Quita el silencio del principio y del final."""
    sonido = np.where(np.abs(x) > umbral)[0]
    return x[sonido[0]:sonido[-1] + 1] if len(sonido) else x


class Imitador:
    def __init__(self, carpeta_modelo, hilos=8):
        carpeta = Path(carpeta_modelo)
        torch.set_num_threads(hilos)
        self._hps = utils.get_hparams_from_file(str(carpeta / "config.json"))
        self.tasa = self._hps.data.sampling_rate
        self._modelo = SynthesizerTrn(
            len(getattr(self._hps, "symbols", [])),
            self._hps.data.filter_length // 2 + 1,
            n_speakers=self._hps.data.n_speakers,
            **self._hps.model,
        )
        punto = torch.load(carpeta / "checkpoint.pth", map_location="cpu", weights_only=True)
        self._modelo.load_state_dict(punto["model"], strict=False)
        self._modelo.eval()

    def _espectro(self, x):
        d = self._hps.data
        y = torch.from_numpy(x).unsqueeze(0)
        return spectrogram_torch(y, d.filter_length, d.sampling_rate, d.hop_length, d.win_length, center=False)

    def huella(self, audios):
        """Saca la "huella" del timbre de uno o varios audios (float32 a self.tasa)."""
        if isinstance(audios, np.ndarray):
            audios = [audios]
        huellas = []
        with torch.no_grad():
            for x in audios:
                espectro = self._espectro(quitar_silencios(x))
                huellas.append(self._modelo.ref_enc(espectro.transpose(1, 2)).unsqueeze(-1))
        return torch.stack(huellas).mean(0)

    def convertir(self, x, huella_origen, huella_destino, tau=0.3):
        """Convierte el audio x (float32 a self.tasa) de un timbre a otro."""
        with torch.no_grad():
            espectro = self._espectro(x)
            longitud = torch.LongTensor([espectro.size(-1)])
            salida = self._modelo.voice_conversion(espectro, longitud, sid_src=huella_origen,
                                                   sid_tgt=huella_destino, tau=tau)[0]
        return salida[0, 0].numpy().astype(np.float32)

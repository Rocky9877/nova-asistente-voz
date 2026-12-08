"""Sonidos cortos de Nova, generados al momento (no hacen falta archivos).

- escucho: dos notas que suben, nada más oír su nombre.
- fin:     dos notas que bajan, cuando deja de escuchar.
- corte:   una nota grave y breve, cuando se le pide que se calle.
- aviso:   tres notas que suben, dos veces, para alarmas, temporizadores y recordatorios.
"""

import numpy as np

TASA = 22050


def _nota(frecuencia, duracion, volumen, caida):
    """Una nota suave, como de cristal: ataque rápido y se apaga poco a poco."""
    t = np.arange(int(TASA * duracion)) / TASA
    onda = (np.sin(2 * np.pi * frecuencia * t)
            + 0.25 * np.sin(2 * np.pi * frecuencia * 2.01 * t)
            + 0.06 * np.sin(2 * np.pi * frecuencia * 3.0 * t))
    envolvente = np.minimum(t / 0.006, 1.0) * np.exp(-t / caida)
    return (volumen * onda * envolvente).astype(np.float32)


def _juntar(notas):
    """notas: [(segundo en que empieza, audio)]. Las suma en una sola pista."""
    largo = max(int(inicio * TASA) + len(audio) for inicio, audio in notas)
    pista = np.zeros(largo, dtype=np.float32)
    for inicio, audio in notas:
        i = int(inicio * TASA)
        pista[i:i + len(audio)] += audio
    return pista


def crear():
    """Devuelve {nombre: muestras float32 a TASA}."""
    return {
        "escucho": _juntar([(0.0, _nota(659.3, 0.35, 0.10, 0.09)),     # mi
                            (0.07, _nota(987.8, 0.45, 0.09, 0.14))]),  # si
        "fin": _juntar([(0.0, _nota(987.8, 0.35, 0.06, 0.09)),
                        (0.08, _nota(659.3, 0.45, 0.06, 0.14))]),
        "corte": _nota(440.0, 0.25, 0.07, 0.06),
        # Tres notas que suben, dos veces: ha llegado la hora de una alarma o un recordatorio.
        "aviso": _juntar([(inicio + paso * 0.16, _nota(frecuencia, 0.6, 0.11, 0.2))
                          for inicio in (0.0, 0.9)
                          for paso, frecuencia in enumerate((784.0, 987.8, 1318.5))]),   # sol, si, mi
    }

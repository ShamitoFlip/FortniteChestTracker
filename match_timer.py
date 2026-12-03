"""Tiempo de la partida desde el primer cofre, independiente del reloj de Windows."""
import math
from time import monotonic


def format_duration(seconds):
    """Mostrar horas completas; None significa que no hay duración registrada."""
    if seconds is None:
        return '—'
    if (isinstance(seconds, bool) or not isinstance(seconds, (int, float))
            or not math.isfinite(seconds) or seconds < 0):
        raise ValueError('La duración debe ser una cantidad finita de segundos no negativos.')
    total = int(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f'{hours:02d}:{minutes:02d}:{seconds:02d}'


class MatchTimer:
    """Una suma inicia; Deshacer y pausar el micrófono no alteran el tiempo."""

    def __init__(self, clock=None):
        self._clock = monotonic if clock is None else clock
        self._started = None

    @property
    def running(self):
        return self._started is not None

    @property
    def elapsed_seconds(self):
        return max(0.0, self._clock() - self._started) if self.running else 0.0

    def start(self):
        """Iniciar una sola vez, también cuando el primer comando suma varios cofres."""
        if not self.running:
            self._started = self._clock()

    def reset(self):
        """Descartar el cronómetro tras guardar o reiniciar explícitamente."""
        self._started = None

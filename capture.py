"""Captura externa de pantalla; no interactúa con el juego."""
import cv2
import ctypes
import sys
from collections import deque
from threading import Condition, Event, Thread
import time
import math
import mss
import numpy as np


def game_is_foreground():
    """Filtro de ventana de Windows; no consulta memoria ni procesos del juego."""
    if sys.platform != 'win32':
        return False
    from ctypes import wintypes
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    title = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(user32.GetForegroundWindow(), title, len(title))
    # No aceptar la ventana "Fortnite Chest Tracker" ni el proyecto en VS Code.
    return title.value.strip().casefold() == 'fortnite'


def monitors():
    with mss.mss() as sct:
        return [dict(item) for item in sct.monitors[1:]]


class ScreenCapture:
    def __init__(self, monitor=1):
        self.monitor = monitor
        self.sct = None

    def __enter__(self):
        self.sct = mss.mss()
        try:
            if not 1 <= self.monitor < len(self.sct.monitors):
                raise ValueError('Monitor inválido. Consulta --list-monitors.')
            self.region = self.sct.monitors[self.monitor]
        except BaseException:
            self.close()
            raise
        return self

    def read(self):
        return cv2.cvtColor(np.asarray(self.sct.grab(self.region)), cv2.COLOR_BGRA2BGR)

    def close(self):
        if self.sct is not None:
            self.sct.close()
            self.sct = None

    def __exit__(self, *args):
        self.close()


def frames(monitor=1):
    """Compatibilidad con la interfaz original; cerrar el generador al terminar."""
    with ScreenCapture(monitor) as capture:
        while True:
            yield capture.read()


class LatestCapture:
    """MSS en su propio hilo; un solo fotograma disponible, sin cola creciente."""
    def __init__(self, monitor=1, fps=30, factory=None):
        if not math.isfinite(fps) or fps <= 0:
            raise ValueError('FPS de captura debe ser positivo y finito')
        self.monitor, self.limit = monitor, fps
        self.factory = factory if factory is not None else ScreenCapture
        self.condition = Condition()
        self.stop = Event()
        self.ready = Event()
        self.thread = None
        self.latest = None
        self.sequence = 0
        self.last_read = 0
        self.timestamp = 0
        self.read_timestamp = 0
        self.error = None
        self.times = deque(maxlen=max(2, min(240, int(fps * 2))))
        self.dropped = 0

    def _run(self):
        try:
            # Crear y cerrar MSS en el mismo hilo: sus recursos son locales al hilo.
            with self.factory(self.monitor) as capture:
                self.ready.set()
                while not self.stop.is_set():
                    started = time.perf_counter()
                    frame = capture.read()
                    stamp = time.perf_counter()
                    with self.condition:
                        self.latest = frame
                        self.timestamp = stamp
                        self.sequence += 1
                        self.times.append(stamp)
                        self.condition.notify_all()
                    # Esperas cortas e interrumpibles, sin espera activa ni cola de frames.
                    deadline = started + 1 / self.limit
                    while not self.stop.is_set():
                        remaining = deadline - time.perf_counter()
                        if remaining <= 0:
                            break
                        time.sleep(min(remaining, .01))
        except BaseException as exc:
            with self.condition:
                self.error = exc
                self.condition.notify_all()
        finally:
            self.ready.set()

    def __enter__(self):
        self.thread = Thread(target=self._run, name='captura-mss')
        self.thread.start()
        try:
            self.ready.wait()
            if self.error:
                raise self.error
        except BaseException:
            self.close()
            raise
        return self

    def read(self):
        with self.condition:
            while self.sequence <= self.last_read and self.error is None and not self.stop.is_set():
                self.condition.wait(timeout=.05)
            if self.error is not None:
                raise self.error
            if self.sequence <= self.last_read:
                raise RuntimeError('La captura ya está cerrada')
            self.dropped += max(0, self.sequence - self.last_read - 1)
            self.last_read = self.sequence
            self.read_timestamp = self.timestamp
            return self.latest

    @property
    def fps(self):
        with self.condition:
            times = list(self.times)
        return (len(times) - 1) / (times[-1] - times[0]) if len(times) > 1 and times[-1] > times[0] else 0

    def close(self):
        self.stop.set()
        with self.condition:
            self.condition.notify_all()
        if self.thread:
            self.thread.join()

    def __exit__(self, *args):
        self.close()

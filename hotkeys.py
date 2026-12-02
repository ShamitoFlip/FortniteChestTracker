"""Consulta opcional del estado de F6/F7/F8; sin hooks ni teclas simuladas."""
import ctypes
import sys

VIRTUAL_KEYS = {0x75: 'abiertos', 0x76: 'destruidos', 0x77: 'negativos'}


def local_label(key):
    # waitKeyEx de OpenCV/Win32 conserva el código virtual en los bits altos.
    return {0x750000: 'abiertos', 0x760000: 'destruidos', 0x770000: 'negativos',
            ord('1'): 'abiertos', ord('2'): 'destruidos', ord('3'): 'negativos'}.get(key)


class BackgroundKeys:
    def __init__(self, enabled=False, bindings=None):
        self.bindings=dict(VIRTUAL_KEYS if bindings is None else bindings)
        self.read_state = None
        self.held = set()
        if enabled:
            if sys.platform != 'win32':
                print('Teclas en segundo plano disponibles solo en Windows; usa los controles locales.')
                return
            user32 = ctypes.WinDLL('user32', use_last_error=True)
            self.read_state = user32.GetAsyncKeyState
            self.read_state.argtypes = [ctypes.c_int]
            self.read_state.restype = ctypes.c_short
            # Una tecla ya sostenida al iniciar no cuenta como pulsación nueva.
            self.held = {key for key in self.bindings if self.read_state(key) & 0x8000}

    def poll(self):
        if self.read_state is None:
            return []
        # Usar el bit alto; el bit de "pulsado desde la última consulta" no es fiable.
        down = {key for key in self.bindings if self.read_state(key) & 0x8000}
        pressed = down - self.held
        self.held = down
        return [self.bindings[key] for key in sorted(pressed)]

"""Un atajo configurable mediante consulta de estado, sin hooks ni input simulado.

Solo se consulta GetAsyncKeyState; no se registra ni se reserva la combinación.
Los botones DPI u otros botones especiales del mouse necesitan que su fabricante
los exponga como una tecla o como uno de los cinco botones estándar de Windows.
"""

from dataclasses import dataclass, replace
import ctypes
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Callable

from app_paths import user_data_root


MOD_CTRL = 1
MOD_ALT = 2
MOD_SHIFT = 4
MOD_ALL = MOD_CTRL | MOD_ALT | MOD_SHIFT

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_ESCAPE = 0x1B
VK_LWIN = 0x5B
VK_RWIN = 0x5C

MOUSE_VKS = frozenset({0x01, 0x02, 0x04, 0x05, 0x06})
_CTRL_VKS = frozenset({VK_CONTROL, 0xA2, 0xA3})
_ALT_VKS = frozenset({VK_MENU, 0xA4, 0xA5})
_SHIFT_VKS = frozenset({VK_SHIFT, 0xA0, 0xA1})
_WIN_VKS = frozenset({VK_LWIN, VK_RWIN})
_MODIFIER_VKS = _CTRL_VKS | _ALT_VKS | _SHIFT_VKS | _WIN_VKS
_FORBIDDEN_VKS = _MODIFIER_VKS | {VK_ESCAPE}
_CAPTURE_VKS = tuple(range(1, 255))

DEFAULT_SETTINGS_PATH = user_data_root() / "voice_shortcuts.json"


class ShortcutSettingsError(ValueError):
    """La configuración no se pudo leer, validar o guardar."""


@dataclass(frozen=True)
class ShortcutBinding:
    vk: int
    modifiers: int = 0
    amount: int = 1
    enabled: bool = True

    def __post_init__(self):
        if type(self.vk) is not int or not 1 <= self.vk <= 254:
            raise ShortcutSettingsError("La tecla debe ser un código virtual de Windows entre 1 y 254.")
        if self.vk in _FORBIDDEN_VKS:
            raise ShortcutSettingsError("Elige una tecla principal: Escape, Windows y los modificadores solos están reservados.")
        if type(self.modifiers) is not int or self.modifiers < 0 or self.modifiers & ~MOD_ALL:
            raise ShortcutSettingsError("Los modificadores permitidos son Ctrl, Alt y Shift.")
        if type(self.amount) is not int or not 1 <= self.amount <= 10000:
            raise ShortcutSettingsError("La cantidad debe ser un número entero entre 1 y 10000.")
        if type(self.enabled) is not bool:
            raise ShortcutSettingsError("El estado del atajo debe ser verdadero o falso.")

    @property
    def is_mouse(self):
        return self.vk in MOUSE_VKS


def binding_label(binding: ShortcutBinding | None) -> str:
    """Nombre de presentación; la etiqueta no implica una reserva del sistema."""
    if binding is None:
        return "Sin asignar"
    names = {
        0x01: "Mouse izquierdo", 0x02: "Mouse derecho", 0x04: "Mouse central",
        0x05: "Mouse X1", 0x06: "Mouse X2", 0x08: "Retroceso", 0x09: "Tab",
        0x0C: "Borrar", 0x0D: "Intro", 0x13: "Pausa", 0x14: "Bloq Mayús",
        0x20: "Espacio", 0x21: "Re Pág", 0x22: "Av Pág", 0x23: "Fin",
        0x24: "Inicio", 0x25: "Flecha izquierda", 0x26: "Flecha arriba",
        0x27: "Flecha derecha", 0x28: "Flecha abajo", 0x2C: "Impr Pant",
        0x2D: "Insert", 0x2E: "Supr", 0x5D: "Menú", 0x6A: "Num *",
        0x6B: "Num +", 0x6D: "Num -", 0x6E: "Num .", 0x6F: "Num /",
        0x90: "Bloq Num", 0x91: "Bloq Despl",
    }
    if 0x30 <= binding.vk <= 0x39 or 0x41 <= binding.vk <= 0x5A:
        name = chr(binding.vk)
    elif 0x70 <= binding.vk <= 0x87:
        name = f"F{binding.vk - 0x6F}"
    elif 0x60 <= binding.vk <= 0x69:
        name = f"Num {binding.vk - 0x60}"
    else:
        # Los códigos OEM cambian según la distribución del teclado.
        name = names.get(binding.vk, f"Tecla VK 0x{binding.vk:02X}")
    parts = []
    for mask, text in ((MOD_CTRL, "Ctrl"), (MOD_ALT, "Alt"), (MOD_SHIFT, "Shift")):
        if binding.modifiers & mask:
            parts.append(text)
    return " + ".join(parts + [name])


def _binding_payload(binding):
    if binding is None:
        return None
    if not isinstance(binding, ShortcutBinding):
        raise ShortcutSettingsError("La configuración del atajo no es válida.")
    return {"vk": binding.vk, "modifiers": binding.modifiers,
            "amount": binding.amount, "enabled": binding.enabled}


def load_settings(settings_path=DEFAULT_SETTINGS_PATH) -> ShortcutBinding | None:
    """Un archivo ausente significa que todavía no existe un atajo habilitado."""
    path = Path(settings_path)
    try:
        with path.open("r", encoding="utf-8") as stream:
            payload = json.load(stream)
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError, ValueError) as exc:
        raise ShortcutSettingsError(f"No se pudo leer la configuración de atajos: {exc}") from exc
    if (type(payload) is not dict or set(payload) != {"version", "binding"}
            or type(payload["version"]) is not int or payload["version"] != 1):
        raise ShortcutSettingsError("La configuración de atajos debe usar el formato JSON de versión 1.")
    binding = payload["binding"]
    if binding is None:
        return None
    if type(binding) is not dict or set(binding) != {"vk", "modifiers", "amount", "enabled"}:
        raise ShortcutSettingsError("La configuración debe incluir tecla, modificadores, cantidad y estado del atajo.")
    return ShortcutBinding(**binding)


def save_settings(settings_path, binding: ShortcutBinding | None) -> None:
    """Reemplaza el archivo solo después de escribir y sincronizar un JSON válido."""
    payload = {"version": 1, "binding": _binding_payload(binding)}
    path = Path(settings_path)
    temporary_path = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                         prefix=f".{path.name}.", suffix=".tmp",
                                         dir=path.parent, delete=False) as stream:
            temporary_path = Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, path)
        temporary_path = None
    except OSError as exc:
        raise ShortcutSettingsError(f"No se pudo guardar la configuración de atajos: {exc}") from exc
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


def _native_reader():
    if sys.platform != "win32":
        return None
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        read_state = user32.GetAsyncKeyState
        read_state.argtypes = [ctypes.c_int]
        read_state.restype = ctypes.c_short
        return read_state
    except (AttributeError, OSError):
        return None


def _modifier_mask(down):
    mask = 0
    for keys, flag in ((_CTRL_VKS, MOD_CTRL), (_ALT_VKS, MOD_ALT), (_SHIFT_VKS, MOD_SHIFT)):
        if down & keys:
            mask |= flag
    return mask


class ShortcutController:
    """Controlador sin hilos; la interfaz llama poll aproximadamente cada 20 ms.

    poll devuelve una cantidad solo al pasar la tecla principal de suelta a
    pulsada, con exactamente los modificadores configurados y sin Windows.
    La captura completa del teclado existe únicamente entre start_capture y
    stop_capture (o su finalización automática).
    """

    def __init__(self, settings_path=DEFAULT_SETTINGS_PATH,
                 read_state: Callable[[int], int] | None = None):
        self.settings_path = Path(settings_path)
        self._read_state = read_state if read_state is not None else _native_reader()
        self._binding = None
        self._closed = False
        self._suspended = False
        self._primary_held = False
        self._capturing = False
        self._capture_held = set()
        self._capture_blocked = set()
        self.capture_cancelled = False
        self.last_error = ""
        try:
            self._binding = load_settings(self.settings_path)
        except ShortcutSettingsError as exc:
            # No se reemplaza un archivo inválido por una configuración vacía.
            self.last_error = str(exc)
        self._baseline_selected()

    @property
    def binding(self):
        return self._binding

    @property
    def available(self):
        return not self._closed and self._read_state is not None

    @property
    def capturing(self):
        return self._capturing

    def _read_down(self, keys):
        if not self.available:
            return set()
        try:
            # Solo el bit alto representa el estado actual; no se usa el bit bajo.
            return {vk for vk in keys if self._read_state(vk) & 0x8000}
        except OSError as exc:
            self.last_error = f"No se pudo consultar el estado del atajo: {exc}"
            self._read_state = None
            return set()

    def _baseline_selected(self):
        self._primary_held = bool(self._binding and self._binding.enabled
                                  and self._read_down((self._binding.vk,)))

    def configure(self, binding: ShortcutBinding) -> None:
        if not isinstance(binding, ShortcutBinding):
            raise ShortcutSettingsError("La configuración del atajo no es válida.")
        # Si guardar falla, tanto el binding activo como el archivo previo siguen vigentes.
        save_settings(self.settings_path, binding)
        self._binding = binding
        self.last_error = ""
        self.stop_capture()
        self._baseline_selected()

    def disable(self) -> None:
        if self._binding is not None:
            self.configure(replace(self._binding, enabled=False))

    def suspend(self, suspended: bool) -> None:
        if type(suspended) is not bool:
            raise ValueError("El estado de suspensión debe ser verdadero o falso.")
        if suspended == self._suspended:
            return
        self._suspended = suspended
        self._primary_held = False
        if not suspended:
            self._baseline_selected()

    def poll(self) -> int:
        binding = self._binding
        if (not self.available or self._suspended or self._capturing
                or binding is None or not binding.enabled):
            return 0
        # Revisar la tecla principal siempre a 20 ms. Los modificadores solo
        # hacen falta ante un flanco nuevo; sostener o soltar no puede sumar.
        primary_down = binding.vk in self._read_down((binding.vk,))
        if not self.available:
            return 0
        fresh_press = primary_down and not self._primary_held
        self._primary_held = primary_down
        if not fresh_press:
            return 0
        down = self._read_down(_MODIFIER_VKS)
        if (self.available and not down & _WIN_VKS
                and _modifier_mask(down) == binding.modifiers):
            return binding.amount
        return 0

    def start_capture(self) -> bool:
        self.stop_capture()
        self.capture_cancelled = False
        if not self.available:
            self.last_error = "La captura de atajos está disponible solo con el lector de teclas de Windows."
            return False
        down = self._read_down(_CAPTURE_VKS)
        if not self.available:
            return False
        self._capturing = True
        self._capture_held = down
        # Todo lo sostenido al abrir debe soltarse antes de aceptar otra entrada.
        self._capture_blocked = set(down)
        return True

    def poll_capture(self) -> ShortcutBinding | None:
        if not self._capturing or not self.available:
            return None
        down = self._read_down(_CAPTURE_VKS)
        if not self.available:
            self.stop_capture()
            return None
        pressed = down - self._capture_held
        self._capture_held = down
        if VK_ESCAPE in pressed:
            self.stop_capture()
            self.capture_cancelled = True
            return None
        if self._capture_blocked:
            self._capture_blocked.intersection_update(down)
            if self._capture_blocked:
                return None
        if down & _WIN_VKS:
            return None
        candidates = pressed - _FORBIDDEN_VKS
        if not candidates:
            return None
        binding = ShortcutBinding(vk=min(candidates), modifiers=_modifier_mask(down), enabled=False)
        self.stop_capture()
        return binding

    def stop_capture(self) -> None:
        was_capturing = self._capturing
        self._capturing = False
        self._capture_held = set()
        self._capture_blocked = set()
        if was_capturing:
            self._baseline_selected()

    def close(self) -> None:
        self._closed = True
        self._capturing = False
        self._capture_held = set()
        self._capture_blocked = set()
        self._primary_held = False
        self._read_state = None

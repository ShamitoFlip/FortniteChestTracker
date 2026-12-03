"""Atajos configurables mediante consulta de estado, sin hooks ni input simulado.

Solo se consulta GetAsyncKeyState; no se registra ni se reserva la combinación.
Los botones DPI u otros botones especiales del mouse necesitan que su fabricante
los exponga como una tecla o como uno de los cinco botones estándar de Windows.
"""

from dataclasses import dataclass, replace
from collections.abc import Mapping
import ctypes
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Callable
from types import MappingProxyType

from app_paths import user_data_root


MOD_CTRL = 1
MOD_ALT = 2
MOD_SHIFT = 4
MOD_ALL = MOD_CTRL | MOD_ALT | MOD_SHIFT
ACTIONS = ("add", "undo", "save")
ACTION_LABELS = {"add": "Sumar cofres", "undo": "Deshacer", "save": "Guardar partida"}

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


@dataclass(frozen=True)
class ShortcutEvent:
    action: str
    amount: int = 1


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


def _binding_from_payload(binding):
    if binding is None:
        return None
    if type(binding) is not dict or set(binding) != {"vk", "modifiers", "amount", "enabled"}:
        raise ShortcutSettingsError("La configuración debe incluir tecla, modificadores, cantidad y estado del atajo.")
    return ShortcutBinding(**binding)


def _validate_bindings(bindings):
    if not isinstance(bindings, Mapping) or set(bindings) != set(ACTIONS):
        raise ShortcutSettingsError("La configuración debe incluir sumar, deshacer y guardar partida.")
    validated = {}
    occupied = {}
    for action in ACTIONS:
        binding = bindings[action]
        if binding is not None and not isinstance(binding, ShortcutBinding):
            raise ShortcutSettingsError("La configuración del atajo no es válida.")
        if binding is not None and binding.enabled:
            combination = (binding.vk, binding.modifiers)
            if combination in occupied:
                previous = ACTION_LABELS[occupied[combination]]
                raise ShortcutSettingsError(f'Los atajos de «{previous}» y «{ACTION_LABELS[action]}» son iguales. Elige combinaciones distintas.')
            occupied[combination] = action
        validated[action] = binding
    return validated


def load_bindings(settings_path=DEFAULT_SETTINGS_PATH):
    """Leer v1/v2 sin crear archivos ni migrar una configuración existente."""
    path = Path(settings_path)
    try:
        with path.open("r", encoding="utf-8") as stream:
            payload = json.load(stream)
    except FileNotFoundError:
        return dict.fromkeys(ACTIONS)
    except (OSError, UnicodeError, ValueError) as exc:
        raise ShortcutSettingsError(f"No se pudo leer la configuración de atajos: {exc}") from exc
    if type(payload) is not dict or type(payload.get("version")) is not int:
        raise ShortcutSettingsError("La configuración de atajos debe usar el formato JSON de versión 1 o 2.")
    if payload["version"] == 1 and set(payload) == {"version", "binding"}:
        return {"add": _binding_from_payload(payload["binding"]), "undo": None, "save": None}
    if payload["version"] == 2 and set(payload) == {"version", "bindings"}:
        values = payload["bindings"]
        if type(values) is dict and set(values) == set(ACTIONS):
            return _validate_bindings({action: _binding_from_payload(values[action]) for action in ACTIONS})
    raise ShortcutSettingsError("La configuración de atajos debe usar el formato JSON de versión 1 o 2.")


def load_settings(settings_path=DEFAULT_SETTINGS_PATH) -> ShortcutBinding | None:
    """API anterior: obtener el atajo de suma, también desde un archivo v2."""
    return load_bindings(settings_path)["add"]


def save_settings(settings_path, binding: ShortcutBinding | None) -> None:
    """API anterior: escribir expresamente un único atajo en formato v1."""
    payload = {"version": 1, "binding": _binding_payload(binding)}
    _save_payload(settings_path, payload)


def save_bindings(settings_path, bindings) -> None:
    """Guardar las tres acciones en v2 después de validar los conflictos."""
    values = _validate_bindings(bindings)
    _save_payload(settings_path, {"version": 2, "bindings": {
        action: _binding_payload(values[action]) for action in ACTIONS}})


def _save_payload(settings_path, payload):
    """Reemplazar el archivo solo después de escribir y sincronizar el JSON."""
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

    poll_actions devuelve una acción al pasar su tecla principal de suelta a
    pulsada, con exactamente los modificadores configurados y sin Windows.
    poll conserva la API anterior y devuelve solo la cantidad de sumar.
    La captura completa del teclado existe únicamente entre start_capture y
    stop_capture (o su finalización automática).
    """

    def __init__(self, settings_path=DEFAULT_SETTINGS_PATH,
                 read_state: Callable[[int], int] | None = None):
        self.settings_path = Path(settings_path)
        self._read_state = read_state if read_state is not None else _native_reader()
        self._binding = None
        self._bindings = dict.fromkeys(ACTIONS)
        self._enabled_actions = ()
        self._primary_keys = ()
        self._held_primary = set()
        self._closed = False
        self._suspended = False
        self._primary_held = False
        self._capturing = False
        self._capture_held = set()
        self._capture_blocked = set()
        self.capture_cancelled = False
        self.last_error = ""
        try:
            self._bindings = load_bindings(self.settings_path)
            self._binding = self._bindings["add"]
        except ShortcutSettingsError as exc:
            # No se reemplaza un archivo inválido por una configuración vacía.
            self.last_error = str(exc)
        self._refresh_binding_keys()
        self._baseline_selected()

    @property
    def binding(self):
        return self._binding

    @property
    def bindings(self):
        return MappingProxyType(self._bindings)

    @property
    def has_enabled_bindings(self):
        return bool(self._enabled_actions)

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

    def _refresh_binding_keys(self):
        self._enabled_actions = tuple((action, self._bindings[action]) for action in ACTIONS
                                      if self._bindings[action] is not None and self._bindings[action].enabled)
        self._primary_keys = tuple(sorted({binding.vk for _, binding in self._enabled_actions}))

    def _baseline_selected(self):
        self._held_primary = self._read_down(self._primary_keys) if self._primary_keys else set()
        self._primary_held = bool(self._binding and self._binding.enabled
                                  and self._binding.vk in self._held_primary)

    def configure(self, binding: ShortcutBinding) -> None:
        if not isinstance(binding, ShortcutBinding):
            raise ShortcutSettingsError("La configuración del atajo no es válida.")
        self.configure_action("add", binding)

    def configure_action(self, action, binding) -> None:
        if action not in ACTIONS:
            raise ShortcutSettingsError("La acción del atajo no es válida.")
        values = dict(self._bindings)
        values[action] = binding
        self.configure_bindings(values)

    def configure_bindings(self, bindings) -> None:
        # Si validar o guardar falla, siguen vigentes el archivo y los tres atajos.
        values = _validate_bindings(bindings)
        save_bindings(self.settings_path, values)
        self._bindings = values
        self._binding = values["add"]
        self._refresh_binding_keys()
        self.last_error = ""
        self.stop_capture()
        self._baseline_selected()

    def disable(self) -> None:
        self.disable_action("add")

    def disable_action(self, action) -> None:
        if action not in ACTIONS:
            raise ShortcutSettingsError("La acción del atajo no es válida.")
        binding = self._bindings[action]
        if binding is not None:
            self.configure_action(action, replace(binding, enabled=False))

    def for_action(self, action):
        if action not in ACTIONS:
            raise ShortcutSettingsError("La acción del atajo no es válida.")
        return _ActionController(self, action)

    def suspend(self, suspended: bool) -> None:
        if type(suspended) is not bool:
            raise ValueError("El estado de suspensión debe ser verdadero o falso.")
        if suspended == self._suspended:
            return
        self._suspended = suspended
        self._primary_held = False
        self._held_primary = set()
        if not suspended:
            self._baseline_selected()

    def poll(self) -> int:
        return next((event.amount for event in self.poll_actions() if event.action == "add"), 0)

    def poll_actions(self) -> tuple[ShortcutEvent, ...]:
        if (not self.available or self._suspended or self._capturing
                or not self._enabled_actions):
            return ()
        # Cada primaria única se consulta una vez por tick, aunque dos acciones
        # usen esa misma tecla con distintos modificadores.
        down = self._read_down(self._primary_keys)
        if not self.available:
            return ()
        fresh = down - self._held_primary
        self._held_primary = down
        self._primary_held = bool(self._binding and self._binding.enabled and self._binding.vk in down)
        # Dos pulsaciones simultáneas se consumen sin ejecutar ninguna acción.
        if len(fresh) != 1:
            return ()
        modifiers = self._read_down(_MODIFIER_VKS)
        if not self.available or modifiers & _WIN_VKS:
            return ()
        mask = _modifier_mask(modifiers)
        matches = [(action, binding) for action, binding in self._enabled_actions
                   if binding.vk in fresh and binding.modifiers == mask]
        if len(matches) != 1:
            return ()
        action, binding = matches[0]
        return (ShortcutEvent(action, binding.amount if action == "add" else 1),)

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
        self._held_primary = set()
        self._read_state = None


class _ActionController:
    """Adaptador del editor anterior; captura y suspensión pertenecen al conjunto."""

    def __init__(self, controller, action):
        self._controller = controller
        self.action = action
        self._previous_suspended = None

    @property
    def binding(self):
        return self._controller.bindings[self.action]

    @property
    def available(self):
        return self._controller.available

    @property
    def capturing(self):
        return self._controller.capturing

    @property
    def capture_cancelled(self):
        return self._controller.capture_cancelled

    @property
    def last_error(self):
        return self._controller.last_error

    def configure(self, binding):
        if not isinstance(binding, ShortcutBinding):
            raise ShortcutSettingsError("La configuración del atajo no es válida.")
        self._controller.configure_action(self.action, binding)

    def disable(self):
        self._controller.disable_action(self.action)

    def suspend(self, suspended):
        if type(suspended) is not bool:
            raise ValueError("El estado de suspensión debe ser verdadero o falso.")
        if suspended:
            if self._previous_suspended is None:
                self._previous_suspended = self._controller._suspended
            self._controller.suspend(True)
        elif self._previous_suspended is not None:
            previous = self._previous_suspended
            self._previous_suspended = None
            self._controller.suspend(previous)

    def start_capture(self):
        return self._controller.start_capture()

    def poll_capture(self):
        return self._controller.poll_capture()

    def stop_capture(self):
        self._controller.stop_capture()

    def poll(self):
        return next((event.amount for event in self._controller.poll_actions() if event.action == self.action), 0)

    def close(self):
        self._controller.close()

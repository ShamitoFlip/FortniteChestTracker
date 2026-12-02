"""Pruebas del atajo sin consultar hardware ni abrir una interfaz gráfica."""

from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import voice_shortcuts as shortcuts


class FakeKeys:
    def __init__(self):
        self.down = set()
        self.low_only = set()
        self.calls = []

    def __call__(self, vk):
        self.calls.append(vk)
        return (0x8000 if vk in self.down else 0) | (1 if vk in self.low_only else 0)


class BindingTests(unittest.TestCase):
    def test_defaults_and_readable_labels(self):
        binding = shortcuts.ShortcutBinding(ord("K"))
        self.assertEqual((binding.modifiers, binding.amount, binding.enabled), (0, 1, True))
        self.assertEqual(shortcuts.binding_label(binding), "K")
        self.assertEqual(shortcuts.binding_label(replace(binding, modifiers=7)), "Ctrl + Alt + Shift + K")
        self.assertEqual(shortcuts.binding_label(None), "Sin asignar")
        self.assertEqual(shortcuts.binding_label(shortcuts.ShortcutBinding(0x7B)), "F12")
        self.assertEqual(shortcuts.binding_label(shortcuts.ShortcutBinding(0xBA)), "Tecla VK 0xBA")

    def test_all_five_standard_mouse_buttons(self):
        for vk in (1, 2, 4, 5, 6):
            with self.subTest(vk=vk):
                binding = shortcuts.ShortcutBinding(vk)
                self.assertTrue(binding.is_mouse)
                self.assertIn("Mouse", shortcuts.binding_label(binding))
        self.assertFalse(shortcuts.ShortcutBinding(ord("K")).is_mouse)

    def test_reject_invalid_or_reserved_primary_keys(self):
        for vk in (0, 255, True, "K", 0x10, 0x11, 0x12, 0x1B, 0x5B, 0x5C,
                   0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5):
            with self.subTest(vk=vk), self.assertRaises(shortcuts.ShortcutSettingsError):
                shortcuts.ShortcutBinding(vk)

    def test_strict_quantity_modifier_and_enabled_types(self):
        for field, values in (("amount", (0, 10001, 1.0, True, "1")),
                              ("modifiers", (-1, 8, 1.0, True, "1")),
                              ("enabled", (0, 1, "true", None))):
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(shortcuts.ShortcutSettingsError):
                    shortcuts.ShortcutBinding(ord("K"), **{field: value})
        self.assertEqual(shortcuts.ShortcutBinding(ord("K"), amount=10000).amount, 10000)


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "voice_shortcuts.json"

    def test_missing_file_is_unassigned_and_does_not_create_file(self):
        self.assertIsNone(shortcuts.load_settings(self.path))
        self.assertFalse(self.path.exists())

    def test_version_one_round_trip_and_explicit_unassigned(self):
        binding = shortcuts.ShortcutBinding(5, modifiers=shortcuts.MOD_CTRL, amount=13, enabled=False)
        shortcuts.save_settings(self.path, binding)
        self.assertEqual(shortcuts.load_settings(self.path), binding)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["version"], 1)
        shortcuts.save_settings(self.path, None)
        self.assertIsNone(shortcuts.load_settings(self.path))

    def test_reject_malformed_or_incomplete_settings_without_changes(self):
        examples = ["{", "[]", '{"version":2,"binding":null}',
                    '{"version":true,"binding":null}', '{"version":1}',
                    '{"version":1,"binding":{"vk":75}}',
                    '{"version":1,"binding":{"vk":75,"modifiers":0,"amount":0,"enabled":true}}',
                    '{"version":1,"binding":{"vk":75,"modifiers":0,"amount":1,"enabled":1}}']
        for payload in examples:
            with self.subTest(payload=payload):
                self.path.write_text(payload, encoding="utf-8")
                with self.assertRaises(shortcuts.ShortcutSettingsError):
                    shortcuts.load_settings(self.path)
                self.assertEqual(self.path.read_text(encoding="utf-8"), payload)

    def test_failed_atomic_replace_keeps_original_and_removes_temporary(self):
        original = shortcuts.ShortcutBinding(ord("A"))
        shortcuts.save_settings(self.path, original)
        old_bytes = self.path.read_bytes()
        with patch.object(shortcuts.os, "replace", side_effect=PermissionError("bloqueado")):
            with self.assertRaisesRegex(shortcuts.ShortcutSettingsError, "guardar"):
                shortcuts.save_settings(self.path, shortcuts.ShortcutBinding(ord("B")))
        self.assertEqual(self.path.read_bytes(), old_bytes)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_save_can_create_settings_parent(self):
        nested = self.path.parent / "config" / self.path.name
        shortcuts.save_settings(nested, shortcuts.ShortcutBinding(ord("K")))
        self.assertEqual(shortcuts.load_settings(nested).vk, ord("K"))


class _ControllerCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "voice_shortcuts.json"
        self.keys = FakeKeys()
        self.controller = shortcuts.ShortcutController(self.path, self.keys)
        self.addCleanup(self.controller.close)

    def configure(self, vk=ord("K"), modifiers=0, amount=1, enabled=True):
        binding = shortcuts.ShortcutBinding(vk, modifiers, amount, enabled)
        self.controller.configure(binding)
        return binding


class ControllerTests(_ControllerCase):
    def test_no_file_means_no_binding_and_no_key_reads(self):
        self.assertIsNone(self.controller.binding)
        self.assertTrue(self.controller.available)
        self.assertEqual(self.controller.poll(), 0)
        self.assertEqual(self.keys.calls, [])
        self.assertFalse(self.path.exists())

    def test_press_adds_configured_amount_once_and_release_rearms(self):
        self.configure(amount=17)
        self.keys.down = {ord("K")}
        self.assertEqual(self.controller.poll(), 17)
        self.assertEqual(self.controller.poll(), 0)
        self.assertEqual(self.controller.poll(), 0)
        self.keys.down.clear()
        self.assertEqual(self.controller.poll(), 0)
        self.keys.down = {ord("K")}
        self.assertEqual(self.controller.poll(), 17)

    def test_low_bit_is_never_a_press(self):
        self.configure()
        self.keys.low_only = {ord("K")}
        self.assertEqual(self.controller.poll(), 0)
        self.keys.down = {ord("K")}
        self.assertEqual(self.controller.poll(), 1)

    def test_held_on_configure_and_load_is_ignored_until_release(self):
        self.keys.down = {ord("K")}
        self.configure()
        self.assertEqual(self.controller.poll(), 0)
        loaded = shortcuts.ShortcutController(self.path, self.keys)
        self.addCleanup(loaded.close)
        self.assertEqual(loaded.poll(), 0)
        self.keys.down.clear()
        self.assertEqual(loaded.poll(), 0)
        self.keys.down = {ord("K")}
        self.assertEqual(loaded.poll(), 1)

    def test_exact_modifiers_and_windows_key_exclusion(self):
        self.configure(modifiers=shortcuts.MOD_CTRL | shortcuts.MOD_ALT)
        for down, expected in (({ord("K")}, 0),
                               ({ord("K"), shortcuts.VK_CONTROL}, 0),
                               ({ord("K"), shortcuts.VK_CONTROL, shortcuts.VK_MENU, shortcuts.VK_SHIFT}, 0),
                               ({ord("K"), shortcuts.VK_CONTROL, shortcuts.VK_MENU, shortcuts.VK_LWIN}, 0),
                               ({ord("K"), shortcuts.VK_CONTROL, shortcuts.VK_MENU, shortcuts.VK_RWIN}, 0),
                               ({ord("K"), shortcuts.VK_CONTROL, shortcuts.VK_MENU}, 1),
                               ({ord("K"), 0xA3, 0xA4}, 1)):
            with self.subTest(down=down):
                self.keys.down.clear()
                self.controller.poll()
                self.keys.down = down
                self.assertEqual(self.controller.poll(), expected)

    def test_adding_modifiers_to_held_primary_is_not_a_fresh_press(self):
        self.configure(modifiers=shortcuts.MOD_CTRL)
        self.keys.down = {ord("K")}
        self.assertEqual(self.controller.poll(), 0)
        self.keys.down.add(shortcuts.VK_CONTROL)
        self.assertEqual(self.controller.poll(), 0)

    def test_mouse_buttons_work_with_one_press_edge(self):
        for vk in shortcuts.MOUSE_VKS:
            with self.subTest(vk=vk):
                self.keys.down.clear()
                self.configure(vk=vk, amount=3)
                self.keys.down = {vk}
                self.assertEqual(self.controller.poll(), 3)
                self.assertEqual(self.controller.poll(), 0)

    def test_regular_poll_only_reads_selected_key_and_modifier_states(self):
        self.configure()
        self.keys.calls.clear()
        self.controller.poll()
        allowed = {ord("K"), 0x10, 0x11, 0x12, 0x5B, 0x5C, *range(0xA0, 0xA6)}
        self.assertEqual(set(self.keys.calls), allowed)
        self.assertNotIn(ord("A"), self.keys.calls)

    def test_disable_is_persisted_and_has_no_reads(self):
        binding = self.configure()
        self.controller.disable()
        self.assertEqual(self.controller.binding, replace(binding, enabled=False))
        self.assertFalse(shortcuts.load_settings(self.path).enabled)
        self.keys.calls.clear()
        self.keys.down = {ord("K")}
        self.assertEqual(self.controller.poll(), 0)
        self.assertEqual(self.keys.calls, [])

    def test_suspend_ignores_presses_and_resume_baselines_held_key(self):
        self.configure()
        self.controller.suspend(True)
        self.keys.calls.clear()
        self.keys.down = {ord("K")}
        self.assertEqual(self.controller.poll(), 0)
        self.assertEqual(self.keys.calls, [])
        self.controller.suspend(False)
        self.assertEqual(self.controller.poll(), 0)
        self.keys.down.clear()
        self.controller.poll()
        self.keys.down = {ord("K")}
        self.assertEqual(self.controller.poll(), 1)

    def test_invalid_config_is_reported_without_replacing_file(self):
        self.path.write_text("corrupto", encoding="utf-8")
        loaded = shortcuts.ShortcutController(self.path, self.keys)
        self.addCleanup(loaded.close)
        self.assertIsNone(loaded.binding)
        self.assertIn("configuración", loaded.last_error)
        self.assertEqual(loaded.poll(), 0)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "corrupto")

    def test_failed_configure_keeps_old_binding_active(self):
        original = self.configure()
        with patch.object(shortcuts, "save_settings", side_effect=shortcuts.ShortcutSettingsError("sin acceso")):
            with self.assertRaises(shortcuts.ShortcutSettingsError):
                self.configure(vk=ord("L"))
        self.assertEqual(self.controller.binding, original)
        self.assertEqual(shortcuts.load_settings(self.path), original)
        self.keys.down = {ord("K")}
        self.assertEqual(self.controller.poll(), 1)

    def test_platform_fallback_avoids_native_calls(self):
        with patch.object(shortcuts.sys, "platform", "other"):
            controller = shortcuts.ShortcutController(self.path)
        self.addCleanup(controller.close)
        self.assertFalse(controller.available)
        controller.configure(shortcuts.ShortcutBinding(ord("K")))
        self.assertEqual(controller.poll(), 0)
        self.assertFalse(controller.start_capture())
        self.assertIn("Windows", controller.last_error)

    def test_read_failure_disables_reader_and_does_not_emit_event(self):
        self.configure()
        self.controller._read_state = unittest.mock.Mock(side_effect=OSError("lector no disponible"))
        self.assertEqual(self.controller.poll(), 0)
        self.assertFalse(self.controller.available)
        self.assertIn("lector no disponible", self.controller.last_error)

    def test_close_prevents_reads_in_every_entry_point(self):
        self.configure()
        self.controller.start_capture()
        self.controller.close()
        self.keys.calls.clear()
        self.assertFalse(self.controller.available)
        self.assertEqual(self.controller.poll(), 0)
        self.assertIsNone(self.controller.poll_capture())
        self.assertFalse(self.controller.start_capture())
        self.controller.stop_capture()
        self.controller.suspend(True)
        self.controller.suspend(False)
        self.assertEqual(self.keys.calls, [])


class CaptureTests(_ControllerCase):
    def test_capture_only_scans_all_keys_while_explicitly_active(self):
        self.assertTrue(self.controller.start_capture())
        self.assertEqual(set(self.keys.calls), set(range(1, 255)))
        self.keys.calls.clear()
        self.controller.poll_capture()
        self.assertEqual(set(self.keys.calls), set(range(1, 255)))
        self.controller.stop_capture()
        self.keys.calls.clear()
        self.controller.poll_capture()
        self.assertEqual(self.keys.calls, [])

    def test_capture_returns_disabled_keyboard_combination_and_stops(self):
        self.controller.suspend(True)
        self.controller.start_capture()
        self.keys.down = {shortcuts.VK_CONTROL}
        self.assertIsNone(self.controller.poll_capture())
        self.keys.down.add(ord("K"))
        self.assertEqual(self.controller.poll_capture(),
                         shortcuts.ShortcutBinding(ord("K"), shortcuts.MOD_CTRL, enabled=False))
        self.assertFalse(self.controller.capturing)
        self.assertIsNone(self.controller.binding)
        self.assertFalse(self.path.exists())

    def test_opening_mouse_click_must_release_before_capture(self):
        self.keys.down = {1}
        self.controller.start_capture()
        self.assertIsNone(self.controller.poll_capture())
        self.keys.down.add(ord("K"))
        self.assertIsNone(self.controller.poll_capture())
        self.keys.down.remove(1)
        self.assertIsNone(self.controller.poll_capture())
        self.assertIsNone(self.controller.poll_capture())
        self.keys.down.clear()
        self.controller.poll_capture()
        self.keys.down = {5}
        binding = self.controller.poll_capture()
        self.assertEqual(binding.vk, 5)
        self.assertFalse(binding.enabled)

    def test_capture_escape_cancels_without_assignment(self):
        self.controller.start_capture()
        self.keys.down = {shortcuts.VK_ESCAPE}
        self.assertIsNone(self.controller.poll_capture())
        self.assertTrue(self.controller.capture_cancelled)
        self.assertFalse(self.controller.capturing)
        self.assertIsNone(self.controller.binding)
        self.controller.start_capture()
        self.assertFalse(self.controller.capture_cancelled)

    def test_releasing_opening_click_and_pressing_key_in_same_poll_captures(self):
        self.keys.down = {1}
        self.controller.start_capture()
        self.keys.down = {0x77}
        self.assertEqual(self.controller.poll_capture(),
                         shortcuts.ShortcutBinding(0x77, enabled=False))
        self.assertFalse(self.controller.capturing)

    def test_capture_rejects_windows_combinations_and_modifiers_alone(self):
        self.controller.start_capture()
        self.keys.down = {shortcuts.VK_LWIN, shortcuts.VK_SHIFT, ord("K")}
        self.assertIsNone(self.controller.poll_capture())
        self.keys.down = {shortcuts.VK_SHIFT}
        self.assertIsNone(self.controller.poll_capture())
        self.keys.down = {shortcuts.VK_SHIFT, ord("L")}
        self.assertEqual(self.controller.poll_capture(),
                         shortcuts.ShortcutBinding(ord("L"), shortcuts.MOD_SHIFT, enabled=False))

    def test_regular_poll_during_capture_never_counts(self):
        self.configure()
        self.controller.start_capture()
        self.keys.down = {ord("K")}
        self.assertEqual(self.controller.poll(), 0)
        self.controller.poll_capture()
        self.assertEqual(self.controller.poll(), 0)
        self.keys.down.clear()
        self.controller.poll()
        self.keys.down = {ord("K")}
        self.assertEqual(self.controller.poll(), 1)


if __name__ == "__main__":
    unittest.main()

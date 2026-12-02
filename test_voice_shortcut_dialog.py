"""Formulario con Tk oculto y controlador falso: nunca consulta teclas reales."""
from dataclasses import replace
import tkinter as tk
import unittest
from unittest.mock import patch

from voice_shortcut_dialog import ShortcutDialog, show_shortcut_dialog
from voice_shortcuts import ShortcutBinding, MOD_CTRL, MOD_SHIFT, binding_label


class FakeController:
    def __init__(self, binding=None):
        self.binding = binding
        self.available = True
        self.last_error = None
        self.capturing = False
        self.capture_cancelled = False
        self.candidate = None
        self.suspensions = []
        self.configured = []
        self.disabled = 0
        self.capture_polls = 0
        self.capture_starts = 0
        self.capture_stops = 0
        self.configure_error = None
        self.disable_error = None
        self.configure_result = None
        self.disable_result = None

    def suspend(self, value):
        self.suspensions.append(value)

    def start_capture(self):
        self.capture_starts += 1
        self.capturing = True
        self.capture_cancelled = False
        return True

    def poll_capture(self):
        self.capture_polls += 1
        if self.candidate is not None:
            self.capturing = False
            candidate, self.candidate = self.candidate, None
            return candidate
        return None

    def stop_capture(self):
        self.capture_stops += 1
        self.capturing = False

    def configure(self, binding):
        if self.configure_error is not None:
            raise self.configure_error
        if self.configure_result is False:
            return False
        self.configured.append(binding)
        self.binding = binding
        return self.configure_result

    def disable(self):
        if self.disable_error is not None:
            raise self.disable_error
        if self.disable_result is False:
            return False
        self.disabled += 1
        if self.binding:
            self.binding = replace(self.binding, enabled=False)
        return self.disable_result

    def poll(self):
        raise AssertionError('El diálogo no debe sondear el contador.')


class ShortcutDialogTests(unittest.TestCase):
    def setUp(self):
        try:
            self.parent = tk.Tk()
            self.parent.withdraw()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        original = tk.Toplevel

        def hidden(parent):
            window = original(parent)
            window.withdraw()
            return window

        self.windows = patch('voice_shortcut_dialog.tk.Toplevel', side_effect=hidden)
        self.windows.start()
        self.title_bar = patch('voice_shortcut_dialog._dark_title_bar')
        self.title_bar.start()
        self.dialogs = []

    def tearDown(self):
        for dialog in self.dialogs:
            dialog.close()
        self.title_bar.stop()
        self.windows.stop()
        self.parent.destroy()

    def dialog(self, binding=None):
        controller = FakeController(binding)
        dialog = ShortcutDialog(self.parent, controller)
        self.dialogs.append(dialog)
        return dialog, controller

    def poll(self, dialog):
        dialog._cancel_capture_timer()
        dialog._poll_capture()

    def test_open_uses_dark_style_default_amount_and_never_captures_automatically(self):
        dialog, controller = self.dialog()
        self.assertEqual(dialog.binding_var.get(), 'Sin asignar')
        self.assertEqual(dialog.amount_var.get(), '1')
        self.assertEqual(controller.suspensions, [True])
        self.assertEqual(controller.capture_starts, 0)
        self.assertEqual(controller.capture_polls, 0)
        self.assertIsNone(dialog._capture_after)
        self.assertEqual(dialog.style.lookup('Shortcut.TSpinbox', 'fieldbackground'), '#15222f')
        dialog.close()
        dialog.close()
        self.assertEqual(controller.suspensions, [True, False])
        self.assertTrue(self.parent.winfo_exists())

    def test_capture_keyboard_is_provisional_until_explicit_save(self):
        previous = ShortcutBinding(vk=0x70, amount=2)
        dialog, controller = self.dialog(previous)
        dialog.start_capture()
        self.assertEqual(controller.capture_starts, 1)
        self.assertTrue(dialog._capture_active)
        self.assertTrue(dialog.save_button.instate(['disabled']))
        self.assertEqual(dialog._return(), 'break')
        self.assertEqual(controller.configured, [])
        candidate = ShortcutBinding(vk=0x4A, modifiers=MOD_CTRL | MOD_SHIFT, enabled=False)
        controller.candidate = candidate
        self.poll(dialog)
        self.assertEqual(dialog.proposed, candidate)
        self.assertEqual(dialog.binding_var.get(), binding_label(candidate))
        self.assertEqual(controller.binding, previous)
        self.assertEqual(controller.configured, [])
        self.assertFalse(dialog._capture_active)
        self.assertIsNone(dialog._capture_after)
        dialog.amount_var.set('7')
        dialog.save()
        self.assertEqual(controller.binding, replace(candidate, amount=7, enabled=True))
        self.assertEqual(dialog.result, controller.binding)
        self.assertEqual(controller.suspensions, [True, False])
        self.assertFalse(dialog.window.winfo_exists())

    def test_mouse_replaces_previous_keyboard_and_cancel_keeps_old_configuration(self):
        previous = ShortcutBinding(vk=0x70, amount=3, enabled=False)
        dialog, controller = self.dialog(previous)
        dialog.start_capture()
        controller.candidate = ShortcutBinding(vk=0x05, modifiers=MOD_CTRL)
        self.poll(dialog)
        self.assertEqual(dialog.proposed.vk, 0x05)
        self.assertTrue(dialog.enabled_var.get())
        dialog.close()
        self.assertEqual(controller.binding, previous)
        self.assertEqual(controller.configured, [])
        self.assertIsNone(dialog.result)

    def test_captured_enter_repeats_do_not_save_until_save_button_is_chosen(self):
        previous = ShortcutBinding(vk=0x70, amount=2)
        dialog, controller = self.dialog(previous)
        event = tk.Event()
        event.widget = dialog.window
        dialog.start_capture()
        self.assertEqual(dialog._return(event), 'break')
        candidate = ShortcutBinding(vk=0x0D, enabled=False)
        controller.candidate = candidate
        self.poll(dialog)
        self.assertFalse(dialog._capture_active)
        self.assertEqual(dialog.proposed, candidate)
        for _ in range(5):
            self.assertEqual(dialog._return(event), 'break')
        self.assertTrue(dialog.window.winfo_exists())
        self.assertEqual(controller.configured, [])
        self.assertEqual(controller.binding, previous)
        event.widget = dialog.save_button
        self.assertEqual(dialog._return(event), 'break')
        self.assertEqual(controller.binding, replace(candidate, amount=2, enabled=True))
        self.assertFalse(dialog.window.winfo_exists())

    def test_escape_first_cancels_capture_then_closes_only_dialog(self):
        previous = ShortcutBinding(vk=0x70)
        dialog, controller = self.dialog(previous)
        dialog.start_capture()
        self.assertEqual(dialog._escape(), 'break')
        self.assertFalse(controller.capturing)
        self.assertTrue(dialog.window.winfo_exists())
        self.assertEqual(controller.suspensions, [True])
        self.assertIsNone(dialog._capture_after)
        self.assertEqual(dialog._escape(), 'break')
        self.assertFalse(dialog.window.winfo_exists())
        self.assertTrue(self.parent.winfo_exists())
        self.assertEqual(controller.binding, previous)

    def test_capture_times_out_after_fifteen_seconds_without_losing_selection(self):
        previous = ShortcutBinding(vk=0x70)
        dialog, controller = self.dialog(previous)
        with patch('voice_shortcut_dialog.monotonic', return_value=10):
            dialog.start_capture()
        with patch('voice_shortcut_dialog.monotonic', return_value=25):
            self.poll(dialog)
        self.assertEqual(controller.capture_polls, 0)
        self.assertFalse(controller.capturing)
        self.assertEqual(dialog.proposed, previous)
        self.assertIn('agotada', dialog.status_var.get())

    def test_controller_escape_cancellation_never_persists(self):
        dialog, controller = self.dialog(ShortcutBinding(vk=0x70))
        dialog.start_capture()
        controller.capture_cancelled = True
        controller.capturing = False
        self.poll(dialog)
        self.assertFalse(dialog._capture_active)
        self.assertIn('cancelada', dialog.status_var.get())
        self.assertEqual(controller.configured, [])

    def test_invalid_amount_and_unassigned_binding_remain_open_without_saving(self):
        dialog, controller = self.dialog()
        dialog.save()
        self.assertIn('Captura primero', dialog.error_var.get())
        dialog.proposed = ShortcutBinding(vk=0x70)
        for text in ('', '0', '-1', '10001', '1.5', '+2', 'dos', '２'):
            with self.subTest(amount=text):
                dialog.amount_var.set(text)
                dialog.save()
                self.assertTrue(dialog.window.winfo_exists())
                self.assertIn('entero', dialog.error_var.get())
                self.assertEqual(controller.configured, [])

    def test_save_amount_boundary_and_enabled_choice(self):
        for amount in (1, 10000):
            with self.subTest(amount=amount):
                dialog, controller = self.dialog(ShortcutBinding(vk=0x70))
                dialog.amount_var.set(str(amount))
                dialog.enabled_var.set(False)
                dialog.save()
                self.assertEqual(controller.binding.amount, amount)
                self.assertFalse(controller.binding.enabled)

    def test_save_failure_preserves_selection_and_allows_retry(self):
        previous = ShortcutBinding(vk=0x70)
        dialog, controller = self.dialog(previous)
        selected = ShortcutBinding(vk=0x06, modifiers=MOD_SHIFT)
        dialog.proposed = selected
        dialog.amount_var.set('9')
        controller.configure_error = OSError('No se pudo escribir la configuración.')
        dialog.save()
        self.assertTrue(dialog.window.winfo_exists())
        self.assertEqual(dialog.proposed, selected)
        self.assertEqual(controller.binding, previous)
        self.assertEqual(controller.suspensions, [True])
        self.assertIn('configuración', dialog.error_var.get())
        controller.configure_error = None
        dialog.save()
        self.assertEqual(controller.binding, replace(selected, amount=9))

    def test_disable_is_explicit_and_failed_write_stays_open(self):
        previous = ShortcutBinding(vk=0x70, amount=3)
        dialog, controller = self.dialog(previous)
        controller.disable_result = False
        controller.last_error = 'No se pudo guardar.'
        dialog.disable()
        self.assertTrue(dialog.window.winfo_exists())
        self.assertEqual(controller.binding, previous)
        self.assertEqual(dialog.error_var.get(), controller.last_error)
        controller.disable_result = True
        dialog.disable()
        self.assertEqual(controller.disabled, 1)
        self.assertFalse(controller.binding.enabled)
        self.assertEqual(dialog.result, controller.binding)

    def test_external_destroy_stops_pending_capture_and_resumes_controller(self):
        dialog, controller = self.dialog()
        dialog.start_capture()
        dialog.window.destroy()
        self.assertFalse(controller.capturing)
        self.assertIsNone(dialog._capture_after)
        self.assertEqual(controller.suspensions, [True, False])

    def test_unavailable_controller_can_still_disable_an_existing_binding(self):
        controller = FakeController(ShortcutBinding(vk=0x70))
        controller.available = False
        controller.last_error = 'Sin lector de teclas.'
        dialog = ShortcutDialog(self.parent, controller)
        self.dialogs.append(dialog)
        self.assertTrue(dialog.capture_button.instate(['disabled']))
        self.assertIn('Sin lector', dialog.status_var.get())
        dialog.disable()
        self.assertFalse(controller.binding.enabled)

    def test_wrapper_returns_modal_result(self):
        sentinel = object()
        with patch('voice_shortcut_dialog.ShortcutDialog') as dialog_type:
            dialog_type.return_value.show.return_value = sentinel
            self.assertIs(show_shortcut_dialog(self.parent, sentinel), sentinel)
        dialog_type.assert_called_once_with(self.parent, sentinel)


if __name__ == '__main__':
    unittest.main()

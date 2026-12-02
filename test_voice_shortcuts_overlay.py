"""Atajos integrados sin hardware: foco, cantidades, micrófono pausado y cierre."""
import tkinter as tk
import unittest
from unittest.mock import patch
from voice_commands import VoiceCounter
from voice_overlay import VoiceOverlay
from voice_shortcuts import ShortcutBinding


class FakeShortcuts:
    def __init__(self):
        self.binding = ShortcutBinding(0x77)
        self.available = True
        self.capturing = False
        self.last_error = ''
        self.events = []
        self.polls = 0
        self.suspends = []
        self.closes = 0

    def poll(self):
        self.polls += 1
        return self.events.pop(0) if self.events else 0

    def suspend(self, value):
        self.suspends.append(value)

    def close(self):
        self.closes += 1
        self.available = False


class ShortcutOverlayTests(unittest.TestCase):
    def setUp(self):
        try:self.window = tk.Tk()
        except tk.TclError as exc:self.skipTest(str(exc))
        self.window.withdraw()
        self.window.focus_displayof = lambda: None
        self.window.grab_current = lambda: None
        self.counter = VoiceCounter(mode='consecutive')
        self.shortcuts = FakeShortcuts()
        self.app = VoiceOverlay(self.window, self.counter, shortcut_controller=self.shortcuts)

    def tearDown(self):
        if hasattr(self, 'app'):self.app.close()
        elif hasattr(self, 'window'):self.window.destroy()

    def tick(self):
        if self.app._shortcut_after is not None:
            self.window.after_cancel(self.app._shortcut_after)
            self.app._shortcut_after = None
        self.app._shortcut_tick()

    def test_shortcut_counts_with_microphone_paused(self):
        self.shortcuts.events = [1, 0]
        self.tick();self.tick()
        self.assertEqual(self.counter.value, 1)
        self.assertFalse(self.app.listening_requested)

    def test_amount_five_is_one_undo_entry(self):
        self.shortcuts.events = [5]
        self.tick()
        self.assertEqual(self.counter.value, 5)
        self.app.undo()
        self.assertEqual(self.counter.value, 0)

    def test_own_fields_and_dialogs_suspend_counting(self):
        self.window.focus_displayof = lambda: object()
        self.tick()
        self.assertEqual(self.shortcuts.polls, 0)
        self.assertEqual(self.counter.value, 0)
        self.window.focus_displayof = lambda: None
        self.tick()
        self.assertEqual(self.shortcuts.suspends[-2:], [True, False])
        self.shortcuts.events = [1]
        self.tick()
        self.assertEqual(self.counter.value, 1)

    def test_invalid_events_never_modify_count(self):
        self.shortcuts.events = [True, -1, None, 10001, 1.5]
        for _ in range(5):self.tick()
        self.assertEqual(self.counter.value, 0)

    def test_opening_settings_preserves_count(self):
        self.counter.add(7)
        with patch('voice_shortcut_dialog.show_shortcut_dialog') as dialog:
            self.app.configure_shortcut()
        dialog.assert_called_once_with(self.window, self.shortcuts)
        self.assertEqual(self.counter.value, 7)

    def test_close_stops_polling_and_releases_controller_once(self):
        self.app.close();self.app.close()
        before = self.shortcuts.polls
        self.app._shortcut_tick()
        self.assertEqual(self.shortcuts.polls, before)
        self.assertEqual(self.shortcuts.closes, 1)
        self.assertIsNone(self.app._shortcut_after)


if __name__ == '__main__':unittest.main()

"""Badge de partidas guardadas: solo refleja guardados confirmados por el handler."""
from pathlib import Path
from types import SimpleNamespace
import tkinter as tk
import unittest
from unittest.mock import Mock
from voice_commands import VoiceCounter
from voice_overlay import VoiceOverlay
from test_voice_overlay import FakeListener


class VoiceMatchBadgeTests(unittest.TestCase):
    def setUp(self):
        self.overlay = None
        self.make_overlay()

    def make_overlay(self, **options):
        if self.overlay is not None:
            self.overlay.close()
        try:
            self.window = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.window.withdraw()
        self.counter = VoiceCounter(mode='consecutive')
        self.listener = FakeListener()
        self.overlay = VoiceOverlay(self.window, self.counter, self.listener, **options)
        return self.overlay

    def tearDown(self):
        if self.overlay is not None:
            self.overlay.close()

    @staticmethod
    def saved(number):
        return SimpleNamespace(match_number=number, path=Path('fake-report.xlsx'))

    def test_initial_default_known_and_unknown_saved_match_numbers(self):
        self.assertEqual(self.overlay.saved_match_number, 0)
        self.assertEqual(self.overlay.match_var.get(), 'P0')
        self.make_overlay(initial_match_number=2)
        self.assertEqual(self.overlay.saved_match_number, 2)
        self.assertEqual(self.overlay.match_var.get(), 'P2')
        self.make_overlay(initial_match_number=None)
        self.assertIsNone(self.overlay.saved_match_number)
        self.assertEqual(self.overlay.match_var.get(), 'P?')

    def test_invalid_initial_number_is_rejected_before_changing_window(self):
        for value in (-1, True, 1.5, '2'):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    VoiceOverlay(self.window, self.counter, initial_match_number=value)
        self.assertEqual(self.overlay.match_var.get(), 'P0')

    def test_success_uses_actual_saved_row_index_then_resets_chest_count(self):
        handler = Mock(side_effect=[self.saved(3), self.saved(8)])
        self.make_overlay(initial_match_number=2, save_handler=handler)
        self.overlay.add()
        self.overlay.add()
        self.assertTrue(self.overlay.save_match())
        self.assertEqual(self.counter.value, 0)
        self.assertEqual(self.overlay.saved_match_number, 3)
        self.assertEqual(self.overlay.match_var.get(), 'P3')
        self.overlay.add()
        self.assertTrue(self.overlay.save_match())
        self.assertEqual(self.overlay.saved_match_number, 8)
        self.assertEqual(self.overlay.match_var.get(), 'P8')
        self.assertEqual([call.args for call in handler.call_args_list], [(2,), (1,)])
        self.assertEqual(self.overlay.compact_delta.cget('text'), '✓')

    def test_failed_save_keeps_badge_count_and_undo_history(self):
        self.make_overlay(initial_match_number=2, save_handler=Mock(side_effect=OSError('Locked test workbook')))
        self.counter.add(5)
        self.assertFalse(self.overlay.save_match())
        self.assertEqual(self.counter.value, 5)
        self.assertEqual(self.overlay.saved_match_number, 2)
        self.assertEqual(self.overlay.match_var.get(), 'P2')
        self.overlay.undo()
        self.assertEqual(self.counter.value, 0)
        self.assertEqual(self.overlay.match_var.get(), 'P2')

    def test_missing_handler_and_unknown_index_do_not_invent_a_match(self):
        self.make_overlay(initial_match_number=None)
        self.counter.add(4)
        self.assertFalse(self.overlay.save_match())
        self.assertIsNone(self.overlay.saved_match_number)
        self.assertEqual(self.overlay.match_var.get(), 'P?')
        self.assertEqual(self.counter.value, 4)
        self.overlay.reset()
        self.assertEqual(self.overlay.match_var.get(), 'P?')

    def test_add_undo_reset_and_open_report_never_change_saved_matches(self):
        handler = Mock(return_value='Informe de prueba abierto')
        self.make_overlay(initial_match_number=2, open_handler=handler)
        self.overlay.add()
        self.overlay.undo()
        self.overlay.add()
        self.overlay.reset()
        self.assertTrue(self.overlay.open_report())
        self.assertEqual(self.overlay.saved_match_number, 2)
        self.assertEqual(self.overlay.match_var.get(), 'P2')
        handler.assert_called_once_with()

    def test_voice_save_updates_badge_once_and_open_command_preserves_it(self):
        handler = Mock(return_value=self.saved(4))
        opening = Mock(return_value='Informe consultado')
        self.make_overlay(initial_match_number=3, save_handler=handler, open_handler=opening)
        self.counter.add(6)
        self.overlay.toggle_listening()
        self.listener.push(text='guardar', confidence=.99, utterance_id='save-once')
        self.overlay.pump()
        self.assertEqual(self.overlay.match_var.get(), 'P4')
        self.assertEqual(self.counter.value, 0)
        self.listener.push(text='guardar', confidence=.99, utterance_id='save-once')
        self.listener.push(text='ver Excel', confidence=.99, utterance_id='view')
        self.overlay.pump()
        handler.assert_called_once_with(6)
        opening.assert_called_once_with()
        self.assertEqual(self.overlay.match_var.get(), 'P4')
        self.assertEqual(self.overlay.saved_match_number, 4)

    def test_compact_badge_fits_below_delta_without_increasing_window(self):
        self.window.update_idletasks()
        self.assertTrue(self.overlay.has_chest_art)
        self.assertEqual(self.overlay.match_badge.winfo_manager(), 'grid')
        self.assertEqual(int(self.overlay.match_badge.grid_info()['row']), 2)
        self.assertEqual(int(self.overlay.match_badge.grid_info()['column']), 1)
        self.assertEqual((self.window.winfo_width(), self.window.winfo_height()), (130, 120))
        self.assertLessEqual(self.overlay.compact_frame.winfo_reqheight(), 120)
        self.assertLess(self.overlay.compact_delta.winfo_y(), self.overlay.match_badge.winfo_y())
        self.assertLessEqual(self.overlay.match_badge.winfo_y() + self.overlay.match_badge.winfo_height(), 120)

    def test_plain_fallback_badge_stays_in_separate_control_column(self):
        self.make_overlay(chest_asset=None, initial_match_number=2)
        self.window.update_idletasks()
        self.assertFalse(self.overlay.has_chest_art)
        self.assertEqual((self.window.winfo_width(), self.window.winfo_height()), (130, 70))
        self.assertEqual(int(self.overlay.match_badge.grid_info()['column']), 1)
        self.assertEqual(int(self.overlay.compact_number.grid_info()['column']), 0)
        self.assertEqual(self.overlay.match_var.get(), 'P2')
        self.assertLessEqual(self.overlay.compact_frame.winfo_reqheight(), 70)
        self.assertLessEqual(self.overlay.match_badge.winfo_y() + self.overlay.match_badge.winfo_height(), 70)

    def test_toggling_presentation_does_not_change_badge_or_listening(self):
        self.make_overlay(initial_match_number=2)
        self.overlay.toggle_listening()
        generation = self.overlay.requested_generation
        timer = self.overlay._after_id
        self.overlay.toggle_compact()
        self.overlay.toggle_compact()
        self.assertEqual(self.overlay.match_var.get(), 'P2')
        self.assertTrue(self.overlay.listening_requested)
        self.assertEqual(self.overlay.requested_generation, generation)
        self.assertEqual(self.overlay._after_id, timer)


if __name__ == '__main__':
    unittest.main()

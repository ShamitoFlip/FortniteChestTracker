"""Actividad de voz informativa: sin micrófono real ni conteo desde parciales."""
import tkinter as tk
import unittest
from voice_commands import VoiceCounter
from voice_overlay import VoiceOverlay
from test_voice_overlay import FakeListener


class VoiceActivityTests(unittest.TestCase):
    def setUp(self):
        try:
            self.window = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.window.withdraw()
        self.counter = VoiceCounter(mode='consecutive')
        self.listener = FakeListener()
        self.overlay = VoiceOverlay(self.window, self.counter, self.listener)

    def tearDown(self):
        if hasattr(self, 'overlay'):
            self.overlay.close()

    def listen(self):
        self.overlay.toggle_listening()
        self.listener.push('listening')
        self.overlay.pump()

    def test_waits_for_endpoint_then_counts_only_final_batch(self):
        self.listen()
        timer = self.overlay._after_id
        self.assertEqual(self.overlay.mode_var.get(), 'ESCUCHANDO')
        self.listener.push('speech')
        self.overlay.pump()
        self.assertEqual(self.counter.value, 0)
        self.assertEqual(self.overlay.count_var.get(), '0')
        self.assertEqual(self.overlay.mode_var.get(), 'ESPERANDO')
        self.assertEqual(self.overlay.compact_mic.cget('foreground'), '#63d5ff')
        self.assertEqual(self.overlay.status_var.get(), 'Te oí. Haz una pausa breve al terminar la orden.')
        self.assertIsNone(self.overlay._animation_after)
        self.listener.push('speech_end')
        self.overlay.pump()
        self.assertEqual(self.counter.value, 0)
        self.assertEqual(self.overlay.mode_var.get(), 'ESCUCHANDO')
        self.assertEqual(self.overlay.status_var.get(), self.overlay.command_hint())
        self.listener.push(text='uno dos tres cuatro cinco', confidence=.99, utterance_id='final-batch')
        self.overlay.pump()
        self.assertEqual(self.counter.value, 5)
        self.assertEqual(self.overlay.mode_var.get(), 'ESCUCHANDO')
        self.assertEqual(self.overlay.compact_mic.cget('foreground'), '#67dba0')
        self.assertEqual(self.overlay._after_id, timer)

    def test_final_without_speech_end_resumes_listening_before_processing(self):
        self.listen()
        self.listener.push('speech')
        self.overlay.pump()
        self.listener.push(text='uno dos', confidence=.99, utterance_id='batch')
        self.overlay.pump()
        self.assertEqual(self.counter.value, 2)
        self.assertEqual(self.overlay.mode_var.get(), 'ESCUCHANDO')
        self.assertTrue(self.overlay.last_recognition['accepted'])
        self.listener.push(text='reiniciar contador', confidence=.99, utterance_id='reset')
        self.overlay.pump()
        self.assertEqual(self.counter.value, 0)
        self.assertIsNone(self.overlay._animation_after)
        self.assertTrue(self.overlay.has_chest_art)

    def test_endpoint_without_text_returns_to_listening_and_does_not_count(self):
        self.listen()
        self.listener.push('speech')
        self.listener.push('speech_end')
        self.overlay.pump()
        self.assertEqual(self.counter.value, 0)
        self.assertEqual(self.overlay.mode_var.get(), 'ESCUCHANDO')
        self.assertEqual(self.overlay.status_var.get(), self.overlay.command_hint())
        self.assertIsNone(self.overlay._animation_after)

    def test_partials_and_nonfinal_payloads_never_count(self):
        self.listen()
        self.listener.push('speech')
        self.listener.push('partial', text='uno dos tres', confidence=.99, utterance_id='partial')
        self.listener.push(text='uno dos tres', confidence=.99, utterance_id='not-final', final=False)
        self.listener.push(text='uno dos tres', confidence=.99, utterance_id='not-final2', is_final=False)
        self.overlay.pump()
        self.assertEqual(self.counter.value, 0)
        self.assertEqual(self.overlay.mode_var.get(), 'ESPERANDO')
        self.assertIsNone(self.overlay.last_recognition)

    def test_old_generations_and_paused_activity_do_not_change_state(self):
        self.listener.push('speech')
        self.overlay.pump()
        self.assertEqual(self.overlay.mode_var.get(), 'PAUSADO')
        self.listen()
        old = self.listener.generation
        self.overlay.toggle_listening()
        self.listener.push('speech')
        self.listener.push('speech_end')
        self.overlay.pump()
        self.assertEqual(self.overlay.mode_var.get(), 'PAUSADO')
        self.assertFalse(self.overlay.listening_requested)
        self.listen()
        self.listener.push('speech')
        self.overlay.pump()
        self.listener.push('speech_end', generation=old)
        self.listener.push('speech', generation=old)
        self.listener.push(generation=old, text='uno dos', confidence=.99, utterance_id='old')
        self.overlay.pump()
        self.assertEqual(self.overlay.mode_var.get(), 'ESPERANDO')
        self.assertEqual(self.counter.value, 0)
        self.assertEqual(self.overlay.requested_generation, self.listener.generation)

    def test_rejected_final_leaves_wait_state_without_increment(self):
        self.listen()
        self.listener.push('speech')
        self.listener.push(text='uno dos tres', confidence=.1, utterance_id='low-confidence')
        self.overlay.pump()
        self.assertEqual(self.counter.value, 0)
        self.assertEqual(self.overlay.mode_var.get(), 'ESCUCHANDO')
        self.assertFalse(self.overlay.last_recognition['accepted'])
        self.assertIn('Confianza', self.overlay.status_var.get())

    def test_closed_overlay_ignores_all_late_activity(self):
        self.listen()
        self.listener.push('speech')
        self.overlay.pump()
        self.overlay.close()
        self.listener.push('speech_end')
        self.listener.push(text='uno dos', confidence=.99, utterance_id='late')
        self.overlay.pump()
        self.assertEqual(self.counter.value, 0)
        self.assertIsNone(self.overlay._after_id)
        self.assertIsNone(self.overlay._animation_after)
        self.assertEqual(self.listener.closes, 1)


if __name__ == '__main__':
    unittest.main()

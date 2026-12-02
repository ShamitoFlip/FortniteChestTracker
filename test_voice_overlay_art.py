"""Integración gráfica del cofre: animación acotada, arrastre y reinicio."""
import time
import tkinter as tk
import unittest
from unittest.mock import patch
from voice_commands import VoiceCounter
from voice_overlay import VoiceOverlay
from test_voice_overlay import FakeListener

class ChestOverlayTests(unittest.TestCase):
    def setUp(self):
        try:self.window=tk.Tk()
        except tk.TclError as exc:self.skipTest(str(exc))
        self.window.withdraw();self.counter=VoiceCounter(mode='consecutive');self.listener=FakeListener()
        self.overlay=VoiceOverlay(self.window,self.counter,self.listener)

    def tearDown(self):self.overlay.close()

    def test_chest_is_below_number_and_is_draggable(self):
        self.window.update_idletasks()
        self.assertTrue(self.overlay.has_chest_art)
        self.assertEqual(int(self.overlay.compact_chest.grid_info()['row']),2)
        self.assertEqual(int(self.overlay.compact_number.grid_info()['row']),0)
        self.assertTrue(self.overlay.compact_chest.bind('<B1-Motion>'))
        self.assertTrue(self.overlay.compact_chest.cget('image'))
        self.assertLessEqual(self.overlay.compact_frame.winfo_reqheight(),self.overlay.COMPACT_SIZE[1])
        self.assertEqual(self.counter.value,0)

    def test_addition_pulses_then_returns_to_idle_without_changing_counts(self):
        result=self.counter.add(3);self.overlay._show_result(result)
        self.assertEqual(self.overlay.compact_delta.cget('text'),'+3')
        self.assertIsNotNone(self.overlay._animation_after)
        self.assertEqual(self.listener.starts,0)
        until=time.monotonic()+1
        while self.overlay._animation_after is not None and time.monotonic()<until:
            self.window.update();time.sleep(.01)
        self.assertIsNone(self.overlay._animation_after)
        self.assertEqual(self.overlay.compact_delta.cget('text'),'')
        self.assertEqual(self.counter.value,3)
        self.assertEqual(self.overlay.compact_number.cget('foreground'),'#f6c85f')

    def test_repeat_or_rejected_voice_does_not_start_another_animation(self):
        self.overlay.toggle_listening()
        self.listener.push(text='uno dos',confidence=.99,utterance_id='batch')
        self.overlay.pump();pending=self.overlay._animation_after
        self.listener.push(text='uno dos',confidence=.99,utterance_id='batch')
        self.overlay.pump()
        self.assertEqual(self.counter.value,2)
        self.assertEqual(self.overlay._animation_after,pending)

    def test_reset_command_and_button_clear_history_and_stop_animation(self):
        self.overlay.add();self.overlay.toggle_listening()
        self.listener.push(text='reiniciar contador',confidence=.99,utterance_id='reset')
        self.overlay.pump()
        self.assertEqual(self.counter.value,0);self.assertEqual(self.overlay.count_var.get(),'0')
        self.assertIsNone(self.overlay._animation_after)
        self.assertTrue(self.overlay.listening_requested)
        self.overlay.undo();self.assertEqual(self.counter.value,0)
        self.overlay.add();self.overlay.reset_button.invoke()
        self.assertEqual(self.counter.value,0)

    def test_close_and_expand_cancel_only_animation(self):
        self.overlay.add();voice_timer=self.overlay._after_id
        self.overlay.toggle_compact()
        self.assertIsNone(self.overlay._animation_after)
        self.assertEqual(self.overlay._after_id,voice_timer)
        self.assertEqual(self.counter.value,1)
        self.overlay.toggle_compact();self.overlay.add()
        self.assertIsNotNone(self.overlay._animation_after)
        self.overlay.close()
        self.assertIsNone(self.overlay._animation_after);self.assertIsNone(self.overlay._after_id)
        self.assertEqual(self.listener.closes,1)

    def test_missing_asset_uses_previous_plain_layout(self):
        self.overlay.close();self.window=tk.Tk();self.window.withdraw()
        self.overlay=VoiceOverlay(self.window,self.counter,self.listener,chest_asset=None)
        self.window.update_idletasks()
        self.assertFalse(self.overlay.has_chest_art)
        self.assertEqual((self.window.winfo_width(),self.window.winfo_height()),self.overlay.PLAIN_COMPACT_SIZE)
        self.overlay.add();self.assertEqual(self.counter.value,1)
        self.overlay.reset();self.assertEqual(self.counter.value,0)

if __name__=='__main__':unittest.main()

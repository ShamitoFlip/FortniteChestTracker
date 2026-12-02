"""Pruebas locales del contador flotante; sin micrófono ni audio reales."""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from voice_commands import VoiceCounter
from voice_overlay import VoiceOverlay


class FakeListener:
    def __init__(self):
        self.generation = 0
        self.events = []
        self.starts = 0
        self.stops = 0
        self.closes = 0
        self.allow_start = True

    def start(self):
        self.starts += 1
        self.generation += 1
        return self.allow_start

    def stop(self):
        self.stops += 1

    def close(self):
        self.closes += 1

    def poll(self):
        events, self.events = self.events, []
        return events

    def push(self, kind='result', generation=None, **values):
        self.events.append(dict(kind=kind,
            generation=self.generation if generation is None else generation, **values))


class VoiceOverlayTests(unittest.TestCase):
    def setUp(self):
        try:
            self.window = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.window.withdraw()
        self.counter = VoiceCounter()
        self.listener = FakeListener()
        self.overlay = VoiceOverlay(self.window, self.counter, self.listener)

    def tearDown(self):
        if hasattr(self, 'overlay'):
            self.overlay.close()
        elif hasattr(self, 'window'):
            try:
                self.window.destroy()
            except tk.TclError:
                pass

    def test_starts_paused_buttons_count_and_undo_without_starting_microphone(self):
        self.assertFalse(self.overlay.listening_requested)
        self.assertEqual(self.listener.starts, 0)
        self.assertEqual(self.overlay.count_var.get(), '0')
        self.overlay.add()
        self.assertEqual(self.counter.value, 1)
        self.assertEqual(self.overlay.count_var.get(), '1')
        self.overlay.compact_undo_button.invoke()
        self.assertEqual(self.counter.value, 0)
        self.assertEqual(self.overlay.count_var.get(), '0')
        self.overlay.compact_undo_button.invoke()
        self.assertEqual(self.counter.value, 0)
        self.overlay._show_result(self.counter.add(5))
        self.overlay.compact_undo_button.invoke()
        self.assertEqual(self.counter.value, 0)

    def test_final_commands_duplicates_and_partial_results(self):
        self.overlay.toggle_listening()
        self.listener.push('listening')
        self.listener.push(text='cofre', confidence=.99, utterance_id='one')
        self.listener.push(text='cofre', confidence=.99, utterance_id='one')
        self.listener.push('partial', text='cofre', confidence=.99, utterance_id='partial')
        self.listener.push(text='cofre', confidence=.99, utterance_id='partial2', final=False)
        self.listener.push(text='cofre', confidence=.99, utterance_id='partial3', is_final=False)
        self.overlay.pump()
        self.assertEqual(self.counter.value, 1)
        self.assertEqual(self.overlay.mode_var.get(), 'ESCUCHANDO')
        self.listener.push(text='deshacer', confidence=.99, utterance_id='two', final=True)
        self.overlay.pump()
        self.assertEqual(self.counter.value, 0)
        self.assertIsNotNone(self.overlay._after_id)

    def test_paused_and_previous_generation_never_change_counter(self):
        self.listener.push(text='cofre', confidence=1., utterance_id='before')
        self.overlay.pump()
        self.assertEqual(self.counter.value, 0)
        self.overlay.toggle_listening()
        old = self.listener.generation
        self.listener.push(text='cofre', confidence=1., utterance_id='accepted')
        self.overlay.pump()
        self.assertEqual(self.counter.value, 1)
        self.overlay.toggle_listening()
        self.listener.push(text='deshacer', confidence=1., utterance_id='paused')
        self.overlay.pump()
        self.assertEqual(self.counter.value, 1)
        self.overlay.toggle_listening()
        self.listener.push('error', generation=old, message='Old error')
        self.listener.push(generation=old, text='deshacer', confidence=1., utterance_id='stale')
        self.listener.push(text='deshacer', confidence=1., utterance_id='new')
        self.overlay.pump()
        self.assertEqual(self.counter.value, 0)
        self.assertTrue(self.overlay.listening_requested)

    def test_current_error_pauses_and_ignores_later_events_in_same_batch(self):
        self.overlay.toggle_listening()
        self.listener.push('error', message='Micrófono desconectado')
        self.listener.push(text='cofre', confidence=1., utterance_id='late')
        self.overlay.pump()
        self.assertFalse(self.overlay.listening_requested)
        self.assertIsNone(self.overlay.requested_generation)
        self.assertEqual(self.counter.value, 0)
        self.assertEqual(self.listener.stops, 1)
        self.overlay.add()
        self.assertEqual(self.counter.value, 1)

    def test_start_failure_remains_paused(self):
        self.listener.allow_start = False
        self.overlay.toggle_listening()
        self.assertFalse(self.overlay.listening_requested)
        self.assertEqual(self.overlay.mode_var.get(), 'PAUSADO')
        self.assertEqual(self.overlay.listen_var.get(), 'Escuchar')
        self.assertEqual(self.counter.value, 0)

    def test_loading_notice_stopped_and_low_confidence(self):
        self.overlay.toggle_listening()
        self.listener.push('loading', message='Cargando modelo local')
        self.overlay.pump()
        self.assertEqual(self.overlay.mode_var.get(), 'ACTIVANDO')
        self.listener.push('notice', message='Aviso local')
        self.overlay.pump()
        self.assertEqual(self.overlay.status_var.get(), 'Aviso local')
        self.listener.push(text='cofre', confidence=.2, utterance_id='uncertain')
        self.overlay.pump()
        self.assertEqual(self.counter.value, 0)
        self.listener.push('stopped')
        self.overlay.pump()
        self.assertFalse(self.overlay.listening_requested)

    def test_close_cancels_timer_closes_listener_once_and_stops_polling(self):
        self.overlay.toggle_listening()
        self.assertIsNotNone(self.overlay._after_id)
        self.overlay.close()
        self.overlay.close()
        self.assertTrue(self.overlay.closed)
        self.assertIsNone(self.overlay._after_id)
        self.assertEqual(self.listener.closes, 1)
        self.listener.push(text='cofre', confidence=1., utterance_id='after-close')
        self.overlay.pump()
        self.assertEqual(self.counter.value, 0)

    def test_external_destroy_also_closes_listener(self):
        self.window.destroy()
        self.assertTrue(self.overlay.closed)
        self.assertEqual(self.listener.closes, 1)
        self.assertIsNone(self.overlay._after_id)

    def test_no_listener_keeps_manual_buttons_available(self):
        self.overlay.close()
        self.window = tk.Tk()
        self.window.withdraw()
        self.overlay = VoiceOverlay(self.window, self.counter)
        self.assertEqual(str(self.overlay.listen_button.cget('state')), 'disabled')
        self.overlay.toggle_listening()
        self.overlay.add()
        self.assertEqual(self.counter.value, 1)
        self.overlay.undo()
        self.assertEqual(self.counter.value, 0)


    def test_compact_is_default_and_size_is_small(self):
        self.window.update_idletasks()
        self.assertTrue(self.overlay.compact)
        self.assertEqual((self.window.winfo_width(), self.window.winfo_height()), self.overlay.COMPACT_SIZE)
        self.assertEqual(self.overlay.compact_frame.winfo_manager(), 'pack')
        self.assertEqual(self.overlay.expanded_frame.winfo_manager(), '')
        self.assertTrue(self.overlay.compact_number.bind('<B1-Motion>'))
        self.assertFalse(self.overlay.listening_requested)

    def test_expand_collapse_preserves_count_listening_position_and_timer(self):
        self.window.attributes('-alpha', 0)
        self.window.attributes('-topmost', False)
        self.window.deiconify()
        self.window.update()
        self.window.geometry(f'{self.overlay.COMPACT_SIZE[0]}x{self.overlay.COMPACT_SIZE[1]}+144+122')
        self.window.update_idletasks()
        position = (self.window.winfo_x(), self.window.winfo_y())
        self.overlay.add()
        self.overlay.toggle_listening()
        self.listener.push('listening')
        self.overlay.pump()
        generation = self.overlay.requested_generation
        timer = self.overlay._after_id
        self.overlay.toggle_compact()
        self.window.update_idletasks()
        self.assertFalse(self.overlay.compact)
        self.assertEqual((self.window.winfo_width(), self.window.winfo_height()), self.overlay.EXPANDED_SIZE)
        self.assertEqual((self.window.winfo_x(), self.window.winfo_y()), position)
        self.assertEqual(self.overlay.expanded_frame.winfo_manager(), 'pack')
        self.assertEqual(self.overlay.listen_button.winfo_manager(), 'pack')
        self.assertEqual(str(self.overlay.listen_button.cget('state')), 'normal')
        self.assertEqual(self.overlay.listen_var.get(), 'Pausar')
        self.overlay.toggle_compact()
        self.window.update_idletasks()
        self.assertTrue(self.overlay.compact)
        self.assertEqual((self.window.winfo_x(), self.window.winfo_y()), position)
        self.assertEqual(self.counter.value, 1)
        self.assertEqual(self.overlay.count_var.get(), '1')
        self.assertTrue(self.overlay.listening_requested)
        self.assertEqual(self.overlay.requested_generation, generation)
        self.assertEqual(self.overlay._after_id, timer)
        self.assertEqual(self.listener.starts, 1)
        self.assertEqual(self.listener.stops, 0)

    def test_number_drags_the_compact_window(self):
        self.window.attributes('-alpha', 0)
        self.window.attributes('-topmost', False)
        self.window.deiconify()
        self.window.update()
        self.window.update_idletasks()
        left, top = self.window.winfo_x(), self.window.winfo_y()
        self.overlay._drag_start(SimpleNamespace(x_root=40, y_root=50))
        self.overlay._drag_move(SimpleNamespace(x_root=65, y_root=85))
        self.window.update_idletasks()
        self.assertEqual((self.window.winfo_x(), self.window.winfo_y()), (left + 25, top + 35))
        self.assertEqual(self.counter.value, 0)

    def test_expanded_constructor_keeps_old_positional_opacity_compatible(self):
        self.overlay.close()
        self.window = tk.Tk()
        self.window.withdraw()
        self.listener = FakeListener()
        self.overlay = VoiceOverlay(self.window, self.counter, self.listener, .75, compact=False)
        self.window.update_idletasks()
        self.assertFalse(self.overlay.compact)
        self.assertEqual((self.window.winfo_width(), self.window.winfo_height()), self.overlay.EXPANDED_SIZE)
        self.assertFalse(self.overlay.listening_requested)
        self.overlay.add()
        self.overlay.toggle_compact()
        self.overlay.close()
        self.assertEqual(self.counter.value, 1)
        self.assertEqual(self.listener.closes, 1)
        self.assertIsNone(self.overlay._after_id)

    def test_transparency_fallback_keeps_controls_usable(self):
        self.overlay.close()
        self.window = tk.Tk()
        self.window.withdraw()
        self.listener = FakeListener()
        attributes = self.window.attributes
        def unavailable(option, *values):
            if option == '-transparentcolor':
                raise tk.TclError('Unsupported transparent color')
            return attributes(option, *values)
        with patch.object(self.window, 'attributes', side_effect=unavailable):
            self.overlay = VoiceOverlay(self.window, self.counter, self.listener)
            self.assertFalse(self.overlay.transparency_supported)
            self.assertEqual(self.window.cget('background'), self.overlay.PANEL_COLOR)
            self.overlay.add()
            self.overlay.toggle_compact()
            self.assertFalse(self.overlay.compact)
            self.assertEqual(self.counter.value, 1)

    def test_backend_detail_messages_and_compact_indicator(self):
        self.overlay.toggle_listening()
        self.listener.push('loading', detail='Preparando modelo de prueba')
        self.overlay.pump()
        self.assertEqual(self.overlay.status_var.get(), 'Preparando modelo de prueba')
        self.assertEqual(self.overlay.compact_mic.cget('foreground'), '#f6c85f')
        self.listener.push('listening')
        self.overlay.pump()
        self.assertEqual(self.overlay.compact_mic.cget('foreground'), '#67dba0')
        self.listener.push('notice', detail='Aviso de prueba')
        self.overlay.pump()
        self.assertEqual(self.overlay.status_var.get(), 'Aviso de prueba')
        self.listener.push('error', detail='Error de prueba')
        self.overlay.pump()
        self.assertEqual(self.overlay.last_error, 'Error de prueba')
        self.assertFalse(self.overlay.listening_requested)
        self.assertEqual(self.overlay.compact_mic.cget('foreground'), '#8392a2')

if __name__ == '__main__':
    unittest.main()

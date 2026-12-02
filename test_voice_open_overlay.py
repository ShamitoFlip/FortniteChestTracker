"""Abrir informes por voz sin guardar, reiniciar ni bloquear el micrófono."""
import tkinter as tk
import unittest
from unittest.mock import Mock
from voice_commands import VoiceCounter
from voice_overlay import VoiceOverlay
from test_voice_overlay import FakeListener


class OpenOverlayTests(unittest.TestCase):
    def setUp(self):
        try:self.window=tk.Tk()
        except tk.TclError as exc:self.skipTest(str(exc))
        self.window.withdraw()
        self.counter=VoiceCounter(mode='consecutive')
        self.counter.add(7)
        self.listener=FakeListener()
        self.opener=Mock(return_value='Registro abierto en el visor de partidas.')
        self.saver=Mock()
        self.app=VoiceOverlay(self.window,self.counter,self.listener,save_handler=self.saver,open_handler=self.opener)

    def tearDown(self):
        if hasattr(self,'app'):self.app.close()
        elif hasattr(self,'window'):self.window.destroy()

    def test_button_opens_without_saving_or_changing_undo(self):
        self.app.open_button.invoke()
        self.opener.assert_called_once_with()
        self.saver.assert_not_called()
        self.assertEqual(self.counter.value,7)
        self.assertEqual(self.app.count_var.get(),'7')
        self.assertEqual(self.counter.undo().count,0)
        self.assertEqual(self.app.last_opened,'Registro abierto en el visor de partidas.')

    def test_voice_aliases_and_duplicate_id_only_open_once_per_utterance(self):
        self.app.toggle_listening()
        for text,identifier in [('abrir Excel','same'),('abrir Excel','same'),('abrir guardado','second')]:
            self.listener.push(text=text,utterance_id=identifier,confidence=1)
        self.app.pump()
        self.assertEqual(self.opener.call_count,2)
        self.assertEqual(self.counter.value,7)
        self.saver.assert_not_called()
        self.assertTrue(self.app.listening_requested)
        self.assertTrue(self.app.last_recognition['opened'])

    def test_ver_excel_and_spoken_csv_open_same_report(self):
        self.app.toggle_listening()
        for index,text in enumerate(('ver Excel','ver CSV','ver ce ese ve','ver ce ese uve')):
            self.listener.push(text=text,utterance_id=f'view-{index}',confidence=1)
        self.app.pump()
        self.assertEqual(self.opener.call_count,4)
        self.assertEqual(self.counter.value,7)
        self.saver.assert_not_called()

    def test_missing_file_reports_error_without_changing_count(self):
        self.opener.side_effect=FileNotFoundError('Primero di guardar para crear el registro.')
        self.assertFalse(self.app.open_report())
        self.assertEqual(self.counter.value,7)
        self.assertIn('Primero di guardar',self.app.status_var.get())
        self.assertIsNone(self.app.last_opened)
        self.saver.assert_not_called()

    def test_paused_low_confidence_stale_and_partial_never_open(self):
        self.listener.push(text='abrir Excel',utterance_id='paused',confidence=1)
        self.app.pump()
        self.app.toggle_listening()
        self.listener.push(text='abrir guardado',utterance_id='low',confidence=.1)
        self.listener.push(text='abrir Excel',utterance_id='old',confidence=1,generation=0)
        self.listener.push('partial',text='abrir Excel',utterance_id='partial',confidence=1)
        self.app.pump()
        self.opener.assert_not_called()
        self.assertEqual(self.counter.value,7)

    def test_close_does_not_open_report(self):
        self.app.close()
        self.assertFalse(self.app.open_report())
        self.opener.assert_not_called()


if __name__=='__main__':unittest.main()

"""Integración del guardado voluntario; sin audio ni reportes reales."""
from pathlib import Path
from types import SimpleNamespace
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock
from voice_commands import VoiceCounter
from voice_overlay import VoiceOverlay
from test_voice_overlay import FakeListener


class SaveOverlayTests(unittest.TestCase):
    def setUp(self):
        try:self.window=tk.Tk()
        except tk.TclError as exc:self.skipTest(str(exc))
        self.window.withdraw()
        self.counter=VoiceCounter(mode='consecutive')
        self.listener=FakeListener()
        self.saver=Mock(return_value=SimpleNamespace(match_number=1,count=5,path=Path('test.xlsx')))
        self.app=VoiceOverlay(self.window,self.counter,self.listener,save_handler=self.saver)

    def tearDown(self):
        if hasattr(self,'app'):self.app.close()
        elif hasattr(self,'window'):self.window.destroy()

    def test_save_receives_old_total_then_resets_and_clears_undo(self):
        self.counter.add(5)
        self.saver.side_effect=lambda count: self.saved_with_current_count(count)
        self.assertTrue(self.app.save_match())
        self.saver.assert_called_once_with(5)
        self.assertEqual(self.counter.value,0)
        self.assertFalse(self.counter.undo().accepted)
        self.assertEqual(self.app.count_var.get(),'0')
        self.assertEqual(self.app.last_saved['match_number'],1)

    def saved_with_current_count(self,count):
        self.assertEqual(self.counter.value,count)
        return SimpleNamespace(match_number=1,count=count,path=Path('test.xlsx'))

    def test_failure_keeps_total_and_undo_for_retry(self):
        self.counter.add(5)
        self.app.count_var.set('5')
        self.saver.side_effect=PermissionError('Archivo abierto')
        self.assertFalse(self.app.save_match())
        self.assertEqual(self.counter.value,5)
        self.assertEqual(self.app.count_var.get(),'5')
        self.assertIsNone(self.app.last_saved)
        self.assertEqual(self.app.last_error,'Archivo abierto')
        self.assertEqual(self.counter.undo().count,0)

    def test_final_voice_command_saved_once_despite_duplicate_id(self):
        self.counter.add(5)
        self.app.toggle_listening()
        for _ in range(2):self.listener.push(text='guardar',confidence=.99,utterance_id='same')
        self.app.pump()
        self.saver.assert_called_once_with(5)
        self.assertEqual(self.counter.value,0)

    def test_paused_low_confidence_stale_and_partial_do_not_save(self):
        self.counter.add(5)
        self.listener.push(text='guardar',confidence=1,utterance_id='paused')
        self.app.pump()
        self.app.toggle_listening()
        self.listener.push(text='guardar',confidence=.4,utterance_id='low')
        self.listener.push(text='guardar',confidence=1,utterance_id='old',generation=0)
        self.listener.push('partial',text='guardar',confidence=1,utterance_id='partial')
        self.app.pump()
        self.saver.assert_not_called()
        self.assertEqual(self.counter.value,5)

    def test_zero_and_button_supported(self):
        self.app.save_button.invoke()
        self.saver.assert_called_once_with(0)
        self.assertEqual(self.counter.value,0)

    def test_close_does_not_save_or_invent_a_match(self):
        self.counter.add(5)
        self.app.close()
        self.saver.assert_not_called()
        self.assertFalse(self.app.save_match())
        self.assertEqual(self.counter.value,5)

    def test_failed_voice_save_can_retry_with_new_command(self):
        self.counter.add(5)
        self.app.toggle_listening()
        self.saver.side_effect=[PermissionError('Abierto'),SimpleNamespace(match_number=1,count=5,path=Path('test.xlsx'))]
        self.listener.push(text='guardar',confidence=1,utterance_id='first')
        self.app.pump()
        self.assertEqual(self.counter.value,5)
        self.assertFalse(self.app.last_recognition['saved'])
        self.listener.push(text='guardar',confidence=1,utterance_id='retry')
        self.app.pump()
        self.assertEqual(self.counter.value,0)
        self.assertTrue(self.app.last_recognition['saved'])
        self.assertIsNone(self.app.last_error)

    def test_two_actual_matches_reopen_excel_and_reset_separately(self):
        from voice_excel import ExcelMatchLog
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'partidas.xlsx'
            self.app.save_handler=ExcelMatchLog(path).save
            self.counter.add(5)
            self.assertTrue(self.app.save_match())
            self.counter.add(3)
            self.assertTrue(self.app.save_match())
            self.assertEqual(self.counter.value,0)
            workbook=load_workbook(path)
            try:
                rows=list(workbook['Partidas'].values)
                self.assertEqual([row[0] for row in rows[1:]],['Partida 1','Partida 2'])
                self.assertEqual([row[1] for row in rows[1:]],[5,3])
            finally:workbook.close()


if __name__=='__main__':unittest.main()

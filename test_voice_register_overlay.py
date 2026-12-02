"""Editar filas guardadas nunca altera el conteo de la partida en curso."""
from pathlib import Path
from types import SimpleNamespace
import tkinter as tk
import unittest
from unittest.mock import Mock
from voice_counter import save_to_register
from voice_commands import VoiceCounter
from voice_overlay import VoiceOverlay


class RegisterOverlayTests(unittest.TestCase):
    def setUp(self):
        try:self.window=tk.Tk()
        except tk.TclError as exc:self.skipTest(str(exc))
        self.window.withdraw()
        self.counter=VoiceCounter(mode='consecutive');self.counter.add(5)
        self.app=VoiceOverlay(self.window,self.counter,initial_match_number=9)

    def tearDown(self):
        if hasattr(self,'app'):self.app.close()
        elif hasattr(self,'window'):self.window.destroy()

    def test_edit_delete_sync_counts_records_without_touching_live_chests(self):
        snapshot=SimpleNamespace(matches=(object(),object()),active_group='Búsqueda 1')
        self.app.update_register(snapshot)
        self.assertEqual(self.app.match_var.get(),'P2')
        self.assertEqual(self.app.active_period,'Búsqueda 1')
        self.assertEqual(self.counter.value,5)
        self.assertEqual(self.counter.undo().count,0)

    def test_highwater_number_and_number_of_records_are_separate(self):
        self.app.save_handler=lambda count: SimpleNamespace(match_number=12,match_count=4,count=count,path=Path('test.xlsx'),group='Día 2')
        self.assertTrue(self.app.save_match())
        self.assertEqual(self.app.last_saved['match_number'],12)
        self.assertEqual(self.app.match_var.get(),'P4')
        self.assertEqual(self.app.active_period,'Día 2')
        self.assertEqual(self.counter.value,0)

    def test_refresh_failure_after_commit_does_not_repeat_or_keep_live_total(self):
        saved=SimpleNamespace(match_number=10,match_count=8,count=5,path=Path('test.xlsx'),group='Día 2')
        log=Mock();log.save.return_value=saved
        viewer=Mock();viewer._exists.return_value=True
        viewer._refresh_clicked.side_effect=RuntimeError('Error de dibujo')
        self.app.save_handler=lambda count:save_to_register(log,viewer,count)
        self.assertTrue(self.app.save_match())
        log.save.assert_called_once_with(5)
        self.assertEqual(self.counter.value,0)
        self.assertEqual(self.app.match_var.get(),'P8')

    def test_failed_backend_never_refreshes_or_resets_the_live_total(self):
        log=Mock();log.save.side_effect=PermissionError('Archivo bloqueado')
        viewer=Mock()
        self.app.save_handler=lambda count:save_to_register(log,viewer,count)
        self.assertFalse(self.app.save_match())
        viewer._refresh_clicked.assert_not_called()
        self.assertEqual(self.counter.value,5)
        self.assertEqual(self.app.match_var.get(),'P9')

    def test_sync_after_closed_window_is_ignored(self):
        self.app.close()
        self.app.update_register(SimpleNamespace(matches=(),active_group='Día 1'))
        self.assertEqual(self.counter.value,5)


if __name__=='__main__':unittest.main()

"""Visor de reportes con libros temporales; nunca abre Excel ni archivos reales."""
from datetime import datetime
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import openpyxl

from voice_excel import ExcelMatchLog, HEADERS
from voice_report_view import ReportOpener, load_match_rows


class MatchRowsTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / 'matches.xlsx'

    def tearDown(self):
        self.directory.cleanup()

    def test_loader_reads_only_partidas_formats_cells_and_never_saves(self):
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.title = 'Partidas'
        sheet.append(HEADERS)
        sheet.append(('Partida 1', 0, datetime(2026, 12, 1), datetime(2026, 12, 1, 13, 5, 9).time()))
        sheet['C2'].number_format = 'dd/mm/yyyy'
        sheet['D2'].number_format = 'hh:mm:ss'
        workbook.create_sheet('Notas')['A1'] = 'No modificar esta hoja'
        workbook.save(self.path)
        workbook.close()
        before = self.path.read_bytes()
        with patch('openpyxl.workbook.workbook.Workbook.save', side_effect=AssertionError('Solo lectura')):
            self.assertEqual(load_match_rows(self.path), [('Partida 1', '0', '01/12/2026', '13:05:09')])
        self.assertEqual(self.path.read_bytes(), before)

    def test_missing_invalid_or_incompatible_book_does_not_change_any_file(self):
        with self.assertRaises(FileNotFoundError):
            load_match_rows(self.path)
        self.path.write_bytes(b'not a workbook')
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            load_match_rows(self.path)
        self.assertEqual(self.path.read_bytes(), before)
        workbook = openpyxl.Workbook()
        workbook.active.title = 'Otra'
        workbook.save(self.path)
        workbook.close()
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            load_match_rows(self.path)
        self.assertEqual(self.path.read_bytes(), before)


class ReportOpenerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / 'matches.xlsx'
        try:
            self.parent = tk.Tk()
            self.parent.withdraw()
        except tk.TclError as exc:
            self.directory.cleanup()
            self.skipTest(str(exc))
        self.opener = ReportOpener(self.parent, self.path)
        original_toplevel = tk.Toplevel

        def hidden_toplevel(parent):
            child = original_toplevel(parent)
            child.withdraw()
            child.deiconify = Mock()
            child.lift = Mock()
            return child

        self.windows_patch = patch('voice_report_view.tk.Toplevel', side_effect=hidden_toplevel)
        self.windows_patch.start()
        self.native_patch = patch('voice_report_view.os.startfile', create=True)
        self.startfile = self.native_patch.start()

    def tearDown(self):
        self.opener.close()
        self.windows_patch.stop()
        self.native_patch.stop()
        self.parent.destroy()
        self.directory.cleanup()

    def test_missing_file_opens_empty_editor_without_creating_workbook(self):
        with patch('voice_report_view._associated_executable') as association:
            self.opener.open()
            association.assert_not_called()
        self.startfile.assert_not_called()
        self.assertTrue(self.opener._exists())
        self.assertEqual(self.opener.tree.get_children(), ())
        self.assertFalse(self.path.exists())

    def test_missing_association_uses_non_modal_viewer_without_windows_chooser(self):
        ExcelMatchLog(self.path).save(7)
        before = self.path.read_bytes()
        with patch('voice_report_view._associated_executable', return_value=None), \
                patch('tkinter.Misc.grab_set', side_effect=AssertionError('No modal')), \
                patch('tkinter.Misc.wait_window', side_effect=AssertionError('No esperar')):
            status = self.opener.open()
        self.assertIn('editor', status)
        self.assertEqual(len(self.opener.tree.get_children()), 1)
        self.startfile.assert_not_called()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue(self.parent.winfo_exists())

    def test_repeated_open_refreshes_the_same_viewer_and_releases_xlsx_between_reads(self):
        log = ExcelMatchLog(self.path)
        log.save(7)
        with patch('voice_report_view._associated_executable', return_value=None):
            self.opener.open()
            first = self.opener.window
            log.save(3)
            before = self.path.read_bytes()
            self.opener.open()
        self.assertIs(self.opener.window, first)
        self.assertEqual(len(self.opener.tree.get_children()), 2)
        first.deiconify.assert_called_once()
        first.lift.assert_called_once()
        self.assertEqual(self.path.read_bytes(), before)

    def test_refresh_button_reads_new_rows_and_handles_missing_file_without_modal(self):
        log = ExcelMatchLog(self.path)
        log.save(7)
        with patch('voice_report_view._associated_executable', return_value=None):
            self.opener.open()
        log.save(2)
        self.opener._refresh_clicked()
        self.assertEqual(len(self.opener.tree.get_children()), 2)
        self.path.unlink()
        self.opener._refresh_clicked()
        self.assertEqual(self.opener.tree.get_children(), ())
        self.assertIn('0 partidas', self.opener.totals_var.get())
        self.assertTrue(self.parent.winfo_exists())

    def test_native_open_is_mocked_and_does_not_create_our_viewer(self):
        ExcelMatchLog(self.path).save(7)
        before = self.path.read_bytes()
        with patch('voice_report_view._associated_executable', return_value='registered-reader.exe'):
            status = self.opener.open_external()
        self.startfile.assert_called_once_with(str(self.path.resolve()))
        self.assertIn('aplicación asociada', status)
        self.assertIsNone(self.opener.window)
        self.assertEqual(self.path.read_bytes(), before)

    def test_native_no_association_error_falls_back_safely(self):
        ExcelMatchLog(self.path).save(7)
        error = OSError('No hay asociación')
        error.winerror = 1155
        self.startfile.side_effect = error
        with patch('voice_report_view._associated_executable', return_value='stale-reader.exe'):
            status = self.opener.open_external()
        self.assertIn('editor', status)
        self.assertIsNotNone(self.opener.window)
        self.assertTrue(self.parent.winfo_exists())

    def test_escape_and_close_destroy_only_the_viewer_and_allow_reopen(self):
        ExcelMatchLog(self.path).save(7)
        with patch('voice_report_view._associated_executable', return_value=None):
            self.opener.open()
            previous = self.opener.window
            self.assertTrue(previous.bind('<Escape>'))
            self.assertEqual(self.opener._escape(), 'break')
            self.assertFalse(previous.winfo_exists())
            self.assertTrue(self.parent.winfo_exists())
            self.opener.close()
            self.opener.open()
        self.assertIsNot(self.opener.window, previous)
        self.assertTrue(self.parent.winfo_exists())

    def test_invalid_book_does_not_leave_an_empty_viewer(self):
        self.path.write_bytes(b'corrupt xlsx')
        with patch('voice_report_view._associated_executable', return_value=None):
            with self.assertRaises(ValueError):
                self.opener.open()
        self.assertIsNone(self.opener.window)

    def test_default_open_keeps_editor_even_when_excel_association_exists(self):
        ExcelMatchLog(self.path).save(7)
        with patch('voice_report_view._associated_executable', return_value='registered-reader.exe') as association:
            self.opener.open()
        association.assert_not_called()
        self.startfile.assert_not_called()
        self.assertTrue(self.opener._exists())
        self.assertEqual(len(self.opener.tree.get_children()), 1)


if __name__ == '__main__':
    unittest.main()

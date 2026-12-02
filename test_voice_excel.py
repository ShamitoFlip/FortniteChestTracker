"""Exportación Excel en directorios temporales; no utiliza reportes reales del usuario."""
from dataclasses import FrozenInstanceError
from datetime import date, datetime, time
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import openpyxl
from openpyxl.workbook.workbook import Workbook

from voice_excel import ExcelMatchLog, SavedMatch, HEADERS


class ExcelMatchLogTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / 'reports' / 'matches.xlsx'

    def tearDown(self):
        self.directory.cleanup()

    def rows(self):
        workbook = openpyxl.load_workbook(self.path)
        try:
            return list(workbook['Partidas'].values)
        finally:
            workbook.close()

    def assert_no_temporary_workbooks(self):
        self.assertEqual(list(self.path.parent.glob('*.tmp.xlsx')), [])

    def test_last_match_number_starts_zero_without_creating_files(self):
        self.assertEqual(ExcelMatchLog(self.path).last_match_number(), 0)
        self.assertFalse(self.path.parent.exists())

    def test_last_match_number_reopens_in_read_only_without_modifying_workbook(self):
        log=ExcelMatchLog(self.path)
        log.save(6)
        log.save(2)
        before=self.path.read_bytes()
        with patch.object(Workbook,'save',side_effect=AssertionError('Solo lectura')):
            self.assertEqual(ExcelMatchLog(self.path).last_match_number(),2)
        self.assertEqual(self.path.read_bytes(),before)

    def test_first_match_and_zero_are_saved_with_real_date_time(self):
        saved = ExcelMatchLog(self.path).save(0)
        self.assertIsInstance(saved, SavedMatch)
        self.assertEqual((saved.match_number, saved.count, saved.path), (1, 0, self.path.resolve()))
        rows = self.rows()
        self.assertEqual(rows[0], HEADERS)
        self.assertEqual(rows[1][:2], ('Partida 1', 0))
        self.assertIsInstance(rows[1][2], (date, datetime))
        self.assertIsInstance(rows[1][3], time)
        with self.assertRaises(FrozenInstanceError):
            saved.count = 8
        self.assert_no_temporary_workbooks()

    def test_multiple_saves_reopen_and_continue_numbering_without_losing_rows(self):
        first = ExcelMatchLog(self.path)
        self.assertEqual(first.save(7).match_number, 1)
        second = ExcelMatchLog(self.path)
        self.assertEqual(second.save(0).match_number, 2)
        self.assertEqual(first.save(12).match_number, 3)
        self.assertEqual(ExcelMatchLog(self.path).save(5).match_number, 4)
        self.assertEqual([row[:2] for row in self.rows()[1:]],
                         [('Partida 1', 7), ('Partida 2', 0), ('Partida 3', 12), ('Partida 4', 5)])

    def test_next_number_uses_existing_maximum_and_preserves_other_sheets(self):
        self.path.parent.mkdir()
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.title = 'Partidas'
        sheet.append(HEADERS)
        sheet.append(('Partida 1', 7, '01/12/2026', '12:30:00'))
        sheet.append(('Partida 4', 3, '01/12/2026', '12:35:00'))
        workbook.create_sheet('Notas')['A1'] = 'Conservar esta nota'
        workbook.save(self.path)
        workbook.close()
        self.assertEqual(ExcelMatchLog(self.path).save(2).match_number, 5)
        self.assertEqual([row[:2] for row in self.rows()[1:]],
                         [('Partida 1', 7), ('Partida 4', 3), ('Partida 5', 2)])
        reopened = openpyxl.load_workbook(self.path)
        try:
            self.assertEqual(reopened['Notas']['A1'].value, 'Conservar esta nota')
        finally:
            reopened.close()

    def test_invalid_counts_do_not_create_workbook_or_directory(self):
        log = ExcelMatchLog(self.path)
        for count in (-1, True, False, 1.0, '7', None):
            with self.subTest(count=count), self.assertRaises(ValueError):
                log.save(count)
        self.assertFalse(self.path.parent.exists())
        with self.assertRaises(ValueError):
            ExcelMatchLog(self.path.with_suffix('.xlsm'))

    def test_failed_replace_preserves_old_file_and_does_not_consume_match_number(self):
        log = ExcelMatchLog(self.path)
        log.save(7)
        before = self.path.read_bytes()
        with patch('voice_excel.os.replace', side_effect=PermissionError('Excel bloqueado')):
            with self.assertRaises(PermissionError):
                log.save(9)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual([row[:2] for row in self.rows()[1:]], [('Partida 1', 7)])
        self.assert_no_temporary_workbooks()
        self.assertEqual(log.save(9).match_number, 2)

    def test_failed_new_file_replace_leaves_no_workbook_and_can_be_retried(self):
        log = ExcelMatchLog(self.path)
        with patch('voice_excel.os.replace', side_effect=PermissionError('No se puede escribir')):
            with self.assertRaises(PermissionError):
                log.save(0)
        self.assertFalse(self.path.exists())
        self.assert_no_temporary_workbooks()
        self.assertEqual(log.save(0).match_number, 1)

    def test_failed_workbook_serialization_preserves_original(self):
        log = ExcelMatchLog(self.path)
        log.save(4)
        before = self.path.read_bytes()
        with patch.object(Workbook, 'save', side_effect=OSError('Disco no disponible')):
            with self.assertRaises(OSError):
                log.save(2)
        self.assertEqual(self.path.read_bytes(), before)
        self.assert_no_temporary_workbooks()

    def test_corrupt_workbook_is_not_replaced(self):
        self.path.parent.mkdir()
        self.path.write_bytes(b'not a valid xlsx archive')
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'dañado'):
            ExcelMatchLog(self.path).save(3)
        self.assertEqual(self.path.read_bytes(), before)
        self.assert_no_temporary_workbooks()

    def test_wrong_headers_missing_sheet_and_duplicate_matches_are_preserved(self):
        for case in ('headers', 'sheet', 'duplicate', 'incomplete', 'extra-column'):
            with self.subTest(case=case):
                self.path.parent.mkdir(exist_ok=True)
                workbook = openpyxl.Workbook()
                sheet = workbook.active
                sheet.title = 'Otra hoja' if case == 'sheet' else 'Partidas'
                sheet.append(('Otro', 'Cofres', 'Fecha', 'Hora') if case == 'headers' else HEADERS)
                sheet.append(('Partida 1', 2, '01/12/2026', '12:00:00'))
                if case == 'duplicate':
                    sheet.append(('Partida 1', 3, '01/12/2026', '12:01:00'))
                if case == 'incomplete':
                    sheet.append(('Partida 2', 3))
                if case == 'extra-column':
                    sheet['E2'] = 'Dato ajeno'
                workbook.save(self.path)
                workbook.close()
                before = self.path.read_bytes()
                with self.assertRaises(ValueError):
                    ExcelMatchLog(self.path).save(9)
                self.assertEqual(self.path.read_bytes(), before)
                self.assert_no_temporary_workbooks()

    def test_external_change_while_saving_is_not_overwritten(self):
        log = ExcelMatchLog(self.path)
        log.save(7)
        original_save = Workbook.save
        external_version = b'external version must not be lost'

        def save_then_external_change(workbook, filename):
            original_save(workbook, filename)
            self.path.write_bytes(external_version)

        with patch.object(Workbook, 'save', new=save_then_external_change):
            with self.assertRaisesRegex(RuntimeError, 'cambió'):
                log.save(8)
        self.assertEqual(self.path.read_bytes(), external_version)
        self.assert_no_temporary_workbooks()


if __name__ == '__main__':
    unittest.main()
"""Eliminación de períodos: solo libros creados en carpetas temporales."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import openpyxl
from openpyxl.workbook.workbook import Workbook

from voice_excel import ExcelMatchLog, HEADERS, PERIOD_HEADER, RegisterSnapshot


class DeleteGroupTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / 'registro' / 'partidas.xlsx'
        self.log = ExcelMatchLog(self.path)

    def tearDown(self):
        self.directory.cleanup()

    def backups(self):
        return list((self.path.parent / 'respaldo').glob('*.xlsx'))

    def assert_no_temporary_workbooks(self):
        self.assertEqual(list(self.path.parent.glob('*.tmp.xlsx')), [])

    def legacy(self):
        self.path.parent.mkdir(parents=True)
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.title = 'Partidas'
        sheet.append(HEADERS)
        sheet.append(('Partida 2', 4, '30/11/2026', '21:22:23'))
        sheet.append((None, None, None, None))
        sheet.append(('Partida 9', 8, '01/12/2026', '09:10:11'))
        sheet.append(('Partida 12', 6, '30/11/2026', '10:11:12'))
        sheet.append(('Partida 20', 3, '29/11/2026', '11:12:13'))
        sheet.append(('Partida 21', 5, '30/11/2026', '12:13:14'))
        notes = workbook.create_sheet('Notas')
        notes['A1'] = 'Conservar comentario'
        notes['B2'] = '=1+2'
        notes.merge_cells('C3:D3')
        notes['C3'] = 'Nota combinada'
        notes['A1'].font = openpyxl.styles.Font(bold=True, color='FF123456')
        workbook.save(self.path)
        workbook.close()

    def test_legacy_delete_removes_interleaved_rows_and_keeps_exact_backup(self):
        self.legacy()
        initial = self.log.snapshot()
        original = self.path.read_bytes()
        result = self.log.delete_group('Día 30/11/2026', expected_revision=initial.revision)
        self.assertIsInstance(result, RegisterSnapshot)
        self.assertEqual([(m.number, m.count, m.group) for m in result.matches],
                         [(9, 8, 'Día 01/12/2026'), (20, 3, 'Día 29/11/2026')])
        self.assertNotIn('Día 30/11/2026', result.groups)
        self.assertEqual(result.last_match_number, 21)
        self.assertNotEqual(result.revision, initial.revision)
        self.assertEqual(ExcelMatchLog(self.path).snapshot(), result)
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual(self.backups()[0].read_bytes(), original)
        workbook = openpyxl.load_workbook(self.path)
        try:
            sheet = workbook['Partidas']
            self.assertEqual(tuple(cell.value for cell in sheet[1]), HEADERS + (PERIOD_HEADER,))
            self.assertIsNone(sheet['A2'].value)
            self.assertEqual((sheet['A3'].value, sheet['E3'].value), ('Partida 9', 'Día 01/12/2026'))
            self.assertEqual((sheet['A4'].value, sheet['E4'].value), ('Partida 20', 'Día 29/11/2026'))
            self.assertEqual(sheet.auto_filter.ref, 'A1:E4')
            self.assertEqual(workbook['Notas']['A1'].value, 'Conservar comentario')
            self.assertTrue(workbook['Notas']['A1'].font.bold)
            self.assertEqual(workbook['Notas']['B2'].value, '=1+2')
            self.assertIn('C3:D3', workbook['Notas'].merged_cells)
            self.assertNotIn('Día 30/11/2026', [row[0] for row in workbook['_Tracker'].iter_rows(min_row=5, values_only=True)])
        finally:
            workbook.close()
        self.assert_no_temporary_workbooks()

    def test_row_mapping_supports_later_edits_deletes_and_save_without_reusing_ids(self):
        self.legacy()
        deleted = self.log.delete_group('Día 30/11/2026')
        edited = self.log.update_match(9, 99, expected_revision=deleted.revision)
        self.assertEqual([(m.number, m.count) for m in edited.matches], [(9, 99), (20, 3)])
        remaining = self.log.delete_match(20, expected_revision=edited.revision)
        self.assertEqual([m.number for m in remaining.matches], [9])
        saved = ExcelMatchLog(self.path).save(2)
        self.assertEqual((saved.match_number, saved.match_count), (22, 2))
        self.assertEqual([(m.number, m.count) for m in self.log.snapshot().matches], [(9, 99), (22, 2)])

    def test_deleting_inactive_period_preserves_other_groups_and_active_selection(self):
        self.log.create_group('A')
        self.log.save(2)
        self.log.create_group('B')
        self.log.save(4)
        self.log.set_active_group('A')
        self.log.save(6)
        self.log.set_active_group('B')
        self.log.create_group('Vacío', activate=False)
        result = self.log.delete_group('A')
        self.assertEqual(result.active_group, 'B')
        self.assertEqual(result.groups, ('B', 'Vacío'))
        self.assertEqual([(m.number, m.count, m.group) for m in result.matches], [(2, 4, 'B')])
        self.assertEqual(result.last_match_number, 3)
        self.assertEqual(self.log.save(7).match_number, 4)
        self.assertEqual(self.log.snapshot().matches[-1].group, 'B')

    def test_deleting_active_period_returns_to_automatic_day(self):
        self.log.create_group('Sesión noche')
        self.log.save(4)
        self.log.create_group('Conservar', activate=False)
        result = self.log.delete_group('Sesión noche')
        self.assertEqual(result.matches, ())
        self.assertNotIn('Sesión noche', result.groups)
        self.assertTrue(result.active_group.startswith('Día '))
        self.assertIn('Conservar', result.groups)
        self.assertEqual(result.last_match_number, 1)
        workbook = openpyxl.load_workbook(self.path)
        try:
            self.assertIsNone(workbook['_Tracker']['B3'].value)
        finally:
            workbook.close()
        saved = ExcelMatchLog(self.path).save(2)
        self.assertEqual(saved.match_number, 2)
        self.assertEqual(saved.group, result.active_group)

    def test_empty_period_is_removed_without_changing_matches(self):
        self.log.create_group('Conservar')
        self.log.save(3)
        initial = self.log.create_group('Vacío', activate=False)
        original = self.path.read_bytes()
        result = self.log.delete_group('Vacío', expected_revision=initial.revision)
        self.assertEqual(result.matches, initial.matches)
        self.assertEqual(result.groups, ('Conservar',))
        self.assertEqual(result.active_group, 'Conservar')
        self.assertEqual(result.last_match_number, initial.last_match_number)
        self.assertEqual(self.backups()[0].read_bytes(), original)

    def test_current_automatic_day_reappears_empty_and_ids_keep_increasing(self):
        self.log.save(5)
        initial = self.log.snapshot()
        result = self.log.delete_group(initial.active_group)
        self.assertEqual(result.matches, ())
        self.assertEqual(result.active_group, initial.active_group)
        self.assertEqual(result.groups, (initial.active_group,))
        self.assertEqual(result.last_match_number, 1)
        workbook = openpyxl.load_workbook(self.path)
        try:
            self.assertIsNone(workbook['_Tracker']['B3'].value)
            self.assertNotIn(initial.active_group,
                             [row[0] for row in workbook['_Tracker'].iter_rows(min_row=5, values_only=True)])
        finally:
            workbook.close()
        self.assertEqual(ExcelMatchLog(self.path).save(0).match_number, 2)

    def test_name_resolution_uses_casefold_whitespace_and_unicode_normalization(self):
        self.log.create_group('Tornéo')
        self.log.save(1)
        result = self.log.delete_group('  TORNE\u0301O  ')
        self.assertNotIn('Tornéo', result.groups)
        self.assertEqual(result.matches, ())

    def test_missing_and_invalid_group_names_preserve_book_without_backup(self):
        self.log.create_group('Conservar')
        self.log.save(2)
        original = self.path.read_bytes()
        for name in ('No existe', '', '  ', '=SUM(A1)', '+cmd', '-cmd', '@cmd',
                     'x' * 81, 'a\nb', None, True, []):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.log.delete_group(name)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.backups(), [])
        self.assert_no_temporary_workbooks()

    def test_invalid_name_does_not_create_a_new_register_or_directory(self):
        with self.assertRaises(ValueError):
            self.log.delete_group('')
        self.assertFalse(self.path.parent.exists())
        with self.assertRaisesRegex(ValueError, 'ya no existe'):
            self.log.delete_group('No existe')
        self.assertFalse(self.path.exists())
        self.assertEqual(self.backups(), [])

    def test_stale_revision_is_rejected_before_backup(self):
        self.log.create_group('A')
        stale = self.log.snapshot().revision
        self.log.save(5)
        original = self.path.read_bytes()
        with patch.object(self.log, '_backup') as backup:
            with self.assertRaisesRegex(RuntimeError, 'cambió'):
                self.log.delete_group('A', expected_revision=stale)
        backup.assert_not_called()
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.backups(), [])

    def test_backup_failure_preserves_book_before_serialization(self):
        self.log.create_group('A')
        self.log.save(3)
        original = self.path.read_bytes()
        with patch.object(self.log, '_backup', side_effect=OSError('Respaldo no disponible')):
            with patch.object(Workbook, 'save') as save:
                with self.assertRaisesRegex(OSError, 'Respaldo'):
                    self.log.delete_group('A')
        save.assert_not_called()
        self.assertEqual(self.path.read_bytes(), original)
        self.assert_no_temporary_workbooks()

    def test_serialization_failure_keeps_original_and_recoverable_backup(self):
        self.log.create_group('A')
        self.log.save(3)
        original = self.path.read_bytes()
        with patch.object(Workbook, 'save', side_effect=OSError('Disco no disponible')):
            with self.assertRaises(OSError):
                self.log.delete_group('A')
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.backups()[0].read_bytes(), original)
        self.assert_no_temporary_workbooks()

    def test_replace_failure_keeps_original_and_allows_retry(self):
        self.log.create_group('A')
        self.log.save(3)
        original = self.path.read_bytes()
        with patch('voice_excel.os.replace', side_effect=PermissionError('Excel bloqueado')):
            with self.assertRaises(PermissionError):
                self.log.delete_group('A')
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.backups()[0].read_bytes(), original)
        self.assert_no_temporary_workbooks()
        self.assertEqual(self.log.delete_group('A').matches, ())

    def test_external_change_during_save_is_not_overwritten(self):
        self.log.create_group('A')
        self.log.save(3)
        original = self.path.read_bytes()
        original_save = Workbook.save
        external = b'Version externa que debe conservarse'

        def save_then_change(workbook, filename):
            original_save(workbook, filename)
            self.path.write_bytes(external)

        with patch.object(Workbook, 'save', new=save_then_change):
            with self.assertRaisesRegex(RuntimeError, 'cambió'):
                self.log.delete_group('A')
        self.assertEqual(self.path.read_bytes(), external)
        self.assertEqual(self.backups()[0].read_bytes(), original)
        self.assert_no_temporary_workbooks()

    def test_lock_failure_leaves_book_and_backups_untouched(self):
        self.log.create_group('A')
        self.log.save(3)
        original = self.path.read_bytes()
        with patch('voice_excel._exclusive_book_lock', side_effect=PermissionError('Otro contador')):
            with self.assertRaises(PermissionError):
                self.log.delete_group('A')
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.backups(), [])

    def test_corrupt_book_is_not_modified_or_backed_up(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b'No es un libro Excel')
        original = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'dañado'):
            self.log.delete_group('A')
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.backups(), [])
        self.assert_no_temporary_workbooks()


if __name__ == '__main__':
    unittest.main()

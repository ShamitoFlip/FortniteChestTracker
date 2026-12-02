"""Contratos del registro editable: usa solamente libros en carpetas temporales."""
from datetime import date, datetime, time
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import openpyxl

from voice_excel import ExcelMatchLog, HEADERS, PERIOD_HEADER


class EditableRegisterTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.path = Path(self.temporary.name) / 'registro' / 'partidas.xlsx'
        self.log = ExcelMatchLog(self.path)

    def tearDown(self):
        self.temporary.cleanup()

    def legacy(self):
        self.path.parent.mkdir(parents=True)
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.title = 'Partidas'
        sheet.append(HEADERS)
        sheet.append(('Partida 2', 4, '30/11/2026', '21:22:23'))
        sheet.append(('Partida 9', 8, '01/12/2026', '09:10:11'))
        workbook.create_sheet('Notas')['A1'] = 'Conservar comentario'
        workbook.save(self.path)
        workbook.close()

    def backups(self):
        return list((self.path.parent / 'respaldo').glob('*.xlsx'))

    def test_missing_snapshot_has_no_filesystem_side_effect(self):
        snapshot = self.log.snapshot()
        self.assertEqual(snapshot.matches, ())
        self.assertEqual(snapshot.last_match_number, 0)
        self.assertEqual(snapshot.revision, '')
        self.assertIn(snapshot.active_group, snapshot.groups)
        self.assertFalse(self.path.parent.exists())

    def test_legacy_snapshot_is_read_only_and_keeps_raw_dates(self):
        self.legacy()
        original = self.path.read_bytes()
        before_names = set(self.path.parent.iterdir())
        snapshot = self.log.snapshot()
        self.assertEqual([entry.number for entry in snapshot.matches], [2, 9])
        self.assertEqual(snapshot.matches[0].day, '30/11/2026')
        self.assertEqual(snapshot.matches[0].clock, '21:22:23')
        self.assertEqual(snapshot.matches[0].group, 'Día 30/11/2026')
        self.assertEqual(snapshot.last_match_number, 9)
        self.assertEqual(len(snapshot.revision), 64)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(set(self.path.parent.iterdir()), before_names)

    def test_edit_preserves_id_other_values_and_exact_backup(self):
        self.legacy()
        before = self.path.read_bytes()
        initial = self.log.snapshot()
        updated = self.log.update_match(2, 0, expected_revision=initial.revision)
        self.assertEqual([(m.number, m.count) for m in updated.matches], [(2, 0), (9, 8)])
        self.assertEqual((updated.matches[0].day, updated.matches[0].clock),
                         ('30/11/2026', '21:22:23'))
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual(self.backups()[0].read_bytes(), before)
        workbook = openpyxl.load_workbook(self.path)
        try:
            self.assertEqual(tuple(c.value for c in workbook['Partidas'][1]), HEADERS + (PERIOD_HEADER,))
            self.assertEqual(workbook['Notas']['A1'].value, 'Conservar comentario')
            self.assertEqual(workbook['_Tracker'].sheet_state, 'hidden')
        finally:
            workbook.close()

    def test_delete_preserves_highwater_across_reopen(self):
        self.legacy()
        snapshot = self.log.delete_match(9)
        self.assertEqual([m.number for m in snapshot.matches], [2])
        self.assertEqual(snapshot.last_match_number, 9)
        saved = ExcelMatchLog(self.path).save(3)
        self.assertEqual((saved.match_number, saved.match_count), (10, 2))
        self.assertEqual([m.number for m in self.log.snapshot().matches], [2, 10])

    def test_empty_register_after_deletes_does_not_reuse_id(self):
        self.log.save(5)
        empty = self.log.delete_match(1)
        self.assertEqual(empty.matches, ())
        self.assertEqual(empty.last_match_number, 1)
        self.assertEqual(ExcelMatchLog(self.path).save(0).match_number, 2)

    def test_stale_revision_rejected_before_backup_and_mutation(self):
        self.log.save(5)
        revision = self.log.snapshot().revision
        ExcelMatchLog(self.path).save(2)
        before = self.path.read_bytes()
        with self.assertRaisesRegex(RuntimeError, 'cambió'):
            self.log.update_match(1, 7, expected_revision=revision)
        with self.assertRaisesRegex(RuntimeError, 'cambió'):
            self.log.delete_match(1, expected_revision=revision)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.backups(), [])

    def test_empty_group_active_selection_and_reopen(self):
        snapshot = self.log.create_group('Torneo noche')
        self.assertEqual(snapshot.active_group, 'Torneo noche')
        self.assertEqual(snapshot.matches, ())
        self.assertIn('Torneo noche', ExcelMatchLog(self.path).snapshot().groups)
        saved = ExcelMatchLog(self.path).save(6)
        self.assertEqual((saved.group, saved.match_count), ('Torneo noche', 1))
        automatic = self.log.set_active_group(None)
        self.assertTrue(automatic.active_group.startswith('Día '))
        self.assertNotEqual(self.log.save(2).group, 'Torneo noche')
        self.assertEqual(self.backups(), [])

    def test_rename_group_reassigns_rows_and_keeps_exact_backup(self):
        self.log.create_group('Viernes')
        self.log.save(3)
        before = self.path.read_bytes()
        snapshot = self.log.rename_group('Viernes', 'Sesión noche')
        self.assertEqual(snapshot.active_group, 'Sesión noche')
        self.assertEqual(snapshot.matches[0].group, 'Sesión noche')
        self.assertNotIn('Viernes', snapshot.groups)
        self.assertEqual(self.backups()[0].read_bytes(), before)
        self.assertEqual(ExcelMatchLog(self.path).save(2).group, 'Sesión noche')

    def test_move_row_group_does_not_change_active_group(self):
        self.log.create_group('A')
        self.log.save(4)
        self.log.create_group('B', activate=False)
        snapshot = self.log.update_match(1, 4, group='B')
        self.assertEqual(snapshot.matches[0].group, 'B')
        self.assertEqual(snapshot.active_group, 'A')
        self.assertEqual(self.log.save(1).group, 'A')

    def test_automatic_day_reuses_group_after_case_only_rename(self):
        self.log.save(2)
        initial = self.log.snapshot()
        renamed = initial.active_group.upper()
        self.log.rename_group(initial.active_group, renamed)
        snapshot = self.log.set_active_group(None)
        equivalents = [name for name in snapshot.groups if name.casefold() == renamed.casefold()]
        self.assertEqual(equivalents, [renamed])
        self.assertEqual(snapshot.active_group, renamed)
        self.assertEqual(self.log.save(3).group, renamed)

    def test_invalid_groups_and_case_duplicates_are_not_saved(self):
        self.log.create_group('Grupo')
        before = self.path.read_bytes()
        for name in ('', '  ', '=SUM(A1)', '+cmd', '-cmd', '@cmd', 'x' * 81, 'a\nb', None):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.log.create_group(name)
        with self.assertRaises(ValueError):
            self.log.create_group('gRUPO')
        self.assertEqual(self.path.read_bytes(), before)

    def test_unchanged_edit_does_not_write_or_create_backup(self):
        self.log.save(5)
        before = self.path.read_bytes()
        result = self.log.update_match(1, 5)
        self.assertEqual(result.revision, self.log.snapshot().revision)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.backups(), [])

    def test_missing_match_and_invalid_counts_preserve_original(self):
        self.log.save(2)
        before = self.path.read_bytes()
        for value in (-1, True, 1.5, '2'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.log.update_match(1, value)
        with self.assertRaises(ValueError):
            self.log.update_match(99, 3)
        with self.assertRaises(ValueError):
            self.log.delete_match(99)
        self.assertEqual(self.path.read_bytes(), before)

    def test_edit_replace_failure_retains_original_and_has_recoverable_backup(self):
        self.log.save(5)
        before = self.path.read_bytes()
        with patch('voice_excel.os.replace', side_effect=PermissionError('Bloqueado')):
            with self.assertRaises(PermissionError):
                self.log.update_match(1, 12)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.backups()[0].read_bytes(), before)
        self.assertEqual(list(self.path.parent.glob('*.tmp.xlsx')), [])

    def test_save_does_not_reread_snapshot_after_commit(self):
        with patch.object(ExcelMatchLog, 'snapshot', side_effect=AssertionError('No releer tras guardar')):
            saved = self.log.save(7)
        self.assertEqual((saved.match_number, saved.count, saved.match_count), (1, 7, 1))
        self.assertEqual(self.log.snapshot().matches[0].count, 7)

    def test_export_summaries_filter_and_native_temporal_types(self):
        self.log.create_group('A')
        self.log.save(2)
        self.log.save(0)
        self.log.create_group('B')
        self.log.save(7)
        before = self.path.read_bytes()
        target = self.path.parent / 'exportado.xlsx'
        self.assertEqual(self.log.export(target, group='A'), target.resolve())
        self.assertEqual(self.path.read_bytes(), before)
        workbook = openpyxl.load_workbook(target)
        try:
            self.assertEqual(workbook.sheetnames, ['Resumen', 'A'])
            self.assertEqual(list(workbook['Resumen'].values),
                             [('Período', 'Partidas', 'Cofres'), ('A', 2, 2), ('TOTAL', 2, 2)])
            rows = list(workbook['A'].values)
            self.assertEqual([row[:2] for row in rows[1:]], [('Partida 1', 2), ('Partida 2', 0)])
            self.assertIsInstance(rows[1][2], (date, datetime))
            self.assertIsInstance(rows[1][3], time)
        finally:
            workbook.close()

    def test_export_protects_source_and_existing_destination(self):
        self.log.save(3)
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.log.export(self.path, overwrite=True)
        target = self.path.parent / 'exportado.xlsx'
        target.write_bytes(b'archivo existente')
        with self.assertRaises(FileExistsError):
            self.log.export(target)
        self.assertEqual(target.read_bytes(), b'archivo existente')
        self.assertEqual(self.path.read_bytes(), before)
        self.log.export(target, overwrite=True)
        self.assertTrue(target.read_bytes().startswith(b'PK'))


if __name__ == '__main__':
    unittest.main()

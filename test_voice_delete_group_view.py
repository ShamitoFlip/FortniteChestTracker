"""Papelera por período con Excel temporal y Tk oculto; nunca usa archivos reales."""
from hashlib import sha256
from pathlib import Path
import tempfile
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from voice_commands import VoiceCounter
from voice_excel import ExcelMatchLog
from voice_report_view import ReportOpener


class DeleteGroupViewTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'matches.xlsx'
        self.log = ExcelMatchLog(self.path)
        self.log.save(7)
        self.day_group = self.log.snapshot().matches[0].group
        self.target = 'Día para eliminar'
        self.keep = 'Búsqueda conservada'
        self.log.create_group(self.target, activate=True)
        self.log.save(2)
        self.log.save(5)
        self.log.create_group(self.keep, activate=True)
        self.log.save(4)
        try:
            self.parent = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.parent.withdraw()
        self.addCleanup(self.parent.destroy)
        original = tk.Toplevel

        def hidden(parent):
            window = original(parent)
            window.withdraw()
            window.lift = Mock()
            window.deiconify = Mock()
            return window

        windows = patch('voice_report_view.tk.Toplevel', side_effect=hidden)
        windows.start()
        self.addCleanup(windows.stop)
        title_bar = patch('voice_report_view._dark_title_bar')
        title_bar.start()
        self.addCleanup(title_bar.stop)
        # El callback representa la sincronización de P; el contador en curso
        # conserva su valor e historial durante las operaciones del registro.
        self.current_counter = VoiceCounter()
        self.current_counter.add(13)
        self.displayed_matches = None
        self.changed = Mock(side_effect=self._update_match_total)
        self.editor = ReportOpener(self.parent, self.path, on_changed=self.changed)
        self.addCleanup(self.editor.close)
        self.editor.open()
        self.changed.reset_mock()

    def _update_match_total(self, snapshot):
        self.displayed_matches = len(snapshot.matches)

    def fingerprint(self):
        return sha256(self.path.read_bytes()).hexdigest()

    def group_id(self, group):
        return next(identifier for identifier, value in self.editor._group_ids.items() if value == group)

    def click(self, identifier, column='#1'):
        event = SimpleNamespace(x=100, y=40)
        with patch.object(self.editor.groups_tree, 'identify_column', return_value=column), \
                patch.object(self.editor.groups_tree, 'identify_row', return_value=identifier):
            return self.editor._group_clicked(event)

    def test_sidebar_has_one_trash_cell_per_group_and_no_trash_in_summary(self):
        self.assertEqual(tuple(self.editor.groups_tree['columns']), ('delete',))
        for group in self.editor.snapshot.groups:
            self.assertEqual(tuple(self.editor.groups_tree.item(self.group_id(group), 'values')), ('🗑',))
        values = self.editor.groups_tree.item('all', 'values')
        self.assertTrue(not values or all(not value for value in values))
        self.assertTrue(self.editor.groups_tree.bind('<Button-1>') or
                        self.editor.groups_tree.bind('<ButtonRelease-1>'))

    def test_cancel_delete_keeps_workbook_hash_selection_and_callback_unchanged(self):
        self.editor.select_group(self.target)
        before = self.fingerprint()
        snapshot = self.editor.snapshot
        with patch('voice_report_view.messagebox.askyesno', return_value=False) as ask:
            self.assertFalse(self.editor.delete_group())
        ask.assert_called_once()
        self.assertIn(self.target, str(ask.call_args))
        self.assertEqual(self.fingerprint(), before)
        self.assertEqual(self.log.snapshot(), snapshot)
        self.assertEqual(self.editor.selected_group, self.target)
        self.changed.assert_not_called()
        self.assertEqual(self.current_counter.value, 13)

    def test_confirm_removes_only_selected_group_rows_and_notifies_updated_match_total(self):
        self.editor.select_group(self.target)
        before = self.log.snapshot()
        survivors = tuple(entry for entry in before.matches if entry.group != self.target)
        with patch('voice_report_view.messagebox.askyesno', return_value=True) as ask:
            self.assertTrue(self.editor.delete_group())
        ask.assert_called_once()
        snapshot = self.log.snapshot()
        self.assertNotIn(self.target, snapshot.groups)
        self.assertIn(self.day_group, snapshot.groups)
        self.assertIn(self.keep, snapshot.groups)
        self.assertEqual(snapshot.matches, survivors)
        self.assertEqual(tuple(entry.number for entry in snapshot.matches), (1, 4))
        self.assertEqual(snapshot.last_match_number, before.last_match_number)
        self.assertEqual(snapshot.active_group, self.keep)
        self.assertEqual(self.editor.tree.get_children(), ('1', '4'))
        self.assertIn('2 partidas', self.editor.totals_var.get())
        self.assertIn('11 cofres', self.editor.totals_var.get())
        self.changed.assert_called_once()
        self.assertEqual(self.changed.call_args.args[0], snapshot)
        self.assertEqual(self.displayed_matches, 2)
        self.assertEqual(self.current_counter.value, 13)
        self.assertEqual(self.current_counter.undo().count, 0)

    def test_summary_is_only_filter_and_never_requests_delete_confirmation(self):
        self.editor.select_group(None)
        before = self.fingerprint()
        with patch('voice_report_view.messagebox.askyesno') as ask:
            self.assertFalse(self.editor.delete_group())
            self.click('all')
        ask.assert_not_called()
        self.assertEqual(self.fingerprint(), before)
        self.changed.assert_not_called()

    def test_summary_trash_column_cannot_delete_another_selected_group(self):
        self.editor.select_group(self.keep)
        before = self.fingerprint()
        with patch.object(self.editor, 'delete_group', wraps=self.editor.delete_group) as delete, \
                patch('voice_report_view.messagebox.askyesno') as ask:
            self.click('all')
            self.click('')
        delete.assert_not_called()
        ask.assert_not_called()
        self.assertEqual(self.fingerprint(), before)

    def test_trash_click_deletes_exact_clicked_group_even_when_selection_is_different(self):
        self.editor.select_group(self.keep)
        identifier = self.group_id(self.target)
        with patch.object(self.editor, 'delete_group', wraps=self.editor.delete_group) as delete, \
                patch('voice_report_view.messagebox.askyesno', return_value=True):
            self.click(identifier)
        delete.assert_called_once_with(self.target)
        snapshot = self.log.snapshot()
        self.assertNotIn(self.target, snapshot.groups)
        self.assertIn(self.keep, snapshot.groups)
        self.assertEqual(snapshot.active_group, self.keep)
        self.assertEqual(tuple(entry.number for entry in snapshot.matches), (1, 4))
        self.assertEqual(self.current_counter.value, 13)

    def test_clicking_group_name_never_deletes_or_opens_confirmation(self):
        before = self.fingerprint()
        with patch.object(self.editor, 'delete_group') as delete, \
                patch('voice_report_view.messagebox.askyesno') as ask:
            self.click(self.group_id(self.target), column='#0')
        delete.assert_not_called()
        ask.assert_not_called()
        self.assertEqual(self.fingerprint(), before)

    def test_save_during_confirmation_conflicts_even_if_editor_refreshes_before_answer(self):
        self.editor.select_group(self.target)
        saved = {}

        def save_refresh_and_confirm(*args, **kwargs):
            self.log.save(9)
            self.editor.refresh()
            saved['fingerprint'] = self.fingerprint()
            return True

        with patch('voice_report_view.messagebox.askyesno', side_effect=save_refresh_and_confirm):
            self.assertFalse(self.editor.delete_group())
        snapshot = self.log.snapshot()
        self.assertEqual(self.fingerprint(), saved['fingerprint'])
        self.assertIn(self.target, snapshot.groups)
        self.assertEqual(tuple(entry.count for entry in snapshot.matches), (7, 2, 5, 4, 9))
        self.assertEqual(self.editor.snapshot, snapshot)
        self.assertEqual(self.displayed_matches, 5)
        self.assertIn('cambió', self.editor.status.get())
        self.assertEqual(self.current_counter.value, 13)

    def test_backup_failure_preserves_workbook_groups_matches_and_live_count(self):
        self.editor.select_group(self.target)
        before = self.fingerprint()
        snapshot = self.log.snapshot()
        with patch('voice_report_view.messagebox.askyesno', return_value=True), \
                patch.object(self.editor.log, '_backup', side_effect=PermissionError('No se pudo crear el respaldo.')) as backup:
            self.assertFalse(self.editor.delete_group())
        backup.assert_called_once()
        self.assertEqual(self.fingerprint(), before)
        self.assertEqual(self.log.snapshot(), snapshot)
        self.assertEqual(self.editor.snapshot, snapshot)
        self.assertIn('respaldo', self.editor.status.get())
        self.assertEqual(self.displayed_matches, 4)
        self.assertEqual(self.current_counter.value, 13)


if __name__ == '__main__':
    unittest.main()

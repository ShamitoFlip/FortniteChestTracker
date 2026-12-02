"""Editor de registro con archivos TEMP; sin abrir Excel ni modificar datos reales."""
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock, patch
import openpyxl

from voice_excel import ExcelMatchLog
from voice_report_view import ReportOpener, _ReportDialog, load_match_rows


class RegisterEditorTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / 'matches.xlsx'
        self.log = ExcelMatchLog(self.path)
        self.log.save(7)
        self.day_group = self.log.snapshot().matches[0].group
        self.log.create_group('Búsqueda 1', activate=True)
        self.log.save(2)
        try:
            self.parent = tk.Tk()
        except tk.TclError as exc:
            self.directory.cleanup()
            self.skipTest(str(exc))
        self.parent.withdraw()
        original = tk.Toplevel
        def hidden(parent):
            window = original(parent)
            window.withdraw()
            window.lift = Mock()
            window.deiconify = Mock()
            return window
        self.windows = patch('voice_report_view.tk.Toplevel', side_effect=hidden)
        self.windows.start()
        self.native = patch('voice_report_view.os.startfile', create=True)
        self.startfile = self.native.start()
        self.changed = Mock()
        self.editor = ReportOpener(self.parent, self.path, on_changed=self.changed)
        self.editor.open()
        self.changed.reset_mock()

    def tearDown(self):
        self.editor.close()
        self.windows.stop()
        self.native.stop()
        self.parent.destroy()
        self.directory.cleanup()

    def select_match(self, number):
        self.editor.tree.selection_set(str(number))

    def read_export(self, path):
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            entries = [tuple(row[:2]) for sheet in workbook if sheet.title != 'Resumen'
                       for row in sheet.iter_rows(min_row=2, values_only=True) if any(v is not None for v in row)]
            summary = list(workbook['Resumen'].values)
            return entries, summary[-1]
        finally:
            workbook.close()

    def test_dark_editor_shows_totals_and_stable_match_ids(self):
        self.assertEqual(self.editor.tree.get_children(), ('1', '2'))
        self.assertEqual(tuple(self.editor.tree['columns']), ('Partida', 'Cofres', 'Fecha', 'Hora', 'Período'))
        self.assertIn('2 partidas', self.editor.totals_var.get())
        self.assertIn('9 cofres', self.editor.totals_var.get())
        self.assertIn('Búsqueda 1', self.editor.active_var.get())
        self.assertEqual(self.editor.window.resizable(), (1, 1))
        self.assertEqual(self.editor.style.lookup('Report.Treeview', 'background'), '#15222f')
        self.startfile.assert_not_called()

    def test_filtering_does_not_change_active_group_or_workbook(self):
        before = self.path.read_bytes()
        active = self.log.snapshot().active_group
        self.assertTrue(self.editor.select_group(self.day_group))
        self.assertEqual(self.editor.tree.get_children(), ('1',))
        self.assertIn('1 partidas', self.editor.totals_var.get())
        self.assertIn('7 cofres', self.editor.totals_var.get())
        self.assertEqual(self.log.snapshot().active_group, active)
        self.assertEqual(self.path.read_bytes(), before)
        self.changed.assert_not_called()
        self.editor.select_group(None)
        self.assertEqual(len(self.editor.tree.get_children()), 2)

    def test_edit_count_and_period_keeps_id_date_time_and_notifies(self):
        original = self.log.snapshot().matches[0]
        self.select_match(1)
        with patch.object(self.editor, '_ask_edit', return_value=(11, 'Búsqueda 1')):
            self.assertTrue(self.editor.edit_selected())
        edited = self.log.snapshot().matches[0]
        self.assertEqual((edited.number, edited.count, edited.group), (1, 11, 'Búsqueda 1'))
        self.assertEqual((edited.day, edited.clock), (original.day, original.clock))
        self.changed.assert_called_once()
        self.assertEqual(self.changed.call_args.args[0].revision, self.log.snapshot().revision)
        self.assertIn('13 cofres', self.editor.totals_var.get())

    def test_delete_cancel_preserves_file_and_confirmed_delete_keeps_other_ids(self):
        self.select_match(1)
        before = self.path.read_bytes()
        with patch('voice_report_view.messagebox.askyesno', return_value=False) as confirm:
            self.assertFalse(self.editor.delete_selected())
        self.assertIn('Partida 1', confirm.call_args.args[1])
        self.assertIn('7 cofres', confirm.call_args.args[1])
        self.assertIn(self.day_group, confirm.call_args.args[1])
        self.assertEqual(self.path.read_bytes(), before)
        with patch('voice_report_view.messagebox.askyesno', return_value=True):
            self.assertTrue(self.editor.delete_selected())
        self.assertEqual(self.editor.tree.get_children(), ('2',))
        self.assertEqual([entry.number for entry in self.log.snapshot().matches], [2])
        self.assertEqual(self.log.snapshot().last_match_number, 2)

    def test_conflict_refreshes_without_overwriting_external_save(self):
        self.select_match(1)
        self.log.save(4)
        before = self.path.read_bytes()
        with patch.object(self.editor, '_ask_edit', return_value=(99, self.day_group)):
            self.assertFalse(self.editor.edit_selected())
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.log.snapshot().matches[0].count, 7)
        self.assertEqual(len(self.editor.tree.get_children()), 3)
        self.assertIn('actualiz', self.editor.status.get().lower())

    def test_delete_conflict_during_confirmation_never_deletes_row(self):
        self.select_match(1)
        def save_then_confirm(*args, **kwargs):
            self.log.save(3)
            self.editor.refresh()
            return True
        with patch('voice_report_view.messagebox.askyesno', side_effect=save_then_confirm):
            self.assertFalse(self.editor.delete_selected())
        self.assertEqual([entry.number for entry in self.log.snapshot().matches], [1, 2, 3])
        self.assertEqual(len(self.editor.tree.get_children()), 3)

    def test_refresh_during_edit_does_not_replace_the_revision_seen_in_dialog(self):
        self.select_match(1)
        def save_refresh_and_edit(entry):
            self.log.save(3)
            self.editor.refresh()
            return 99, entry.group
        with patch.object(self.editor, '_ask_edit', side_effect=save_refresh_and_edit):
            self.assertFalse(self.editor.edit_selected())
        self.assertEqual([entry.count for entry in self.log.snapshot().matches], [7, 2, 3])
        self.assertEqual(len(self.editor.tree.get_children()), 3)

    def test_refresh_during_group_dialog_keeps_original_revision_for_create_and_rename(self):
        self.editor.select_group('Búsqueda 1')
        def save_refresh_and_name(*args):
            self.log.save(3)
            self.editor.refresh()
            return 'Nuevo nombre'
        with patch.object(self.editor, '_ask_group_name', side_effect=save_refresh_and_name):
            self.assertFalse(self.editor.rename_group())
            self.assertFalse(self.editor.create_group())
        snapshot = self.log.snapshot()
        self.assertNotIn('Nuevo nombre', snapshot.groups)
        self.assertIn('Búsqueda 1', snapshot.groups)
        self.assertEqual(len(snapshot.matches), 4)

    def test_create_rename_activate_and_return_to_day_group(self):
        with patch.object(self.editor, '_ask_group_name', return_value='Día 1'):
            self.assertTrue(self.editor.create_group())
        self.assertEqual(self.log.snapshot().active_group, 'Día 1')
        self.assertEqual(self.editor.selected_group, 'Día 1')
        self.assertEqual(self.editor.tree.get_children(), ())
        self.editor.select_group('Búsqueda 1')
        self.assertEqual(self.log.snapshot().active_group, 'Día 1')
        self.assertTrue(self.editor.use_selected_group())
        self.assertEqual(self.log.snapshot().active_group, 'Búsqueda 1')
        with patch.object(self.editor, '_ask_group_name', return_value='Búsqueda principal'):
            self.assertTrue(self.editor.rename_group())
        self.assertEqual(self.log.snapshot().active_group, 'Búsqueda principal')
        self.assertEqual(self.editor.selected_group, 'Búsqueda principal')
        self.assertEqual(self.log.snapshot().matches[1].group, 'Búsqueda principal')
        self.assertTrue(self.editor.use_day_group())
        self.assertEqual(self.log.snapshot().active_group, self.day_group)

    def test_all_is_only_a_filter_and_cannot_be_renamed_or_activated(self):
        before = self.path.read_bytes()
        self.editor.select_group(None)
        self.assertFalse(self.editor.rename_group())
        self.assertFalse(self.editor.use_selected_group())
        with patch('voice_report_view.filedialog.asksaveasfilename') as chooser:
            self.assertIsNone(self.editor.export_selected_group())
        chooser.assert_not_called()
        self.assertEqual(self.path.read_bytes(), before)

    def test_export_group_and_all_do_not_change_master_workbook(self):
        before = self.path.read_bytes()
        group_export = Path(self.directory.name) / 'group.xlsx'
        all_export = Path(self.directory.name) / 'all.xlsx'
        self.editor.select_group('Búsqueda 1')
        with patch('voice_report_view.filedialog.asksaveasfilename', return_value=str(group_export)):
            self.assertEqual(self.editor.export_selected_group(), group_export)
        entries, total = self.read_export(group_export)
        self.assertEqual(entries, [('Partida 2', 2)])
        self.assertEqual(total, ('TOTAL', 1, 2))
        with patch('voice_report_view.filedialog.asksaveasfilename', return_value=str(all_export)):
            self.assertEqual(self.editor.export_all(), all_export)
        entries, total = self.read_export(all_export)
        self.assertEqual(len(entries), 2)
        self.assertEqual(total, ('TOTAL', 2, 9))
        self.assertEqual(self.path.read_bytes(), before)

    def test_export_cancel_overwrite_and_master_path_protection(self):
        destination = Path(self.directory.name) / 'existing.xlsx'
        destination.write_bytes(b'old export')
        with patch('voice_report_view.filedialog.asksaveasfilename', return_value=str(destination)), \
                patch('voice_report_view.messagebox.askyesno', return_value=False):
            self.assertIsNone(self.editor.export_all())
        self.assertEqual(destination.read_bytes(), b'old export')
        with patch('voice_report_view.filedialog.asksaveasfilename', return_value=str(destination)), \
                patch('voice_report_view.messagebox.askyesno', return_value=True):
            self.assertEqual(self.editor.export_all(), destination)
        self.assertEqual(len(self.read_export(destination)[0]), 2)
        before = self.path.read_bytes()
        with patch('voice_report_view.filedialog.asksaveasfilename', return_value=str(self.path)):
            self.assertIsNone(self.editor.export_all())
        self.assertEqual(self.path.read_bytes(), before)
        with patch('voice_report_view.filedialog.asksaveasfilename', return_value=''):
            self.assertIsNone(self.editor.export_all())

    def test_refresh_notifies_and_errors_do_not_open_modal(self):
        self.log.save(5)
        self.editor._refresh_clicked()
        self.assertEqual(len(self.editor.tree.get_children()), 3)
        self.changed.assert_called_once()
        with patch.object(self.editor.log, 'snapshot', side_effect=PermissionError('Archivo bloqueado')), \
                patch('voice_report_view.messagebox.showerror') as dialog:
            self.assertFalse(self.editor._refresh_clicked())
        dialog.assert_not_called()
        self.assertIn('bloqueado', self.editor.status.get())

    def test_edit_dialog_validates_integer_and_preserves_readonly_identity(self):
        entry = self.log.snapshot().matches[0]
        form = _ReportDialog(self.editor.window, 'Editar partida', entry=entry, groups=self.log.snapshot().groups)
        form.count_var.set('-1')
        form.submit()
        self.assertIsNone(form.result)
        self.assertTrue(form.window.winfo_exists())
        form.count_var.set('3.5')
        form.submit()
        self.assertIsNone(form.result)
        form.count_var.set('0')
        form.group_var.set('Búsqueda 1')
        form.submit()
        self.assertEqual(form.result, (0, 'Búsqueda 1'))
        self.assertEqual(self.log.snapshot().matches[0].count, 7)

    def test_new_period_dialog_rejects_formula_length_and_control_characters(self):
        form = _ReportDialog(self.editor.window, 'Nuevo período')
        for invalid in ('', '=1+1', '+prueba', '-prueba', '@prueba', 'A' * 81, 'Día\x01'):
            form.name_var.set(invalid)
            form.submit()
            self.assertIsNone(form.result)
        form.name_var.set('Día 2 / Búsqueda A\\B')
        form.submit()
        self.assertEqual(form.result, 'Día 2 / Búsqueda A\\B')

    def test_callback_failure_does_not_undo_a_successful_edit(self):
        self.editor.on_changed = Mock(side_effect=RuntimeError('Temporary view issue'))
        self.select_match(1)
        with patch.object(self.editor, '_ask_edit', return_value=(9, self.day_group)):
            self.assertTrue(self.editor.edit_selected())
        self.assertEqual(self.log.snapshot().matches[0].count, 9)


class EmptyEditorTests(unittest.TestCase):
    def test_empty_editor_can_prepare_group_without_opening_real_workbook(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'new.xlsx'
            try:
                root = tk.Tk()
            except tk.TclError as exc:
                self.skipTest(str(exc))
            root.withdraw()
            original = tk.Toplevel
            def hidden(parent):
                window = original(parent)
                window.withdraw()
                return window
            editor = ReportOpener(root, path)
            try:
                with patch('voice_report_view.tk.Toplevel', side_effect=hidden):
                    editor.open()
                self.assertFalse(path.exists())
                self.assertEqual(editor.tree.get_children(), ())
                with patch.object(editor, '_ask_group_name', return_value='Búsqueda 1'):
                    self.assertTrue(editor.create_group())
                self.assertEqual(editor.snapshot.active_group, 'Búsqueda 1')
                self.assertEqual(editor.snapshot.matches, ())
            finally:
                editor.close()
                root.destroy()


if __name__ == '__main__':
    unittest.main()

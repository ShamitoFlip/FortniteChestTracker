"""Documentación local y ventana hija: libros, micrófono y atajos no se modifican."""
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import bundle_help
from voice_commands import VoiceCounter
from voice_overlay import VoiceOverlay


class DocumentationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        (self.root / 'GUIA_USO.md').write_text('Guía: cofre y bóveda.', encoding='utf-8')

    def tearDown(self):
        self.directory.cleanup()

    def test_source_accepts_license_documentation_fallback_without_writing_files(self):
        folder = self.root / 'docs'
        folder.mkdir()
        (folder / 'LICENCIAS.md').write_text('Avisos de componentes.', encoding='utf-8')
        before = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        with patch.object(sys, 'frozen', False, create=True):
            result = bundle_help.load_documentation(self.root)
        self.assertTrue(result.available)
        self.assertIn('bóveda', result.guide)
        self.assertEqual(result.licenses, 'Avisos de componentes.')
        self.assertEqual(before, {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()})

    def test_frozen_includes_summary_and_full_license_texts_with_relative_titles(self):
        (self.root / 'THIRD_PARTY_LICENSES.md').write_text('Resumen incluido.', encoding='utf-8')
        folder = self.root / 'LICENSES' / 'Componente'
        folder.mkdir(parents=True)
        (folder / 'COPYING').write_text('Licencia completa y copyright.', encoding='utf-8')
        with patch.object(sys, 'frozen', True, create=True):
            with patch('bundle_help.resource_root', return_value=self.root):
                result = bundle_help.load_documentation()
        self.assertTrue(result.available)
        self.assertIn('Resumen incluido.', result.licenses)
        self.assertIn('Componente/COPYING', result.licenses)
        self.assertIn('Licencia completa y copyright.', result.licenses)
        self.assertNotIn(str(self.root), result.licenses)

    def test_frozen_rejects_missing_full_license_texts(self):
        (self.root / 'THIRD_PARTY_LICENSES.md').write_text('Resumen.', encoding='utf-8')
        with patch.object(sys, 'frozen', True, create=True):
            self.assertFalse(bundle_help.load_documentation(self.root).available)

    def test_frozen_does_not_accept_source_license_fallback(self):
        folder = self.root / 'docs'
        folder.mkdir()
        (folder / 'LICENCIAS.md').write_text('Sólo fuente.', encoding='utf-8')
        with patch.object(sys, 'frozen', True, create=True):
            result = bundle_help.load_documentation(self.root)
        self.assertFalse(result.available)
        self.assertEqual(result.licenses, '')

    def test_missing_documents_return_empty_text_without_personal_paths(self):
        with patch.object(sys, 'frozen', False, create=True):
            result = bundle_help.load_documentation(self.root / 'ausente')
        self.assertFalse(result.available)
        self.assertEqual((result.guide, result.licenses), ('', ''))


class HelpWindowTests(unittest.TestCase):
    def setUp(self):
        try:
            self.window = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.window.withdraw()
        self.documentation = bundle_help.Documentation('Ayuda local.', 'Licencia completa.', True)
        self.loader = patch('bundle_help.load_documentation', return_value=self.documentation)
        self.loader.start()

    def tearDown(self):
        if hasattr(self, 'loader'):
            self.loader.stop()
        if hasattr(self, 'overlay'):
            self.overlay.close()
        elif hasattr(self, 'window'):
            self.window.destroy()

    def test_tabs_are_read_only_dark_and_close_keeps_parent_alive(self):
        viewer = bundle_help.BundleHelpWindow(self.window, visible=False)
        self.assertEqual(set(viewer.texts), {'Ayuda', 'Licencias'})
        self.assertEqual(viewer.texts['Ayuda'].get('1.0', 'end-1c'), 'Ayuda local.')
        self.assertEqual(viewer.texts['Licencias'].get('1.0', 'end-1c'), 'Licencia completa.')
        for text in viewer.texts.values():
            self.assertEqual(str(text.cget('state')), 'disabled')
            self.assertEqual(str(text.cget('background')), '#101923')
        viewer.select('Licencias')
        self.assertEqual(viewer.pages['Ayuda'].winfo_manager(), '')
        self.assertEqual(viewer.pages['Licencias'].winfo_manager(), 'pack')
        self.assertIsNone(self.window.grab_current())
        viewer.close()
        self.assertEqual(self.window.winfo_exists(), 1)

    def test_opening_again_reuses_window_and_closed_window_can_be_reopened(self):
        constructor = bundle_help.BundleHelpWindow
        with patch('bundle_help.BundleHelpWindow', side_effect=lambda parent: constructor(parent, visible=False)):
            first = bundle_help.show_bundle_help(self.window)
            with patch.object(first.window, 'deiconify'), patch.object(first.window, 'lift'):
                self.assertIs(bundle_help.show_bundle_help(self.window), first)
            first.close()
            second = bundle_help.show_bundle_help(self.window)
            self.assertIsNot(second, first)
            second.close()
        self.assertEqual(self.window.winfo_exists(), 1)

    def test_overlay_help_preserves_count_listening_hotkeys_and_window_size(self):
        counter = VoiceCounter(mode='consecutive')
        counter.process('bóveda')
        listener = SimpleNamespace(start=Mock(return_value=True), stop=Mock(), close=Mock(),
                                   poll=Mock(return_value=[]), generation=1)
        shortcuts = Mock()
        with patch('voice_overlay.load_chest_frames', return_value=()):
            self.overlay = VoiceOverlay(self.window, counter, listener=listener,
                                        compact=False, shortcut_controller=shortcuts)
        self.overlay.toggle_listening()
        self.window.update_idletasks()
        before = (self.overlay.count_var.get(), self.overlay.listening_requested,
                  self.overlay.requested_generation, self.overlay.mode_var.get(),
                  self.overlay._after_id, self.overlay._shortcut_after, self.window.geometry())
        constructor = bundle_help.BundleHelpWindow
        with patch('bundle_help.BundleHelpWindow', side_effect=lambda parent: constructor(parent, visible=False)):
            self.overlay.help_button.invoke()
        viewer = self.window._bundle_help
        self.assertEqual(self.overlay.help_button.cget('text'), 'Ayuda y licencias')
        self.assertEqual(counter.value, 5)
        self.assertEqual(before, (self.overlay.count_var.get(), self.overlay.listening_requested,
                         self.overlay.requested_generation, self.overlay.mode_var.get(),
                         self.overlay._after_id, self.overlay._shortcut_after, self.window.geometry()))
        listener.start.assert_called_once()
        listener.stop.assert_not_called()
        listener.close.assert_not_called()
        shortcuts.suspend.assert_not_called()
        shortcuts.configure.assert_not_called()
        shortcuts.poll.assert_not_called()
        viewer.close()
        self.assertFalse(self.overlay.closed)
        self.overlay.undo()
        self.assertEqual(counter.value, 0)


if __name__ == '__main__':
    unittest.main()

"""Rutas de fuente y ejecutable con entorno simulado; no abre ventanas ni audio."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import app_paths


class _ParsingComplete(Exception):
    pass


class AppPathsTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.bundle = self.root / 'programa' / '_internal'
        self.local = self.root / 'usuario' / 'Local'
        self.source = Path(app_paths.__file__).resolve().parent

    def tearDown(self):
        self.directory.cleanup()

    def module(self, name):
        # Un alias evita recargar y alterar los módulos usados por otras pruebas.
        alias = '_paths_test_' + name
        spec = importlib.util.spec_from_file_location(alias, self.source / (name + '.py'))
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {alias: module}):
            spec.loader.exec_module(module)
        return module

    def consumers(self):
        return {name: self.module(name) for name in
                ('voice_setup', 'overlay_art', 'voice_shortcuts', 'voice_excel')}

    def assert_defaults(self, modules, resources, data):
        self.assertEqual(modules['voice_setup'].ROOT, resources)
        self.assertEqual(modules['voice_setup'].DEFAULT_MODEL,
                         resources / 'voice_models' / 'vosk-model-small-es-0.42')
        self.assertEqual(modules['overlay_art'].DEFAULT_CHEST_ASSET,
                         resources / 'assets' / 'voice_chest.png')
        self.assertEqual(modules['voice_shortcuts'].DEFAULT_SETTINGS_PATH,
                         data / 'voice_shortcuts.json')
        self.assertEqual(modules['voice_excel'].DEFAULT_EXCEL_PATH,
                         data / 'reportes' / 'cofres_por_partida.xlsx')

    def test_source_roots_preserve_project_directory(self):
        with patch.object(sys, 'frozen', False, create=True):
            with patch.object(sys, '_MEIPASS', str(self.bundle), create=True):
                with patch.dict(os.environ, {'LOCALAPPDATA': str(self.local)}):
                    self.assertEqual(app_paths.resource_root(), self.source)
                    self.assertEqual(app_paths.user_data_root(), self.source)
        self.assertFalse(self.bundle.exists())
        self.assertFalse(self.local.exists())

    def test_frozen_roots_separate_bundled_resources_from_user_data(self):
        with patch.object(sys, 'frozen', True, create=True):
            with patch.object(sys, '_MEIPASS', str(self.bundle), create=True):
                with patch.dict(os.environ, {'LOCALAPPDATA': str(self.local)}):
                    self.assertEqual(app_paths.resource_root(), self.bundle)
                    self.assertEqual(app_paths.user_data_root(), self.local / 'FortniteChestTracker')
        self.assertFalse(self.bundle.exists())
        self.assertFalse(self.local.exists())

    def test_frozen_user_data_falls_back_to_local_app_data_under_home(self):
        environment = {key: value for key, value in os.environ.items()
                       if key.casefold() != 'localappdata'}
        home = self.root / 'perfil'
        with patch.object(sys, 'frozen', True, create=True):
            with patch.dict(os.environ, environment, clear=True):
                with patch.object(Path, 'home', return_value=home):
                    self.assertEqual(app_paths.user_data_root(),
                                     home / 'AppData' / 'Local' / 'FortniteChestTracker')
        self.assertFalse(home.exists())

    def test_frozen_resource_fallback_uses_executable_directory(self):
        with patch.object(sys, 'frozen', True, create=True):
            with patch.object(sys, 'executable', str(self.root / 'programa' / 'contador.exe')):
                with patch.dict(sys.__dict__, sys.__dict__.copy()):
                    sys.__dict__.pop('_MEIPASS', None)
                    self.assertEqual(app_paths.resource_root(), self.root / 'programa')

    def test_source_defaults_keep_all_existing_relative_locations(self):
        with patch.object(sys, 'frozen', False, create=True):
            modules = self.consumers()
            self.assert_defaults(modules, self.source, self.source)
        self.assertFalse(self.local.exists())

    def test_frozen_defaults_use_bundle_for_assets_and_local_app_data_for_writes(self):
        with patch.object(sys, 'frozen', True, create=True):
            with patch.object(sys, '_MEIPASS', str(self.bundle), create=True):
                with patch.dict(os.environ, {'LOCALAPPDATA': str(self.local)}):
                    modules = self.consumers()
                    self.assert_defaults(modules, self.bundle, self.local / 'FortniteChestTracker')
        self.assertFalse(self.bundle.exists())
        self.assertFalse(self.local.exists())

    def test_cli_uses_shared_defaults_in_source_and_frozen_modes(self):
        for frozen in (False, True):
            with self.subTest(frozen=frozen):
                with patch.object(sys, 'frozen', frozen, create=True):
                    with patch.object(sys, '_MEIPASS', str(self.bundle), create=True):
                        with patch.dict(os.environ, {'LOCALAPPDATA': str(self.local)}):
                            modules = self.consumers()
                            with patch.dict(sys.modules, modules):
                                counter = self.module('voice_counter')
                            with patch.object(counter.argparse, 'ArgumentParser') as factory:
                                parser = factory.return_value
                                parser.parse_args.side_effect = _ParsingComplete
                                with self.assertRaises(_ParsingComplete):
                                    counter.main()
                            options = {args[0]: kwargs for args, kwargs in parser.add_argument.call_args_list}
                            self.assertEqual(options['--excel-file']['default'],
                                             modules['voice_excel'].DEFAULT_EXCEL_PATH)
                            self.assertEqual(options['--model']['default'],
                                             modules['voice_setup'].DEFAULT_MODEL)
                            self.assertEqual(options['--shortcut-settings']['default'],
                                             modules['voice_shortcuts'].DEFAULT_SETTINGS_PATH)
        self.assertFalse(self.local.exists())


if __name__ == '__main__':
    unittest.main()

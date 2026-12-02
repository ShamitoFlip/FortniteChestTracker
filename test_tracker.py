"""Pruebas de cierre, errores, persistencia y confirmación temporal."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import cv2
import numpy as np

import main
from detector import ChestEvent, TemporalDetector
from storage import Statistics


class LifecycleTests(unittest.TestCase):
    def run_capture(self, keys=None, visible=None, error=None):
        with tempfile.TemporaryDirectory() as directory:
            args = argparse.Namespace(no_preview=False, list_monitors=False, monitor=1,
                database=Path(directory) / 'stats.db', dataset=Path(directory) / 'dataset',
                allow_preview_capture=False, fps=30, duration=0)
            capture = MagicMock()
            capture.read.side_effect = error
            with patch('main.ScreenCapture') as factory, patch('main.preview.create', return_value=True), \
                 patch('main.preview.is_open', side_effect=visible or [True] * 10), \
                 patch('main.cv2.resize', return_value=MagicMock()), \
                 patch('main.cv2.putText'), patch('main.cv2.imshow'), \
                 patch('main.cv2.waitKey', side_effect=keys or [-1]), \
                 patch('main.cv2.destroyAllWindows') as destroy:
                factory.return_value.__enter__.return_value = capture
                result = main.run(args)
                factory.return_value.__exit__.assert_called_once()
                destroy.assert_called_once()
            with closing(sqlite3.connect(args.database)) as db:
                self.assertIsNotNone(db.execute('SELECT ended_at FROM sessions').fetchone()[0])
                csv_path = Path(db.execute('SELECT csv_path FROM tracker_runs').fetchone()[0])
                self.assertTrue(csv_path.is_file())
                self.assertIn('TOTAL;;;;0;0;0',csv_path.read_text(encoding='utf-8-sig'))
            return result

    def test_quit_keys(self):
        for key in [ord('q'), ord('Q'), 27]:
            with self.subTest(key=key):
                self.assertEqual(self.run_capture(keys=[key]), 0)

    def test_close_x_before_render(self):
        self.assertEqual(self.run_capture(visible=[False]), 0)

    def test_close_x_after_render(self):
        self.assertEqual(self.run_capture(visible=[True, False]), 0)

    def test_ctrl_c(self):
        self.assertEqual(self.run_capture(error=KeyboardInterrupt()), 0)

    def test_capture_exception(self):
        self.assertEqual(self.run_capture(error=RuntimeError('fallo simulado')), 1)


class DetectorTests(unittest.TestCase):
    def test_no_model_never_counts(self):
        detector = TemporalDetector()
        for index in range(20):
            self.assertEqual(detector.update(None, index), [])

    def test_confirmation_and_deduplication(self):
        event = ChestEvent('cofre-1', 'abierto', .95, 'apertura visible')
        model = MagicMock()
        model.detect.return_value = [event, event]
        detector = TemporalDetector(model)
        self.assertEqual(detector.update(None, 1), [])
        self.assertEqual(detector.update(None, 2), [])
        self.assertEqual(detector.update(None, 3), [event])
        model.detect.return_value = [ChestEvent('cofre-1', 'destruido', .95, 'rotura visible')]
        for index in range(4, 20):
            self.assertEqual(detector.update(None, index), [])

    def test_missing_evidence_low_confidence_and_disappearance(self):
        model = MagicMock()
        detector = TemporalDetector(model)
        for events in [[], [ChestEvent('a', 'abierto', .99, '')],
                       [ChestEvent('b', 'destruido', .2, 'rotura')]]:
            model.detect.return_value = events
            for index in range(15):
                self.assertEqual(detector.update(None, index), [])

    def test_votes_expire(self):
        model = MagicMock()
        event = ChestEvent('a', 'abierto', .99, 'apertura')
        detector = TemporalDetector(model, window=3)
        for index, events in enumerate([[event], [], [], [], [event], [event]]):
            model.detect.return_value = events
            self.assertEqual(detector.update(None, index), [])


class StorageTests(unittest.TestCase):
    def test_sessions_totals_and_persistence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'stats.db'
            opened = ChestEvent('a', 'abierto', .99, 'apertura')
            with Statistics(path) as stats:
                stats.record(opened)
                stats.record(opened)
                stats.record(ChestEvent('b', 'destruido', .99, 'rotura'))
                self.assertEqual(stats.totals(True), {'abiertos': 1, 'destruidos': 1, 'total': 2})
            with Statistics(path) as stats:
                self.assertEqual(stats.totals(True)['total'], 0)
                self.assertEqual(stats.totals()['total'], 2)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM sessions WHERE ended_at IS NOT NULL').fetchone()[0], 2)


class ManualLabelTests(unittest.TestCase):
    def test_original_frame_is_saved_for_all_labels(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for key, label in [('a', 'abiertos'), ('D', 'destruidos'), ('n', 'normales')]:
                (root / label).mkdir()
                self.assertTrue(main.handle_key(ord(key), np.zeros((80, 120, 3), dtype=np.uint8), root))
                files = list((root / label).glob('*.jpg'))
                self.assertEqual(len(files), 1)
                self.assertEqual(cv2.imread(str(files[0])).shape, (80, 120, 3))


if __name__ == '__main__':
    unittest.main()


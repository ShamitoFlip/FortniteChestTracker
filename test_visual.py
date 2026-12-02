"""Escenarios sintéticos deterministas: NO miden precisión sobre Fortnite."""
from contextlib import closing
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import patch, MagicMock

import cv2
import numpy as np

from evaluate import event_metrics, evaluate_video
from storage import Statistics
from train import audit, train
from visual_detector import HUDRules, VisualDetector, AsyncInference, Prediction


class RuleTests(unittest.TestCase):
    def prompt(self, rules, base=0):
        rules.update_text(['E SEARCH'], base)
        rules.update_text(['E SEARCH'], base + .4)

    def test_temporal_opening_once_and_sqlite(self):
        rules = HUDRules()
        self.prompt(rules)
        self.assertEqual(rules.update_text(['CHEST +100 XP'], .8), [])
        events = rules.update_text(['CHEST +100 XP'], 1.2)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].kind, 'abierto')
        self.assertEqual(rules.last_prediction.confidence_type, 'fraccion_de_reglas_no_probabilidad')
        for index in range(4, 12):
            self.assertEqual(rules.update_text(['CHEST +100 XP'], index * .4), [])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'stats.db'
            with Statistics(path) as stats:
                self.assertTrue(stats.record(events[0]))
                self.assertFalse(stats.record(events[0]))
                stats.record_prediction(rules.last_prediction, 'hud')
                self.assertEqual(stats.totals(True)['abiertos'], 1)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM predictions').fetchone()[0], 1)

    def test_disappearance_generic_xp_quest_and_missing_prompt_rejected(self):
        for text in [[], ['+100 XP'], ['CHEST'], ['QUEST CHEST +100 XP'], ['SEARCH CHEST']]:
            rules = HUDRules()
            self.prompt(rules)
            for timestamp in [.8, 1.2, 1.6]:
                self.assertEqual(rules.update_text(text, timestamp), [])
        rules = HUDRules()
        for index in range(8):
            self.assertEqual(rules.update_text(['COFRE +100 PE'], index * .4), [])
        self.assertIn('interacción previa', rules.last_prediction.reason)

    def test_single_frame_and_long_gap_never_confirm(self):
        rules = HUDRules()
        self.prompt(rules)
        self.assertEqual(rules.update_text(['CHEST +100 XP'], .8), [])
        self.assertEqual(rules.update_text(['CHEST +100 XP'], 5), [])

    def test_new_interaction_after_clear_can_count(self):
        rules = HUDRules()
        self.prompt(rules)
        rules.update_text(['COFRE +100 PE'], .8)
        first = rules.update_text(['COFRE +100 PE'], 1.2)
        rules.update_text([], 2)
        rules.update_text([], 3.3)
        self.prompt(rules, 3.7)
        rules.update_text(['COFRE +100 PE'], 4.5)
        second = rules.update_text(['COFRE +100 PE'], 4.9)
        self.assertEqual(len(second), 1)
        self.assertNotEqual(first[0].chest_id, second[0].chest_id)


class MetricTests(unittest.TestCase):
    def test_duplicates_wrong_class_and_missing_events(self):
        report = event_metrics([{'time': 2, 'kind': 'abierto'}, {'time': 2.1, 'kind': 'abierto'},
                                {'time': 7, 'kind': 'abierto'}],
                               [{'time': 2, 'kind': 'abierto'}, {'time': 7, 'kind': 'destruido'}], .5)
        self.assertEqual((report['abierto']['tp'], report['abierto']['fp'], report['abierto']['fn']), (1, 2, 0))
        self.assertEqual(report['destruido']['fn'], 1)

    def test_matching_is_one_to_one_maximum(self):
        report = event_metrics([{'time': 1, 'kind': 'abierto'}, {'time': 0, 'kind': 'abierto'}],
                               [{'time': 0, 'kind': 'abierto'}, {'time': 2, 'kind': 'abierto'}], 1)
        self.assertEqual(report['abierto']['tp'], 2)

    def test_empty_denominators_and_invalid_times(self):
        self.assertIsNone(event_metrics([], [])['abierto']['precision'])
        with self.assertRaises(ValueError):
            event_metrics([{'kind': 'abierto', 'time': float('nan')}], [])


class PipelineTests(unittest.TestCase):
    def test_real_video_decode_and_ocr_adapter_contract(self):
        class ImageOCR:
            # Doble de prueba determinista: solo prueba el transporte de imágenes.
            def recognize(self, image):
                value = float(image.mean())
                return ['E SEARCH'] if value < 50 else ['CHEST +100 XP']
            def close(self):
                pass
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'synthetic.avi'
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'MJPG'), 10, (96, 64))
            self.assertTrue(writer.isOpened())
            for index in range(30):
                writer.write(np.full((64, 96, 3), 0 if index < 10 else 200, np.uint8))
            writer.release()
            detector = VisualDetector(ocr=ImageOCR())
            try:
                report = evaluate_video(path, detector, infer_fps=3)
            finally:
                detector.close()
            self.assertEqual(len(report['events']), 1)
            self.assertGreater(len(report['predictions']), 3)

    def test_training_refuses_missing_data_before_importing_torch(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(audit(directory), ([], []))
            with self.assertRaisesRegex(ValueError, 'Entrenamiento rechazado'):
                train(directory, Path(directory) / 'weights.pt')

    def test_async_has_no_backlog_and_drains_on_close(self):
        release = Event()
        detector = MagicMock()
        detector.last_prediction = Prediction(1)
        calls = []
        def infer(frame, timestamp):
            calls.append(timestamp)
            release.wait(timeout=2)
            return []
        detector.update.side_effect = infer
        inference = AsyncInference(detector)
        try:
            frame = np.zeros((32, 32, 3), np.uint8)
            inference.update(frame, 1)
            inference.update(frame, 2)
            release.set()
        finally:
            inference.close()
        self.assertEqual(calls, [1])
        detector.close.assert_called_once()

    def test_live_automatic_path_records_without_keys(self):
        # Doble de inferencia para comprobar únicamente la conexión main/SQLite.
        from detector import ChestEvent
        import main
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = argparse.Namespace(no_preview=True, list_monitors=False, monitor=1,
                database=root / 'stats.db', dataset=root / 'dataset', allow_preview_capture=False,
                fps=30, duration=.15, detector='hud', model=None, device='auto',
                ocr_roi=(.25,.2,.85,.85), infer_fps=20, allow_desktop_inference=True)
            backend = MagicMock()
            def infer(frame, timestamp):
                backend.last_prediction = Prediction(timestamp, 'abierto', 1, 'Solo prueba de integración', accepted=True)
                return [ChestEvent('test-fixed-id', 'abierto', 1, 'Solo prueba de integración')]
            backend.update.side_effect = infer
            with patch('main.ScreenCapture') as screen, patch('main.build_detector', return_value=backend):
                screen.return_value.__enter__.return_value.read.return_value = np.zeros((32, 32, 3), np.uint8)
                self.assertEqual(main.run(args), 0)
            backend.close.assert_called_once()
            with closing(sqlite3.connect(args.database)) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM events').fetchone()[0], 1)
                self.assertIsNotNone(db.execute('SELECT ended_at FROM sessions').fetchone()[0])


@unittest.skipUnless(sys.platform == 'win32', 'El OCR integrado requiere Windows')
class RealOCRSmokeTests(unittest.TestCase):
    def test_synthetic_video_real_ocr_and_sqlite_not_fortnite_accuracy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / 'synthetic.avi'
            writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*'MJPG'), 10, (960, 540))
            self.assertTrue(writer.isOpened())
            try:
                for index in range(60):
                    image = np.zeros((540, 960, 3), np.uint8)
                    text = 'E SEARCH' if index < 15 else 'CHEST +100 XP' if 20 <= index < 40 else ''
                    cv2.putText(image, text, (300, 250), cv2.FONT_HERSHEY_SIMPLEX, 1.25, (255, 255, 255), 2)
                    writer.write(image)
            finally:
                writer.release()
            detector = VisualDetector()
            process = detector.ocr.process
            try:
                report = evaluate_video(video, detector)
            finally:
                detector.close()
            self.assertIsNotNone(process.poll())
            self.assertEqual(len(report['events']), 1, report['predictions'])
            self.assertEqual(event_metrics(report['events'], [{'kind': 'abierto', 'time': 2}])['abierto']['tp'], 1)
            from detector import ChestEvent
            with Statistics(root / 'stats.db') as stats:
                for event in report['events']:
                    stats.record(ChestEvent(event['chest_id'], event['kind'], event['confidence'], event['evidence']))
                self.assertEqual(stats.totals(True)['total'], 1)


if __name__ == '__main__':
    unittest.main()

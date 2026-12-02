"""Regresiones sintéticas de intermitencia, asociación HUD y captura desacoplada."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
from threading import Event, get_ident, enumerate as threads
import time
import unittest
from unittest.mock import patch, MagicMock

import numpy as np

from capture import LatestCapture
from detector import ChestEvent
from hud_rules import HUDRules, Prediction, reward_signal
from storage import Statistics
from visual_detector import AsyncInference, VisualDetector
import main
import preview


def prepared(**options):
    rules = HUDRules(**options)
    rules.update_text([], 0, ['E REGISTRAR'])
    rules.update_text([], .3, ['E REGISTRAR'])
    return rules


class IntermittentHUDTests(unittest.TestCase):
    def test_empty_frames_keep_candidate_and_frozen_interaction(self):
        rules = prepared(prompt_seconds=.5, confirm_window=3)
        self.assertEqual(rules.update_text(['+ 600 PE', 'COFRE'], .6, []), [])
        identifier = rules.last_prediction.candidate_id
        for timestamp in (.9, 1.3, 2.1):
            self.assertEqual(rules.update_text([], timestamp, []), [])
            self.assertEqual(rules.last_prediction.state, 'pendiente')
            self.assertEqual(rules.last_prediction.candidate_id, identifier)
            self.assertEqual(rules.last_prediction.confidence, .75)
        events = rules.update_text(['+600 PE', 'COFRÉ'], 2.8, [])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].chest_id, identifier)

    def test_configurable_window_and_expiration_log(self):
        for window, expected in ((2, 0), (4, 1)):
            with self.subTest(window=window):
                rules = prepared(confirm_window=window)
                rules.update_text(['COFRE +600 PE'], .6, [])
                rules.update_text([], 2, [])
                events = rules.update_text(['COFRE +600 PE'], 4.1, [])
                self.assertEqual(len(events), expected)
                if not expected:
                    self.assertTrue(any(t['state'] == 'expirado' for t in rules.last_prediction.transitions))

    def test_single_positive_and_duplicate_timestamp_never_count(self):
        rules = prepared(confirm_window=1)
        rules.update_text(['COFRE +600 PE'], .6, [])
        self.assertEqual(rules.update_text([], 1.7, []), [])
        self.assertEqual(rules.last_prediction.state, 'expirado')
        with self.assertRaises(ValueError):
            rules.update_text(['COFRE +600 PE'], 1.7, [])

    def test_persistent_notice_and_missing_ocr_do_not_duplicate(self):
        rules = prepared()
        rules.update_text(['COFRE +600 PE'], .6, [])
        self.assertEqual(len(rules.update_text(['COFRE +600 PE'], 1, [])), 1)
        for timestamp, text in [(1.4, []), (2.3, []), (2.8, ['COFRE +600 PE']),
                                (3.2, ['COFRE +600 PE']), (4, ['COFRE +1200 PE'])]:
            self.assertEqual(rules.update_text(text, timestamp, []), [])

    def test_consecutive_openings_need_fresh_interaction_and_notice(self):
        rules = prepared()
        rules.update_text(['COFRE +600 PE'], .6, [])
        first = rules.update_text(['COFRE +600 PE'], 1, [])
        rules.update_text([], 1.3, [])
        rules.update_text([], 2.1, ['E REGISTRAR'])
        rules.update_text([], 2.4, ['E REGISTRAR'])
        rules.update_text(['COFRE +600 PE'], 2.8, [])
        second = rules.update_text(['COFRE +600 PE'], 3.2, [])
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertNotEqual(first[0].chest_id, second[0].chest_id)

    def test_new_prompt_does_not_reuse_old_persistent_reward(self):
        rules = prepared()
        rules.update_text(['COFRE +600 PE'], .6, [])
        rules.update_text(['COFRE +600 PE'], 1, [])
        for timestamp in (1.4, 1.8, 2.2):
            self.assertEqual(rules.update_text(['COFRE +600 PE'], timestamp, ['E REGISTRAR']), [])
            self.assertEqual(rules.last_prediction.state, 'duplicado')

    def test_extra_confirmations_are_not_lower_threshold(self):
        rules = prepared(confirmations=3)
        self.assertEqual(rules.update_text(['COFRE +600 PE'], .6, []), [])
        self.assertEqual(rules.update_text(['COFRE +600 PE'], 1, []), [])
        self.assertEqual(len(rules.update_text(['COFRE +600 PE'], 1.4, [])), 1)
        with self.assertRaises(ValueError):
            HUDRules(confirmations=1)

    def test_allowed_ocr_variants_and_material_copper(self):
        for label in ('COFRE', 'COFRÉ', 'C0FRE', 'COFR3', 'CHE5T'):
            self.assertEqual(reward_signal([f'{label} +600 PE'])[0], 600)
        for label in ('COBRE', 'RIFLE COFRE', 'COFRES 1 DE 5', 'OBJETO COFRE'):
            self.assertIsNone(reward_signal([f'{label} +600 PE'])[0])

    def test_unrelated_xp_and_spatially_distant_text_rejected(self):
        for lines in [['+600 PE', 'ESCUDO ROTO'], ['COFRE', '+600 PE', 'ESCUDO ROTO'],
                      ['+600 PE', 'RIFLE', 'COFRE'], ['MISION COFRE +600 PE'],
                      [{'text': '+600 PE', 'box': [.05,.1,.2,.05]},
                       {'text': 'COFRE', 'box': [.75,.7,.2,.05]}]]:
            self.assertIsNone(reward_signal(lines)[0], lines)
        self.assertEqual(reward_signal([{'text': '+600 PE', 'box': [.3,.2,.2,.05]},
                                      {'text': 'COFRE', 'box': [.31,.28,.2,.05]}])[0], 600)

    def test_lifecycle_persisted_without_changing_historical_events(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'test.db'
            with Statistics(path) as old:
                old.record(ChestEvent('history', 'destruido', .9, 'Evento histórico de prueba'))
            with Statistics(path) as stats:
                rules = prepared(confirm_window=1)
                rules.update_text(['COFRE +600 PE'], .6, [])
                stats.record_prediction(rules.last_prediction, 'hud')
                rules.update_text([], 2, [])
                stats.record_prediction(rules.last_prediction, 'hud')
                self.assertEqual(stats.totals()['destruidos'], 1)
                self.assertEqual(stats.totals(True)['total'], 0)
            with closing(sqlite3.connect(path)) as db:
                states = [r[0] for r in db.execute('SELECT state FROM candidate_transitions ORDER BY id')]
                self.assertEqual(states, ['creado', 'expirado'])

    def test_finish_audits_pending_candidate(self):
        rules = prepared()
        rules.update_text(['COFRE +600 PE'], .6, [])
        rules.finish()
        self.assertEqual(rules.last_prediction.state, 'descartado')
        self.assertIn('finalizada', rules.last_prediction.reason)


class FastSource:
    def __init__(self):
        self.owner = None
        self.count = 0
        self.advanced = Event()
        self.closed = False

    def __enter__(self):
        self.owner = get_ident()
        return self

    def read(self):
        if get_ident() != self.owner:
            raise RuntimeError('La captura se está usando desde otro hilo')
        self.count += 1
        if self.count >= 5:
            self.advanced.set()
        return np.full((16, 16, 3), self.count % 255, np.uint8)

    def __exit__(self, *args):
        self.closed = True


class PerformanceAndWindowTests(unittest.TestCase):
    def test_ocr_receives_only_the_two_hud_regions(self):
        class RegionsOCR:
            def recognize_regions(self, images):
                self.sizes = {name: image.shape for name, image in images.items()}
                return {'reward': [], 'interaction': []}
            def close(self):
                pass
        ocr = RegionsOCR()
        detector = VisualDetector(ocr=ocr)
        try:
            detector.update(np.zeros((1000,1000,3), np.uint8), 1)
            self.assertEqual(ocr.sizes, {'reward': (400,520,3), 'interaction': (450,550,3)})
        finally:
            detector.close()

    def test_slow_consumer_gets_latest_frame_and_capture_thread_closes(self):
        source = FastSource()
        with LatestCapture(fps=60, factory=lambda monitor: source) as capture:
            capture.read()
            self.assertTrue(source.advanced.wait(timeout=2))
            # La fuente avisa antes de publicar el frame: sincronizar con la cola real.
            with capture.condition:
                self.assertTrue(capture.condition.wait_for(lambda: capture.sequence >= 5, timeout=2))
            image = capture.read()
            self.assertGreaterEqual(int(image[0,0,0]), 5)
            self.assertGreaterEqual(capture.dropped, 3)
            self.assertEqual(capture.latest.shape, (16,16,3))
        self.assertTrue(source.closed)
        self.assertFalse(capture.thread.is_alive())

    def test_blocked_ocr_does_not_stop_capture_and_no_inference_backlog(self):
        source, release, entered = FastSource(), Event(), Event()
        backend = MagicMock()
        backend.last_prediction = Prediction(1)
        def slow(frame, timestamp):
            entered.set()
            release.wait(timeout=2)
            return []
        backend.update.side_effect = slow
        inference = AsyncInference(backend)
        try:
            with LatestCapture(fps=60, factory=lambda monitor: source) as capture:
                inference.update(capture.read(), 1)
                self.assertTrue(entered.wait(timeout=1))
                self.assertTrue(source.advanced.wait(timeout=1))
                inference.update(capture.read(), 2)
                self.assertEqual(backend.update.call_count, 1)
                release.set()
        finally:
            release.set()
            inference.close()

    def test_capture_fps_is_limited(self):
        source = FastSource()
        with LatestCapture(fps=30, factory=lambda monitor: source) as capture:
            started = time.perf_counter()
            time.sleep(.15)
            elapsed = time.perf_counter() - started
            self.assertLessEqual(capture.sequence, 30 * elapsed + 2)

    def test_x_closes_threaded_capture_and_session(self):
        source = FastSource()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = argparse.Namespace(no_preview=False, list_monitors=False, monitor=1,
                database=root/'test.db', dataset=root/'dataset', allow_preview_capture=False,
                fps=30, duration=0, sync_capture=False)
            with patch('capture.ScreenCapture', return_value=source), patch('main.preview.create', return_value=True), \
                 patch('main.preview.is_open', side_effect=[True,False]), \
                 patch('main.cv2.imshow'), patch('main.cv2.waitKey', return_value=-1), \
                 patch('main.cv2.destroyAllWindows') as destroy:
                self.assertEqual(main.run(args), 0)
                destroy.assert_called_once()
            self.assertTrue(source.closed)
            self.assertFalse(any(t.name == 'captura-mss' for t in threads()))
            with closing(sqlite3.connect(args.database)) as db:
                self.assertIsNotNone(db.execute('SELECT ended_at FROM sessions').fetchone()[0])

    def test_no_exclusion_and_no_safe_monitor_disables_preview(self):
        source = FastSource()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = argparse.Namespace(no_preview=False, list_monitors=False, monitor=1,
                database=root/'test.db', dataset=root/'dataset', allow_preview_capture=True,
                fps=30, duration=.05)
            with patch('main.ScreenCapture', return_value=source), patch('main.preview.create', return_value=False), \
                 patch('main.preview.safe_alternative', return_value=None), \
                 patch('main.cv2.imshow') as show, patch('main.cv2.destroyAllWindows'):
                self.assertEqual(main.run(args), 0)
                show.assert_not_called()

    def test_preview_contains_regions_metrics_and_preserves_source(self):
        image = np.zeros((540,960,3), np.uint8)
        original = image.copy()
        rendered = image.copy()
        canvas = preview.draw_status(rendered, Prediction(1, reason='Prueba'),
                            ((.3,.25,.82,.65),(.25,.35,.8,.8)),
                            {'abiertos':2,'destruidos':0}, {'abiertos':5,'destruidos':1}, 30, 5, 15)
        self.assertTrue(np.array_equal(image, original))
        self.assertGreater(np.count_nonzero(rendered), 100)
        self.assertEqual(canvas.shape, (730,960,3))


if __name__ == '__main__':
    unittest.main()

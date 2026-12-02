"""Pruebas de búfer, vídeo real, metadatos, controles y revisión del dataset."""
from contextlib import closing
import argparse
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from hotkeys import BackgroundKeys, local_label
from recorder import EventRecorder, FrameBuffer, Sample
from review import list_examples, load_example, revise_example
import main
from unittest.mock import MagicMock


class BufferTests(unittest.TestCase):
    def test_last_five_seconds_and_boundary(self):
        buffer = FrameBuffer()
        for index in range(101):
            buffer.append(Sample(index / 10, b'image'))
        samples = buffer.snapshot(10)
        self.assertAlmostEqual(samples[0].timestamp, 5)
        self.assertAlmostEqual(samples[-1].timestamp, 10)
        self.assertEqual(len(samples), 51)
        buffer.append(Sample(10.13, b'image'))
        self.assertLessEqual(buffer.samples[0].timestamp, 5.13)
        self.assertGreater(buffer.samples[1].timestamp, 5.13)

    def test_byte_limit_and_oversized_frame(self):
        buffer = FrameBuffer(max_bytes=10)
        for timestamp in range(5):
            buffer.append(Sample(timestamp, b'1234'))
        self.assertEqual(buffer.byte_count, 8)
        self.assertEqual(len(buffer.samples), 2)
        buffer.append(Sample(5, b'x' * 11))
        self.assertEqual(buffer.byte_count, 0)
        self.assertEqual(len(buffer.samples), 0)

    def test_timestamps_must_increase(self):
        buffer = FrameBuffer()
        buffer.append(Sample(1, b'a'))
        with self.assertRaises(ValueError):
            buffer.append(Sample(1, b'b'))


class RecordingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.frame = np.full((48, 64, 3), 60, np.uint8)

    def tearDown(self):
        self.temp.cleanup()

    def make_example(self, label='abiertos', interrupted=False):
        with EventRecorder(self.root, 'session-test', fps=10, width=64) as recorder:
            for index in range(51):
                recorder.add_frame(self.frame, index / 10)
            identifier = recorder.mark(label, 5)
            self.assertIsNotNone(identifier)
            for index in range(51, 61 if interrupted else 81):
                recorder.add_frame(self.frame, index / 10)
        path = self.root / label / f'{identifier}.json'
        return path, json.loads(path.read_text(encoding='utf-8'))

    def test_clip_and_metadata_for_each_label(self):
        for label in ('abiertos', 'destruidos', 'negativos'):
            with self.subTest(label=label):
                path, data = self.make_example(label)
                self.assertEqual(data['id'], path.stem)
                self.assertEqual(data['label'], label)
                self.assertEqual(data['session_id'], 'session-test')
                self.assertEqual(data['fps'], 10)
                self.assertEqual(data['resolution'], {'width': 64, 'height': 48})
                self.assertEqual(data['source_resolution'], {'width': 64, 'height': 48})
                self.assertTrue(data['complete'])
                self.assertFalse(data['interrupted'])
                self.assertGreaterEqual(data['actual_pre_seconds'], 5)
                self.assertGreaterEqual(data['actual_post_seconds'], 3)
                self.assertIn('+00:00', data['marked_at'])
                capture = cv2.VideoCapture(str(path.with_suffix('.avi')))
                try:
                    frames = 0
                    while True:
                        ok, image = capture.read()
                        if not ok:
                            break
                        self.assertEqual(image.shape[:2], (48, 64))
                        frames += 1
                    self.assertEqual(frames, data['video_frame_count'])
                    self.assertAlmostEqual(frames / data['fps'], 8.1)
                finally:
                    capture.release()

    def test_warmup_no_double_press_and_pending_limit(self):
        with EventRecorder(self.root, 'session', fps=10, width=64) as recorder:
            recorder.add_frame(self.frame, 0)
            self.assertIsNone(recorder.mark('abiertos', 0))
            for index in range(1, 51):
                recorder.add_frame(self.frame, index / 10)
            first = recorder.mark('abiertos', 5)
            self.assertIsNotNone(first)
            self.assertIsNone(recorder.mark('abiertos', 5.1))
            second = recorder.mark('destruidos', 5)
            self.assertIsNotNone(second)
            self.assertNotEqual(first, second)
            self.assertIsNone(recorder.mark('negativos', 5))
        self.assertEqual(len(list_examples(self.root)), 2)

    def test_close_preserves_partial_and_joins_worker(self):
        path, data = self.make_example(interrupted=True)
        self.assertFalse(data['complete'])
        self.assertTrue(data['interrupted'])
        self.assertAlmostEqual(data['actual_post_seconds'], 1)
        self.assertFalse(any(t.name.startswith('guardar-clips') for t in threading.enumerate()))
        self.assertFalse(list(self.root.rglob('*.partial.*')))

    def test_irregular_capture_does_not_accelerate_video(self):
        with EventRecorder(self.root, 'session', fps=10, width=64) as recorder:
            for timestamp in [0, 1, 2, 3, 4, 5]:
                recorder.add_frame(self.frame, timestamp)
            identifier = recorder.mark('negativos', 5)
            for timestamp in [6, 7, 8]:
                recorder.add_frame(self.frame, timestamp)
        data = json.loads((self.root / 'negativos' / f'{identifier}.json').read_text())
        self.assertEqual(data['source_frame_count'], 9)
        self.assertEqual(data['video_frame_count'], 81)
        self.assertAlmostEqual(data['observed_fps'], 1)

    def test_write_failure_is_reported_and_leaves_no_ready_example(self):
        with patch('recorder.cv2.VideoWriter') as writer:
            writer.return_value.isOpened.return_value = False
            with self.assertRaises(OSError):
                self.make_example(interrupted=True)
        self.assertEqual(list_examples(self.root), [])
        self.assertFalse(any(t.name.startswith('guardar-clips') for t in threading.enumerate()))

    def test_review_relabels_and_discards_pair(self):
        path, _ = self.make_example()
        new_path = revise_example(self.root, path, 'negativos')
        self.assertFalse(path.exists())
        self.assertFalse(path.with_suffix('.avi').exists())
        _, video, data = load_example(self.root, new_path)
        self.assertTrue(video.exists())
        self.assertEqual(data['label'], 'negativos')
        self.assertTrue(data['reviewed'])
        self.assertEqual(data['review_history'][0]['previous_label'], 'abiertos')
        discarded = revise_example(self.root, new_path, discard=True)
        self.assertTrue(discarded.exists())
        self.assertTrue(discarded.with_suffix('.avi').exists())
        self.assertEqual(list_examples(self.root), [])

    def test_review_ignores_orphans_and_rejects_outside_paths(self):
        (self.root / 'negativos').mkdir()
        (self.root / 'negativos' / ('a' * 32 + '.json')).write_text('{}')
        self.assertEqual(list_examples(self.root), [])
        with self.assertRaises(ValueError):
            load_example(self.root, self.root.parent / 'outside.json')


class HotkeyTests(unittest.TestCase):
    def test_edges_do_not_repeat_held_keys(self):
        keys = BackgroundKeys()
        down = set()
        keys.read_state = lambda key: 0x8000 if key in down else 0
        self.assertEqual(keys.poll(), [])
        down.add(0x75)
        self.assertEqual(keys.poll(), ['abiertos'])
        self.assertEqual(keys.poll(), [])
        down.clear()
        keys.poll()
        down.update([0x76, 0x77])
        self.assertEqual(keys.poll(), ['destruidos', 'negativos'])

    def test_local_keys(self):
        for key, label in [(0x750000, 'abiertos'), (0x760000, 'destruidos'),
                           (0x770000, 'negativos'), (ord('3'), 'negativos')]:
            self.assertEqual(local_label(key), label)


class CollectionIntegrationTests(unittest.TestCase):
    def test_local_and_background_f6_use_one_mark_and_cleanup(self):
        for background in (False, True):
            with self.subTest(background=background), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                args = argparse.Namespace(no_preview=False, list_monitors=False, monitor=1,
                    database=root / 'stats.db', dataset=root / 'dataset',
                    allow_preview_capture=False, fps=30, duration=0, collect=True,
                    background_keys=background, clip_fps=10, clip_width=64, buffer_mb=64)
                with patch('main.ScreenCapture') as screen, patch('main.EventRecorder') as factory, \
                     patch('main.BackgroundKeys') as keys_factory, \
                     patch('main.preview.create', return_value=True), \
                     patch('main.preview.is_open', return_value=True), \
                     patch('main.preview.LabelControls') as controls, \
                     patch('main.cv2.imshow'), patch('main.cv2.waitKeyEx', side_effect=[0x750000, ord('q')]), \
                     patch('main.cv2.destroyAllWindows') as destroy:
                    screen.return_value.__enter__.return_value.read.return_value = np.zeros((48, 64, 3), np.uint8)
                    recorder = factory.return_value.__enter__.return_value
                    recorder.status = 'buffer simulado'
                    controls.return_value.take.return_value = []
                    keys = keys_factory.return_value
                    keys.read_state = MagicMock() if background else None
                    keys.poll.side_effect = [['abiertos'] if background else [], []]
                    self.assertEqual(main.run(args), 0)
                    recorder.mark.assert_called_once_with('abiertos')
                    factory.return_value.__exit__.assert_called_once()
                    screen.return_value.__exit__.assert_called_once()
                    destroy.assert_called_once()
                with closing(sqlite3.connect(args.database)) as db:
                    self.assertIsNotNone(db.execute('SELECT ended_at FROM sessions').fetchone()[0])
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM events').fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()

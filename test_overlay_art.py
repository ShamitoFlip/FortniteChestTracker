"""Pruebas de imágenes en memoria; no capturan escritorio ni activan micrófono."""
import hashlib
import importlib.util
import io
from pathlib import Path
import struct
import sys
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch
import zlib

from overlay_art import DEFAULT_CHEST_ASSET, load_chest_frames


BOXES = ((64, 56), (68, 58), (72, 60))


def png_rgba(path, width=20, height=14, transparent=False):
    def chunk(kind, data):
        return (struct.pack('>I', len(data)) + kind + data
                + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff))
    rows = []
    for y in range(height):
        row = bytearray()
        for x in range(width):
            visible = not transparent and 6 <= x < 14 and 5 <= y < 9
            row.extend((235, 170, 15, 128) if visible else (0, 0, 0, 0))
        rows.append(b'\0' + bytes(row))
    header = struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header)
                     + chunk(b'IDAT', zlib.compress(b''.join(rows))) + chunk(b'IEND', b''))
    return path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def transparent(frame, x, y):
    return frame.tk.getboolean(frame.tk.call(str(frame), 'transparency', 'get', x, y))


def visible_bounds(frame):
    pixels = [(x, y) for y in range(frame.height()) for x in range(frame.width())
              if not transparent(frame, x, y)]
    return (min(x for x, _ in pixels), min(y for _, y in pixels),
            max(x for x, _ in pixels) + 1, max(y for _, y in pixels) + 1)


class OverlayArtTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = png_rgba(Path(self.directory.name) / 'fixture.png')
        try:
            self.window = tk.Tk()
            self.window.withdraw()
        except tk.TclError as exc:
            self.directory.cleanup()
            self.skipTest(str(exc))

    def tearDown(self):
        self.window.destroy()
        self.directory.cleanup()

    def check_frames(self, frames):
        self.assertIsInstance(frames, tuple)
        self.assertEqual(tuple((f.width(), f.height()) for f in frames), BOXES)
        for frame in frames:
            self.assertTrue(transparent(frame, 0, 0))
            self.assertTrue(transparent(frame, frame.width() - 1, frame.height() - 1))
            left, top, right, bottom = visible_bounds(frame)
            width, height = right - left, bottom - top
            self.assertGreaterEqual(width, frame.width() - 2)
            self.assertAlmostEqual(width / height, 2, delta=.1)
            self.assertLessEqual(right, frame.width())
            self.assertLessEqual(bottom, frame.height())

    def test_dimensions_aspect_transparency_and_in_memory_padding_crop(self):
        before = digest(self.path)
        frames = load_chest_frames(self.window, self.path)
        self.check_frames(frames)
        self.assertEqual(digest(self.path), before)

    def test_pillow_is_optional_and_tk_fallback_preserves_asset(self):
        before = digest(self.path)
        with patch.dict(sys.modules, {'PIL': None}):
            frames = load_chest_frames(self.window, self.path)
        self.check_frames(frames)
        self.assertTrue(all(isinstance(frame, tk.PhotoImage) for frame in frames))
        self.assertEqual(digest(self.path), before)

    @unittest.skipUnless(importlib.util.find_spec('PIL'), 'Pillow no está instalado')
    def test_partial_alpha_is_preserved_instead_of_squared(self):
        from PIL import Image
        frame = load_chest_frames(self.window, self.path)[0]
        encoded = frame.tk.call(str(frame), 'data', '-format', 'png')
        with Image.open(io.BytesIO(bytes(encoded))) as image:
            rgba = image.convert('RGBA')
            self.assertEqual(rgba.getpixel((frame.width() // 2, frame.height() // 2))[3], 128)
            self.assertEqual(rgba.getpixel((0, 0))[3], 0)

    def test_none_missing_and_unreadable_images_return_empty(self):
        bad = Path(self.directory.name) / 'bad.png'
        bad.write_bytes(b'not a PNG')
        for path in (None, Path(self.directory.name) / 'missing.png', bad, self.directory.name):
            with self.subTest(path=path):
                self.assertEqual(load_chest_frames(self.window, path), ())
        with patch.dict(sys.modules, {'PIL': None}):
            self.assertEqual(load_chest_frames(self.window, bad), ())
            self.assertEqual(load_chest_frames(self.window, None), ())

    def test_fully_transparent_image_is_ignored_in_both_backends(self):
        path = png_rgba(Path(self.directory.name) / 'empty.png', transparent=True)
        self.assertEqual(load_chest_frames(self.window, path), ())
        with patch.dict(sys.modules, {'PIL': None}):
            self.assertEqual(load_chest_frames(self.window, path), ())

    def test_no_window_does_not_create_an_implicit_tk_window(self):
        self.assertEqual(load_chest_frames(None, self.path), ())

    def test_asset_default_is_portable_and_real_png_stays_unchanged(self):
        import overlay_art
        self.assertEqual(DEFAULT_CHEST_ASSET, Path(overlay_art.__file__).resolve().parent / 'assets/voice_chest.png')
        self.assertTrue(DEFAULT_CHEST_ASSET.is_file())
        before = digest(DEFAULT_CHEST_ASSET)
        self.check_real_sizes(load_chest_frames(self.window))
        self.assertEqual(digest(DEFAULT_CHEST_ASSET), before)

    def check_real_sizes(self, frames):
        self.assertEqual(tuple((f.width(), f.height()) for f in frames), BOXES)


if __name__ == '__main__':
    unittest.main()
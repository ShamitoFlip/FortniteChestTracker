"""Coordenadas, conservación de etiquetas y controles reales de la interfaz Tk."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import tkinter as tk
import unittest

import cv2
import numpy as np

from indicator_tools import save_json
from yolo_dataset import load, save_annotations
from yolo_annotator import Viewport, AnnotationSession, AnnotatorWindow


def dataset(root):
    root = Path(root)
    document = load(root)
    # Datos sintéticos de interfaz; no son ejemplos ni detecciones de Fortnite.
    image = np.full((600, 1000, 3), (40, 70, 100), np.uint8)
    cv2.rectangle(image, (300, 200), (600, 400), (0, 180, 220), 3)
    for index in range(2):
        path = root/f'{index}.jpg'
        cv2.imwrite(str(path), image)
        item = {'id': f'image-{index}', 'image': path.name, 'label': f'labels/{index}.txt',
                'boxes': [[0, .45, .5, .3, .3]] if index==0 else [],
                'reviewed': index==0, 'time': float(index), 'custom_metadata': 'conservar'}
        document['images'].append(item)
        save_annotations(root, document, item, item['boxes'], item['reviewed'])
    return document


class ViewportTests(unittest.TestCase):
    def test_fit_keeps_aspect_and_letterbox_is_not_image(self):
        view = Viewport(1920, 1080)
        view.resize(1000, 1000)
        self.assertAlmostEqual(view.scale, 1000/1920)
        self.assertAlmostEqual(view.y, 218.75)
        self.assertIsNone(view.to_image(10, 100))
        self.assertEqual(view.to_image(500, 500), (960, 540))

    def test_cursor_anchor_survives_zoom_and_pan_maps_back(self):
        view = Viewport(1920, 1080)
        view.resize(960, 540)
        original = view.to_image(400, 250)
        view.zoom_at(400, 250, 2)
        np.testing.assert_allclose(view.to_image(400, 250), original)
        view.pan(-80, -40)
        np.testing.assert_allclose(view.to_canvas(*original), (320, 210))

    def test_boxes_stay_original_at_every_zoom_resize_and_drag_direction(self):
        view = Viewport(1000, 600)
        view.resize(800, 700)
        expected = [2, .45, .5, .3, .3]
        a, b = (300, 210), (600, 390)
        for step in range(3):
            if step==1:
                view.zoom_at(400, 350, 3)
                view.pan(-40, -20)
            elif step==2:
                view.resize(1500, 850)
            result = view.box(view.to_canvas(*b), view.to_canvas(*a), 2)
            np.testing.assert_allclose(result, expected)

    def test_clips_to_image_and_rejects_accidental_click(self):
        view = Viewport(1000, 500)
        view.resize(1000, 500)
        self.assertIsNone(view.box((10, 10), (11, 11), 0))
        np.testing.assert_allclose(view.box((900, 400), (1500, 800), 1), [1, .95, .9, .1, .2])
        view.zoom_at(500, 250, 100)
        self.assertEqual(view.zoom, 32)
        view.pan(100000, 100000)
        self.assertEqual((view.x, view.y), (0, 0))
        view.zoom_at(500, 250, .0001)
        self.assertEqual(view.zoom, 1)


class SessionTests(unittest.TestCase):
    def test_open_does_not_rewrite_existing_annotations(self):
        with tempfile.TemporaryDirectory() as root:
            document = dataset(root)
            paths = [Path(root)/'yolo_manifest.json', Path(root)/'labels/0.txt', Path(root)/'labels/1.txt']
            before = [p.read_bytes() for p in paths]
            session = AnnotationSession(root, start=0)
            self.assertEqual(session.item['boxes'], document['images'][0]['boxes'])
            self.assertEqual(session.progress, {'total': 2, 'reviewed': 1, 'labeled': 1})
            self.assertEqual([p.read_bytes() for p in paths], before)

    def test_edits_undo_review_and_negative_preserve_dataset_format(self):
        with tempfile.TemporaryDirectory() as root:
            document = dataset(root)
            session = AnnotationSession(root)
            session.change([[1, .4, .4, .2, .2]])
            self.assertFalse(session.item['reviewed'])
            session.undo()
            self.assertEqual(session.item['boxes'], document['images'][0]['boxes'])
            session.approve()
            session.index = 1
            session.approve()  # Negativo revisado, no hace falta inventar una caja.
            self.assertEqual(session.progress, {'total': 2, 'reviewed': 2, 'labeled': 1})
            saved = load(root)
            self.assertEqual(saved['images'][0]['custom_metadata'], 'conservar')
            self.assertEqual((Path(root)/'labels/0.txt').read_text(), '0 0.45000000 0.50000000 0.30000000 0.30000000\n')
            self.assertEqual((Path(root)/'labels/1.txt').read_text(), '')


class WindowTests(unittest.TestCase):
    def make_window(self, root):
        try:
            window = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f'Sin pantalla/Tk: {exc}')
        self.addCleanup(lambda: self.destroy(window))
        app = AnnotatorWindow(window, root)
        window.update()
        app._render()
        return app

    @staticmethod
    def destroy(window):
        try:
            window.destroy()
        except tk.TclError:
            pass

    def test_real_widgets_draw_at_zoom_save_navigate_and_close(self):
        with tempfile.TemporaryDirectory() as root:
            dataset(root)
            app = self.make_window(root)
            self.assertTrue(all(app.window.resizable()))
            app._wheel(SimpleNamespace(x=app.viewport.width//2, y=app.viewport.height//2, delta=120))
            app._render()
            app.class_var.set(2)
            first = app.viewport.to_canvas(400, 250)
            second = app.viewport.to_canvas(500, 350)
            app._press(SimpleNamespace(x=first[0], y=first[1]))
            app._drag(SimpleNamespace(x=second[0], y=second[1]))
            app._release(SimpleNamespace(x=second[0], y=second[1]))
            saved = load(root)
            self.assertEqual(len(saved['images'][0]['boxes']), 2)
            np.testing.assert_allclose(saved['images'][0]['boxes'][1], [2, .45, .5, .1, 1/6])
            self.assertFalse(saved['images'][0]['reviewed'])
            app.save()
            self.assertTrue(load(root)['images'][0]['reviewed'])
            app.next_button.invoke()
            self.assertEqual(app.session.index, 1)
            app.save()
            self.assertEqual(app.progress_var.get(), 'Revisadas: 2 / 2')
            app.previous_button.invoke()
            self.assertEqual(app.session.index, 0)
            self.assertEqual(len(app.session.item['boxes']), 2)
            self.assertFalse(any(app.canvas.type(item)=='text' for item in app.canvas.find_all()))
            app.close()
            self.assertTrue(app.closed)

    def test_open_resize_pan_and_close_never_rewrite_dataset(self):
        with tempfile.TemporaryDirectory() as root:
            dataset(root)
            paths = [Path(root)/'yolo_manifest.json', Path(root)/'labels/0.txt']
            before = [p.read_bytes() for p in paths]
            app = self.make_window(root)
            app.window.geometry('1100x740')
            app.window.update()
            app._wheel(SimpleNamespace(x=300, y=250, delta=120))
            app._pan_start(SimpleNamespace(x=300, y=250))
            app._pan_move(SimpleNamespace(x=200, y=200))
            app._pan_end(None)
            app.fit()
            app._render()
            app.close()
            self.assertEqual([p.read_bytes() for p in paths], before)


if __name__=='__main__':
    unittest.main()

"""Contratos de rendimiento de navegación: sin E/S al seleccionar una miniatura."""
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch
import cv2
import numpy as np
from indicator_tools import save_json
from yolo_dataset import load,save_annotations,sha256
from frame_triage import triage_summary
from video_review import BatchReview

class ReviewPerformanceTests(unittest.TestCase):
    def prepare(self,root):
        doc=load(root)
        doc['sources']['session']={'session_id':'session','split':'train','source':'test.mp4'}
        for index in range(13):
            image=root/f'frame-{index}.png'
            cv2.imwrite(str(image),np.random.default_rng(index).integers(0,255,(72,128,3),dtype=np.uint8))
            label=root/f'frame-{index}.txt';label.write_text('',encoding='utf-8')
            doc['images'].append({'id':str(index),'source_id':'session','image':image.name,
                'label':label.name,'image_sha256':sha256(image),'dhash':index,'time':index,
                'boxes':[],'reviewed':False,'video_import':{'proposals':[]}})
        save_json(root/'yolo_manifest.json',doc)

    def test_same_page_selection_reuses_images_widgets_and_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);self.prepare(root)
            window=tk.Tk();window.withdraw()
            try:
                app=BatchReview(window,root);photos=tuple(app.photos);buttons=tuple(app.buttons)
                with patch('video_review.cv2.imread',side_effect=AssertionError('No releer imagen al seleccionar')), \
                     patch('video_review.triage_summary',side_effect=AssertionError('No recalcular resumen al seleccionar')), \
                     patch('video_review.load',side_effect=AssertionError('No releer dataset al seleccionar')):
                    for index in range(10):
                        app.select(index);app.toggle_checked(index)
                    app.select(0)
                self.assertEqual(tuple(app.photos),photos);self.assertEqual(tuple(app.buttons),buttons)
                self.assertEqual(len(app.checked),10)
                self.assertIn('10 seleccionadas',app.status.get())
                self.assertEqual(app.buttons[0].cget('background'),'#ffdc99')
            finally:window.destroy()

    def test_page_and_explicit_refresh_renew_images_and_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);self.prepare(root)
            window=tk.Tk();window.withdraw()
            try:
                app=BatchReview(window,root)
                with patch('video_review.cv2.imread',wraps=cv2.imread) as reader:
                    app.select(12)
                    self.assertEqual(reader.call_count,1)
                    self.assertEqual(len(app.photos),1)
                doc=load(root);item=doc['images'][0]
                save_annotations(root,doc,item,[],True)
                app.refresh()
                self.assertEqual(app.triage_stats['negatives_confirmed'],1)
                self.assertEqual(len(app.rows),12)
            finally:window.destroy()

    def test_summary_reuses_same_document_without_loading_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);self.prepare(root);doc=load(root)
            expected=triage_summary(root)
            with patch('frame_triage.load',side_effect=AssertionError('Se recibió instantánea')):
                self.assertEqual(triage_summary(root,document=doc),expected)

if __name__=='__main__':unittest.main()

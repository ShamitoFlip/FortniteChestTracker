"""Safety and functional tests for offline proposals."""
import tempfile
import unittest
from pathlib import Path
from copy import deepcopy
import cv2
import numpy as np
from indicator_tools import save_json
from yolo_dataset import load,sha256
from auto_annotation import auto_label,deduplicate,propagate,ReferenceEngine,annotation_stats
from test_live_teaching import seed_existing

class AutoTests(unittest.TestCase):
    def pending(self,root):
        doc=seed_existing(root)
        row=deepcopy(doc['images'][0]);row.update(id='pending',reviewed=False,boxes=[],time=1.,video_import={'proposals':[],'discarded':False})
        row['image']='pending.jpg';row['label']='pending.txt'
        cv2.imwrite(str(root/row['image']),np.random.default_rng(9).integers(0,255,(120,160,3),dtype=np.uint8))
        row['image_sha256']=sha256(root/row['image'])
        (root/row['label']).write_text('')
        doc['images'].append(row);save_json(root/'yolo_manifest.json',doc)
        return doc

    def test_repeat_preserves_reviewed_labels_and_rejections(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);doc=self.pending(root)
            labels={i['label']:(root/i['label']).read_bytes() for i in doc['images']}
            p=dict(box=[0,.5,.5,.2,.2],score=.9,source='fake')
            self.assertEqual(auto_label(root,lambda f:[p],max_gap=0)['generated'],1)
            current=load(root)
            self.assertEqual(current['images'][:-1],doc['images'][:-1])
            self.assertFalse(current['images'][-1]['reviewed'])
            self.assertEqual(current['images'][-1]['boxes'],[])
            current['images'][-1]['video_import']['proposals'][0]['state']='rejected'
            save_json(root/'yolo_manifest.json',current)
            self.assertEqual(auto_label(root,lambda f:[dict(p,score=.95)],repeat=True,max_gap=0)['generated'],0)
            self.assertEqual(load(root)['images'][-1]['video_import']['proposals'][0]['state'],'rejected')
            self.assertEqual(auto_label(root,lambda f:self.fail('Already processed'),max_gap=0)['processed'],0)
            for path,data in labels.items():self.assertEqual((root/path).read_bytes(),data)
            self.assertEqual(annotation_stats(root)['images_processed'],1)

    def test_invalid_and_errors_are_reported_and_retryable(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);self.pending(root)
            report=auto_label(root,lambda f:[dict(box=[0,2,.5,.2,.2],score=.9,source='bad')],max_gap=0)
            self.assertEqual(len(report['errors']),1)
            self.assertEqual(report['processed'],0)
            self.assertEqual(auto_label(root,lambda f:[],max_gap=0)['processed'],1)

    def test_near_duplicates_are_class_aware(self):
        p=dict(box=[0,.5,.5,.2,.2],score=.9,source='a')
        self.assertEqual(len(deduplicate([p,dict(p,box=[0,.501,.5,.2,.2]),dict(p,box=[1,.5,.5,.2,.2])])),2)

    def test_temporal_match_and_gap_and_source_limits(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            frame=np.random.default_rng(4).integers(0,255,(120,160,3),dtype=np.uint8)
            cv2.imwrite(str(root/'ref.png'),frame)
            previous=dict(id='ref',image='ref.png',reviewed=True,source_id='s',time=0,boxes=[[0,.5,.5,.3,.3]])
            target=dict(source_id='s',time=1)
            moved=cv2.warpAffine(frame,np.float32([[1,0,4],[0,1,3]]),(160,120))
            result=propagate(root,target,moved,[previous],2)
            self.assertEqual(len(result),1)
            self.assertAlmostEqual(result[0]['box'][1],.525,places=2)
            self.assertEqual(propagate(root,dict(target,time=4),moved,[previous],2),[])
            self.assertEqual(propagate(root,dict(target,source_id='other'),moved,[previous],2),[])
            previous['reviewed']=False
            self.assertEqual(propagate(root,target,moved,[previous],2),[])

    def test_reference_loading_does_not_modify_dataset(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);self.pending(root)
            before=(root/'yolo_manifest.json').read_bytes()
            engine=ReferenceEngine(root)
            try:engine(cv2.imread(str(root/'pending.jpg')))
            finally:engine.close()
            self.assertEqual((root/'yolo_manifest.json').read_bytes(),before)


class ReviewTests(unittest.TestCase):
    def test_review_click_reject_and_batch_negative(self):
        import tkinter as tk
        from unittest.mock import patch
        from video_review import BatchReview,VideoAnnotator
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);original=AutoTests().pending(root)
            auto_label(root,lambda f:[dict(box=[0,.5,.5,.2,.2],score=.9,source='fake')],max_gap=0)
            window=tk.Tk()
            try:
                batch=BatchReview(window,root);window.update()
                self.assertEqual(len(batch.rows),1)
                child=tk.Toplevel(window)
                app=VideoAnnotator(child,root,['pending'],'pending')
                child.update()
                app.proposal_list.selection_set(0);app.accept_one()
                self.assertFalse(load(root)['images'][-1]['reviewed'])
                self.assertEqual(len(load(root)['images'][-1]['boxes']),1)
                app.clear();app.proposal_list.selection_set(0);app.reject_one()
                self.assertEqual(app.proposals,[])
                child.destroy()
                batch.checked={'pending'}
                from frame_triage import token
                expected={'pending':token(load(root)['images'][-1])}
                with patch.object(batch,'preview_negatives',return_value=expected):batch.approve_checked(True)
                current=load(root)
                self.assertTrue(current['images'][-1]['reviewed'])
                self.assertEqual(current['images'][-1]['boxes'],[])
                self.assertEqual(current['images'][:-1],original['images'][:-1])
            finally:window.destroy()

if __name__=='__main__':unittest.main()

"""Safety tests: triage is not ground truth; only previewed human negatives count."""
from copy import deepcopy
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch
import cv2
import numpy as np
from indicator_tools import save_json
from yolo_dataset import load,sha256,perceptual_hash,audit
from test_live_teaching import seed_existing
from video_dataset import discard
from frame_triage import analyze,quality,quality_ok,token,confirm_negatives,diverse_sample,triage_summary

class TriageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.original=seed_existing(self.root)
        self.oldfiles={i[k]:sha256(self.root/i[k]) for i in self.original['images'] for k in ('image','label')}
    def tearDown(self):self.temp.cleanup()
    def add(self,key,time=0,source='video',image=None,proposals=None,boxes=None,discarded=False):
        doc=load(self.root)
        if image is None:image=np.random.default_rng(sum(key.encode())).integers(10,245,(120,192,3),dtype=np.uint8)
        path=self.root/(key+'.png');cv2.imwrite(str(path),image)
        label=self.root/(key+'.txt');label.write_text('')
        row=dict(id=key,source_id=source,image=path.name,label=label.name,time=time,image_sha256=sha256(path),dhash=perceptual_hash(image),boxes=boxes or [],reviewed=False,video_import=dict(proposals=proposals or [],discarded=discarded))
        doc['sources'].setdefault(source,dict(session_id=source,split='train'))
        doc['images'].append(row);save_json(self.root/'yolo_manifest.json',doc)
        return row
    def run_analysis(self,**kw):return analyze(self.root,kw.pop('engine',lambda f:[]),progress=lambda *a:None,**kw)
    def rows(self):return {i['id']:i for i in load(self.root)['images']}
    def assert_preserved(self,sources):
        doc=load(self.root);self.assertEqual(doc['sources'],sources)
        self.assertEqual(doc['images'][:3],self.original['images'])
        for path,digest in self.oldfiles.items():self.assertEqual(sha256(self.root/path),digest)
    def context(self):
        for n in range(3):self.add('context'+str(n),time=n)
        self.run_analysis()
        return self.rows()['context1']

    def test_four_groups_preserve_labels_and_sources(self):
        self.add('alone',time=20)
        self.add('strong',time=30,proposals=[dict(box=[0,.5,.5,.2,.2],score=.9,source='fake')])
        self.add('weak',time=40,proposals=[dict(box=[0,.5,.5,.2,.2],score=.3,source='fake')])
        self.add('black',time=50,image=np.zeros((120,192,3),np.uint8))
        self.add('corrupt',time=60);(self.root/'corrupt.png').write_bytes(b'broken')
        doc=load(self.root);doc['images'][-1]['image_sha256']=sha256(self.root/'corrupt.png');save_json(self.root/'yolo_manifest.json',doc)
        sources=deepcopy(doc['sources']);report=self.run_analysis()
        self.assertFalse(report['errors']);rows=self.rows()
        for key,group in [('alone','uncertain'),('strong','possible_chest'),('weak','uncertain'),('black','invalid'),('corrupt','invalid')]:
            self.assertEqual(rows[key]['video_import']['triage']['group'],group)
            self.assertFalse(rows[key]['reviewed']);self.assertFalse(rows[key]['video_import']['discarded'])
            self.assertEqual((self.root/rows[key]['label']).read_text(),'')
        self.assert_preserved(sources)

    def test_negatives_need_extra_evidence_preview_and_confirmation(self):
        candidate=self.context();rows=self.rows()
        self.assertEqual(candidate['video_import']['triage']['group'],'negative_candidate')
        self.assertEqual(rows['context0']['video_import']['triage']['group'],'uncertain')
        expected={candidate['id']:token(candidate)}
        with self.assertRaises(ValueError):confirm_negatives(self.root,expected)
        with self.assertRaises(ValueError):confirm_negatives(self.root,{'context0':token(rows['context0'])},True)
        self.assertEqual(triage_summary(self.root)['negatives_confirmed'],0)
        labels={i['label']:(self.root/i['label']).read_bytes() for i in rows.values()}
        self.assertEqual(confirm_negatives(self.root,expected,True),1)
        self.assertEqual(triage_summary(self.root)['negatives_confirmed'],1)
        for path,data in labels.items():self.assertEqual((self.root/path).read_bytes(),data)
        self.assertFalse(audit(self.root)['ready'])

    def test_batch_is_all_validated_before_any_confirmation(self):
        candidate=self.context();other=self.rows()['context0']
        expected={candidate['id']:token(candidate),other['id']:token(other)}
        with self.assertRaises(ValueError):confirm_negatives(self.root,expected,True)
        self.assertFalse(self.rows()[candidate['id']]['reviewed'])
        stale={candidate['id']:token(candidate)}
        doc=load(self.root);doc['images'][-2]['video_import']['proposals']=[dict(box=[0,.5,.5,.2,.2],score=.9,source='new')];save_json(self.root/'yolo_manifest.json',doc)
        with self.assertRaises(ValueError):confirm_negatives(self.root,stale,True)

    def test_invalid_discard_is_reversible_and_restoration_is_respected(self):
        self.add('black',image=np.zeros((120,192,3),np.uint8))
        self.add('manual',discarded=True)
        self.add('draftblack',image=np.zeros((120,192,3),np.uint8),boxes=[[0,.5,.5,.2,.2]])
        before=load(self.root);files={i[k]:sha256(self.root/i[k]) for i in before['images'] for k in ('image','label')}
        self.run_analysis(discard_invalid=True)
        black=self.rows()['black'];self.assertTrue(black['video_import']['discarded']);self.assertEqual(black['video_import']['discard_reason']['reason'],'uniform_black_frame')
        self.assertFalse(self.rows()['draftblack']['video_import']['discarded'])
        self.assertEqual(self.rows()['manual'],before['images'][-2])
        discard(self.root,'black',False)
        self.run_analysis(discard_invalid=True,repeat=True)
        restored=self.rows()['black'];self.assertFalse(restored['video_import']['discarded']);self.assertFalse(restored['reviewed'])
        self.assertEqual(restored['video_import']['discard_history'][-1]['action'],'restore')
        for path,digest in files.items():self.assertEqual(sha256(self.root/path),digest)

    def test_resume_retry_and_changed_images(self):
        self.add('a',time=10);self.add('b',time=20)
        first=self.run_analysis(limit=1);self.assertEqual(first['processed'],1)
        second=self.run_analysis(engine=lambda f:[]);self.assertEqual(second['processed'],1);self.assertEqual(second['resumed_skipped'],1)
        third=self.run_analysis(engine=lambda f:self.fail('No rerun'));self.assertEqual(third['processed'],0)
        (self.root/'a.png').write_bytes(b'changed')
        fourth=self.run_analysis();self.assertEqual(len(fourth['errors']),1)
        self.assertFalse(self.rows()['a']['video_import']['discarded'])
        self.add('failure',time=40)
        def fail(f):raise ValueError('detector failed')
        self.assertTrue(self.run_analysis(engine=fail)['errors'])
        self.assertNotIn('triage',self.rows()['failure']['video_import'])
        self.assertEqual(self.run_analysis()['processed'],1)

    def test_duplicates_stay_pending_and_do_not_cross_sources_or_classes(self):
        image=np.random.default_rng(99).integers(10,245,(120,192,3),dtype=np.uint8)
        self.add('d1',time=10,image=image);self.add('d2',time=20,image=image)
        self.add('d3',time=30,image=image,source='testvideo')
        self.add('d4',time=40,image=image,proposals=[dict(box=[1,.5,.5,.2,.2],score=.9,source='fake')])
        self.run_analysis();rows=self.rows()
        grouped=[i for i in rows.values() if i.get('video_import',{}).get('triage',{}).get('duplicate_of')]
        self.assertEqual(len(grouped),1);self.assertIn(grouped[0]['id'],('d1','d2'))
        self.assertTrue(all(not rows[key]['reviewed'] for key in ('d1','d2','d3','d4')))
        self.assertFalse(rows['d3']['video_import']['triage'].get('duplicate_of'))

    def test_diverse_sample_prioritizes_hard_examples_and_excludes_uncertain(self):
        candidate=self.context();doc=load(self.root)
        clone=deepcopy(candidate);clone['id']='hard';clone['source_id']='another'
        clone['video_import']['triage']['quality']['hard_negative_score']=1
        selected=diverse_sample(doc['images']+[clone],1)
        self.assertEqual(selected[0]['id'],'hard')
        self.assertNotIn('context0',[i['id'] for i in diverse_sample(doc['images'],12)])

    def test_confirming_representative_never_confirms_hidden_duplicates(self):
        image=np.random.default_rng(99).integers(10,245,(120,192,3),dtype=np.uint8)
        for n in range(5):self.add(f'stable{n}',time=n,image=image)
        self.run_analysis()
        candidates=[i for i in self.rows().values() if i.get('video_import',{}).get('triage',{}).get('group')=='negative_candidate']
        self.assertEqual(len(candidates),3)
        representative=next(i for i in candidates if not i['video_import']['triage'].get('duplicate_of'))
        self.assertEqual(len(diverse_sample(candidates,12)),1)
        confirm_negatives(self.root,{representative['id']:token(representative)},True)
        rows=self.rows()
        self.assertEqual(sum(rows[i['id']]['reviewed'] for i in candidates),1)
        self.assertEqual(triage_summary(self.root)['negatives_confirmed'],1)

    def test_dark_or_blurred_scene_is_uncertain_not_auto_invalid(self):
        image=np.full((120,192,3),10,np.uint8);image[25:40,25:40]=25
        self.add('dark',image=image)
        self.run_analysis(discard_invalid=True)
        row=self.rows()['dark'];self.assertEqual(row['video_import']['triage']['group'],'uncertain');self.assertFalse(row['video_import']['discarded'])

    def test_preview_requires_all_pages_and_explicit_checkbox(self):
        from video_review import NegativePreview
        item=self.add('preview')
        items=[dict(item,id=f'preview{n}') for n in range(13)]
        window=tk.Tk();window.withdraw()
        try:
            preview=NegativePreview(window,self.root,items)
            self.assertEqual(str(preview.commit['state']),'disabled')
            preview.confirmed.set(True);preview.update_button()
            self.assertEqual(str(preview.commit['state']),'disabled')
            preview.turn(1);self.assertEqual(str(preview.commit['state']),'normal')
            preview.confirmed.set(False);preview.accept();self.assertIsNone(preview.result)
            preview.confirmed.set(True);preview.accept();self.assertEqual(len(preview.result),13)
            self.assertFalse(self.rows()['preview']['reviewed'])
        finally:window.destroy()

    def test_ui_filters_and_similar_toggle(self):
        from video_review import BatchReview
        image=np.random.default_rng(99).integers(10,245,(120,192,3),dtype=np.uint8)
        self.add('dup1',time=10,image=image);self.add('dup2',time=20,image=image)
        self.add('strong',time=30,proposals=[dict(box=[0,.5,.5,.2,.2],score=.9,source='fake')])
        self.run_analysis()
        window=tk.Tk();window.withdraw()
        try:
            batch=BatchReview(window,self.root);self.assertEqual(batch.rows[0]['id'],'strong');self.assertEqual(batch.hidden_similar,1)
            batch.show_similar.set(True);batch.refresh();self.assertEqual(len(batch.rows),3)
            batch.filter.set('Posibles cofres');batch.refresh();self.assertEqual([i['id'] for i in batch.rows],['strong'])
            batch.filter.set('Dudosos');batch.refresh();self.assertEqual(len(batch.rows),2)
        finally:window.destroy()

if __name__=='__main__':unittest.main()

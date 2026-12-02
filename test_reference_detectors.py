"""Pruebas de código sintéticas y comprobaciones de referencias reales conocidas."""
from pathlib import Path
import tempfile
import json
import unittest

import cv2
import numpy as np

from chest_indicator import ChestIndicatorDetector,Template
from physical_chest import PhysicalChestDetector
from hybrid_detector import HybridStateMachine
from hud_rules import HUDRules
from reference_data import import_asset,add_box,export_templates,load_asset,box_metrics


def white_scene(two=False,halo=True):
    image=np.full((360,640,3),25,np.uint8)
    for x in ((180,400) if two else (340,)):
        if halo:
            cv2.ellipse(image,(x+14,126),(70,35),0,180,350,(50,180,240),6)
        cv2.rectangle(image,(x,112),(x+27,125),(255,255,255),-1)
        cv2.rectangle(image,(x+12,115),(x+15,122),(10,10,10),-1)
        cv2.rectangle(image,(x+1,131),(x+26,135),(255,255,255),-1)
    return image


def white_detector():
    positive=white_scene()[107:141,336:372].copy()
    negative=np.zeros((30,30,3),np.uint8)
    cv2.rectangle(negative,(3,3),(25,26),(255,255,255),3)
    cv2.line(negative,(8,11),(22,11),(255,255,255),3)
    return ChestIndicatorDetector('.',roi=(0,0,1,1),inner_radius=0,outer_radius=2,templates=[
        Template('synthetic-white','chest',positive,640,'white_gold','pixel'),
        Template('synthetic-marker','physical_marker',negative,640,'white_gold','pixel')])


class WhiteSymbolTests(unittest.TestCase):
    def test_shape_halo_multiple_and_tracking(self):
        detector=white_detector()
        self.assertEqual(len(detector.detect(white_scene(two=True))),2)
        tracks=[]
        for stamp in (0,.25,.5):
            tracks=detector.update(white_scene(two=True),stamp)['tracks']
        self.assertEqual(len({t['id'] for t in tracks}),2)
        self.assertTrue(all(t['stable'] for t in tracks))

    def test_no_halo_or_only_yellow_physical_outline_is_not_the_symbol(self):
        detector=white_detector()
        self.assertEqual(detector.detect(white_scene(halo=False)),[])
        image=np.full((360,640,3),25,np.uint8)
        cv2.rectangle(image,(320,120),(430,220),(0,230,255),4)
        self.assertEqual(detector.detect(image),[])


class PhysicalReferenceTests(unittest.TestCase):
    def model(self,ambiguous=False):
        random=np.random.default_rng(42)
        closed=random.integers(0,255,(96,112,3),dtype=np.uint8)
        opened=closed.copy() if ambiguous else random.integers(0,255,(96,112,3),dtype=np.uint8)
        templates=[Template('closed','physical_closed',closed,640,'physical','pixel'),
                   Template('open','physical_open',opened,640,'physical','pixel')]
        return PhysicalChestDetector('.',roi=(0,0,1,1),templates=templates),closed,opened

    def frame(self,patch):
        image=np.zeros((360,640,3),np.uint8)
        image[140:236,330:442]=patch
        return image

    def test_geometric_matching_and_temporal_closed_to_open(self):
        model,closed,opened=self.model()
        self.assertEqual(model.detect(self.frame(closed))[0]['state'],'closed')
        self.assertEqual(model.detect(self.frame(opened))[0]['state'],'open')
        for stamp in (0,.25,.5):
            model.update(self.frame(closed),stamp)
        model.update(self.frame(opened),.75)
        result=model.update(self.frame(opened),1)
        track=result['tracks'][0]
        self.assertEqual(track['physical_state'],'open')
        self.assertIsNotNone(track['transition'])
        rules=HUDRules()
        rules.update_text([],0,['E SEARCH']);rules.update_text([],.3,['E SEARCH'])
        rules.update_text(['COFRE +600 PE'],.6,[])
        machine=HybridStateMachine()
        obs={'timestamp':1,'tracks':[],'enabled':True,'camera_motion':False,'signals':[],
             'physical':result,'transitions':[]}
        machine.observe(obs)
        proof=machine.physical_opening_proof(rules.candidate,obs)
        self.assertIsNotNone(proof)
        events=rules.update_text([],1,[],proof)
        self.assertEqual(len(events),1)
        self.assertEqual(events[0].kind,'abierto')

    def test_conflicting_state_references_abstain(self):
        model,closed,_=self.model(ambiguous=True)
        detected=model.detect(self.frame(closed))
        self.assertEqual(detected[0]['state'],'indeterminate')

    def test_hybrid_visual_only_uses_real_orb_inference_without_prompt(self):
        from hybrid_detector import HybridDetector
        class NoOCR:
            def recognize_regions(self, images):
                return {'reward':[], 'interaction':[]}
            def close(self):
                pass
        class QuietIndicators:
            def update(self, frame, timestamp):
                return {'timestamp':timestamp,'enabled':False,'status':'synthetic test',
                        'tracks':[],'transitions':[],'camera_motion':False,'signals':[]}
        model,closed,opened = self.model()
        with tempfile.TemporaryDirectory() as root:
            detector = HybridDetector(root,ocr=NoOCR())
            detector.indicators = QuietIndicators()
            detector.physical = model
            try:
                events = []
                for stamp,patch in [(0,closed),(.25,closed),(.5,closed),(.75,opened),(1,opened),(1.25,opened)]:
                    events.extend(detector.update(self.frame(patch),stamp))
                self.assertEqual(len(events),1)
                self.assertEqual(json.loads(events[0].evidence)['origin'],'vision')
            finally:
                detector.close()

    def test_camera_breaks_closed_open_association(self):
        model,closed,opened=self.model()
        for stamp in (0,.25,.5):model.update(self.frame(closed),stamp)
        model.update(self.frame(opened),.75,camera_motion=True)
        result=model.update(self.frame(opened),1)
        self.assertIsNone(result['tracks'][0]['transition'])


class ReferenceDatasetTests(unittest.TestCase):
    def test_import_deduplicates_and_export_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source.png'
            cv2.imwrite(str(source),white_scene())
            identifier=import_asset(source,root/'data','calibration')
            self.assertEqual(import_asset(source,root/'data','evaluation'),identifier)
            add_box(root/'data',identifier,'sound_chest',(336,107,36,34),approved=True)
            add_box(root/'data',identifier,'sound_chest',(336,107,36,34),approved=True)
            self.assertEqual(export_templates(root/'data',root/'templates'),1)
            self.assertEqual(export_templates(root/'data',root/'templates'),0)
            metadata=list((root/'templates').glob('*.json'))[0]
            data=json.loads(metadata.read_text())
            self.assertEqual(data['profile'],'white_gold')
            self.assertEqual(data['scale_mode'],'pixel')
            ann=root/'data'/'annotations'/f'{identifier}.json'
            content=json.loads(ann.read_text());content['boxes']=[];ann.write_text(json.dumps(content))
            export_templates(root/'data',root/'templates')
            self.assertFalse(json.loads(metadata.read_text())['approved'])

    def test_detection_metrics_count_duplicates_and_missed_objects(self):
        box=(.1,.1,.2,.2)
        result=box_metrics([box,box],[box])
        self.assertEqual((result['tp'],result['fp'],result['fn']),(1,1,0))
        self.assertEqual(box_metrics([], [box])['fn'],1)
        self.assertIsNone(box_metrics([],[])['precision'])


class KnownRealReferenceTests(unittest.TestCase):
    def test_known_positive_and_known_open_physical_negative(self):
        root=Path(__file__).resolve().parent
        plan=root/'calibration'/'real_reference_plan.json'
        if not plan.exists():
            self.skipTest('Referencias reales no instaladas')
        entries=json.loads(plan.read_text())['references']
        detector=ChestIndicatorDetector(root/'calibration'/'templates',roi=(0,0,1,1),inner_radius=0,outer_radius=2)
        for suffix,expected in (('000418.png',1),('000706.png',0)):
            entry=next(item for item in entries if item['file'].endswith(suffix))
            _,path=load_asset(root/'dataset'/'references',entry['asset_id'])
            self.assertEqual(len(detector.detect(cv2.imread(str(path)))),expected)


if __name__=='__main__':
    unittest.main()

"""Escenarios SINTÉTICOS: verifican código, no precisión sobre Fortnite."""
from dataclasses import asdict
from pathlib import Path
import tempfile
import unittest
import json
from unittest.mock import patch

import cv2
import numpy as np

from chest_indicator import ChestIndicatorDetector, IndicatorTracker, Template, load_templates
from hybrid_detector import HybridDetector, HybridStateMachine
from hud_rules import HUDRules, Prediction
from indicator_tools import SEQUENCE_LABELS, add_annotation, annotation_document, save_template, annotate
from storage import Statistics


def icons():
    chest=np.zeros((32,36,3),np.uint8)
    color=(0,220,255)
    cv2.rectangle(chest,(5,13),(30,27),color,2)
    cv2.ellipse(chest,(18,13),(13,8),0,180,360,color,2)
    cv2.rectangle(chest,(16,12),(20,20),color,-1)
    other=np.zeros_like(chest)
    cv2.ellipse(other,(10,15),(4,10),-20,0,360,color,-1)
    cv2.ellipse(other,(26,20),(4,10),20,0,360,color,-1)
    return chest,other


def configured_detector():
    chest,other=icons()
    return ChestIndicatorDetector('.',templates=[Template('synthetic-chest','chest',chest,640),
                                                Template('synthetic-other','other_sound',other,640)])


def scene(icon=None,x=370,y=135):
    frame=np.zeros((360,640,3),np.uint8)
    if icon is not None:
        frame[y:y+icon.shape[0],x:x+icon.shape[1]]=icon
    return frame


def observation(timestamp,visible=True,missing_since=None,motion=False,signals=(),count=1):
    tracks=[{'id':f'track-{i}','box':(.57+i*.12,.35,.06,.09),'first_seen':0.,
             'last_seen':timestamp if visible else missing_since-.2,'hits':5,'stable':True,
             'visible':visible,'missing_since':missing_since,'score':.95,'uncertain':motion}
            for i in range(count)]
    return {'timestamp':timestamp,'enabled':True,'status':'SINTÉTICO','tracks':tracks,
            'transitions':[],'camera_motion':motion,'signals':[{'kind':s,'score':.95} for s in signals]}


def candidate_rules():
    rules=HUDRules()
    rules.update_text([],0,['E SEARCH'])
    rules.update_text([],.3,['E SEARCH'])
    rules.update_text(['COFRE +600 PE'],.6,[])
    return rules


class IndicatorTests(unittest.TestCase):
    def test_color_and_shape_positive_and_other_sound_negative(self):
        detector=configured_detector()
        chest,other=icons()
        self.assertTrue(detector.enabled)
        detected=detector.detect(scene(chest))
        self.assertEqual(len(detected),1,detected)
        self.assertGreater(detected[0]['shape_iou'],.8)
        self.assertEqual(detector.detect(scene(other)),[])

    def test_yellow_rectangle_wrong_color_and_ambiguous_shape_rejected(self):
        detector=configured_detector()
        rectangle=np.full((32,36,3),(0,220,255),np.uint8)
        self.assertEqual(detector.detect(scene(rectangle)),[])
        chest,_=icons()
        blue=chest.copy()
        blue[np.any(blue>0,axis=2)]=(255,0,0)
        self.assertEqual(detector.detect(scene(blue)),[])
        detector.negative=[Template('ambiguous','other_sound',chest,640)]
        self.assertEqual(detector.detect(scene(chest)),[])

    def test_missing_templates_never_label_yellow_as_chest(self):
        with tempfile.TemporaryDirectory() as directory:
            detector=ChestIndicatorDetector(directory)
            self.assertFalse(detector.enabled)
            self.assertEqual(detector.detect(scene(icons()[0])),[])
            self.assertIn('PENDIENTE',detector.status)

    def test_reference_scale_and_roi(self):
        detector=configured_detector()
        enlarged=cv2.resize(scene(icons()[0]),(1280,720),interpolation=cv2.INTER_NEAREST)
        self.assertEqual(len(detector.detect(enlarged)),1)
        detector.roi=(0,0,.2,.2)
        self.assertEqual(detector.detect(enlarged),[])

    def test_loading_requires_explicit_real_gameplay_approval(self):
        with tempfile.TemporaryDirectory() as directory:
            frame=scene(icons()[0])
            path=save_template(directory,frame,(370,135,36,32),'chest','synthetic.avi',1,approved=False)
            self.assertTrue(path.exists())
            self.assertEqual(load_templates(directory),[])
            with self.assertRaises(ValueError):
                save_template(directory,frame,(-1,0,12,12),'chest','synthetic.avi',1)

    def test_tracking_appearance_occlusion_reacquisition_and_retirement(self):
        tracker=IndicatorTracker(ttl=2)
        det={'box':(.5,.3,.04,.06),'score':.95}
        tracks,changes=tracker.update([det],0)
        identifier=tracks[0]['id']
        self.assertEqual(changes[0]['state'],'aparece')
        tracker.update([det],.2)
        tracks,_=tracker.update([det],.4)
        self.assertTrue(tracks[0]['stable'])
        tracks,changes=tracker.update([],.6)
        self.assertFalse(tracks[0]['visible'])
        tracks,changes=tracker.update([{'box':(.51,.3,.04,.06),'score':.9}],.8)
        self.assertEqual(tracks[0]['id'],identifier)
        self.assertEqual(changes[0]['state'],'reaparece')
        tracks,changes=tracker.update([],3)
        self.assertEqual(tracks,[])
        self.assertIn('retirado',[c['state'] for c in changes])

    def test_isolated_flickers_do_not_become_a_stable_indicator(self):
        tracker=IndicatorTracker()
        item={'box':(.5,.3,.04,.06),'score':.95}
        tracker.update([item],0)
        tracker.update([],1)
        tracker.update([item],2)
        tracker.update([],3)
        tracks,_=tracker.update([item],4)
        self.assertFalse(tracks[0]['stable'])


class HybridLogicTests(unittest.TestCase):
    def test_exact_200ms_observations_survive_float_rounding(self):
        rules=HUDRules()
        rules.update_text([],0,['E SEARCH'])
        rules.update_text([],.3,['E SEARCH'])
        rules.update_text(['COFRE +600 PE'],1.1,[])
        self.assertEqual(len(rules.update_text(['COFRE +600 PE'],1.3,[])),1)

    def test_invalid_or_stale_corroboration_cannot_confirm(self):
        rules=candidate_rules()
        proof={'kind':'indicator_loss','candidate_id':rules.candidate.id,'track_id':'x',
               'stable':True,'ambiguous':False,'camera_motion':False,'observed_at':1.7,
               'first_seen':0,'missing_since':None}
        self.assertEqual(rules.update_text([],1.7,[],proof),[])
        self.assertIsNotNone(rules.candidate)

    def test_single_strong_ocr_plus_independent_transition_confirms_once(self):
        rules=candidate_rules()
        machine=HybridStateMachine()
        obs=observation(1.7,False,1.0)
        machine.observe(obs)
        proof=machine.opening_proof(rules.candidate,obs)
        self.assertIsNotNone(proof)
        events=rules.update_text([],1.7,[],proof)
        self.assertEqual(len(events),1)
        self.assertIn('HÍBRIDO',rules.last_prediction.reason)
        machine.associate(events,rules.last_prediction,obs)
        self.assertEqual(machine.cases['track-0']['state'],'confirmado')
        self.assertEqual(rules.update_text(['COFRE +600 PE'],2,[]),[])

    def test_presence_alone_camera_multiple_tracks_or_damage_cannot_corroborate(self):
        for obs in [observation(1.7),observation(1.7,False,1.0,motion=True),
                    observation(1.7,False,1.0,count=2),observation(1.7,False,1.0,signals=('impact',))]:
            rules=candidate_rules()
            machine=HybridStateMachine()
            machine.observe(obs)
            self.assertIsNone(machine.opening_proof(rules.candidate,obs))
            self.assertEqual(rules.update_text([],1.7,[]),[])

    def test_disappearance_without_damage_is_indeterminate_not_destroyed(self):
        machine=HybridStateMachine()
        machine.observe(observation(.5))
        machine.observe(observation(2.2,False,1.0))
        self.assertEqual(machine.cases['track-0']['state'],'indeterminado')
        self.assertIsNone(machine.cases['track-0']['proposed_kind'])

    def test_even_all_destruction_signals_remain_unvalidated(self):
        machine=HybridStateMachine()
        machine.observe(observation(.5,signals=('impact',)))
        machine.observe(observation(.8,signals=('breakage',)))
        machine.observe(observation(1.7,False,1.0,signals=('loot',)))
        self.assertEqual(machine.cases['track-0']['state'],'posible_destruccion')
        machine.observe(observation(3.2,False,1.0))
        self.assertEqual(machine.cases['track-0']['state'],'indeterminado')
        self.assertEqual(machine.cases['track-0']['proposed_kind'],'destruido')

    def test_opening_excludes_destruction_and_reappearance_resolves_unknown(self):
        machine=HybridStateMachine()
        machine.observe(observation(.5))
        machine.observe(observation(2.2,False,1.0))
        self.assertEqual(machine.cases['track-0']['state'],'indeterminado')
        machine.openings.append((1.1,'confirmed-ocr-id'))
        machine.observe(observation(2.4,False,1.0,signals=('breakage','loot')))
        self.assertEqual(machine.cases['track-0']['state'],'confirmado')
        self.assertEqual(machine.cases['track-0']['proposed_kind'],'abierto')
        other=HybridStateMachine()
        other.observe(observation(2.2,False,1.0))
        other.observe(observation(2.5,True))
        self.assertEqual(other.cases['track-0']['state'],'visible')

    def test_unknown_counts_separate_and_idempotent_without_rewriting_history(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'test.db'
            with Statistics(path) as stats:
                from detector import ChestEvent
                stats.record(ChestEvent('history','abierto',.9,'Evento histórico sintético'))
            with Statistics(path) as stats:
                machine=HybridStateMachine()
                obs=observation(2.2,False,1.0)
                machine.observe(obs)
                prediction=Prediction(2.2,visual={**obs,'case_updates':machine.changes})
                prediction.visual['tracks']=[{**t,'state':'indeterminado'} for t in obs['tracks']]
                stats.record_prediction(prediction,'hybrid')
                stats.record_prediction(prediction,'hybrid')
                self.assertEqual(stats.hybrid_totals(True),{'indeterminados':1})
                self.assertEqual(stats.totals(),{'abiertos':1,'destruidos':0,'total':1})
                self.assertEqual(stats.totals(True)['total'],0)
                machine.openings.append((1.2,'ocr-event'))
                machine.observe(observation(2.4,False,1))
                prediction=Prediction(2.4,visual={'case_updates':machine.changes})
                stats.record_prediction(prediction,'hybrid')
                self.assertEqual(stats.hybrid_totals(True)['indeterminados'],0)

    def test_end_to_end_pixel_tracking_and_one_ocr_observation(self):
        class OCR:
            def __init__(self):
                self.index=0
            def recognize_regions(self,images):
                i=self.index
                self.index+=1
                return {'interaction':['E SEARCH'] if i<2 else [],
                        'reward':['COFRE +600 PE'] if i==3 else []}
            def close(self):
                pass
        with tempfile.TemporaryDirectory() as directory:
            detector=HybridDetector(directory,ocr=OCR())
            detector.indicators=configured_detector()
            events=[]
            try:
                for index,timestamp in enumerate([0,.2,.4,.6,.8,1.0,1.3,1.5,1.8]):
                    events.extend(detector.update(scene(icons()[0]) if index<=3 else scene(),timestamp))
                self.assertEqual(len(events),1)
                self.assertEqual(events[0].kind,'abierto')
                self.assertTrue(detector.last_prediction.visual['enabled'])
            finally:
                detector.close()


class AnnotationTests(unittest.TestCase):
    def test_video_annotation_saves_categories_and_closes(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            video=root/'synthetic.avi'
            writer=cv2.VideoWriter(str(video),cv2.VideoWriter_fourcc(*'MJPG'),10,(640,360))
            self.assertTrue(writer.isOpened())
            try:
                for _ in range(20):
                    writer.write(scene())
            finally:
                writer.release()
            with patch('indicator_tools.cv2.namedWindow'),patch('indicator_tools.cv2.resizeWindow'), \
                 patch('indicator_tools.cv2.waitKey',return_value=-1),patch('indicator_tools.cv2.imshow'), \
                 patch('indicator_tools.cv2.getWindowProperty',return_value=1), \
                 patch('indicator_tools.cv2.waitKeyEx',side_effect=[ord(k) for k in '123456vq']), \
                 patch('indicator_tools.cv2.destroyAllWindows') as destroy:
                output=annotate(video,root/'templates')
                destroy.assert_called_once()
            data=json.loads(output.read_text(encoding='utf-8'))
            self.assertEqual(len(data['observations']),6)
            self.assertEqual(len(data['events']),2)
            self.assertTrue(data['reviewed_exhaustive'])

    def test_all_six_categories_only_positive_truth_events_and_review_reset(self):
        data=annotation_document('synthetic.avi')
        for index,kind in enumerate(SEQUENCE_LABELS):
            add_annotation(data,kind,index)
        self.assertEqual(len(data['observations']),6)
        self.assertEqual([e['kind'] for e in data['events']],['abierto','destruido'])
        data['reviewed_exhaustive']=True
        add_annotation(data,'negativo',9)
        self.assertFalse(data['reviewed_exhaustive'])


if __name__=='__main__':
    unittest.main()

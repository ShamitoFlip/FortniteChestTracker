"""Reglas sintéticas de seguridad y comprobaciones sobre referencias reales.
No representan precisión ni recall independiente de Fortnite.
"""
import copy
import json
from pathlib import Path
import tempfile
import unittest
import cv2
import numpy as np
from destruction_detector import DestructionMachine,DestructionVision,related
from detector import ChestEvent
from storage import Statistics
from indicator_tools import annotation_document,add_annotation
from media_paths import resolve_source_video


class DestructionRulesTests(unittest.TestCase):
    def observation(self,t,subtype='DIRECTA',visible=True,damage=False,collapse=False):
        chest = (.4,.2,.2,.2) if subtype!='CONTENEDOR' else (.45,.3,.1,.1)
        structure = (.35,.4,.3,.3) if subtype=='SOPORTE' else (.35,.2,.3,.4)
        track = {'id':'chest-1','box':chest,'visible':visible,'stable':True,'uncertain':False,
                 'physical_state':'closed','last_seen':t if visible else 1.6,'missing_since':None if visible else 2.}
        structures = [] if subtype=='DIRECTA' else [dict(track,id='structure-1',box=structure,subtype=subtype)]
        point = (.45 if t<1.5 else .52,.3) if subtype=='DIRECTA' else ((.48 if t<1.5 else .54,.55) if subtype=='SOPORTE' else (.38 if t<1.5 else .42,.48))
        signals = [{'kind':'damage','point':point,'localized':True}] if damage else []
        if collapse:
            signals.append({'kind':'collapse','localized':True,'target_id':'chest-1' if subtype=='DIRECTA' else 'structure-1'})
        return {'timestamp':t,'physical':{'tracks':[track]},'structures':structures,'damage_signals':signals,'camera_motion':False}

    def sequence(self,subtype='DIRECTA'):
        machine = DestructionMachine()
        for t,damage in [(1.,False),(1.3,True),(1.6,True)]:
            machine.update(self.observation(t,subtype,damage=damage))
        machine.update(self.observation(2.,subtype,False))
        return machine

    def test_three_subtypes_have_complete_proof_but_never_auto_confirm(self):
        for subtype in ('DIRECTA','CONTENEDOR','SOPORTE'):
            with self.subTest(subtype=subtype):
                machine = self.sequence(subtype)
                cases = machine.update(self.observation(2.8,subtype,False,collapse=True))
                self.assertTrue(cases[0]['evidence_complete'],cases)
                self.assertEqual(cases[0]['subtype'],subtype)
                self.assertEqual(cases[0]['state'],'indeterminado')
                self.assertFalse(cases[0]['validated'])
                self.assertEqual(machine.update(self.observation(3.,subtype,False,collapse=True)),[])

    def test_disappearance_loot_halo_and_no_chest_are_insufficient(self):
        machine = DestructionMachine()
        first = self.observation(1.)
        first['physical']['tracks'][0]['physical_state']='highlighted'
        machine.update(first)
        second = self.observation(2.8,visible=False,collapse=True)
        second['damage_signals'] += [{'kind':'loot','localized':True,'point':(.5,.4)}, {'kind':'indicator_loss'}]
        result = machine.update(second)[0]
        self.assertFalse(result['evidence_complete'])
        self.assertFalse(result['evidence']['prior_chest'])
        self.assertEqual(DestructionMachine().update({'timestamp':1,'physical':{'tracks':[]},'structures':[]}),[])

    def test_camera_color_ambiguity_and_opening_veto(self):
        for reason in ('camera_motion','color_shift','uncertain','opened','notice'):
            machine = self.sequence('SOPORTE')
            obs = self.observation(2.8,'SOPORTE',False,collapse=True)
            if reason in ('camera_motion','color_shift'): obs[reason]=True
            if reason=='uncertain': obs['physical']['tracks'][0]['uncertain']=True
            result = machine.update(obs,opened_ids=['chest-1'] if reason=='opened' else [],opening_notice=reason=='notice')[0]
            self.assertFalse(result['evidence_complete'])
            self.assertEqual(result['state'],'indeterminado')
            if reason=='notice':
                machine.update(self.observation(3.,'SOPORTE',False,collapse=True))
                result=machine.cases['chest-1']
                self.assertTrue(result['evidence']['opening_conflict'])

    def test_nearby_unrelated_structure_cannot_supply_damage(self):
        machine = DestructionMachine()
        for t in (1.,1.3,1.6):
            obs = self.observation(t,'SOPORTE',damage=True)
            obs['structures'][0]['box']=(.05,.7,.1,.1)
            machine.update(obs)
        result = machine.update(self.observation(2.8,'SOPORTE',False,collapse=True))[0]
        self.assertFalse(result['evidence_complete'])
        self.assertFalse(result['evidence']['repeated_damage'])

    def test_one_persistent_ring_is_not_multiple_hits(self):
        machine=DestructionMachine()
        for t in (1.,1.1,1.2,1.3,1.4,1.5,1.6):
            obs=self.observation(t,damage=True)
            obs['damage_signals'][0]['point']=(.5,.3)
            machine.update(obs)
        result=machine.update(self.observation(2.8,visible=False,collapse=True))[0]
        self.assertFalse(result['evidence']['repeated_damage'])

    def test_relation_is_geometric_not_only_distance(self):
        self.assertTrue(related((.4,.2,.2,.2),(.35,.4,.3,.3),'SOPORTE'))
        self.assertFalse(related((.4,.2,.2,.2),(.1,.6,.2,.2),'SOPORTE'))
        self.assertFalse(related((.4,.2,.2,.2),(.5,.2,.2,.2),'CONTENEDOR'))

    def test_timestamp_and_subtype_annotation_validation(self):
        machine=DestructionMachine()
        machine.update(self.observation(1.))
        with self.assertRaises(ValueError): machine.update(self.observation(1.))
        data=annotation_document('test.mp4')
        add_annotation(data,'destruido',1.,'SOPORTE')
        self.assertEqual(data['events'][0]['subtype'],'SOPORTE')
        with self.assertRaises(ValueError):add_annotation(data,'abierto',2.,'DIRECTA')

    def test_finish_converts_pending_to_indeterminate(self):
        machine=self.sequence('SOPORTE')
        result=machine.finish()
        self.assertTrue(result)
        self.assertTrue(all(c['state']=='indeterminado' for c in result))

    def test_bounded_optical_flow_rejects_camera_blank_and_expired_anchor(self):
        with tempfile.TemporaryDirectory() as root:
            model=DestructionVision(root)
            random=np.random.default_rng(6)
            before=random.integers(0,255,(540,960),dtype=np.uint8)
            model.previous_gray=before
            tracks,_=model.tracker.update([{'box':(.4,.3,.15,.15),'score':.95}],0)
            model.anchors[tracks[0]['id']]=0
            shifted=np.roll(before,3,axis=1)
            self.assertTrue(model.follow_regions(shifted,model.tracker,.2,[]))
            self.assertEqual(model.follow_regions(shifted,model.tracker,.2,[],True),[])
            self.assertEqual(model.follow_regions(shifted,model.tracker,2.1,[]),[])
            self.assertEqual(model.follow_regions(np.zeros_like(before),model.tracker,.2,[]),[])

    def test_global_hue_change_is_vetoed_even_with_same_brightness(self):
        with tempfile.TemporaryDirectory() as root:
            model=DestructionVision(root)
            hsv=np.full((540,960,3),(10,150,180),dtype=np.uint8)
            first=cv2.cvtColor(hsv,cv2.COLOR_HSV2BGR)
            observation={'timestamp':1.,'camera_motion':False,'physical':{'tracks':[]}}
            self.assertFalse(model.update(first,observation)['color_shift'])
            hsv[:,:,0]=130
            observation['timestamp']=1.2
            self.assertTrue(model.update(cv2.cvtColor(hsv,cv2.COLOR_HSV2BGR),observation)['color_shift'])

    def test_subtype_persistence_dedup_and_confirmed_total(self):
        with tempfile.TemporaryDirectory() as root:
            with Statistics(Path(root)/'s.db') as stats:
                for subtype in ('DIRECTA','CONTENEDOR','SOPORTE'):
                    event=ChestEvent(subtype,'destruido',1,json.dumps({'subtype':subtype,'track_id':subtype,'origin':'revision_manual'}))
                    self.assertTrue(stats.record(event))
                    self.assertFalse(stats.record(event))
                self.assertEqual(stats.totals(True),{'abiertos':0,'destruidos':3,'total':3})
                self.assertEqual(stats.db.execute('SELECT COUNT(*) FROM event_details').fetchone()[0],3)


class RealReferenceTests(unittest.TestCase):
    def test_real_reference_structure_shape_is_detected_not_trained_accuracy(self):
        root=Path(__file__).resolve().parent
        prepared=root/'dataset/destruction/prepared.json'
        if not prepared.exists():self.skipTest('No hay vídeos iniciales importados')
        entry=json.loads(prepared.read_text())['videos'][0]
        video=resolve_source_video(root/'dataset',entry['asset_id'],entry)
        capture=cv2.VideoCapture(str(video))
        try:
            capture.set(cv2.CAP_PROP_POS_MSEC,5400)
            ok,frame=capture.read()
            self.assertTrue(ok)
        finally:capture.release()
        model=DestructionVision(root/'calibration/destruction_templates')
        detections=model.reference_detections(frame)
        self.assertIn('structure_support',{d['role'] for d in detections})
        self.assertIn('physical_closed',{d['role'] for d in detections})
        blank=np.zeros_like(frame)
        self.assertEqual(model.reference_detections(blank),[])
        self.assertEqual(model.impact_rings(cv2.resize(blank,(960,540))),[])


if __name__=='__main__':unittest.main()

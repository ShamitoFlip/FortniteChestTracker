"""Identidades observadas SINTÉTICAS y persistencia; no precisión real de Fortnite."""
import csv
import io
import json
from pathlib import Path
import tempfile
import time
from threading import Event
import unittest
from unittest.mock import MagicMock
import numpy as np
from detector import ChestEvent
from hud_rules import Prediction
from observed_chests import ObservedChestManager,ObservedDetector,ObservationExtractor
from storage import Statistics
from observed_tools import association_metrics,prepare,evaluate
from visual_detector import AsyncInference


def observation(x=.4,source='physical-1',kind='physical_visible',descriptor=None,detector='orb'):
    return {'source_ids':[source],'detector':detector,'kind':kind,'box':(x,.3,.1,.15),'score':.96,
            'appearance':descriptor or [1.,0.,0.],'context':descriptor or [1.,0.,0.],'uncertain':False}


def stable(manager, observations, start=0):
    for t in (start,start+.3,start+.6):
        snapshot=manager.update(observations,t)
    return snapshot


class ObservedManagerTests(unittest.TestCase):
    def test_single_observation_is_not_an_action_or_unique_identity(self):
        m=ObservedChestManager(1)
        snapshot=m.update([observation()],0)
        self.assertEqual((snapshot['area'],snapshot['unique']),(1,0))
        self.assertEqual(snapshot['tracks'][0]['state'],'OBSERVADO')
        self.assertIsNone(snapshot['tracks'][0]['calibrated_confidence'])

    def test_repeated_chest_and_two_simultaneous_chests(self):
        m=ObservedChestManager(1)
        snapshot=stable(m,[observation(.2),observation(.65,'physical-2',descriptor=[0.,1.,0.])])
        self.assertEqual((snapshot['area'],snapshot['unique']),(2,2))
        ids={t['id'] for t in snapshot['tracks']}
        snapshot=m.update([observation(.21),observation(.66,'physical-2',descriptor=[0.,1.,0.])],1.)
        self.assertEqual({t['id'] for t in snapshot['tracks']},ids)
        self.assertEqual(snapshot['unique'],2)

    def test_similar_nearby_detections_from_same_detector_are_not_merged(self):
        m=ObservedChestManager(1)
        snapshot=m.update([observation(.4),observation(.42,'physical-2')],0)
        self.assertEqual(len(snapshot['tracks']),2)
        self.assertFalse(any(t['merged_into'] for t in snapshot['tracks']))
        self.assertEqual(snapshot['unique'],0)

    def test_cross_detector_duplicate_requires_appearance_and_extent(self):
        m=ObservedChestManager(1,diagnostic=True)
        snapshot=stable(m,[observation(),observation(.4,'ai-physical-1',detector='yolo')])
        self.assertEqual((snapshot['area'],snapshot['unique']),(1,1))
        self.assertEqual(len(snapshot['tracks'][0]['source_ids']),2)
        self.assertTrue(any(d['state']=='DUPLICADO' for d in snapshot['diagnostics']))

    def test_disappearance_expiry_and_reveal_keep_unique_memory(self):
        m=ObservedChestManager(1,area_ttl=2,reid_seconds=20)
        first=stable(m,[observation(kind='revealed_silhouette')])
        snapshot=m.update([],1.)
        self.assertEqual(snapshot['tracks'][0]['state'],'PERDIDO_DE_VISTA')
        self.assertEqual(snapshot['area'],1)
        snapshot=m.update([],3.)
        self.assertEqual((snapshot['area'],snapshot['unique']),(0,1))
        snapshot=m.update([observation(source='new-spirit-id',kind='revealed_silhouette')],3.3)
        self.assertEqual(snapshot['tracks'][0]['id'],first['tracks'][0]['id'])
        self.assertEqual((snapshot['area'],snapshot['unique']),(1,1))

    def test_camera_translation_uses_appearance_not_only_location(self):
        m=ObservedChestManager(1)
        first=stable(m,[observation(.2)])
        snapshot=m.update([observation(.4)],1.,motion=[[1,0,.2],[0,1,0]])
        self.assertEqual(snapshot['tracks'][0]['id'],first['tracks'][0]['id'])
        changed=observation(.4,source='another',descriptor=[0.,1.,0.])
        snapshot=m.update([changed],1.3)
        self.assertEqual(len(snapshot['tracks']),2)
        self.assertEqual(snapshot['unique'],1)

    def test_uncertain_reappearance_never_promotes_another_unique_by_repetition(self):
        m=ObservedChestManager(1,area_ttl=1,reid_seconds=20)
        stable(m,[observation(.2)])
        m.update([],2.)
        m.update([observation(.8,'new-alias')],2.3,camera_uncertain=True)
        for t in (2.6,2.9,3.2,3.5):
            snapshot=m.update([observation(.8,'new-alias')],t)
        self.assertEqual(snapshot['unique'],1)
        self.assertTrue(any(t['state']=='INDETERMINADO' for t in snapshot['tracks']))

    def test_confirmed_track_can_recover_after_camera_uncertainty(self):
        m=ObservedChestManager(1)
        stable(m,[observation()])
        m.update([observation()],1.,camera_uncertain=True)
        for t in (1.3,1.6,1.9):snapshot=m.update([observation()],t)
        self.assertEqual((snapshot['area'],snapshot['unique']),(1,1))

    def test_icon_and_body_are_not_two_unique_chests(self):
        m=ObservedChestManager(1)
        snapshot=stable(m,[observation(source='icon-1',kind='sound_icon')])
        self.assertEqual((snapshot['area'],snapshot['unique']),(1,0))
        snapshot=stable(m,[observation(),observation(.7,'icon-1',kind='sound_icon')],1.)
        self.assertEqual((snapshot['area'],snapshot['unique']),(1,1))

    def test_open_and_destroy_link_once_but_ocr_requires_no_prior_track(self):
        for kind,state in (('abierto','ABIERTO'),('destruido','DESTRUIDO')):
            m=ObservedChestManager(1)
            stable(m,[observation()])
            event=ChestEvent('event-1',kind,1,json.dumps({'corroboration':{'track_id':'physical-1'}}))
            target=m.event_target(event)
            self.assertIsNotNone(target)
            self.assertTrue(m.resolve(target,event))
            self.assertEqual(m.snapshot()['area'],0)
            self.assertEqual(m.snapshot()['unique'],1)
            self.assertEqual(m.snapshot()['tracks'][0]['state'],state)
            self.assertFalse(m.resolve(target,ChestEvent('different-id',kind,1,event.evidence)))
        m=ObservedChestManager(1)
        event=ChestEvent('ocr-only','abierto',1,'{}')
        self.assertTrue(m.resolve(m.event_target(event),event))
        self.assertEqual(m.snapshot()['unique'],0)

    def test_merge_requires_proof_and_never_merges_previously_distinct_tracks(self):
        m=ObservedChestManager(1)
        first=stable(m,[observation(.2)])['tracks'][0]['id']
        snapshot=m.update([observation(.8,'other-id')],1.)
        second=next(t['id'] for t in snapshot['tracks'] if t['id']!=first)
        self.assertFalse(m.merge(first,second))
        m.tracks[second].box=m.tracks[first].box
        self.assertTrue(m.merge(first,second))
        self.assertEqual(m.snapshot()['unique'],1)
        m=ObservedChestManager(1)
        snapshot=stable(m,[observation(.2),observation(.7,'second')])
        a,b=list(m.tracks)
        m.tracks[b].box=m.tracks[a].box
        self.assertFalse(m.merge(a,b))

    def test_buried_candidate_requires_explicit_visual_evidence(self):
        m=ObservedChestManager(1)
        candidate=observation(kind='buried_candidate')
        self.assertEqual(m.update([candidate],0)['area'],0)
        candidate['evidence_verified']=True
        self.assertEqual(m.update([candidate],.3)['area'],1)

    def test_changing_icon_appearance_or_alias_never_inflates_area(self):
        m=ObservedChestManager(1)
        m.update([observation(source='icon',kind='sound_icon')],0)
        snapshot=m.update([observation(source='icon',kind='sound_icon',descriptor=[0.,1.,0.])],.3)
        self.assertEqual(len(snapshot['tracks']),1)
        snapshot=m.update([observation(source='new-icon',kind='sound_icon',descriptor=[0.,0.,1.])],.6)
        self.assertLessEqual(snapshot['area'],1)
        self.assertEqual(snapshot['unique'],0)

    def test_new_silhouette_cannot_assume_a_distinct_identity_from_lost_body(self):
        m=ObservedChestManager(1)
        stable(m,[observation()])
        m.update([],1.)
        snapshot=stable(m,[observation(.7,'spirit-new','revealed_silhouette',descriptor=[0.,1.,0.])],1.3)
        self.assertEqual(snapshot['unique'],1)
        self.assertTrue(any(t['state']=='INDETERMINADO' for t in snapshot['tracks']))


class ObservedStorageTests(unittest.TestCase):
    def test_sessions_matches_csv_and_event_identity_dedup(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'stats.db'
            with Statistics(path) as stats:
                match=stats.active_match
                m=ObservedChestManager(match)
                snapshot=stable(m,[observation()])
                stats.record_observed(snapshot)
                self.assertEqual(stats.observed_totals(at_time=.6),{'observados_area':1,'observados_unicos':1})
                event=ChestEvent('open','abierto',1,json.dumps({'observed_track_id':snapshot['tracks'][0]['id'],'observed_match_id':match}))
                self.assertTrue(stats.record(event))
                self.assertFalse(stats.record(ChestEvent('duplicate-new-id','abierto',1,event.evidence)))
                self.assertEqual(stats.totals(True)['total'],1)
                stats.start_match()
                self.assertEqual(stats.observed_totals(at_time=.6)['observados_unicos'],0)
                stats.record_observed(snapshot)  # Inferencia antigua pertenece a la partida anterior.
                self.assertEqual(stats.observed_totals(at_time=.6)['observados_area'],0)
                self.assertEqual(stats.observed_totals(match_id=match,at_time=100)['observados_area'],0)
                stats.checkpoint()
                rows=list(csv.reader(io.StringIO(stats.csv_path.read_text(encoding='utf-8-sig')),delimiter=';'))
                self.assertEqual(rows[0][-4:],['Cofres únicos observados','Cofres abiertos','Cofres destruidos','Total procesados'])
                self.assertEqual(rows[1][-4:],['1','1','0','1'])
                self.assertEqual(rows[2][-4:],['0','0','0','0'])
                self.assertEqual(rows[-1][-4:],['1','1','0','1'])
            with Statistics(path) as second:
                self.assertEqual(second.totals(True)['total'],0)
                self.assertEqual(second.observed_totals()['observados_unicos'],0)
                self.assertEqual(second.db.execute('SELECT COUNT(*) FROM observed_tracks').fetchone()[0],1)
                self.assertEqual(second.totals()['total'],1)

    def test_observed_only_never_creates_action_events(self):
        with tempfile.TemporaryDirectory() as root:
            with Statistics(Path(root)/'s.db') as stats:
                m=ObservedChestManager(stats.active_match)
                snapshot=stable(m,[observation(),observation(.7,'second',descriptor=[0.,1.,0.])])
                stats.record_observed(snapshot)
                stats.record_observed(snapshot)
                self.assertEqual(stats.totals(True),{'abiertos':0,'destruidos':0,'total':0})
                self.assertEqual(stats.db.execute('SELECT COUNT(*) FROM observed_tracks').fetchone()[0],2)
                self.assertEqual(stats.db.execute('SELECT COUNT(*) FROM chest_observations').fetchone()[0],2)

    def test_wrapper_keeps_context_and_does_not_require_a_visual_detection_for_ocr(self):
        backend=MagicMock()
        backend.last_prediction=Prediction(0)
        backend.update.return_value=[]
        wrapper=ObservedDetector(backend,diagnostic=True)
        frame=np.zeros((180,320,3),np.uint8)
        wrapper.set_context(1)
        wrapper.update(frame,1.)
        self.assertEqual(wrapper.last_prediction.visual['observed']['match_id'],1)
        wrapper.set_context(2)
        event=ChestEvent('ocr','abierto',1,'{}')
        backend.update.return_value=[event]
        backend.last_prediction=Prediction(2.)
        events=wrapper.update(frame,2.)
        self.assertEqual(events[0].chest_id,'ocr')
        self.assertEqual(json.loads(events[0].evidence)['observed_match_id'],2)
        self.assertEqual(wrapper.last_prediction.visual['observed']['unique'],0)
        wrapper.close()

    def test_inflight_frame_retains_original_match_context(self):
        started=Event();release=Event()
        class Backend:
            last_prediction=Prediction(0)
            def update(self,frame,timestamp):
                started.set();release.wait(timeout=2)
                self.last_prediction=Prediction(timestamp)
                return []
            def close(self):pass
        inference=AsyncInference(ObservedDetector(Backend()),fps=5)
        frame=np.zeros((90,160,3),np.uint8)
        try:
            inference.update(frame,10.,context=1)
            self.assertTrue(started.wait(timeout=2))
            inference.update(frame,11.,context=2)  # Ocupado: descartar frame, no cambiar contexto del worker.
            release.set();inference.future.result(timeout=2);inference.poll()
            self.assertEqual(inference.last_prediction.visual['observed']['match_id'],1)
            inference.update(frame,12.,context=2)
            inference.future.result(timeout=2);inference.poll()
            self.assertEqual(inference.last_prediction.visual['observed']['match_id'],2)
        finally:
            release.set();inference.close()


class AssociationEvaluationTests(unittest.TestCase):
    def test_overlapping_boxes_use_maximum_one_to_one_matching(self):
        frames=[{'objects':[{'identity':'one','box':[.1,.1,.2,.2]},
                            {'identity':'two','box':[.14,.1,.2,.2]}]}]
        tracks=[{'id':name,'box':box,'visible':True,'identity_confirmed':True} for name,box in
                [('a',[.1,.1,.2,.2]),('b',[.08,.1,.17,.2])]]
        result=association_metrics([{'unique':2,'tracks':tracks}],frames)
        self.assertEqual((result['tp'],result['fp'],result['fn']),(2,0,0))

    def test_metrics_detect_identity_switch_and_duplicate_unique(self):
        box=[.2,.3,.1,.15]
        frames=[{'objects':[{'identity':'real-1','box':box}]} for _ in range(2)]
        predictions=[{'unique':index+1,'tracks':[{'id':identity,'box':box,'visible':True,
                      'identity_confirmed':True,'merged_into':None}]} for index,identity in enumerate(('a','b'))]
        result=association_metrics(predictions,frames)
        self.assertEqual(result['id_switches'],1)
        self.assertEqual(result['duplicate_confirmed_identities'],1)
        self.assertEqual(result['unique_count_error'],1)
        self.assertEqual(result['sampled_observation_precision'],1)

    def test_metrics_count_false_positives_and_missing_identities(self):
        frames=[{'objects':[{'identity':'real','box':[.1,.1,.1,.1]}]}]
        result=association_metrics([{'unique':1,'tracks':[{'id':'wrong','box':[.7,.7,.1,.1],
            'visible':True,'identity_confirmed':True}]}],frames)
        self.assertEqual((result['tp'],result['fp'],result['fn']),(0,1,1))

    def test_real_video_template_requires_explicit_identity_review(self):
        import cv2
        with tempfile.TemporaryDirectory() as root:
            root=Path(root);video=root/'synthetic-test.avi'
            writer=cv2.VideoWriter(str(video),cv2.VideoWriter_fourcc(*'MJPG'),10,(96,64))
            for i in range(10):writer.write(np.zeros((64,96,3),np.uint8))
            writer.release()
            truth=root/'truth.json'
            doc=prepare(video,truth,2)
            self.assertFalse(doc['reviewed_exhaustive'])
            self.assertEqual(len(doc['frames']),2)
            with self.assertRaisesRegex(ValueError,'revisados'):evaluate(video,root/'out.json',truth)


if __name__=='__main__':unittest.main()

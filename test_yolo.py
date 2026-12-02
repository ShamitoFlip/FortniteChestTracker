"""Contratos y seguridad YOLO sin instalar pesos ni inventar métricas sobre Fortnite."""
import argparse
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock,patch
import cv2
import numpy as np
from yolo_dataset import (CLASSES,load,save_annotations,label_text,assign,audit,export,sha256,extract)
from yolo_runtime import check_classes,checkpoint_metadata,publish_checkpoint,object_metrics,runtime,independent_video
from yolo_detector import convert_boxes,YoloObjects,YoloHybridDetector
from train_yolo import train
from evaluate_yolo import evaluate
from visual_detector import build_detector
from indicator_tools import save_json
from storage import Statistics
import main


class DatasetTests(unittest.TestCase):
    def make_item(self,root,doc,key,session='s1',split='train',seed=1,reviewed=False):
        image=Path(root)/'images/pool'/f'{key}.jpg'
        image.parent.mkdir(parents=True,exist_ok=True)
        frame=np.random.default_rng(seed).integers(0,255,(64,96,3),dtype=np.uint8)
        cv2.imwrite(str(image),frame)
        doc['sources'][key]={'session_id':session,'split':split}
        item={'id':key,'source_id':key,'image':image.relative_to(root).as_posix(),
              'label':f'labels/pool/{key}.txt','image_sha256':sha256(image),'dhash':seed*92853489,
              'boxes':[],'reviewed':reviewed}
        doc['images'].append(item)
        save_annotations(root,doc,item,[],reviewed)
        return item

    def test_empty_label_is_not_negative_until_reviewed(self):
        with tempfile.TemporaryDirectory() as root:
            doc=load(root)
            item=self.make_item(root,doc,'a')
            self.assertEqual(audit(root)['negative_frames'],{})
            save_annotations(root,doc,item,[],True)
            self.assertEqual(audit(root)['negative_frames']['train'],1)
            self.assertFalse(audit(root)['ready'])

    def test_edit_clears_review_and_label_bounds_are_checked(self):
        with tempfile.TemporaryDirectory() as root:
            doc=load(root);item=self.make_item(root,doc,'a')
            save_annotations(root,doc,item,[[0,.5,.5,.2,.2]],True)
            self.assertEqual(audit(root)['counts']['train']['chest_closed'],1)
            save_annotations(root,doc,item,[[1,.5,.5,.2,.2]],False)
            self.assertEqual(audit(root)['counts']['train']['chest_open'],0)
            for invalid in ([[4,.5,.5,.2,.2]],[[0,.5,.5,-1,.2]],[[0,.99,.5,.2,.2]],[[0,float('nan'),.5,.2,.2]]):
                with self.assertRaises(ValueError):label_text(invalid)

    def test_assign_moves_whole_session_not_individual_frames(self):
        with tempfile.TemporaryDirectory() as root:
            doc=load(root)
            self.make_item(root,doc,'a',session='same');self.make_item(root,doc,'b',session='same',seed=5)
            assign(root,'same','val')
            self.assertTrue(all(s['split']=='val' for s in load(root)['sources'].values()))

    def test_session_and_near_duplicate_leaks_are_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            doc=load(root)
            self.make_item(root,doc,'a',session='same',split='train',reviewed=True)
            self.make_item(root,doc,'b',session='same',split='val',seed=2,reviewed=True)
            doc['images'][1]['dhash']=doc['images'][0]['dhash']
            save_json(Path(root)/'yolo_manifest.json',doc)
            errors=audit(root)['integrity_errors']
            self.assertTrue(any('sesión' in e for e in errors))
            self.assertTrue(any('casi idénticas' in e for e in errors))

    def test_external_changes_and_export_only_reviewed_frames(self):
        with tempfile.TemporaryDirectory() as root:
            doc=load(root);a=self.make_item(root,doc,'a',reviewed=True)
            self.make_item(root,doc,'b',seed=6)
            export(root)
            self.assertEqual(len((Path(root)/'yolo_train.txt').read_text().splitlines()),1)
            (Path(root)/a['label']).write_text('0 .5 .5 .2 .2\n')
            self.assertTrue(audit(root)['integrity_errors'])

    def test_extract_is_idempotent_and_group_is_immutable(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);video=root/'input.avi'
            writer=cv2.VideoWriter(str(video),cv2.VideoWriter_fourcc(*'MJPG'),10,(96,64))
            self.assertTrue(writer.isOpened())
            for i in range(10):writer.write(np.random.default_rng(i).integers(0,255,(64,96,3),dtype=np.uint8))
            writer.release()
            target=root/'data'
            self.assertGreater(extract(target,[{'video':str(video)}],'synthetic-unit-session',.2),0)
            self.assertEqual(extract(target,[{'video':str(video)}],'synthetic-unit-session',.2),0)
            with self.assertRaises(ValueError):extract(target,[{'video':str(video)}],'different-session',.2)
            self.assertTrue(all(not i['reviewed'] for i in load(target)['images']))

    def test_training_refuses_before_import_or_download(self):
        with tempfile.TemporaryDirectory() as root,patch('train_yolo.runtime') as dependencies:
            with self.assertRaisesRegex(ValueError,'BLOQUEADO'):train(root)
            dependencies.assert_not_called()

    def test_test_set_requires_review_before_runtime(self):
        with tempfile.TemporaryDirectory() as root,patch('evaluate_yolo.runtime') as dependencies:
            with self.assertRaisesRegex(ValueError,'revisados'):evaluate(root,'missing.pt')
            dependencies.assert_not_called()

    def test_unreviewed_session_does_not_satisfy_diversity_guard(self):
        with tempfile.TemporaryDirectory() as root:
            doc=load(root)
            self.make_item(root,doc,'a',session='reviewed-session',reviewed=True)
            self.make_item(root,doc,'b',session='unreviewed-session',seed=6)
            result=audit(root)
            self.assertEqual(result['sessions']['train'],['reviewed-session'])
            self.assertTrue(any('2 sesiones' in reason for reason in result['reasons']))


class RuntimeTests(unittest.TestCase):
    def test_final_events_reject_seen_video_even_with_renamed_session(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);video=root/'unit.bin';video.write_bytes(b'unit-source-not-a-real-video')
            digest=sha256(video);doc=load(root)
            doc['sources'][digest]={'split':'train','session_id':'s1'}
            save_json(root/'yolo_manifest.json',doc)
            metadata={'train_sessions':['s1'],'val_sessions':['s2'],'source_hashes':{'train':[digest],'val':[]}}
            with self.assertRaises(ValueError):independent_video(root,video,metadata)
            doc['sources'][digest]={'split':'test','session_id':'renamed-session'}
            save_json(root/'yolo_manifest.json',doc)
            with self.assertRaises(ValueError):independent_video(root,video,metadata)
            metadata['source_hashes']['train']=[]
            self.assertEqual(independent_video(root,video,metadata)['protocol'],'held_out_session_test')

    def test_generic_coco_and_random_class_maps_rejected(self):
        with self.assertRaises(ValueError):check_classes({0:'person',1:'car'})
        check_classes(dict(enumerate(CLASSES)))
        with self.assertRaises(ValueError):checkpoint_metadata(None)
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'test.pt';path.write_bytes(b'unit-test-not-a-network')
            with self.assertRaises(ValueError):checkpoint_metadata(path)
            publish_checkpoint(path,{'train_sessions':['s1'],'val_sessions':['s2']},1)
            self.assertEqual(checkpoint_metadata(path)['trained_epochs'],1)
            publish_checkpoint(path,{},9)
            self.assertEqual(checkpoint_metadata(path)['trained_epochs'],1)
            path.write_bytes(b'changed')
            with self.assertRaises(ValueError):checkpoint_metadata(path)

    def test_cuda_selection_and_cpu_fallback(self):
        torch=MagicMock();ultralytics=SimpleNamespace(YOLO=object)
        with patch.dict('sys.modules',{'torch':torch,'ultralytics':ultralytics}):
            torch.cuda.is_available.return_value=True
            self.assertEqual(runtime()[2],'0')
            self.assertEqual(runtime('cpu')[2],'cpu')
            torch.cuda.is_available.return_value=False
            self.assertEqual(runtime()[2],'cpu')
            with self.assertRaises(RuntimeError):runtime('cuda')

    def test_boxes_keep_class_identity_and_reject_invalid_numbers(self):
        result=convert_boxes([[10,20,50,60],[0,0,0,10],[0,0,10,10],[0,0,10,10]],
                             [.9,.9,.3,.9],[2,0,0,7],100,100)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['class'],'chest_sound_icon')
        self.assertEqual(result[0]['box'],(.1,.2,.4,.4))
        self.assertEqual(convert_boxes([[0,0,float('nan'),1]],[.9],[0],10,10),[])

    def test_predict_adapter_calls_actual_api_contract_once(self):
        detector=YoloObjects.__new__(YoloObjects)
        detector.torch=MagicMock();detector.device='cpu';detector.imgsz=640;detector.confidence=.5
        boxes=MagicMock()
        boxes.xyxy.detach.return_value.cpu.return_value.tolist.return_value=[[10,20,50,60]]
        boxes.conf.detach.return_value.cpu.return_value.tolist.return_value=[.95]
        boxes.cls.detach.return_value.cpu.return_value.tolist.return_value=[0]
        detector.model=MagicMock()
        detector.model.predict.return_value=[SimpleNamespace(boxes=boxes)]
        self.assertEqual(detector.update(np.zeros((100,100,3),np.uint8))[0]['class'],'chest_closed')
        detector.model.predict.assert_called_once()
        self.assertFalse(detector.model.predict.call_args.kwargs['half'])

    def test_missing_classes_have_no_invented_map(self):
        metric=SimpleNamespace(box=SimpleNamespace(ap_class_index=[0,2],p=[.8,.7],r=[.6,.5],
            ap50=[.7,.6],ap=[.5,.4],mp=.75,mr=.55,map50=.65,map=.45))
        report=object_metrics(metric)
        self.assertIsNone(report['per_class']['chest_open'])
        self.assertEqual(report['per_class']['chest_sound_icon']['map50_95'],.4)

    def test_modes_require_custom_weights_and_parse_independent_fps(self):
        with self.assertRaises(ValueError):build_detector('yolo')
        with patch('sys.argv',['main.py','--detector','hybrid-ai','--model','custom.pt','--ai-infer-fps','4']):
            args=main.arguments()
        self.assertEqual(args.detector,'hybrid-ai')
        self.assertEqual(args.infer_fps,4)


class SyntheticTemporalIntegration(unittest.TestCase):
    """Cajas sintéticas prueban integración; NO son inferencias ni precisión real de YOLO."""
    def backend(self,root):
        cache=SimpleNamespace(detections=[],device='cpu',metadata={'sha256':'synthetic-unit-contract'},model=None)
        cache.update=MagicMock()
        with patch('yolo_detector.YoloObjects',return_value=cache):
            detector=YoloHybridDetector('unused-unit-test',with_ocr=False,template_dir=root,destruction_templates=root)
        return detector,cache

    def test_closed_to_open_counts_once_and_disappearance_never_destroys(self):
        with tempfile.TemporaryDirectory() as root:
            detector,cache=self.backend(root)
            frame=np.zeros((360,640,3),np.uint8)
            events=[]
            try:
                for timestamp,cls in [(0,'chest_closed'),(.3,'chest_closed'),(.6,'chest_closed'),
                                      (.9,'chest_open'),(1.2,'chest_open'),(1.5,'chest_open')]:
                    cache.detections=[{'class':cls,'box':(.5,.3,.15,.2),'score':.98}]
                    events.extend(detector.update(frame,timestamp))
                self.assertEqual(len(events),1)
                self.assertEqual(events[0].kind,'abierto')
                self.assertIn('checkpoint_sha256',json.loads(events[0].evidence)['visual']['ai'])
                cache.detections=[]
                for timestamp in (1.8,2.2,2.6,3.):self.assertEqual(detector.update(frame,timestamp),[])
                self.assertEqual(cache.update.call_count,10)
                with Statistics(Path(root)/'unit.db') as stats:
                    self.assertTrue(stats.record(events[0]))
                    self.assertFalse(stats.record(events[0]))
                    self.assertEqual(stats.totals(True)['total'],1)
            finally:detector.close()

    def test_two_chests_are_not_assigned_one_ambiguous_opening(self):
        with tempfile.TemporaryDirectory() as root:
            detector,cache=self.backend(root)
            frame=np.zeros((360,640,3),np.uint8)
            try:
                for t in range(6):
                    cache.detections=[{'class':'chest_closed' if t<3 else 'chest_open',
                        'box':(x,.3,.12,.18),'score':.98} for x in (.3,.65)]
                    self.assertEqual(detector.update(frame,t*.3),[])
            finally:detector.close()


if __name__=='__main__':unittest.main()

"""Enseñanza con imágenes sintéticas: no entrenamiento, precisión ni pesos reales."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
from threading import Event
import tkinter as tk
import unittest
import sqlite3
from contextlib import closing
from unittest.mock import patch,MagicMock
import numpy as np

from indicator_tools import save_json
from yolo_dataset import load,save_annotations,assign,audit,CLASSES
from live_teaching import TeachingStore,LiveTeacher,TeachingKeys,key_bindings,suggestions,annotation_digest
from yolo_runtime import publish_checkpoint
from model_registry import activate,rollback,resolve_model
from hud_rules import Prediction
import main
from storage import Statistics
from detector import ChestEvent


def pixels(seed=1):return np.random.default_rng(seed).integers(0,255,(120,192,3),dtype=np.uint8)


def seed_existing(root):
    import cv2
    doc=load(root)
    for index in range(3):
        image=Path(root)/f'original-{index}.png';cv2.imwrite(str(image),pixels(80+index))
        item={'id':f'original-{index}','image':image.name,'label':f'labels/pool/{index}.txt','source_id':'original-session',
              'image_sha256':hashlib.sha256(image.read_bytes()).hexdigest(),'dhash':index+888,'boxes':[],
              'reviewed':False,'untouched':'metadata'}
        doc['sources'].setdefault('original-session',{'session_id':'original-session','split':'train'})
        doc['images'].append(item)
        save_annotations(root,doc,item,[[0,.5,.5,.2,.2]],True)
    return copy.deepcopy(load(root))


class TeachingStoreTests(unittest.TestCase):
    def test_capture_preserves_original_rows_and_shares_image_not_object_requests(self):
        with tempfile.TemporaryDirectory() as root:
            original=seed_existing(root);store=TeachingStore(root)
            first=store.capture(pixels(),'chest_closed','run','group',1,{'frame_time':20})
            second=store.capture(pixels(),'chest_closed','run','group',1)
            pending=store.pending()
            self.assertEqual(len(pending),1);self.assertEqual(pending[0]['marks'],2)
            self.assertNotEqual(first,second)
            self.assertEqual(len(list((Path(root)/'teaching/captures').glob('*.png'))),1)
            self.assertEqual(load(root),original)
            row=pending[0]
            stage,requests,proposals,digest=store.review(row['id'],'group')
            self.assertEqual(proposals,[]);self.assertIsNone(digest)
            self.assertEqual(load(stage)['images'][0]['boxes'],[])
            boxes=[[0,.25,.5,.15,.2],[0,.7,.5,.15,.2]]
            identifier=store.approve(row['id'],'group',boxes,digest)
            updated=load(root)
            self.assertEqual(updated['images'][:3],original['images'])
            self.assertEqual(len(updated['images']),4)
            self.assertEqual(updated['images'][-1]['id'],identifier)
            self.assertEqual(updated['images'][-1]['boxes'],boxes)
            self.assertEqual(store.pending(),[])

    def test_undo_pending_and_approved_never_deletes_boxes_or_originals(self):
        with tempfile.TemporaryDirectory() as root:
            original=seed_existing(root);store=TeachingStore(root)
            request=store.capture(pixels(),'chest_closed','run','group',1)
            row=store.pending()[0];boxes=[[0,.5,.5,.2,.2]]
            store.approve(row['id'],'group',boxes,None)
            self.assertEqual(store.undo('run'),request)
            doc=load(root)
            self.assertEqual(doc['images'][:3],original['images'])
            self.assertFalse(doc['images'][-1]['reviewed']);self.assertEqual(doc['images'][-1]['boxes'],boxes)
            self.assertTrue((Path(root)/doc['images'][-1]['label']).is_file())
            self.assertEqual(store.pending(),[])
            request=store.capture(pixels(2),'negative','run','group',2)
            self.assertEqual(store.undo('run'),request)
            self.assertEqual(store.pending(),[])

    def test_negative_and_class_capture_need_explicit_manual_review(self):
        with tempfile.TemporaryDirectory() as root:
            store=TeachingStore(root);store.capture(pixels(),'negative','run','group',None)
            row=store.pending()[0]
            with self.assertRaises(ValueError):store.approve(row['id'],'group',[],None)
            store.approve(row['id'],'group',[],None,allow_negative=True)
            item=load(root)['images'][0]
            self.assertTrue(item['reviewed']);self.assertEqual(item['boxes'],[])
            self.assertEqual((Path(root)/item['label']).read_text(),'')

    def test_destruction_is_separate_event_not_yolo_class_or_counter(self):
        with tempfile.TemporaryDirectory() as root:
            original=seed_existing(root);store=TeachingStore(root)
            request=store.capture(pixels(),'destruction_event','run','group',1)
            row=store.pending()[0]
            self.assertEqual(store.approve_event(row['id'],'group','SOPORTE'),1)
            self.assertEqual(load(root),original)
            event=json.loads((Path(root)/'teaching/events'/f'{request}.json').read_text())
            self.assertEqual(event['kind'],'destruido');self.assertTrue(event['not_a_yolo_class'])
            self.assertFalse(event['used_for_counters'])
            store.undo('run')
            event=json.loads((Path(root)/'teaching/events'/f'{request}.json').read_text())
            self.assertEqual(event['state'],'undone')
            self.assertEqual(load(root),original)

    def test_near_duplicates_need_review_and_distinct_objects_can_be_kept(self):
        with tempfile.TemporaryDirectory() as root:
            store=TeachingStore(root)
            store.capture(pixels(),'chest_closed','run','group',1)
            row=store.pending()[0];store.approve(row['id'],'group',[[0,.2,.5,.1,.2]],None)
            image=pixels();image[0,0,0]^=1
            store.capture(image,'chest_closed','run','group',1)
            row=store.pending()[0]
            with self.assertRaisesRegex(ValueError,'casi idéntica'):
                store.approve(row['id'],'group',[[0,.7,.5,.1,.2]],None)
            store.approve(row['id'],'group',[[0,.7,.5,.1,.2]],None,keep_similar=True)
            self.assertEqual(len(load(root)['images']),2)

    def test_whole_play_session_keeps_same_split_across_matches_and_runs(self):
        with tempfile.TemporaryDirectory() as root:
            store=TeachingStore(root)
            for run,match,seed in [('run1',1,1),('run2',9,2)]:
                store.capture(pixels(seed),'chest_closed',run,'whole-play-session',match)
                row=store.pending()[0];store.approve(row['id'],row['group_id'],[[0,.5,.5,.2,.2]],None)
            assign(root,'whole-play-session','val')
            doc=load(root)
            self.assertEqual(len({i['source_id'] for i in doc['images']}),1)
            self.assertTrue(all(s['split']=='val' for s in doc['sources'].values()))
            self.assertEqual(audit(root)['integrity_errors'],[])

    def test_stale_editor_cannot_overwrite_a_live_example_or_lose_new_rows(self):
        with tempfile.TemporaryDirectory() as root:
            original=seed_existing(root);stale=load(root);other=load(root)
            store=TeachingStore(root);store.capture(pixels(),'chest_closed','run','group',1)
            row=store.pending()[0];store.approve(row['id'],'group',[[0,.5,.5,.2,.2]],None)
            save_annotations(root,stale,stale['images'][0],[[1,.5,.5,.2,.2]],True)
            self.assertEqual(len(load(root)['images']),4)
            self.assertTrue(load(root)['images'][-1].get('teaching'))
            with self.assertRaisesRegex(ValueError,'otra ventana'):
                save_annotations(root,other,other['images'][0],[[2,.5,.5,.2,.2]],True)
            self.assertEqual(load(root)['images'][0]['boxes'][0][0],1)

    def test_review_uses_revision_specific_private_drafts(self):
        with tempfile.TemporaryDirectory() as root:
            store=TeachingStore(root);store.capture(pixels(),'chest_closed','run','group',1)
            row=store.pending()[0];stage,_,_,before=store.review(row['id'],'group')
            store.approve(row['id'],'group',[[0,.5,.5,.2,.2]],before)
            again,_,_,after=store.review(row['id'],'group')
            self.assertNotEqual(stage,again)
            self.assertTrue(stage.exists())
            with self.assertRaises(ValueError):store.approve(row['id'],'group',[[1,.5,.5,.2,.2]],before)


class TeachingControlsTests(unittest.TestCase):
    def test_main_capture_f10_never_changes_historical_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);database=root/'stats.db';dataset=root/'dataset'
            with Statistics(database) as history:history.record(ChestEvent('historical','abierto',1,'{}'))
            with patch('sys.argv',['main.py','--teach','--teach-no-global-keys','--sync-capture',
                    '--detector','off','--database',str(database),'--dataset',str(dataset),'--report-dir',str(root/'reports')]):
                args=main.arguments()
            capture=MagicMock();capture.read.return_value=pixels()
            with patch('main.ScreenCapture') as factory,patch('main.preview.create',return_value=True), \
                    patch('main.preview.safe_alternative',return_value=None),patch('main.preview.is_open',return_value=True), \
                    patch('main.cv2.imshow'),patch('main.cv2.waitKeyEx',return_value=ord('q')), \
                    patch('main.cv2.destroyAllWindows'),patch('main.game_is_foreground',return_value=True), \
                    patch('main.TeachingKeys.poll',return_value=['destruction_event']):
                factory.return_value.__enter__.return_value=capture
                self.assertEqual(main.run(args),0)
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual(db.execute('SELECT kind,COUNT(*) FROM events GROUP BY kind').fetchall(),[('abierto',1)])
                latest=db.execute('SELECT id FROM sessions ORDER BY started_at DESC LIMIT 1').fetchone()[0]
                self.assertEqual(db.execute('SELECT COUNT(*) FROM events WHERE session_id=?',(latest,)).fetchone()[0],0)
            self.assertEqual(len(TeachingStore(dataset).pending()),1)

    def test_mapping_conflicts_and_collect_conflict(self):
        self.assertEqual(key_bindings()['undo'],0x7b)
        with self.assertRaises(ValueError):key_bindings(['chest_closed=F7'])
        self.assertEqual(key_bindings(['undo=F5'])['undo'],0x74)
        with patch('sys.argv',['main.py','--teach','--collect']):
            with self.assertRaises(SystemExit):main.arguments()
        with patch('sys.argv',['main.py','--teach','--teach-no-global-keys','--teach-key','undo=F5']):
            self.assertTrue(main.arguments().teach)

    def test_key_edges_pause_and_no_consumption_or_autorepeat(self):
        keys=TeachingKeys(enabled=False);down=set()
        keys.read_state=lambda key:0x8000 if key in down else 0
        down.add(0x75);self.assertEqual(keys.poll(),['chest_closed']);self.assertEqual(keys.poll(),[])
        down.clear();keys.poll();down.add(0x75);self.assertEqual(keys.poll(),['chest_closed'])
        keys.active=False;down.add(0x78);self.assertEqual(keys.poll(),[])
        keys.active=True;self.assertEqual(keys.poll(),[])
        down.clear();keys.poll()
        self.assertEqual(keys.local(0x750000),'chest_closed');self.assertIsNone(keys.local(0x750000))

    def test_suggestions_are_fresh_matching_proposals_not_approved_labels(self):
        prediction=Prediction(10.)
        prediction.visual={'ai':{'detections':[{'class':'chest_closed','box':[.2,.3,.1,.2],'score':.95}]}}
        result=suggestions(prediction,10.2)
        self.assertEqual(len(result),1);self.assertTrue(result[0]['requires_confirmation'])
        self.assertEqual(result[0]['box'][0],0)
        self.assertEqual(suggestions(prediction,15),[])

    def test_writer_queue_is_bounded_and_drained_on_close(self):
        with tempfile.TemporaryDirectory() as root:
            teacher=LiveTeacher(root,'run',max_pending=1)
            started=Event();release=Event();original=teacher.store.capture
            def slow(*args,**kwargs):
                started.set();release.wait(timeout=2);return original(*args,**kwargs)
            try:
                with patch.object(teacher.store,'capture',side_effect=slow):
                    self.assertTrue(teacher.submit('chest_closed',pixels(),1,10.))
                    self.assertTrue(started.wait(timeout=2))
                    self.assertFalse(teacher.submit('chest_open',pixels(),1,11.))
                    release.set();teacher.close()
                self.assertEqual(len(teacher.store.pending()),1)
                self.assertEqual(teacher.futures,[])
            finally:release.set();teacher.close()


class VersionRegistryTests(unittest.TestCase):
    def model(self,root,name,content):
        model=Path(root)/name;model.write_bytes(content)
        publish_checkpoint(model,{'train_sessions':['train1','train2'],'val_sessions':['val'],'source_hashes':{'train':[],'val':[]}},1)
        report=Path(root)/(name+'.validation.json')
        save_json(report,{'model_sha256':hashlib.sha256(content).hexdigest(),'split':'test','independent_session_test':True,
                         'sessions':['test'],'per_class':{c:{'precision':.95,'recall':.9,'map50_95':.8} for c in CLASSES},
                         'synthetic_unit_fixture_not_real_accuracy':True})
        return model,report

    def test_validation_required_previous_model_preserved_and_rollback(self):
        with tempfile.TemporaryDirectory() as root:
            registry=Path(root)/'registry'
            a,va=self.model(root,'old-best.pt',b'unit-not-network-A')
            b,vb=self.model(root,'new-best.pt',b'unit-not-network-B')
            old_bytes=a.read_bytes();first=activate(a,va,registry)
            second=activate(b,vb,registry)
            self.assertNotEqual(first,second);self.assertEqual(a.read_bytes(),old_bytes)
            self.assertEqual(resolve_model('active',registry),second)
            self.assertEqual(rollback(registry),first)
            self.assertEqual(resolve_model('active',registry),first)
            before=(registry/'registry.json').read_bytes()
            data=json.loads(vb.read_text());data['per_class']['chest_closed']['recall']=.1;save_json(vb,data)
            with self.assertRaises(ValueError):activate(b,vb,registry)
            self.assertEqual((registry/'registry.json').read_bytes(),before)


class TeachingUITests(unittest.TestCase):
    def test_suggestion_requires_click_and_save_then_publishes(self):
        from teach_review import TeachingAnnotator
        with tempfile.TemporaryDirectory() as root:
            store=TeachingStore(root)
            proposal={'box':[0,.5,.5,.2,.2],'score':.96,'requires_confirmation':True}
            store.capture(pixels(),'chest_closed','run','group',1,{'proposals':[proposal]})
            row=store.pending()[0]
            try:window=tk.Tk()
            except tk.TclError as exc:self.skipTest(str(exc))
            try:
                app=TeachingAnnotator(window,store,row['id'],'group')
                window.update();app._render()
                self.assertEqual(app.session.item['boxes'],[])
                self.assertTrue(app.canvas.find_withtag('proposals'))
                self.assertEqual(load(root)['images'],[])
                app.accept_suggestions()
                self.assertEqual(len(app.session.item['boxes']),1)
                self.assertEqual(load(root)['images'],[])
                app.save()
                self.assertEqual(len(load(root)['images']),1)
                self.assertTrue(load(root)['images'][0]['reviewed'])
                app.close()
            finally:
                try:window.destroy()
                except tk.TclError:pass


if __name__=='__main__':unittest.main()

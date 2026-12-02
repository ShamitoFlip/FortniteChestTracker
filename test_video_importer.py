"""Pruebas de importación/revisión. No miden precisión real de detección de cofres."""
import json
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch
import cv2
import numpy as np

from indicator_tools import save_json
from yolo_dataset import load,sha256,save_annotations,CLASSES
from video_dataset import (feature,choose,near,scan,import_folder,session_for,auto_split,
                           summary,discard,save_sequence,ProposalEngine,KIND)
from test_live_teaching import seed_existing
from train_yolo import train


def video(path,seed=1,seconds=2,static=False):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    writer=cv2.VideoWriter(str(path),cv2.VideoWriter_fourcc(*'mp4v'),10,(160,96))
    if not writer.isOpened():raise RuntimeError('El entorno no dispone de codificador mp4v para las pruebas')
    try:
        for i in range(round(seconds*10)):
            frame=np.random.default_rng(seed if static else seed+i).integers(0,255,(96,160,3),dtype=np.uint8)
            writer.write(frame)
    finally:writer.release()
    return path


def silent(*args):pass


class SelectionTests(unittest.TestCase):
    def test_identical_and_near_frames_deduplicate_but_local_object_change_survives(self):
        rng=np.random.default_rng(5);frame=rng.integers(20,220,(96,160,3),dtype=np.uint8)
        a=feature(frame,0,10);a['change']=0
        b=feature(frame.copy(),10,10);b['change']=0
        self.assertTrue(near(a,b))
        changed=frame.copy();changed[25:45,30:50]=255
        c=feature(changed,20,10);c['change']=.1
        self.assertFalse(near(a,c))
        selected=choose([a,b,c],20)
        self.assertEqual(len(selected),2)
        self.assertEqual(len(choose([a,b,c],1)),1)

    def test_scan_static_video_and_limits(self):
        with tempfile.TemporaryDirectory() as directory:
            path=video(Path(directory)/'static.mp4',static=True)
            pool,info=scan(path,.1,4,silent)
            self.assertEqual(len(choose(pool,4)),1)
            self.assertGreater(info['consecutive_duplicates'],0)
            self.assertLessEqual(len(pool),info['candidate_budget'])

    def test_proposals_prioritize_but_do_not_create_truth(self):
        items=[]
        for i in range(3):
            item=feature(np.random.default_rng(i).integers(0,255,(96,160,3),dtype=np.uint8),i,1)
            item.update(change=0,sharpness=0,proposals=[]);items.append(item)
        items[2]['proposals']=[{'box':[0,.5,.5,.2,.2],'requires_confirmation':True}]
        self.assertEqual(choose(items,1)[0]['index'],2)
        self.assertNotIn('boxes',items[2])


class ImportTests(unittest.TestCase):
    def test_incremental_import_hash_renames_and_original_annotations_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);root=base/'data';inbox=base/'input'
            root.mkdir()
            original=seed_existing(root)
            original_files={i['image']:sha256(root/i['image']) for i in original['images']}
            source=video(inbox/'play1'/'a.mp4');digest=sha256(source)
            proposal={'box':[0,.5,.5,.2,.2],'score':.9,'requires_confirmation':True}
            result=import_folder(root,inbox,3,.2,engine=lambda f:[proposal],progress=silent)
            self.assertEqual(len(result['imported']),1);self.assertLessEqual(result['imported'][0]['frames'],3)
            doc=load(root);self.assertEqual(doc['images'][:3],original['images'])
            self.assertEqual(sha256(source),digest)
            for path,before in original_files.items():self.assertEqual(sha256(root/path),before)
            for item in doc['images'][3:]:
                self.assertFalse(item['reviewed']);self.assertEqual(item['boxes'],[])
                self.assertEqual((root/item['label']).read_text(),'')
                self.assertEqual(item['video_import']['proposals'],[proposal])
            before=(root/'yolo_manifest.json').read_bytes()
            source.rename(source.with_name('renamed.mp4'))
            repeated=import_folder(root,inbox,50,.1,engine=lambda f:self.fail('No reprocesar'),progress=silent)
            self.assertEqual(len(repeated['skipped']),1);self.assertEqual(repeated['imported'],[])
            self.assertEqual((root/'yolo_manifest.json').read_bytes(),before)
            self.assertEqual(sha256(source.with_name('renamed.mp4')),digest)

    def test_bad_video_is_not_registered_and_others_continue(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);inbox=base/'input';inbox.mkdir()
            (inbox/'bad.mp4').write_bytes(b'not a video')
            video(inbox/'good.mp4')
            result=import_folder(base/'data',inbox,2,.5,progress=silent)
            self.assertEqual(len(result['errors']),1);self.assertEqual(len(result['imported']),1)
            self.assertEqual(len(load(base/'data')['sources']),1)

    def test_identical_frames_from_different_files_are_omitted_with_session_provenance(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);root=base/'data';inbox=base/'input'
            original=video(inbox/'a'/'clip.mp4',static=True)
            other=inbox/'b'/'copy.mp4';other.parent.mkdir()
            # Contenedor MP4 distinto (átomo free), con exactamente los mismos fotogramas.
            other.write_bytes(original.read_bytes()+b'\x00\x00\x00\x08free')
            self.assertNotEqual(sha256(original),sha256(other))
            report=import_folder(root,inbox,3,.2,progress=silent);doc=load(root)
            self.assertEqual(len(report['imported']),2)
            self.assertEqual(len(doc['images']),1)
            self.assertEqual(summary(root)['exact_duplicates_skipped'],1)
            self.assertEqual(len({s['split'] for s in doc['sources'].values()}),1)
            self.assertTrue(any(s.get('duplicate_references') for s in doc['sources'].values()))

    def test_invalid_configuration_and_no_videos(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory)
            for maximum,interval in [(0,1),(1001,1),(4,float('nan')),(4,.01)]:
                with self.assertRaises(ValueError):import_folder(base/'data',base/'input',maximum,interval)
            result=import_folder(base/'data',base/'input',progress=silent)
            self.assertEqual(result['imported'],[])
            self.assertFalse((base/'data/yolo_manifest.json').exists())

    def test_pending_proposals_never_satisfy_training_audit_or_load_torch(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);video(base/'input'/'clip.mp4')
            import_folder(base/'data',base/'input',2,.5,progress=silent)
            with patch('train_yolo.runtime') as runtime:
                with self.assertRaisesRegex(ValueError,'BLOQUEADO'):train(base/'data')
                runtime.assert_not_called()
            self.assertEqual(summary(base/'data')['boxes_by_class'],dict.fromkeys(CLASSES,0))

    def test_commit_retry_after_interruption_preserves_ids_and_drafts(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);root=base/'data';video(base/'input'/'clip.mp4')
            with patch('video_dataset.auto_split',side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):import_folder(root,base/'input',2,.5,progress=silent)
            doc=load(root);ids=[i['id'] for i in doc['images']]
            self.assertTrue(all(s['split']=='unassigned' for s in doc['sources'].values()))
            result=import_folder(root,base/'input',2,.5,progress=silent)
            self.assertEqual(len(result['skipped']),1)
            self.assertEqual([i['id'] for i in load(root)['images']],ids)
            self.assertTrue(all(s['split']=='train' for s in load(root)['sources'].values()))

    def test_discard_is_reversible_no_file_deletion_and_no_change_to_legacy(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);root=base/'data';root.mkdir();seed_existing(root)
            with self.assertRaises(ValueError):discard(root,'original-0')
            video(base/'input'/'clip.mp4')
            import_folder(root,base/'input',2,.5,progress=silent)
            item=load(root)['images'][-1];doc=load(root)
            save_annotations(root,doc,doc['images'][-1],[[0,.5,.5,.2,.2]],True)
            with self.assertRaises(ValueError):discard(root,item['id'])
            self.assertTrue(load(root)['images'][-1]['reviewed'])
            # Solo los borradores pueden descartarse; lo confirmado queda protegido.
            save_annotations(root,doc,doc['images'][-1],[[0,.5,.5,.2,.2]],False)
            label=(root/item['label']).read_bytes();discard(root,item['id'])
            latest=load(root)['images'][-1]
            self.assertFalse(latest['reviewed']);self.assertTrue(latest['video_import']['discarded'])
            self.assertEqual((root/item['label']).read_bytes(),label)
            self.assertTrue((root/item['image']).exists())
            discard(root,item['id'],False);self.assertFalse(load(root)['images'][-1]['video_import']['discarded'])
            report=summary(root);self.assertEqual(report['images_reviewed'],3)
            self.assertEqual(report['boxes_by_class']['chest_closed'],3)
            self.assertGreater(report['frames_pending'],0)


class SessionTests(unittest.TestCase):
    def test_folder_and_flat_groups_are_conservative(self):
        root=Path.cwd()/'test-input'
        self.assertEqual(session_for(root/'a.mp4',root),'video-inbox')
        self.assertEqual(session_for(root/'b.mp4',root),'video-inbox')
        self.assertEqual(session_for(root/'day1'/'part2'/'c.mp4',root),'video-session:day1')
        self.assertEqual(session_for(root/'day1'/'d.mp4',root),'video-session:day1')
        self.assertEqual(session_for(root/'day2'/'e.mp4',root,'same-session'),'same-session')

    def test_four_independent_sessions_split_whole_and_stay_stable(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);doc=load(root)
            for i in range(8):doc['sources'][str(i)]={'session_id':f'session-{i//2}','source_kind':KIND,'split':'unassigned'}
            save_json(root/'yolo_manifest.json',doc);auto_split(root)
            doc=load(root);splits={}
            for source in doc['sources'].values():splits.setdefault(source['session_id'],set()).add(source['split'])
            self.assertTrue(all(len(v)==1 for v in splits.values()))
            self.assertEqual(sorted(next(iter(v)) for v in splits.values()),['test','train','train','val'])
            before=(root/'yolo_manifest.json').read_bytes();auto_split(root)
            self.assertEqual(before,(root/'yolo_manifest.json').read_bytes())

    def test_near_duplicates_stay_in_same_partition_and_existing_assignments_are_immutable(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);doc=load(root)
            doc['sources']={'old':{'session_id':'old','split':'val'},
                            'new':{'session_id':'new','split':'unassigned','source_kind':KIND}}
            doc['images']=[{'id':'a','source_id':'old','dhash':123}, {'id':'b','source_id':'new','dhash':123}]
            save_json(root/'yolo_manifest.json',doc)
            result=auto_split(root);latest=load(root)
            self.assertEqual(latest['sources']['old'],doc['sources']['old'])
            self.assertEqual(latest['sources']['new']['split'],'val')
            self.assertEqual(result['duplicate_pair_count'],1)

    def test_old_unassigned_reference_prevents_automatic_leak(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);doc=load(root)
            doc['sources']={'old':{'session_id':'old','split':'unassigned'},
                            'new':{'session_id':'new','split':'unassigned','source_kind':KIND}}
            doc['images']=[{'id':'a','source_id':'old','dhash':123}, {'id':'b','source_id':'new','dhash':123}]
            save_json(root/'yolo_manifest.json',doc);before=(root/'yolo_manifest.json').read_bytes()
            self.assertTrue(auto_split(root)['warnings']);self.assertEqual(before,(root/'yolo_manifest.json').read_bytes())

    def test_cross_partition_duplicates_are_reported_without_rewriting_history(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);doc=load(root)
            doc['sources']={'a':{'session_id':'a','split':'train'},'b':{'session_id':'b','split':'test'}}
            doc['images']=[{'id':'x','source_id':'a','dhash':123},{'id':'y','source_id':'b','dhash':123}]
            save_json(root/'yolo_manifest.json',doc);before=(root/'yolo_manifest.json').read_bytes()
            report=auto_split(root)
            self.assertEqual(report['cross_split_pair_count'],1)
            self.assertTrue(report['warnings']);self.assertTrue(report['duplicate_pairs'][0]['cross_split'])
            self.assertEqual((root/'yolo_manifest.json').read_bytes(),before)


class SequenceTests(unittest.TestCase):
    def test_temporal_events_separate_idempotent_and_original_intact(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);root=base/'data';path=video(base/'input'/'play'/'clip.mp4',seconds=3)
            digest=sha256(path);import_folder(root,base/'input',2,.5,progress=silent)
            original=(root/'yolo_manifest.json').read_bytes()
            event=save_sequence(root,digest,1.5,'destruido',.5,.5,'SOPORTE')
            meta=json.loads(event.read_text(encoding='utf-8'))
            self.assertEqual(meta['kind'],'destruido');self.assertEqual(meta['subtype'],'SOPORTE')
            self.assertTrue(meta['not_yolo_object_labels']);self.assertFalse(meta['used_for_counters'])
            self.assertEqual(meta['frames'],10);self.assertTrue(Path(meta['video']).exists())
            self.assertEqual(save_sequence(root,digest,1.5,'destruido',.5,.5,'SOPORTE'),event)
            self.assertEqual((root/'yolo_manifest.json').read_bytes(),original);self.assertEqual(sha256(path),digest)
            for kwargs in ({'at':9,'kind':'abierto'},{'at':1,'kind':'abierto','subtype':'DIRECTA'},
                           {'at':1,'kind':'unknown'},{'at':1,'kind':'destruido','before':float('nan')},
                           {'at':0,'kind':'abierto','before':3,'after':0}):
                with self.assertRaises(ValueError):save_sequence(root,digest,**kwargs)


class ReviewTests(unittest.TestCase):
    def test_real_widgets_thumbnails_suggestions_manual_save_negative_and_playback_close(self):
        from video_review import BatchReview,VideoAnnotator,SegmentPlayer
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);root=base/'data';video(base/'input'/'clip.mp4')
            proposal={'box':[0,.5,.5,.2,.2],'score':.9,'requires_confirmation':True}
            import_folder(root,base/'input',3,.3,engine=lambda f:[proposal],progress=silent)
            try:window=tk.Tk()
            except tk.TclError as exc:self.skipTest(str(exc))
            try:
                batch=BatchReview(window,root);window.update()
                self.assertEqual(len(batch.photos),3);batch.move(1)
                item=batch.item;child=tk.Toplevel(window)
                app=VideoAnnotator(child,root,[i['id'] for i in batch.rows],item['id'],batch.refresh)
                window.update();self.assertEqual(app.session.item['boxes'],[])
                with patch('yolo_annotator.messagebox.showerror') as error:
                    self.assertFalse(app.save());self.assertTrue(error.called)
                app.accept_suggestions();self.assertFalse(load(root)['images'][1]['reviewed'])
                self.assertTrue(app.save());self.assertTrue(load(root)['images'][1]['reviewed'])
                app.navigate(1);app.negative.set(True);self.assertTrue(app.save())
                self.assertEqual(load(root)['images'][2]['boxes'],[])
                app.close()
                player=SegmentPlayer(tk.Toplevel(window),root,item);player.toggle();window.update()
                player.close();self.assertFalse(player.cap.isOpened())
                batch.filter.set('Todas');batch.refresh();batch.select(0);batch.discard(True)
                self.assertTrue(load(root)['images'][0]['video_import']['discarded'])
            finally:
                try:window.destroy()
                except tk.TclError:pass


if __name__=='__main__':unittest.main()

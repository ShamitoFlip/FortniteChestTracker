"""Conflictos reales controlados, reintentos acotados y continuidad de lotes."""
from pathlib import Path
from threading import Event,Thread
from unittest.mock import patch
import unittest
import cv2
import numpy as np
import test_frame_triage as fixtures
from dataset_lock import dataset_lock
from frame_triage import analyze,pending_errors,quality
from indicator_tools import save_json
from yolo_dataset import load,save_annotations

class ConcurrencyTests(unittest.TestCase):
    setUp=fixtures.TriageTests.setUp
    tearDown=fixtures.TriageTests.tearDown
    add=fixtures.TriageTests.add
    rows=fixtures.TriageTests.rows
    assert_preserved=fixtures.TriageTests.assert_preserved

    def run_analysis(self,engine=lambda f:[],**kw):return analyze(self.root,engine,progress=kw.pop('progress',lambda *a:None),**kw)
    def mutate(self,identifier,callback):
        with dataset_lock(self.root):
            doc=load(self.root);row=next(i for i in doc['images'] if i['id']==identifier);callback(row);save_json(self.root/'yolo_manifest.json',doc)

    def test_future_row_changed_after_batch_snapshot_uses_fresh_state(self):
        self.add('first',time=10);self.add('second',time=20)
        sources=load(self.root)['sources'];calls=[]
        def engine(frame):
            calls.append(1)
            if len(calls)==1:self.mutate('second',lambda i:i.update(editor_note='concurrent change'))
            return []
        report=self.run_analysis(engine)
        self.assertEqual(report['processed'],2);self.assertEqual(report['retries'],0);self.assertEqual(report['failed'],0)
        self.assertEqual(self.rows()['second']['editor_note'],'concurrent change');self.assert_preserved(sources)

    def test_real_concurrent_edit_retries_and_preserves_change(self):
        self.add('race');started=Event();edited=Event();calls=[];failures=[]
        def writer():
            try:
                if not started.wait(5):raise AssertionError('engine did not start')
                self.mutate('race',lambda i:i.update(editor_note='must survive'))
            except BaseException as exc:failures.append(exc)
            finally:edited.set()
        thread=Thread(target=writer);thread.start()
        def engine(frame):
            calls.append(1)
            if len(calls)==1:started.set();self.assertTrue(edited.wait(5))
            return []
        try:report=self.run_analysis(engine)
        finally:thread.join(5)
        self.assertEqual(failures,[]);self.assertEqual(len(calls),2)
        self.assertEqual(report['retries'],1);self.assertEqual(report['failed'],0)
        self.assertIn('editor_note',report['conflicts'][0]['changed_fields'])
        self.assertEqual(self.rows()['race']['editor_note'],'must survive')

    def test_repeated_conflicts_are_bounded_journaled_and_other_images_continue(self):
        self.add('unstable',time=10);self.add('next',time=20);calls=[]
        def engine(frame):
            calls.append(1)
            if len(calls)<=3:self.mutate('unstable',lambda i:i.update(external_revision=len(calls)))
            return []
        report=self.run_analysis(engine,max_retries=2,discard_invalid=True)
        self.assertEqual(len(calls),4);self.assertEqual(report['processed'],1);self.assertEqual(report['failed'],1);self.assertEqual(report['retries'],2)
        row=self.rows()['unstable'];self.assertNotIn('triage',row['video_import']);self.assertFalse(row['reviewed']);self.assertFalse(row['video_import']['discarded'])
        self.assertEqual(pending_errors(self.root)['unstable']['attempts'],3)
        again=self.run_analysis(retry_errors_only=True)
        self.assertEqual(again['processed'],1);self.assertEqual(again['failed'],0);self.assertEqual(pending_errors(self.root),{})

    def test_rejection_during_inference_survives_retry(self):
        proposal=dict(box=[0,.5,.5,.2,.2],score=.9,source='reference')
        self.add('rejected',proposals=[proposal]);calls=[]
        def engine(frame):
            calls.append(1)
            if len(calls)==1:self.mutate('rejected',lambda i:i['video_import']['proposals'][0].update(state='rejected'))
            return [dict(proposal)]
        report=self.run_analysis(engine)
        self.assertEqual(report['retries'],1)
        self.assertEqual(self.rows()['rejected']['video_import']['proposals'][0]['state'],'rejected')
        self.assertFalse(self.rows()['rejected']['reviewed'])

    def test_manual_confirmation_during_inference_is_not_overwritten(self):
        self.add('reviewed');confirmed=[]
        def engine(frame):
            doc=load(self.root);row=next(i for i in doc['images'] if i['id']=='reviewed')
            save_annotations(self.root,doc,row,[[1,.5,.5,.2,.2]],True)
            confirmed.append(self.rows()['reviewed']);return []
        report=self.run_analysis(engine)
        self.assertEqual(report['concurrent_skipped'],1);self.assertEqual(report['processed'],0)
        self.assertEqual(self.rows()['reviewed'],confirmed[0])

    def test_physical_file_change_during_inference_is_detected_without_discard(self):
        self.add('file');calls=[]
        def engine(frame):
            calls.append(1);(self.root/'file.png').write_bytes(b'external replacement');return []
        report=self.run_analysis(engine,discard_invalid=True)
        self.assertEqual(len(calls),1);self.assertEqual(report['failed'],1)
        self.assertEqual(report['conflicts'][0]['kind'],'image_file_conflict')
        self.assertNotIn('triage',self.rows()['file']['video_import'])
        self.assertFalse(self.rows()['file']['video_import']['discarded']);self.assertFalse(self.rows()['file']['reviewed'])
        self.assertEqual((self.root/'file.png').read_bytes(),b'external replacement')

    def test_file_disappearing_during_inference_stays_pending_on_future_runs(self):
        self.add('missing')
        def engine(frame):
            (self.root/'missing.png').unlink();return []
        first=self.run_analysis(engine,discard_invalid=True)
        self.assertEqual(first['failed'],1)
        self.assertFalse(self.rows()['missing']['video_import']['discarded'])
        second=self.run_analysis(discard_invalid=True,retry_errors_only=True)
        self.assertEqual(second['failed'],1)
        self.assertNotIn('triage',self.rows()['missing']['video_import'])
        self.assertFalse(self.rows()['missing']['reviewed'])

    def test_manifest_lock_contention_retries_and_keeps_other_writer_changes(self):
        self.add('busy');release=Event();locked=Event();calls=[]
        def writer():
            with dataset_lock(self.root):
                doc=load(self.root);doc['external_writer']='preserved';save_json(self.root/'yolo_manifest.json',doc)
                locked.set();release.wait(5)
        thread=Thread(target=writer)
        def engine(frame):
            calls.append(1)
            if len(calls)==1:thread.start();self.assertTrue(locked.wait(5))
            return []
        def progress(message):
            if message.startswith('Reintento'):release.set();thread.join(5)
        try:report=self.run_analysis(engine,progress=progress)
        finally:release.set();thread.join(5)
        self.assertEqual(report['processed'],1);self.assertEqual(report['retries'],1)
        self.assertEqual(load(self.root)['external_writer'],'preserved')

    def test_second_classifier_is_excluded_without_blocking_review(self):
        self.add('single');started=Event();release=Event();reports=[];failures=[]
        def engine(frame):started.set();release.wait(5);return []
        def worker():
            try:reports.append(self.run_analysis(engine))
            except BaseException as exc:failures.append(exc)
        thread=Thread(target=worker);thread.start()
        try:
            self.assertTrue(started.wait(5))
            with self.assertRaisesRegex(RuntimeError,'Otra clasificación'):self.run_analysis()
            self.mutate('single',lambda i:i.update(review_window_note='allowed'))
        finally:release.set();thread.join(10)
        self.assertEqual(failures,[]);self.assertEqual(reports[0]['processed'],1)
        self.assertEqual(self.rows()['single']['review_window_note'],'allowed')

    def test_error_journal_survives_keyboard_interrupt_before_final_report(self):
        self.add('failed',time=10);self.add('interrupt',time=20);calls=[]
        def engine(frame):
            calls.append(1)
            if len(calls)==1:raise ValueError('unreadable detector result')
            raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):self.run_analysis(engine)
        self.assertIn('failed',pending_errors(self.root))
        report=self.run_analysis(retry_errors_only=True)
        self.assertEqual(report['processed'],1);self.assertEqual(report['pending_errors'],0)
        self.assertNotIn('triage',self.rows()['interrupt']['video_import'])

    def test_hundreds_of_images_and_resume_do_not_repeat_detector(self):
        for n in range(220):
            image=np.random.default_rng(n).integers(10,245,(32,48,3),dtype=np.uint8)
            self.add(f'frame{n:03d}',time=n*10,image=image)
        sources=load(self.root)['sources'];calls=[]
        first=self.run_analysis(lambda f:calls.append(1) or [])
        self.assertEqual(first['processed'],220);self.assertEqual(first['failed'],0)
        second=self.run_analysis(lambda f:self.fail('Completed frames should be reused'))
        self.assertEqual(second['resumed_skipped'],220);self.assertEqual(second['failed'],0)
        self.assertEqual(len(calls),220);self.assert_preserved(sources)
        self.assertTrue(all(not i.get('reviewed') for i in self.rows().values() if 'video_import' in i))

    def test_error_resolved_by_manual_review_is_omitted_without_overwriting_it(self):
        self.add('resolved')
        def fail(frame):raise ValueError('temporary detector failure')
        self.assertEqual(self.run_analysis(fail)['failed'],1)
        doc=load(self.root);row=next(i for i in doc['images'] if i['id']=='resolved')
        save_annotations(self.root,doc,row,[[0,.5,.5,.2,.2]],True)
        reviewed=self.rows()['resolved']
        report=self.run_analysis(lambda f:self.fail('Reviewed images must not be inferred'),retry_errors_only=True)
        self.assertEqual(report['concurrent_skipped'],1);self.assertEqual(report['pending_errors'],0)
        self.assertEqual(self.rows()['resolved'],reviewed)

if __name__=='__main__':unittest.main()

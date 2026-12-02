"""Regresión de sesiones, partidas, CSV y recuperación; no mide precisión de Fortnite."""
import csv
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import time
from contextlib import closing
from detector import ChestEvent
from storage import Statistics
from session_report import recover
from report_stats import report
from hybrid_detector import HybridStateMachine
from chest_indicator import IndicatorTracker


class SessionReports(unittest.TestCase):
    def test_two_sessions_matches_duplicates_and_excel_csv(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/'stats.db'
            with Statistics(path) as first:
                self.assertEqual(first.totals(True)['total'],0)
                event = ChestEvent('a','abierto',1,json.dumps({'origin':'vision'}))
                self.assertTrue(first.record(event))
                first.start_match()
                self.assertFalse(first.record(event))
                self.assertTrue(first.record(ChestEvent('b','destruido',1,'{}')))
                csv_path = first.csv_path
            raw = csv_path.read_bytes()
            self.assertTrue(raw.startswith(b'\xef\xbb\xbf'))
            rows = list(csv.reader(io.StringIO(raw.decode('utf-8-sig')),delimiter=';'))
            self.assertEqual(rows[1][-3:],['1','0','1'])
            self.assertEqual(rows[2][-3:],['0','1','1'])
            self.assertEqual(rows[-1],['TOTAL','','','','0','1','1','2'])
            with Statistics(path) as second:
                self.assertNotEqual(first.session_id,second.session_id)
                self.assertEqual(second.totals(True),{'abiertos':0,'destruidos':0,'total':0})
                self.assertEqual(second.totals()['total'],2)
                self.assertNotIn('accumulated',report(second.db))
                self.assertEqual(report(second.db)['session_counts']['total'],0)
                self.assertIn('accumulated',report(second.db,True))
            self.assertIn('TOTAL;;;;0;0;0',second.csv_path.read_text(encoding='utf-8-sig'))

    def test_recovery_rebuilds_committed_events_without_inventing_end(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/'s.db'
            stats = Statistics(path)
            stats.record(ChestEvent('saved','abierto',1,'{}'))
            sid = stats.session_id
            stats.db.close()  # Simular fin abrupto, sin close/finally.
            self.assertEqual(recover(path),[str(stats.csv_path)])
            self.assertIn('TOTAL;;;;0;1;0;1',stats.csv_path.read_text(encoding='utf-8-sig'))
            with closing(sqlite3.connect(path)) as db:
                self.assertIsNone(db.execute('SELECT ended_at FROM sessions WHERE id=?',(sid,)).fetchone()[0])
                self.assertEqual(db.execute('SELECT status FROM tracker_runs').fetchone()[0],'interrupted')
            self.assertEqual(recover(path),[])

    def test_periodic_snapshot_and_close_are_idempotent(self):
        with tempfile.TemporaryDirectory() as root:
            stats = Statistics(Path(root)/'s.db')
            stats.record(ChestEvent('a','abierto',1,'{}'))
            stats.checkpoint()
            self.assertIn('TOTAL;;;;0;1;0;1',stats.csv_path.read_text(encoding='utf-8-sig'))
            stats.end_match()
            stats.close()
            stats.close()

    def test_delayed_inference_stays_in_original_match(self):
        with tempfile.TemporaryDirectory() as root:
            with Statistics(Path(root)/'s.db') as stats:
                captured = time.perf_counter()
                first = stats.active_match
                stats.start_match()
                stats.record(ChestEvent('delayed','abierto',1,json.dumps({'timestamp':captured})))
                self.assertEqual(stats.db.execute('SELECT match_id FROM event_matches').fetchone()[0],first)


class VisualOnly(unittest.TestCase):
    def observation(self):
        return {'timestamp':3.,'camera_motion':False,'physical':{'tracks':[
            {'id':'physical-1','stable':True,'visible':True,'uncertain':False,'score':.95,
             'physical_state':'open','transition':{'closed_at':1.,'open_at':2.5}}]}}

    def test_visual_transition_without_ocr_and_single_use(self):
        machine = HybridStateMachine()
        observation = self.observation()
        self.assertIsNotNone(machine.visual_opening(observation))
        self.assertIsNone(machine.visual_opening(observation))

    def test_ambiguous_camera_missing_transition_and_open_only_rejected(self):
        for mode in ['camera','ambiguous','missing','lost','uncertain','weak','stale']:
            with self.subTest(mode=mode):
                obs = self.observation()
                track = obs['physical']['tracks'][0]
                if mode=='camera': obs['camera_motion']=True
                if mode=='ambiguous': obs['physical']['tracks'].append(dict(track,id='other'))
                if mode=='missing': track['transition']=None
                if mode=='lost': track['visible']=False
                if mode=='uncertain': track['uncertain']=True
                if mode=='weak': track['score']=.6
                if mode=='stale': obs['timestamp']=8
                self.assertIsNone(HybridStateMachine().visual_opening(obs))

    def test_ocr_and_visual_are_one_event(self):
        machine = HybridStateMachine()
        machine.openings.append((2.6,'ocr-event'))
        self.assertIsNone(machine.visual_opening(self.observation()))

    def test_one_second_inference_stabilizes_but_flickers_do_not(self):
        tracker = IndicatorTracker()
        detection = {'box':(.5,.3,.04,.06),'score':.95}
        for time in [0,1,2]:
            tracks,_ = tracker.update([detection],time)
        self.assertTrue(tracks[0]['stable'])


if __name__ == '__main__':
    unittest.main()

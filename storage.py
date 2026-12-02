"""Sesiones y eventos confirmados en SQLite (biblioteca estándar)."""
import sqlite3
import json
import time
from datetime import datetime, timezone
from uuid import uuid4
from pathlib import Path
from session_report import SCHEMA, export_session


def now():
    return datetime.now(timezone.utc).isoformat()


class Statistics:
    def __init__(self, path, report_dir=None):
        self.db = sqlite3.connect(path)
        self.session_id = uuid4().hex
        self.closed = False
        self.active_match = None
        self.match_intervals = []
        self._observed_saved = {}
        self._observed_latest = {}
        self.report_dir = Path(report_dir) if report_dir else Path(path).resolve().parent / 'reportes'
        self.csv_path = (self.report_dir / f'tracker_{datetime.now():%Y-%m-%d_%H-%M-%S_%f}.csv').resolve()
        try:
            self.db.executescript('''
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, started_at TEXT NOT NULL, ended_at TEXT);
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id),
                    chest_id TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('abierto','destruido')),
                    confidence REAL NOT NULL, evidence TEXT NOT NULL, created_at TEXT NOT NULL,
                    UNIQUE(session_id, chest_id));
                CREATE TABLE IF NOT EXISTS predictions (
                    id INTEGER PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id),
                    frame_time REAL NOT NULL, backend TEXT NOT NULL, label TEXT NOT NULL,
                    confidence REAL NOT NULL, confidence_type TEXT NOT NULL,
                    reason TEXT NOT NULL, accepted INTEGER NOT NULL, text TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS candidate_transitions (
                    id INTEGER PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id),
                    frame_time REAL NOT NULL, candidate_id TEXT NOT NULL,
                    state TEXT NOT NULL, reason TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS indicator_tracks (
                    session_id TEXT NOT NULL, track_id TEXT NOT NULL, first_seen REAL NOT NULL,
                    last_seen REAL NOT NULL, state TEXT NOT NULL, detail_json TEXT NOT NULL,
                    PRIMARY KEY(session_id,track_id));
                CREATE TABLE IF NOT EXISTS hybrid_cases (
                    session_id TEXT NOT NULL, track_id TEXT NOT NULL, state TEXT NOT NULL,
                    reason TEXT NOT NULL, detail_json TEXT NOT NULL,
                    PRIMARY KEY(session_id,track_id));
                CREATE TABLE IF NOT EXISTS visual_transitions (
                    id INTEGER PRIMARY KEY, session_id TEXT NOT NULL, frame_time REAL NOT NULL,
                    track_id TEXT NOT NULL, state TEXT NOT NULL, detail_json TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS physical_tracks (
                    session_id TEXT NOT NULL, track_id TEXT NOT NULL, first_seen REAL NOT NULL,
                    last_seen REAL NOT NULL, state TEXT NOT NULL, detail_json TEXT NOT NULL,
                    PRIMARY KEY(session_id,track_id));
            ''')
            self.db.execute('INSERT INTO sessions(id, started_at) VALUES (?, ?)',
                            (self.session_id, now()))
            self.db.executescript(SCHEMA)
            self.db.execute('INSERT INTO tracker_runs VALUES (?,?,?)',
                            (self.session_id, str(self.csv_path), 'active'))
            self.db.commit()
            # Segmento inicial declarado; no se pretende detectar el lobby ni el fin real.
            self.start_match()
            self.checkpoint()
        except BaseException:
            self.db.close()
            raise

    def record(self, event):
        if self.db.execute('SELECT 1 FROM events WHERE session_id=? AND chest_id=?',
                           (self.session_id,event.chest_id)).fetchone():
            return False
        try:
            evidence = json.loads(event.evidence)
        except (ValueError, TypeError):
            evidence = {}
        if not isinstance(evidence, dict):
            evidence = {}
        stamp = evidence.get('timestamp')
        observed_id=evidence.get('observed_track_id')
        observed_match=evidence.get('observed_match_id')
        target = None
        if isinstance(stamp,(float,int)):
            target = next((identifier for identifier,start,end in reversed(self.match_intervals)
                           if start <= stamp and (end is None or stamp < end)),None)
        if observed_match is not None and self.db.execute('SELECT 1 FROM matches WHERE id=? AND session_id=?',
                                                         (observed_match,self.session_id)).fetchone():
            target=observed_match
        elif observed_match is not None:
            observed_id=None  # Un replay de otra sesión no vincula identidades ajenas.
        if observed_id and target is not None:
            if self.db.execute('SELECT 1 FROM observed_event_links WHERE session_id=? AND match_id=? AND track_id=?',
                               (self.session_id,target,observed_id)).fetchone():
                return False
        with self.db:
            if self.active_match is None and target is None:
                # Los eventos fuera de partida quedan en un segmento explícito, nunca se pierden.
                self.start_match()
            cursor = self.db.execute('''INSERT INTO events
                (session_id,chest_id,kind,confidence,evidence,created_at)
                VALUES (?,?,?,?,?,?) ON CONFLICT(session_id,chest_id) DO NOTHING''',
                (self.session_id, event.chest_id, event.kind, event.confidence, event.evidence, now()))
            if cursor.rowcount == 1:
                origin = evidence.get('origin') or ('combinada' if evidence.get('corroboration') else 'ocr')
                self.db.execute('INSERT INTO event_matches VALUES (?,?,?)',
                                (cursor.lastrowid,target or self.active_match,origin))
                if observed_id:
                    self.db.execute('INSERT INTO observed_event_links VALUES (?,?,?,?)',
                        (cursor.lastrowid,self.session_id,target or self.active_match,observed_id))
                if event.kind=='destruido' and evidence.get('subtype') in ('DIRECTA','CONTENEDOR','SOPORTE'):
                    self.db.execute('INSERT INTO event_details VALUES (?,?,?)',
                                    (cursor.lastrowid,evidence['subtype'],evidence.get('track_id',event.chest_id)))
        return cursor.rowcount == 1

    def record_observed(self, snapshot):
        match_id=snapshot.get('match_id')
        if match_id is None or not self.db.execute('SELECT 1 FROM matches WHERE id=? AND session_id=?',
                                                  (match_id,self.session_id)).fetchone():
            return
        pending={}
        with self.db:
            for track in snapshot.get('tracks',[]):
                details=json.dumps(track,ensure_ascii=False,sort_keys=True)
                key=(match_id,track['id'])
                if self._observed_saved.get(key)!=details:
                    self.db.execute('''INSERT INTO observed_tracks VALUES (?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(session_id,match_id,track_id) DO UPDATE SET last_seen=excluded.last_seen,
                        state=excluded.state,identity_confirmed=excluded.identity_confirmed,
                        merged_into=excluded.merged_into,details_json=excluded.details_json''',
                        (self.session_id,match_id,track['id'],track['first_seen'],track['last_seen'],track['state'],
                         int(track['identity_confirmed']),track.get('merged_into'),details))
                    pending[key]=details
                if track.get('visible'):
                    self.db.execute('''INSERT OR IGNORE INTO chest_observations
                        (session_id,match_id,track_id,frame_time,details_json) VALUES (?,?,?,?,?)''',
                        (self.session_id,match_id,track['id'],snapshot['timestamp'],details))
            for item in snapshot.get('diagnostics',[]):
                self.db.execute('INSERT INTO observed_associations(session_id,match_id,frame_time,details_json) VALUES (?,?,?,?)',
                    (self.session_id,match_id,snapshot['timestamp'],json.dumps(item,ensure_ascii=False)))
        self._observed_saved.update(pending)
        self._observed_latest[match_id]=snapshot

    def observed_totals(self, match_id=None, at_time=None):
        match_id=self.active_match if match_id is None else match_id
        at_time=time.perf_counter() if at_time is None else at_time
        cached=self._observed_latest.get(match_id)
        if cached is None:
            rows=self.db.execute('SELECT details_json FROM observed_tracks WHERE session_id=? AND match_id=?',
                                 (self.session_id,match_id)).fetchall()
            tracks=[json.loads(row[0]) for row in rows]
        else:
            tracks=cached['tracks']
        return {'observados_area':sum(bool(t.get('in_area')) and at_time<=t.get('area_until',-1) for t in tracks),
                'observados_unicos':sum(t['identity_confirmed'] and not t.get('merged_into') for t in tracks)}

    def start_match(self):
        self.end_match('manual_next')
        number = self.db.execute('SELECT COUNT(*)+1 FROM matches WHERE session_id=?', (self.session_id,)).fetchone()[0]
        with self.db:
            self.active_match = self.db.execute('INSERT INTO matches(session_id,number,started_at) VALUES (?,?,?)',
                                               (self.session_id,number,now())).lastrowid
        self.match_intervals.append([self.active_match,time.perf_counter(),None])
        return number

    def end_match(self, reason='manual'):
        if self.active_match is not None:
            with self.db:
                self.db.execute('UPDATE matches SET ended_at=?,end_reason=? WHERE id=?',
                                (now(),reason,self.active_match))
            self.active_match = None
            self.match_intervals[-1][2] = time.perf_counter()

    def checkpoint(self):
        self.db.commit()
        return export_session(self.db,self.session_id,self.csv_path)

    def record_prediction(self, prediction, backend):
        with self.db:
            self.db.execute('''INSERT INTO predictions
                (session_id,frame_time,backend,label,confidence,confidence_type,reason,accepted,text)
                VALUES (?,?,?,?,?,?,?,?,?)''',
                (self.session_id, prediction.timestamp, backend, prediction.label,
                 prediction.confidence, prediction.confidence_type, prediction.reason,
                 int(prediction.accepted), prediction.text))
            for transition in getattr(prediction, 'transitions', []):
                self.db.execute('''INSERT INTO candidate_transitions
                    (session_id,frame_time,candidate_id,state,reason) VALUES (?,?,?,?,?)''',
                    (self.session_id, prediction.timestamp, transition['candidate_id'],
                     transition['state'], transition['reason']))
            visual=getattr(prediction,'visual',{})
            if visual:
                diagnostic = {'indicator_enabled':visual.get('enabled'), 'indicator_status':visual.get('status'),
                    'detections':len(visual.get('detections',[])), 'tracks':len(visual.get('tracks',[])),
                    'stable':sum(t.get('stable',False) for t in visual.get('tracks',[])),
                    'camera_motion':visual.get('camera_motion'),
                    'physical_status':visual.get('physical',{}).get('status'),
                    'physical_tracks':len(visual.get('physical',{}).get('tracks',[])),
                    'destruction':visual.get('destruction',{}),'ai':visual.get('ai',{})}
                self.db.execute('INSERT INTO visual_diagnostics(session_id,frame_time,detail_json) VALUES (?,?,?)',
                                (self.session_id,prediction.timestamp,json.dumps(diagnostic,ensure_ascii=False)))
            for track in visual.get('tracks',[]):
                self.db.execute('''INSERT INTO indicator_tracks VALUES (?,?,?,?,?,?)
                    ON CONFLICT(session_id,track_id) DO UPDATE SET last_seen=excluded.last_seen,
                    state=excluded.state,detail_json=excluded.detail_json''',
                    (self.session_id,track['id'],track['first_seen'],track['last_seen'],
                     track['state'],json.dumps(track,ensure_ascii=False)))
            for case in visual.get('case_updates',[]):
                details=json.dumps(case,ensure_ascii=False)
                self.db.execute('''INSERT INTO hybrid_cases VALUES (?,?,?,?,?)
                    ON CONFLICT(session_id,track_id) DO UPDATE SET state=excluded.state,
                    reason=excluded.reason,detail_json=excluded.detail_json''',
                    (self.session_id,case['track_id'],case['state'],case['reason'],details))
                self.db.execute('INSERT INTO visual_transitions(session_id,frame_time,track_id,state,detail_json) VALUES (?,?,?,?,?)',
                                (self.session_id,prediction.timestamp,case['track_id'],case['state'],details))
            for transition in visual.get('transitions',[]):
                self.db.execute('INSERT INTO visual_transitions(session_id,frame_time,track_id,state,detail_json) VALUES (?,?,?,?,?)',
                    (self.session_id,prediction.timestamp,transition['track_id'],transition['state'],
                     json.dumps(transition,ensure_ascii=False)))
            for track in visual.get('physical',{}).get('tracks',[]):
                self.db.execute('''INSERT INTO physical_tracks VALUES (?,?,?,?,?,?)
                    ON CONFLICT(session_id,track_id) DO UPDATE SET last_seen=excluded.last_seen,
                    state=excluded.state,detail_json=excluded.detail_json''',
                    (self.session_id,track['id'],track['first_seen'],track['last_seen'],track['physical_state'],
                     json.dumps(track,ensure_ascii=False)))
            for transition in visual.get('physical',{}).get('transitions',[]):
                self.db.execute('INSERT INTO visual_transitions(session_id,frame_time,track_id,state,detail_json) VALUES (?,?,?,?,?)',
                    (self.session_id,prediction.timestamp,transition['track_id'],transition['state'],
                     json.dumps(transition,ensure_ascii=False)))

    def hybrid_totals(self,session_only=False):
        query="SELECT COUNT(*) FROM hybrid_cases WHERE state='indeterminado'"
        params=()
        if session_only:
            query+=' AND session_id=?'
            params=(self.session_id,)
        return {'indeterminados':self.db.execute(query,params).fetchone()[0]}

    def totals(self, session_only=False):
        query = 'SELECT kind, COUNT(*) FROM events'
        params = ()
        if session_only:
            query += ' WHERE session_id=?'
            params = (self.session_id,)
        counts = dict(self.db.execute(query + ' GROUP BY kind', params))
        opened, destroyed = counts.get('abierto', 0), counts.get('destruido', 0)
        return {'abiertos': opened, 'destruidos': destroyed, 'total': opened + destroyed}

    def close(self):
        if self.closed:
            return
        try:
            self.end_match('tracker_shutdown')
            with self.db:
                self.db.execute('UPDATE sessions SET ended_at=? WHERE id=?', (now(), self.session_id))
            self.checkpoint()
            with self.db:
                self.db.execute("UPDATE tracker_runs SET status='closed' WHERE session_id=?", (self.session_id,))
            print(f'CSV de esta sesión: {self.csv_path}', flush=True)
        finally:
            self.closed = True
            self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

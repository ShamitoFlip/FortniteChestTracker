"""Partidas declaradas por el usuario, instantáneas y recuperación sin tocar el historial."""
import csv
from datetime import datetime
from pathlib import Path
import os
import sqlite3
from contextlib import closing

SCHEMA = '''
CREATE TABLE IF NOT EXISTS tracker_runs(session_id TEXT PRIMARY KEY, csv_path TEXT NOT NULL, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS matches(id INTEGER PRIMARY KEY, session_id TEXT NOT NULL,
 number INTEGER NOT NULL, started_at TEXT NOT NULL, ended_at TEXT, end_reason TEXT);
CREATE TABLE IF NOT EXISTS event_matches(event_id INTEGER PRIMARY KEY, match_id INTEGER NOT NULL, origin TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS visual_diagnostics(id INTEGER PRIMARY KEY, session_id TEXT NOT NULL, frame_time REAL, detail_json TEXT);
CREATE TABLE IF NOT EXISTS event_details(event_id INTEGER PRIMARY KEY, subtype TEXT CHECK(subtype IN ('DIRECTA','CONTENEDOR','SOPORTE')), track_id TEXT);
CREATE TABLE IF NOT EXISTS observed_tracks(session_id TEXT NOT NULL, match_id INTEGER NOT NULL,
 track_id TEXT NOT NULL, first_seen REAL NOT NULL, last_seen REAL NOT NULL, state TEXT NOT NULL,
 identity_confirmed INTEGER NOT NULL, merged_into TEXT, details_json TEXT NOT NULL,
 PRIMARY KEY(session_id,match_id,track_id));
CREATE TABLE IF NOT EXISTS chest_observations(id INTEGER PRIMARY KEY, session_id TEXT NOT NULL,
 match_id INTEGER NOT NULL, track_id TEXT NOT NULL, frame_time REAL NOT NULL, details_json TEXT NOT NULL,
 UNIQUE(session_id,match_id,track_id,frame_time));
CREATE TABLE IF NOT EXISTS observed_associations(id INTEGER PRIMARY KEY, session_id TEXT NOT NULL,
 match_id INTEGER NOT NULL, frame_time REAL NOT NULL, details_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS observed_event_links(event_id INTEGER UNIQUE NOT NULL,
 session_id TEXT NOT NULL, match_id INTEGER NOT NULL, track_id TEXT NOT NULL,
 PRIMARY KEY(session_id,match_id,track_id));
'''


def export_session(db, session_id, path):
    """Reemplazo atómico: el último CSV completo sobrevive a una escritura interrumpida."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = db.execute('''SELECT m.number,m.started_at,m.ended_at,
        SUM(CASE WHEN e.kind='abierto' THEN 1 ELSE 0 END),
        SUM(CASE WHEN e.kind='destruido' THEN 1 ELSE 0 END)
        FROM matches m LEFT JOIN event_matches x ON x.match_id=m.id
        LEFT JOIN events e ON e.id=x.event_id AND e.session_id=m.session_id
        WHERE m.session_id=? GROUP BY m.id ORDER BY m.number''', (session_id,)).fetchall()
    temporary = path.with_suffix('.csv.tmp')
    opened = destroyed = observed = 0
    has_observed=db.execute("SELECT 1 FROM sqlite_master WHERE name='observed_tracks'").fetchone()
    with temporary.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream, delimiter=';')
        writer.writerow(['Partida','Fecha','Hora inicio','Hora fin','Cofres únicos observados','Cofres abiertos','Cofres destruidos','Total procesados'])
        for number, start, end, a, d in rows:
            unique=db.execute('''SELECT COUNT(*) FROM observed_tracks t JOIN matches m ON m.id=t.match_id
                WHERE t.session_id=? AND m.number=? AND m.session_id=? AND t.identity_confirmed=1
                AND t.merged_into IS NULL''',(session_id,number,session_id)).fetchone()[0] if has_observed else 0
            start = datetime.fromisoformat(start).astimezone()
            end = datetime.fromisoformat(end).astimezone() if end else None
            writer.writerow([number,start.strftime('%Y-%m-%d'),start.strftime('%H:%M:%S'),
                             end.strftime('%H:%M:%S') if end else '',unique,a,d,a+d])
            opened += a
            destroyed += d
            observed += unique
        writer.writerow(['TOTAL','','','',observed,opened,destroyed,opened+destroyed])
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    return path


def recover(database):
    """Reconstruye instantáneas de ejecuciones interrumpidas; no inventa hora de fin."""
    with closing(sqlite3.connect(database)) as db, db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='tracker_runs'").fetchone():
            return []
        paths = []
        for sid, path in db.execute("SELECT session_id,csv_path FROM tracker_runs WHERE status='active'").fetchall():
            paths.append(str(export_session(db, sid, path)))
            db.execute("UPDATE tracker_runs SET status='interrupted' WHERE session_id=?", (sid,))
        return paths

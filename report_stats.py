"""Consulta de la última sesión; el historial requiere --history."""
import argparse
import json
from pathlib import Path
import sqlite3


def report(db, history=False):
    db.row_factory = sqlite3.Row
    session = db.execute('SELECT * FROM sessions ORDER BY started_at DESC LIMIT 1').fetchone()
    if session is None:
        return {'session_counts':{'abierto':0,'destruido':0,'total':0},'partidas':0}
    sid = session['id']
    counts = dict(db.execute('SELECT kind,COUNT(*) FROM events WHERE session_id=? GROUP BY kind',(sid,)).fetchall())
    a,d = counts.get('abierto',0),counts.get('destruido',0)
    output = {'last_session':dict(session),'session_counts':{'abierto':a,'destruido':d,'total':a+d}}
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    output.update(partidas=0,csv_path=None)
    if 'matches' in tables:
        output['partidas'] = db.execute('SELECT COUNT(*) FROM matches WHERE session_id=?',(sid,)).fetchone()[0]
        output['matches'] = [dict(row) for row in db.execute('SELECT number,started_at,ended_at,end_reason FROM matches WHERE session_id=?',(sid,))]
    if 'tracker_runs' in tables:
        row = db.execute('SELECT csv_path,status FROM tracker_runs WHERE session_id=?',(sid,)).fetchone()
        if row:
            output.update(dict(row))
    for table,key,fields in [('candidate_transitions','candidate_transitions','candidate_id,state,reason'),
                              ('hybrid_cases','last_hybrid_cases','track_id,state,reason'),
                              ('predictions','last_predictions','label,confidence,reason,accepted')]:
        if table in tables:
            output[key] = [dict(row) for row in db.execute(f'SELECT {fields} FROM {table} WHERE session_id=? ORDER BY rowid DESC LIMIT 20',(sid,))]
    if 'candidate_transitions' in tables:
        output['unconfirmed_summary'] = [dict(row) for row in db.execute(
            "SELECT state,reason,COUNT(*) AS count FROM candidate_transitions WHERE session_id=? AND state IN ('descartado','expirado') GROUP BY state,reason",(sid,))]
    if 'visual_diagnostics' in tables:
        output['visual_diagnostics'] = [json.loads(row[0]) for row in db.execute('SELECT detail_json FROM visual_diagnostics WHERE session_id=? ORDER BY id DESC LIMIT 3',(sid,))]
    if 'event_matches' in tables:
        output['origins'] = dict(db.execute('SELECT x.origin,COUNT(*) FROM event_matches x JOIN events e ON e.id=x.event_id WHERE e.session_id=? GROUP BY x.origin',(sid,)).fetchall())
    if 'event_details' in tables:
        output['destruction_subtypes'] = dict(db.execute('SELECT x.subtype,COUNT(*) FROM event_details x JOIN events e ON e.id=x.event_id WHERE e.session_id=? GROUP BY x.subtype',(sid,)).fetchall())
    if 'hybrid_cases' in tables:
        output['indeterminados'] = db.execute("SELECT COUNT(*) FROM hybrid_cases WHERE session_id=? AND state='indeterminado'",(sid,)).fetchone()[0]
    if 'observed_tracks' in tables:
        output['observed_by_match']=[dict(row) for row in db.execute('''SELECT m.number,
            SUM(CASE WHEN t.identity_confirmed=1 AND t.merged_into IS NULL THEN 1 ELSE 0 END) AS unique_observed
            FROM matches m LEFT JOIN observed_tracks t ON t.match_id=m.id AND t.session_id=m.session_id
            WHERE m.session_id=? GROUP BY m.id ORDER BY m.number''',(sid,))]
        output['observed_identity_status']='Experimental; candidatos ambiguos e iconos aislados no suman únicos'
    if history:
        output['history'] = [dict(row) for row in db.execute('SELECT s.*,COUNT(e.id) AS total FROM sessions s LEFT JOIN events e ON e.session_id=s.id GROUP BY s.id ORDER BY s.started_at DESC')]
        output['accumulated'] = dict(db.execute('SELECT kind,COUNT(*) FROM events GROUP BY kind').fetchall())
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database',type=Path,default=Path(__file__).with_name('stats.sqlite3'))
    parser.add_argument('--history',action='store_true')
    args = parser.parse_args()
    if not args.database.is_file():
        print('Todavía no existe la base de datos.')
        return 1
    db = sqlite3.connect(args.database.resolve().as_uri()+'?mode=ro',uri=True)
    try:
        print(json.dumps(report(db,args.history),indent=2,ensure_ascii=False))
    finally:
        db.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

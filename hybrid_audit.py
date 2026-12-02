"""Auditoría histórica de expiraciones. Solo lectura; no recupera cofres supuestos."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sqlite3

from hud_rules import reward_signal

ROOT=Path(__file__).resolve().parent


def audit(database,session=None,windows=(3,4,5)):
    if not Path(database).is_file():
        raise ValueError('La base no existe')
    if any(not math.isfinite(w) or w<.2 or w>30 for w in windows):
        raise ValueError('Ventanas entre 0.2 y 30 segundos')
    db=sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro',uri=True)
    try:
        if session is None:
            row=db.execute('SELECT id FROM sessions ORDER BY started_at DESC LIMIT 1').fetchone()
            if not row:
                raise ValueError('Sin sesiones')
            session=row[0]
        metadata=db.execute('SELECT started_at,ended_at FROM sessions WHERE id=?',(session,)).fetchone()
        if not metadata:
            raise ValueError('Sesión desconocida')
        states=db.execute('SELECT state,COUNT(*) FROM candidate_transitions WHERE session_id=? GROUP BY state',(session,)).fetchall()
        expired=db.execute("SELECT candidate_id,frame_time,reason FROM candidate_transitions WHERE session_id=? AND state='expirado'",(session,)).fetchall()
        cases=[]
        for identifier,expiry,reason in expired:
            created=db.execute("SELECT frame_time FROM candidate_transitions WHERE session_id=? AND candidate_id=? AND state='creado' ORDER BY id LIMIT 1",(session,identifier)).fetchone()
            if not created:
                continue
            start=created[0]
            readings=db.execute('SELECT frame_time,text FROM predictions WHERE session_id=? AND frame_time>=? AND frame_time<=? ORDER BY frame_time',
                                (session,start,start+max(windows))).fetchall()
            support=[]
            amount=None
            for timestamp,text in readings:
                found,_=reward_signal(text.split(' | '))
                if found is None:
                    continue
                if amount is None:
                    amount=found
                if found==amount and (not support or timestamp-support[-1]>=.2):
                    support.append(timestamp)
            cases.append({'candidate_id':identifier,'reason':reason,'created_frame_time':start,
                          'expired_frame_time':expiry,'same_xp_support':
                          {str(w):sum(t<=start+w for t in support) for w in windows},
                          'warning':'Más soporte en otra ventana no demuestra que sea el mismo cofre ni una apertura real'})
        return {'session_id':session,'started_at':metadata[0],'ended_at':metadata[1],
                'counts':dict(db.execute('SELECT kind,COUNT(*) FROM events WHERE session_id=? GROUP BY kind',(session,))),
                'candidate_states':dict(states),'expired_count':len(cases),'expired_candidates':cases,
                'indicator_data_available':False,
                'warning':'Sin fotogramas/indicadores históricos no se puede validar ni completar estos eventos. No se modifica SQLite.'}
    finally:
        db.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database',type=Path,default=ROOT/'stats.sqlite3')
    parser.add_argument('--session')
    parser.add_argument('--windows',type=float,nargs='+',default=(3,4,5))
    parser.add_argument('--output',type=Path,default=ROOT/'diagnostics'/'hybrid_audit.json')
    args=parser.parse_args()
    try:
        report=audit(args.database,args.session,args.windows)
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
        print(json.dumps(report,indent=2,ensure_ascii=False))
        return 0
    except (ValueError,OSError,sqlite3.Error) as exc:
        print(f'Error: {exc}')
        return 1


if __name__=='__main__':
    raise SystemExit(main())

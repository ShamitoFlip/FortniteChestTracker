"""Importar, extraer evidencias y evaluar vídeos reales sin cambiar estadísticas."""
import argparse
import json
import math
import time
from pathlib import Path
from datetime import datetime, timezone
import cv2

from reference_data import import_asset, load_asset
from indicator_tools import save_json, save_template
from evaluate import evaluate_video, event_metrics
from hybrid_detector import HybridDetector

ROOT = Path(__file__).resolve().parent


def prepare(plan_path, source, root, templates):
    plan = json.loads(Path(plan_path).read_text(encoding='utf-8-sig'))
    root,source,templates = Path(root),Path(source),Path(templates)
    target = root/'prepared.json'
    old = json.loads(target.read_text(encoding='utf-8-sig')) if target.exists() else {'videos':[]}
    existing = {item['file']:item for item in old['videos']}
    videos = []
    for entry in plan['videos']:
        video = source/entry['file']
        identifier = import_asset(video,root,entry['split'])
        _,copied = load_asset(root,identifier)
        truth = root/'annotations'/f'{identifier}.events.json'
        if not truth.exists():
            save_json(truth,{'schema_version':2,'video':str(copied.resolve()),'asset_id':identifier,
                'reviewed_exhaustive':entry.get('reviewed_exhaustive',False),'review_method':entry.get('review_method'),
                'events':entry.get('events',[]),'observations':sorted(entry.get('observations',[])+entry.get('events',[]),key=lambda e:e['time']),
                'relations':entry.get('relations',[]),'independent_validation':False})
        capture = cv2.VideoCapture(str(copied))
        previous = existing.get(entry['file'],{}).get('template_keys',{})
        keys = {}
        try:
            if not capture.isOpened():
                raise OSError(f'Vídeo ilegible: {video}')
            for sample in entry.get('samples',[]):
                capture.set(cv2.CAP_PROP_POS_MSEC,sample['time']*1000)
                ok,frame = capture.read()
                if not ok:
                    raise ValueError('Fotograma fuera del vídeo')
                key = json.dumps(sample,sort_keys=True)
                output = root/'keyframes'/f'{identifier}_{sample["name"]}.jpg'
                output.parent.mkdir(parents=True,exist_ok=True)
                if not cv2.imwrite(str(output),frame):
                    raise OSError('No se pudo guardar el fotograma')
                if sample.get('template_kind'):
                    if entry['split']!='calibration':
                        raise ValueError('No extraer plantillas de vídeos de evaluación')
                    saved = previous.get(key)
                    if not saved or not Path(saved).is_file():
                        saved = str(save_template(templates,frame,sample['box'],sample['template_kind'],
                            copied,sample['time'],approved=True,source_asset=identifier))
                    keys[key] = saved
        finally:
            capture.release()
        videos.append({'file':entry['file'],'asset_id':identifier,'video':str(copied.resolve()),
                       'truth':str(truth.resolve()),'split':entry['split'],'template_keys':keys})
    save_json(target,{'schema_version':1,'plan':str(Path(plan_path).resolve()),'videos':videos,
                      'warning':'Calibración inicial; no hay vídeos independientes de destrucción'})
    return target


def evaluate_dataset(root, templates, output, infer_fps=5):
    if not math.isfinite(infer_fps) or not 0<infer_fps<=30:
        raise ValueError('Frecuencia de evaluación: 0 < FPS <= 30')
    cv2.setNumThreads(2)
    prepared = json.loads((Path(root)/'prepared.json').read_text(encoding='utf-8-sig'))
    reports = []
    predicted,expected = [],[]
    offset = 0
    for entry in prepared['videos']:
        truth = json.loads(Path(entry['truth']).read_text(encoding='utf-8-sig'))
        if not truth.get('reviewed_exhaustive'):
            raise ValueError('Revisar todas las etiquetas antes de medir métricas')
        detector = HybridDetector(ROOT/'calibration'/'templates',destruction_templates=templates,confirm_window=5)
        try:
            started = time.perf_counter()
            report = evaluate_video(entry['video'],detector,infer_fps)
            report.update(file=entry['file'],split=entry['split'],truth=truth['events'],
                          metrics=event_metrics(report['events'],truth['events'],.8),
                          independent_validation=False,infer_fps=infer_fps,
                          evaluation_wall_seconds=time.perf_counter()-started)
            cases = {}
            proposals = {}
            for prediction in report['predictions']:
                for case in prediction.get('visual',{}).get('destruction',{}).get('case_updates',[]):
                    cases[case['track_id']] = case
                    if case.get('evidence_complete'):
                        proposals.setdefault(case['track_id'],{'time':prediction['timestamp'],
                            'kind':'destruido','subtype':case['subtype'],'track_id':case['track_id']})
            report['destruction_cases'] = list(cases.values())
            report['unvalidated_proposals'] = list(proposals.values())
            report['unvalidated_proposal_metrics'] = event_metrics(list(proposals.values()),
                [e for e in truth['events'] if e['kind']=='destruido'],.8)
            save_json(Path(output).parent/(Path(entry['file']).stem+'.evaluation.json'),report)
            reports.append({key:report[key] for key in ('file','split','metrics','destruction_cases','unvalidated_proposal_metrics')})
            predicted.extend({**e,'time':e['time']+offset} for e in report['events'])
            expected.extend({**e,'time':e['time']+offset} for e in truth['events'])
            offset += report['duration_seconds']+10
        finally:
            detector.close()
    subtypes = {}
    for subtype in ('DIRECTA','CONTENEDOR','SOPORTE'):
        positive = [e for e in expected if e.get('subtype')==subtype]
        emitted = [e for e in predicted if json.loads(e['evidence']).get('subtype')==subtype]
        subtypes[subtype] = event_metrics(emitted,positive,.8)['destruido']
    summary = {'protocol':'Diagnóstico inicial, incluye calibración; NO validación independiente',
        'metrics':event_metrics(predicted,expected,.8),'subtypes':subtypes,'videos':reports,
        'destruction_status':'Propuestas únicamente; no se emiten destrucciones automáticas',
        'missing_data':['destrucción directa','vídeos independientes por subtipo','caja vacía golpeada',
                        'suelo sin cofre destruido','tormenta y oclusiones etiquetadas']}
    save_json(output,summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=ROOT/'dataset'/'destruction')
    parser.add_argument('--templates',type=Path,default=ROOT/'calibration'/'destruction_templates')
    sub = parser.add_subparsers(dest='command',required=True)
    importer = sub.add_parser('prepare')
    importer.add_argument('--plan',type=Path,default=ROOT/'calibration'/'destruction_plan.json')
    importer.add_argument('--source',type=Path,required=True)
    evaluation = sub.add_parser('evaluate')
    evaluation.add_argument('--output',type=Path,default=ROOT/'diagnostics'/'destruction'/'evaluation.json')
    evaluation.add_argument('--infer-fps',type=float,default=5)
    review = sub.add_parser('review')
    review.add_argument('--report',type=Path,required=True)
    review.add_argument('--track-id',required=True)
    review.add_argument('--label',choices=('ABIERTO','DESTRUIDO','INDETERMINADO','NEGATIVO'),required=True)
    review.add_argument('--subtype',choices=('DIRECTA','CONTENEDOR','SOPORTE'))
    review.add_argument('--note',default='')
    args = parser.parse_args()
    try:
        if args.command=='prepare':
            print(prepare(args.plan,args.source,args.root,args.templates))
        elif args.command=='evaluate':
            report = evaluate_dataset(args.root,args.templates,args.output,args.infer_fps)
            print(json.dumps({k:report[k] for k in ('protocol','metrics','subtypes')},indent=2,ensure_ascii=False))
        else:
            document = json.loads(args.report.read_text(encoding='utf-8-sig'))
            if args.track_id not in {c['track_id'] for c in document.get('destruction_cases',[])}:
                raise ValueError('Pista no presente en el informe de vídeo')
            if args.label=='DESTRUIDO' and not args.subtype:
                raise ValueError('Una destrucción revisada requiere subtipo')
            if args.label!='DESTRUIDO' and args.subtype:
                raise ValueError('El subtipo corresponde solo a DESTRUIDO')
            reviews = args.root/'reviews.json'
            data = json.loads(reviews.read_text()) if reviews.exists() else []
            data.append({'report':str(args.report.resolve()),'track_id':args.track_id,'label':args.label,
                         'subtype':args.subtype,'note':args.note,'reviewed_at':datetime.now(timezone.utc).isoformat()})
            save_json(reviews,data)
            print('Revisión guardada como dato de entrenamiento; estadísticas históricas intactas.')
        return 0
    except (OSError,ValueError,KeyError,cv2.error) as exc:
        print(f'Error: {exc}')
        return 1


if __name__=='__main__':
    raise SystemExit(main())

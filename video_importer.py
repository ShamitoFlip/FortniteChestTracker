"""Preparar y revisar vídeos offline sin tocar estadísticas ni entrenar automáticamente."""
import argparse
import json
from pathlib import Path
from yolo_dataset import ROOT
from video_dataset import import_folder,ProposalEngine,summary,auto_split,save_sequence


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset',type=Path,default=ROOT/'dataset')
    sub=parser.add_subparsers(dest='command',required=True)
    importing=sub.add_parser('import')
    importing.add_argument('--input',type=Path,default=ROOT/'training_videos')
    importing.add_argument('--max-images',type=int,default=60)
    importing.add_argument('--interval',type=float,default=1.,help='Segundos entre muestras; no equivale a eventos')
    importing.add_argument('--session-id',help='Agrupar todos los MP4 como una misma sesión real')
    importing.add_argument('--proposals',choices=('visual','off','yolo'),default='visual')
    importing.add_argument('--model');importing.add_argument('--device',choices=('cpu','cuda','auto'),default='cpu')
    automatic=sub.add_parser('auto-label')
    automatic.add_argument('--detector',choices=('visual','yolo'),default='visual')
    automatic.add_argument('--model',default='active')
    automatic.add_argument('--device',choices=('auto','cpu','cuda'),default='auto')
    automatic.add_argument('--limit',type=int)
    automatic.add_argument('--repeat',action='store_true')
    automatic.add_argument('--max-gap',type=float,default=2.)
    triage=sub.add_parser('classify',help='Clasificar pendientes sin confirmar etiquetas')
    triage.add_argument('--detector',choices=('visual','yolo'),default='visual')
    triage.add_argument('--model',default='active')
    triage.add_argument('--device',choices=('auto','cpu','cuda'),default='auto')
    triage.add_argument('--limit',type=int)
    triage.add_argument('--repeat',action='store_true')
    triage.add_argument('--discard-invalid',action='store_true')
    triage.add_argument('--max-gap',type=float,default=2.)
    triage.add_argument('--max-retries',type=int,choices=range(6),default=2,help='Reintentos por conflicto, además del intento inicial (0–5)')
    triage.add_argument('--id',action='append',help='Procesar solo este ID; se puede repetir')
    triage.add_argument('--retry-errors',action='store_true',help='Procesar solo errores pendientes persistidos')
    restoring=sub.add_parser('restore')
    restore_choice=restoring.add_mutually_exclusive_group(required=True)
    restore_choice.add_argument('--id')
    restore_choice.add_argument('--auto-invalid',action='store_true')
    reviewing=sub.add_parser('review');reviewing.add_argument('--all',action='store_true',help='Incluir también el dataset previo')
    sub.add_parser('status');sub.add_parser('audit');sub.add_parser('split')
    sequence=sub.add_parser('sequence');sequence.add_argument('--source-id',required=True)
    sequence.add_argument('--time',type=float,required=True)
    sequence.add_argument('--kind',choices=('abierto','destruido','indeterminado','negativo'),required=True)
    sequence.add_argument('--before',type=float,default=3);sequence.add_argument('--after',type=float,default=3)
    sequence.add_argument('--subtype',choices=('DIRECTA','CONTENEDOR','SOPORTE'))
    args=parser.parse_args()
    try:
        if args.command=='restore':
            from yolo_dataset import load
            from video_dataset import discard
            items=load(args.dataset)['images']
            ids=[i['id'] for i in items if i.get('video_import',{}).get('discarded') and ((args.id and i['id']==args.id) or (args.auto_invalid and i['video_import'].get('discard_reason',{}).get('kind')=='auto_invalid'))]
            if args.id and not ids:raise ValueError('ID no encontrado entre los descartados')
            for identifier in ids:discard(args.dataset,identifier,False,reason='cli_restore')
            print(json.dumps({'restored':ids},indent=2))
            return 0
        elif args.command=='classify':
            from auto_annotation import ReferenceEngine
            from frame_triage import analyze
            engine=ReferenceEngine(args.dataset,args.detector,args.model,args.device)
            try:
                print(engine.status)
                result=analyze(args.dataset,engine,args.limit,args.repeat,args.discard_invalid,args.max_gap,max_retries=args.max_retries,ids=args.id,retry_errors_only=args.retry_errors)
            finally:engine.close()
            print(json.dumps(result,indent=2,ensure_ascii=False))
            return 1 if result['errors'] or result.get('finalization_error') else 0
        elif args.command=='auto-label':
            from auto_annotation import ReferenceEngine,auto_label
            engine=ReferenceEngine(args.dataset,args.detector,args.model,args.device)
            try:
                print(engine.status)
                result=auto_label(args.dataset,engine,args.limit,args.repeat,args.max_gap)
            finally:engine.close()
            print(json.dumps(result,indent=2,ensure_ascii=False))
            return 1 if result['errors'] else 0
        elif args.command=='import':
            engine=ProposalEngine(args.proposals,args.model,args.device)
            try:
                print(engine.status)
                result=import_folder(args.dataset,args.input,args.max_images,args.interval,args.session_id,engine)
            finally:engine.close()
            print(json.dumps(result,indent=2,ensure_ascii=False))
            return 1 if result['errors'] else 0
        elif args.command=='review':
            from video_review import run_review
            run_review(args.dataset,args.all)
        elif args.command=='sequence':
            print(save_sequence(args.dataset,args.source_id,args.time,args.kind,args.before,args.after,args.subtype))
        elif args.command=='split':print(json.dumps(auto_split(args.dataset),indent=2,ensure_ascii=False))
        else:
            report=summary(args.dataset)
            from auto_annotation import annotation_stats
            report['auto_annotation']=annotation_stats(args.dataset)
            from frame_triage import triage_summary
            report['triage']=triage_summary(args.dataset)
            print(json.dumps(report,indent=2,ensure_ascii=False))
            if args.command=='audit':return 0 if report['audit']['ready'] else 1
        return 0
    except KeyboardInterrupt:
        print('Importación/revisión detenida. Las fuentes ya publicadas se conservan; vuelve a ejecutar para reintentar.');return 0
    except (OSError,ValueError,RuntimeError,KeyError,StopIteration) as exc:
        print(f'Importador: {exc}');return 1


if __name__=='__main__':raise SystemExit(main())

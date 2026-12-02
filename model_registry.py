"""Versiones inmutables de pesos y activación explícita tras evaluación independiente."""
import argparse
import json
import math
from pathlib import Path
import shutil
import hashlib
from datetime import datetime,timezone

from yolo_dataset import ROOT,CLASSES,sha256
from yolo_runtime import checkpoint_metadata
from indicator_tools import save_json
from dataset_lock import dataset_lock


def activate(model,validation,root=ROOT/'models',min_precision=.8,min_recall=.7,min_map=.5):
    model,validation,root=Path(model),Path(validation),Path(root)
    metadata=checkpoint_metadata(model)
    report=json.loads(validation.read_text(encoding='utf-8-sig'))
    if (report.get('model_sha256')!=metadata['sha256'] or report.get('split')!='test' or
            report.get('independent_session_test') is not True or not report.get('sessions')):
        raise ValueError('Se requiere evaluate_yolo.py --split test del mismo checkpoint y sesiones independientes')
    if set(report['sessions']) & (set(metadata['train_sessions'])|set(metadata['val_sessions'])):
        raise ValueError('La evaluación reutiliza sesiones de entrenamiento/validación')
    thresholds={'precision':min_precision,'recall':min_recall,'map50_95':min_map}
    if any(not math.isfinite(v) or not 0<=v<=1 for v in thresholds.values()):raise ValueError('Umbrales de validación inválidos')
    for name in CLASSES:
        metrics=report.get('per_class',{}).get(name)
        if not metrics or any(type(metrics.get(key)) not in (int,float) or not math.isfinite(metrics[key]) or
                              not minimum<=metrics[key]<=1 for key,minimum in thresholds.items()):
            raise ValueError(f'Validación insuficiente para {name}; no se cambia el modelo activo')
    with dataset_lock(root):
        index=root/'registry.json'
        registry=json.loads(index.read_text(encoding='utf-8-sig')) if index.exists() else {'active':None,'history':[],'versions':{}}
        version=metadata['sha256']
        folder=root/'versions'/version;folder.mkdir(parents=True,exist_ok=True)
        target=folder/'model.pt'
        if target.exists() and sha256(target)!=version:raise ValueError('La versión archivada fue modificada; no sobrescribir')
        if not target.exists():
            temporary=folder/'model.pending'
            shutil.copy2(model,temporary)
            if sha256(temporary)!=version:
                raise ValueError('Los pesos cambiaron durante la copia; espera a que finalice el entrenamiento')
            temporary.replace(target)
        sidecar=target.with_suffix('.tracker.json')
        if not sidecar.exists():save_json(sidecar,metadata)
        checkpoint_metadata(target)
        evidence=folder/(hashlib.sha256(json.dumps(report,sort_keys=True).encode()).hexdigest()+'.validation.json')
        if not evidence.exists():save_json(evidence,report)
        old=registry['active']
        if old and old!=version:registry['history'].append(old)
        registry['active']=version
        registry['versions'][version]={'checkpoint':str(target.resolve()),'validation':str(evidence.resolve()),
            'activated_at':datetime.now(timezone.utc).isoformat(),'thresholds':thresholds,
            'scope':'object_detection_only_not_temporal_events'}
        save_json(index,registry)
        return target


def rollback(root=ROOT/'models'):
    root=Path(root)
    with dataset_lock(root):
        index=root/'registry.json';registry=json.loads(index.read_text(encoding='utf-8-sig'))
        if not registry['history']:raise ValueError('No hay versión anterior activada')
        previous=registry['history'][-1]
        checkpoint_metadata(registry['versions'][previous]['checkpoint'])
        registry['last_deactivated']=registry['active']
        registry['active']=registry['history'].pop()
        save_json(index,registry)
        return Path(registry['versions'][previous]['checkpoint'])


def resolve_model(model,root=ROOT/'models'):
    if str(model).lower()!='active':return model
    registry=json.loads((Path(root)/'registry.json').read_text(encoding='utf-8-sig'))
    if not registry.get('active'):raise ValueError('No hay modelo validado activo')
    path=Path(registry['versions'][registry['active']]['checkpoint'])
    checkpoint_metadata(path)
    return path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=ROOT/'models')
    sub=parser.add_subparsers(dest='command',required=True)
    promotion=sub.add_parser('activate');promotion.add_argument('--model',type=Path,required=True)
    promotion.add_argument('--validation',type=Path,required=True)
    promotion.add_argument('--min-precision',type=float,default=.8);promotion.add_argument('--min-recall',type=float,default=.7)
    promotion.add_argument('--min-map',type=float,default=.5)
    sub.add_parser('rollback');sub.add_parser('status')
    args=parser.parse_args()
    try:
        if args.command=='activate':print(activate(args.model,args.validation,args.root,args.min_precision,args.min_recall,args.min_map))
        elif args.command=='rollback':print(rollback(args.root))
        else:print((args.root/'registry.json').read_text(encoding='utf-8-sig') if (args.root/'registry.json').exists() else 'Sin modelos activados.')
        return 0
    except (OSError,ValueError,KeyError) as exc:print(f'Registro de modelos: {exc}');return 1


if __name__=='__main__':raise SystemExit(main())

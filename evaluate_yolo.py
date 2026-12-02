"""Métricas de objetos YOLO; el conjunto test debe ser independiente del entrenamiento/val."""
import argparse
import json
from pathlib import Path
from yolo_dataset import ROOT,CLASSES,audit,export
from yolo_runtime import checkpoint_metadata,runtime,check_classes,object_metrics
from indicator_tools import save_json


def evaluate(dataset,model,split='test',device='auto',imgsz=640):
    if split not in ('val','test'):
        raise ValueError('Evaluación solo en val o test')
    report=audit(dataset)
    if report['integrity_errors']:
        raise ValueError('\n'.join(report['integrity_errors']))
    if not report['reviewed_frames'].get(split):
        raise ValueError('No hay fotogramas revisados en la partición solicitada')
    metadata=checkpoint_metadata(model)
    if split=='test':
        used=set(metadata['train_sessions'])|set(metadata['val_sessions'])
        if used & set(report['sessions']['test']):
            raise ValueError('Test NO independiente: sesión utilizada en entrenamiento o validación')
        used_sources=set(metadata['source_hashes']['train'])|set(metadata['source_hashes']['val'])
        if used_sources & set(report['source_hashes']['test']):
            raise ValueError('Test NO independiente: vídeo usado durante entrenamiento o validación')
        if any(report['counts']['test'][name]==0 for name in CLASSES) or not report['negative_frames'].get('test'):
            raise ValueError('Para evaluación final se requieren las cuatro clases y negativos revisados en test')
    data=export(dataset)
    _,YOLO,selected=runtime(device)
    network=YOLO(str(model),task='detect')
    check_classes(network.names)
    metrics=network.val(data=str(data),split=split,device=selected,imgsz=imgsz,workers=0,plots=True)
    return {**object_metrics(metrics),'split':split,'independent_session_test':split=='test',
            'sessions':report['sessions'][split],'model_sha256':metadata['sha256']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset',type=Path,default=ROOT/'dataset')
    parser.add_argument('--model',type=Path,required=True)
    parser.add_argument('--split',choices=('val','test'),default='test')
    parser.add_argument('--device',choices=('auto','cpu','cuda'),default='auto')
    parser.add_argument('--imgsz',type=int,default=640)
    parser.add_argument('--output',type=Path,default=ROOT/'diagnostics/yolo_objects.json')
    args=parser.parse_args()
    try:
        result=evaluate(args.dataset,args.model,args.split,args.device,args.imgsz)
        save_json(args.output,result)
        print(json.dumps(result,indent=2,ensure_ascii=False))
        return 0
    except (OSError,ValueError,RuntimeError,KeyError) as exc:
        print(f'Evaluación YOLO no disponible: {exc}')
        return 1


if __name__=='__main__':
    raise SystemExit(main())

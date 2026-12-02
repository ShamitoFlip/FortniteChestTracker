"""Dependencias opcionales y contrato de pesos específicos de Fortnite."""
import json
import sys
from pathlib import Path
from yolo_dataset import CLASSES,sha256,load
from indicator_tools import save_json


def runtime(device='auto'):
    try:
        import torch
        from ultralytics import YOLO
    except (ImportError,OSError) as exc:
        raise RuntimeError(f'YOLO requiere el entorno opcional PyTorch/Ultralytics; Python actual {sys.version_info.major}.{sys.version_info.minor}. '
                           'Consulta YOLO.md y requirements-yolo.txt. El entorno OCR permanece disponible.') from exc
    torch.set_num_threads(2)
    if device=='cuda' and not torch.cuda.is_available():
        raise RuntimeError('CUDA solicitada pero torch.cuda.is_available() es False')
    selected='0' if device!='cpu' and torch.cuda.is_available() else 'cpu'
    return torch,YOLO,selected


def names_list(names):
    return [names.get(i,names.get(str(i))) for i in range(len(names))] if isinstance(names,dict) else list(names)


def check_classes(names):
    if names_list(names)!=list(CLASSES):
        raise ValueError('Pesos incompatibles: se requieren las cuatro clases Fortnite en su orden. '
                         'Los pesos COCO preentrenados no reconocen estos cofres.')


def checkpoint_metadata(path):
    if path is None:
        raise ValueError('Falta --model con pesos YOLO específicos de Fortnite')
    path=Path(path)
    if not path.is_file() or path.suffix.lower()!='.pt':
        raise ValueError('Indica --model con un checkpoint .pt específico de Fortnite existente')
    metadata=path.with_suffix('.tracker.json')
    if not metadata.is_file():
        raise ValueError('Falta el manifiesto .tracker.json de train_yolo.py; no usar pesos COCO como detector Fortnite')
    data=json.loads(metadata.read_text(encoding='utf-8-sig'))
    if (data.get('classes')!=list(CLASSES) or data.get('trained_epochs',0)<1 or
            data.get('sha256')!=sha256(path)):
        raise ValueError('Checkpoint sin entrenamiento registrado o manifiesto incompatible con sus pesos')
    return data


def publish_checkpoint(path,manifest,epochs):
    path=Path(path)
    if path.is_file():
        previous=path.with_suffix('.tracker.json')
        digest=sha256(path)
        if previous.exists() and json.loads(previous.read_text(encoding='utf-8-sig')).get('sha256')==digest:
            return  # El best.pt antiguo conserva su época real.
        save_json(path.with_suffix('.tracker.json'),{**manifest,'classes':list(CLASSES),
            'trained_epochs':int(epochs),'sha256':digest,'temporal_events_validated':False})


def object_metrics(metrics):
    """No copiar el mAP global a clases ausentes en la evaluación."""
    box=metrics.box
    values={int(cls):index for index,cls in enumerate(box.ap_class_index)}
    per_class={}
    for cls,name in enumerate(CLASSES):
        index=values.get(cls)
        per_class[name]=(None if index is None else {'precision':float(box.p[index]),'recall':float(box.r[index]),
            'map50':float(box.ap50[index]),'map50_95':float(box.ap[index])})
    return {'precision':float(box.mp),'recall':float(box.mr),'map50':float(box.map50),
            'map50_95':float(box.map),'per_class':per_class,
            'warning':'Métricas de objetos; no son métricas de aperturas ni destrucciones.'}


def independent_video(dataset,video,metadata):
    sources=load(dataset)['sources']
    digest=sha256(video)
    source=sources.get(digest)
    if source is None or source['split']!='test':
        raise ValueError('Evaluación final: importa el vídeo y asigna su sesión a test')
    used=set(metadata['train_sessions'])|set(metadata['val_sessions'])
    used_sources=set(metadata['source_hashes']['train'])|set(metadata['source_hashes']['val'])
    if source['session_id'] in used or digest in used_sources:
        raise ValueError('El vídeo/sesión de test ya se utilizó en entrenamiento o validación')
    return {'protocol':'held_out_session_test','session_id':source['session_id'],'source_sha256':digest}

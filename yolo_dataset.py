"""Dataset YOLO local: etiquetas manuales, revisión y separación por sesión."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import cv2
import copy
from dataset_lock import dataset_lock

from indicator_tools import save_json
from reference_data import import_asset, load_asset

ROOT=Path(__file__).resolve().parent
CLASSES=('chest_closed','chest_open','chest_sound_icon','chest_highlighted')
SPLITS=('train','val','test')


def sha256(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(8*1024*1024),b''):
            digest.update(chunk)
    return digest.hexdigest()


def perceptual_hash(frame):
    gray=cv2.resize(cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY),(9,8))
    return sum(int(bit)<<index for index,bit in enumerate((gray[:,1:]>gray[:,:-1]).flat))


def load(root):
    path=Path(root)/'yolo_manifest.json'
    return json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {
        'schema_version':1,'classes':list(CLASSES),'sources':{},'images':[]}


def label_text(boxes):
    lines=[]
    for box in boxes:
        if len(box)!=5:
            raise ValueError('Cada caja requiere clase, cx, cy, ancho y alto')
        cls,cx,cy,w,h=box
        if (not isinstance(cls,int) or not 0<=cls<len(CLASSES) or
            any(not isinstance(v,(float,int)) or not math.isfinite(v) for v in (cx,cy,w,h)) or
            not 0<w<=1 or not 0<h<=1 or cx-w/2 < -1e-6 or cx+w/2>1+1e-6 or
            cy-h/2 < -1e-6 or cy+h/2>1+1e-6):
            raise ValueError('Caja YOLO fuera de imagen o clase inválida')
        lines.append(f'{cls} {cx:.8f} {cy:.8f} {w:.8f} {h:.8f}')
    return '\n'.join(lines)+ ('\n' if lines else '')


def save_annotations(root, document, item, boxes, reviewed=False):
    text=label_text(boxes)
    with dataset_lock(root):
        current=load(root)
        target=next((row for row in current['images'] if row['id']==item['id']),None)
        if target is not None and (target['boxes']!=item['boxes'] or target['reviewed']!=item['reviewed']):
            raise ValueError('Esta imagen cambió en otra ventana. Vuelve a abrirla antes de guardar.')
        for key,source in document['sources'].items():current['sources'].setdefault(key,copy.deepcopy(source))
        if target is None:
            target=copy.deepcopy(item);current['images'].append(target)
        target.update(boxes=copy.deepcopy(boxes),reviewed=bool(reviewed))
        if 'auto_annotation' in target.get('video_import',{}):
            target['video_import']['state']='reviewed' if reviewed else 'pending_review'
            if reviewed:
                from physical_chest import box_iou
                def xywh(b):return b[1]-b[3]/2,b[2]-b[4]/2,b[3],b[4]
                for proposal in target['video_import'].get('proposals',[]):
                    proposal['state']='accepted' if any(b[0]==proposal['box'][0] and box_iou(xywh(b),xywh(proposal['box']))>.75 for b in boxes) else 'rejected'
        path=Path(root)/target['label'];path.parent.mkdir(parents=True,exist_ok=True)
        temporary=path.with_suffix(path.suffix+'.tmp')
        temporary.write_text(text,encoding='utf-8');temporary.replace(path)
        save_json(Path(root)/'yolo_manifest.json',current)
        # Mantener las referencias que usa la interfaz y conservar filas añadidas en otra ventana.
        old={row['id']:row for row in document['images']}
        for row in current['images']:
            if row['id'] in old:
                old[row['id']].clear();old[row['id']].update(row)
        document['images'][:]=[old.get(row['id'],row) for row in current['images']]
        document['sources']=current['sources']


def extract(root, videos, session_id, interval=.5):
    if not session_id.strip() or not math.isfinite(interval) or interval<.1:
        raise ValueError('Indica sesión real e intervalo >=0.1s')
    root=Path(root)
    doc=load(root)
    existing={item['id'] for item in doc['images']}
    added=0
    for specification in videos:
        source=Path(specification['video'])
        digest=sha256(source)
        previous=doc['sources'].get(digest)
        if previous and previous['session_id']!=session_id:
            raise ValueError('El mismo vídeo no puede reasignarse a otra sesión')
        # Importación con hash: originales intactos, también para vídeos nuevos.
        identifier=import_asset(source,root/'yolo_sources','unassigned')
        _,copied=load_asset(root/'yolo_sources',identifier)
        doc['sources'].setdefault(digest,{'video':str(copied.resolve()),'source':str(source.resolve()),
                                         'session_id':session_id,'split':'unassigned'})
        capture=cv2.VideoCapture(str(copied))
        try:
            fps=capture.get(cv2.CAP_PROP_FPS)
            total=int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
            if not capture.isOpened() or not math.isfinite(fps) or fps<=0 or total<1:
                raise ValueError('Vídeo ilegible o sin tiempos válidos')
            indices=set(range(0,total,max(1,round(fps*interval))))
            anchors=set()
            for event in specification.get('events',[]):
                for offset in (-.4,-.2,0,.2,.4):
                    index=round((event['time']+offset)*fps)
                    if 0<=index<total:
                        anchors.add(index)
            indices |= anchors
            last_hash=None
            for index in sorted(indices):
                capture.set(cv2.CAP_PROP_POS_FRAMES,index)
                ok,frame=capture.read()
                if not ok:
                    continue
                fingerprint=perceptual_hash(frame)
                if index not in anchors and last_hash is not None and (fingerprint^last_hash).bit_count()<6:
                    continue
                last_hash=fingerprint
                key=f'{digest}_{index:08d}'
                if key in existing:
                    continue
                image=root/'images'/'pool'/f'{key}.jpg'
                image.parent.mkdir(parents=True,exist_ok=True)
                if not cv2.imwrite(str(image),frame,[cv2.IMWRITE_JPEG_QUALITY,92]):
                    raise OSError('No se pudo guardar fotograma')
                item={'id':key,'source_id':digest,'frame_index':index,'time':index/fps,
                      'image':image.relative_to(root).as_posix(),'label':f'labels/pool/{key}.txt',
                      'image_sha256':sha256(image),'dhash':fingerprint,'boxes':[],
                      'reviewed':False,'width':frame.shape[1],'height':frame.shape[0]}
                doc['images'].append(item)
                save_annotations(root,doc,item,[],False)
                existing.add(key)
                added+=1
        finally:
            capture.release()
    # No reescribir filas antiguas desde una copia cargada antes de la extracción.
    with dataset_lock(root):
        current=load(root)
        for key,source in doc['sources'].items():current['sources'].setdefault(key,source)
        save_json(root/'yolo_manifest.json',current)
    return added


def assign(root,session_id,split):
    if split not in SPLITS:
        raise ValueError('Partición inválida')
    with dataset_lock(root):
        doc=load(root)
        sources=[s for s in doc['sources'].values() if s['session_id']==session_id]
        if not sources:raise ValueError('Sesión no encontrada')
        for source in sources:source['split']=split
        save_json(Path(root)/'yolo_manifest.json',doc)


def audit(root):
    root=Path(root)
    doc=load(root)
    reasons=[]
    counts={split:Counter() for split in SPLITS}
    class_frames={split:Counter() for split in SPLITS}
    frames=Counter()
    negatives=Counter()
    groups=defaultdict(set)
    reviewed_sessions=defaultdict(set)
    class_sessions=defaultdict(set)
    signatures={}
    near_buckets=defaultdict(list)
    if doc.get('classes')!=list(CLASSES):
        reasons.append('Mapa de clases incompatible')
    for source in doc['sources'].values():
        if source['split'] in SPLITS:
            groups[source['session_id']].add(source['split'])
    if any(len(splits)>1 for splits in groups.values()):
        reasons.append('Fuga: una sesión aparece en varias particiones')
    content=hashlib.sha256()
    for item in sorted(doc['images'],key=lambda item:item['id']):
        if not item.get('reviewed'):
            continue  # Un archivo vacío no es negativo hasta su revisión explícita.
        source=doc['sources'][item['source_id']]
        split=source['split']
        if split not in SPLITS:
            reasons.append('Hay fotogramas revisados sin partición')
            continue
        image=root/item['image']
        label=root/item['label']
        if not image.is_file() or not label.is_file():
            reasons.append('Falta imagen o etiqueta revisada')
            continue
        actual=sha256(image)
        if actual!=item['image_sha256']:
            reasons.append('Imagen modificada después de extraer; importar y revisar de nuevo')
        text=label_text(item['boxes'])
        if label.read_text(encoding='utf-8-sig')!=text:
            reasons.append('Etiqueta editada externamente; sincronizar y revisar antes de entrenar')
        content.update((item['id']+actual+text+source['session_id']+split).encode())
        if actual in signatures and signatures[actual]!=split:
            reasons.append('Fuga: imagen idéntica en varias particiones')
        signatures[actual]=split
        fingerprint=int(item['dhash'])
        candidates={pair for band in range(8) for pair in near_buckets[(band,(fingerprint>>(8*band))&255)]}
        if any(other_split!=split and (fingerprint^other).bit_count()<=4 for other,other_split in candidates):
            reasons.append('Posible fuga: imágenes casi idénticas entre particiones; revisar')
        for band in range(8):
            near_buckets[(band,(fingerprint>>(8*band))&255)].append((fingerprint,split))
        frames[split]+=1
        reviewed_sessions[split].add(source['session_id'])
        if not item['boxes']:
            negatives[split]+=1
        counts[split].update(box[0] for box in item['boxes'])
        class_frames[split].update({box[0] for box in item['boxes']})
        for cls in {box[0] for box in item['boxes']}:
            class_sessions[(split,cls)].add(source['session_id'])
    integrity_errors=sorted(set(reasons))
    train_groups=reviewed_sessions['train']
    val_groups=reviewed_sessions['val']
    if len(train_groups)<2 or not val_groups:
        reasons.append('Se requieren al menos 2 sesiones de entrenamiento y 1 distinta de validación')
    for split,minimum in (('train',30),('val',10)):
        for index,name in enumerate(CLASSES):
            if counts[split][index]<minimum:
                reasons.append(f'{split}: {name} requiere {minimum} cajas revisadas; hay {counts[split][index]}')
            if class_frames[split][index] < (10 if split=='train' else 5):
                reasons.append(f'{split}: {name} requiere más fotogramas distintos revisados')
            if split=='train' and len(class_sessions[(split,index)])<2:
                reasons.append(f'train: {name} requiere ejemplos en al menos dos sesiones')
        if negatives[split]<5:
            reasons.append(f'{split}: se requieren al menos 5 negativos revisados')
    return {'ready':not reasons,'reasons':sorted(set(reasons)),'integrity_errors':integrity_errors,'reviewed_frames':dict(frames),
            'unreviewed_frames':sum(not i.get('reviewed') for i in doc['images']),
            'negative_frames':dict(negatives),'counts':{s:{CLASSES[c]:counts[s][c] for c in range(4)} for s in SPLITS},
            'sessions':{s:sorted(reviewed_sessions[s]) for s in SPLITS},
            'source_hashes':{s:sorted(key for key,source in doc['sources'].items() if source['split']==s) for s in SPLITS},
            'fingerprint':content.hexdigest(),
            'warning':'Mínimos operativos de arranque; cumplirlos no demuestra fiabilidad.'}


def export(root):
    root=Path(root).resolve()
    doc=load(root)
    for split in SPLITS:
        paths=[(root/i['image']).as_posix() for i in doc['images'] if i.get('reviewed') and
               doc['sources'][i['source_id']]['split']==split]
        (root/f'yolo_{split}.txt').write_text('\n'.join(paths)+ ('\n' if paths else ''),encoding='utf-8')
    # JSON es YAML válido; no obliga a instalar PyYAML en el entorno OCR.
    save_json(root/'data.yaml',{'path':root.as_posix(),'train':'yolo_train.txt',
                              'val':'yolo_val.txt','test':'yolo_test.txt','names':list(CLASSES)})
    return root/'data.yaml'


def annotate(root,start=0):
    # Importaci?n diferida: extraer/auditar datos no necesita abrir una interfaz.
    from yolo_annotator import run_annotator
    run_annotator(root,start)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=ROOT/'dataset')
    sub=parser.add_subparsers(dest='command',required=True)
    extraction=sub.add_parser('extract')
    extraction.add_argument('--prepared',type=Path,default=ROOT/'dataset/destruction/prepared.json')
    extraction.add_argument('--video',type=Path)
    extraction.add_argument('--session-id',required=True)
    extraction.add_argument('--interval',type=float,default=.5)
    annotation=sub.add_parser('annotate');annotation.add_argument('--start',type=int,default=0)
    splitting=sub.add_parser('assign');splitting.add_argument('--session-id',required=True);splitting.add_argument('--split',choices=SPLITS,required=True)
    sync=sub.add_parser('sync-labels');sync.add_argument('--id',required=True)
    sub.add_parser('audit');sub.add_parser('export')
    args=parser.parse_args()
    try:
        if args.command=='extract':
            videos=[{'video':str(args.video)}] if args.video else json.loads(args.prepared.read_text(encoding='utf-8-sig'))['videos']
            for entry in videos:
                if entry.get('truth'):
                    entry['events']=json.loads(Path(entry['truth']).read_text(encoding='utf-8-sig'))['events']
            print('Fotogramas nuevos:',extract(args.root,videos,args.session_id,args.interval))
        elif args.command=='assign':assign(args.root,args.session_id,args.split)
        elif args.command=='annotate':annotate(args.root,args.start)
        elif args.command=='audit':print(json.dumps(audit(args.root),indent=2,ensure_ascii=False))
        elif args.command=='export':print(export(args.root))
        else:
            doc=load(args.root)
            item=next(i for i in doc['images'] if i['id']==args.id)
            boxes=[]
            for line in (args.root/item['label']).read_text(encoding='utf-8-sig').splitlines():
                if line.strip():
                    cls,*values=line.split();boxes.append([int(cls),*map(float,values)])
            save_annotations(args.root,doc,item,boxes,False)
            print('Sincronizado; requiere revisión G antes de entrenar.')
        return 0
    except (OSError,ValueError,KeyError,StopIteration,RuntimeError,cv2.error) as exc:
        print(f'Error dataset YOLO: {exc}')
        return 1


if __name__=='__main__':
    raise SystemExit(main())

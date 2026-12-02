"""Dataset local de imágenes/vídeos y anotaciones de objetos; sin entrenar un modelo."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil

import cv2

from indicator_tools import save_json,save_template,annotate

ROOT=Path(__file__).resolve().parent
LABELS=('sound_chest','other_indicator','physical_marker','closed','open','highlighted','negative')


def import_asset(source,root,split='unassigned'):
    source=Path(source).resolve()
    if split not in ('calibration','evaluation','unassigned') or not source.is_file():
        raise ValueError('Archivo o partición inválidos')
    if source.suffix.lower() not in ('.png','.jpg','.jpeg','.bmp','.webp','.mp4','.avi','.mkv','.mov'):
        raise ValueError('Formato no soportado')
    hasher=hashlib.sha256()
    with source.open('rb') as stream:
        for chunk in iter(lambda:stream.read(8*1024*1024),b''):
            hasher.update(chunk)
    digest=hasher.hexdigest()
    root=Path(root)
    folder=root/'media'
    folder.mkdir(parents=True,exist_ok=True)
    target=folder/(digest+source.suffix.lower())
    metadata=root/'assets'/f'{digest}.json'
    if metadata.exists():
        data=json.loads(metadata.read_text(encoding='utf-8-sig'))
        sources=data.setdefault('sources',[data['source']])
        if str(source) not in sources:
            sources.append(str(source))
            save_json(metadata,data)
        return digest  # No cambiar asignaciones/anotaciones existentes al reimportar.
    image=cv2.imread(str(source)) if source.suffix.lower() in ('.png','.jpg','.jpeg','.bmp','.webp') else None
    if source.suffix.lower() in ('.png','.jpg','.jpeg','.bmp','.webp') and image is None:
        raise ValueError('Imagen ilegible')
    shutil.copy2(source,target)
    data={'id':digest,'source':str(source),'file':str(target.relative_to(root)),'split':split,
          'media_type':'image' if image is not None else 'video',
          'geometry':'crop_origin_unknown','imported_at':datetime.now(timezone.utc).isoformat()}
    if image is not None:
        data['resolution']={'width':image.shape[1],'height':image.shape[0]}
    save_json(metadata,data)
    save_json(root/'annotations'/f'{digest}.json',{'asset_id':digest,'boxes':[],
        'fully_annotated_classes':[],'reviewed':False})
    return digest


def load_asset(root,identifier):
    root=Path(root).resolve()
    if len(identifier)!=64 or any(c not in '0123456789abcdef' for c in identifier):
        raise ValueError('ID de archivo inválido')
    data=json.loads((root/'assets'/f'{identifier}.json').read_text(encoding='utf-8-sig'))
    path=(root/data['file']).resolve()
    path.relative_to(root)
    return data,path


def add_box(root,identifier,label,box,approved=False):
    if label not in LABELS:
        raise ValueError('Etiqueta inválida')
    asset,path=load_asset(root,identifier)
    image=cv2.imread(str(path))
    if image is None:
        raise ValueError('Para un vídeo usa annotate-video y selecciona instantes')
    x,y,w,h=map(int,box)
    if min(w,h)<6 or min(x,y)<0 or x+w>image.shape[1] or y+h>image.shape[0]:
        raise ValueError('Caja fuera de la imagen o demasiado pequeña')
    annotation=Path(root)/'annotations'/f'{identifier}.json'
    data=json.loads(annotation.read_text(encoding='utf-8-sig'))
    item={'id':hashlib.sha256(f'{label}:{x}:{y}:{w}:{h}'.encode()).hexdigest()[:16],
          'label':label,'box':[x,y,w,h],'approved':bool(approved)}
    previous=next((b for b in data['boxes'] if b['id']==item['id']),None)
    if previous is not None:
        if previous.get('approved') or not approved:
            return data
        previous['approved']=True
    else:
        data['boxes'].append(item)
    data['reviewed']=False
    data['fully_annotated_classes']=[]
    save_json(annotation,data)
    return data


def export_templates(root,templates):
    count=0
    existing={}
    for path in Path(templates).glob('*.json'):
        meta=json.loads(path.read_text(encoding='utf-8-sig'))
        existing[(meta.get('source_asset'),meta.get('annotation_id'))]=path
    kinds={'sound_chest':'chest','other_indicator':'other_indicator','physical_marker':'physical_marker',
           'closed':'physical_closed','open':'physical_open','highlighted':'physical_highlighted','negative':'physical_negative'}
    active=set()
    known=set()
    for path in (Path(root)/'assets').glob('*.json'):
        asset,_=load_asset(root,path.stem)
        if asset['media_type']!='image':
            continue
        known.add(path.stem)
        if asset['split']=='calibration':
            data=json.loads((Path(root)/'annotations'/path.name).read_text(encoding='utf-8-sig'))
            active.update((path.stem,item['id']) for item in data['boxes'] if item.get('approved'))
    for key,path in existing.items():
        if key[0] in known:
            meta=json.loads(path.read_text(encoding='utf-8-sig'))
            if meta.get('approved')!=(key in active):
                meta['approved']=key in active
                save_json(path,meta)
    for path in sorted((Path(root)/'assets').glob('*.json')):
        identifier=path.stem
        asset,media=load_asset(root,identifier)
        if asset['split']!='calibration' or asset['media_type']!='image':
            continue
        annotations=json.loads((Path(root)/'annotations'/f'{identifier}.json').read_text(encoding='utf-8-sig'))
        image=cv2.imread(str(media))
        for item in annotations['boxes']:
            if not item['approved'] or (identifier,item['id']) in existing:
                continue
            kind=kinds[item['label']]
            target=save_template(templates,image,item['box'],kind,media,0,approved=True,
                profile='white_gold' if item['label'] in ('sound_chest','other_indicator','physical_marker') else 'physical',
                scale_mode='pixel',source_asset=identifier)
            meta_path=target.with_suffix('.json')
            meta=json.loads(meta_path.read_text(encoding='utf-8'))
            meta['annotation_id']=item['id']
            meta['geometry']='crop_origin_unknown; matching in pixel scale, not assumed full-screen resolution'
            save_json(meta_path,meta)
            existing[(identifier,item['id'])]=meta_path
            count+=1
    return count


def annotate_image(root,identifier):
    asset,path=load_asset(root,identifier)
    if asset['media_type']!='image':
        raise ValueError('Usa annotate-video para archivos de vídeo')
    original=cv2.imread(str(path))
    title='Fortnite - referencias reales'
    cv2.namedWindow(title,cv2.WINDOW_NORMAL)
    cv2.resizeWindow(title,min(1280,original.shape[1]),min(900,original.shape[0]))
    cv2.waitKey(1)
    pending=None
    print('1 indicador sonido; 2 otro indicador; 3 marcador físico; 4 cerrado; 5 abierto; '
          '6 resaltado/oculto; 7 negativo. Arrastrar ROI, Enter, G aprueba. U deshace; V revisión exhaustiva; Q/ESC/X salir.')
    try:
        while cv2.getWindowProperty(title,cv2.WND_PROP_VISIBLE)>=1:
            canvas=original.copy()
            data=json.loads((Path(root)/'annotations'/f'{identifier}.json').read_text(encoding='utf-8-sig'))
            for item in data['boxes']:
                x,y,w,h=item['box']
                cv2.rectangle(canvas,(x,y),(x+w,y+h),(0,255,0),2)
                cv2.putText(canvas,item['label'],(x,max(18,y-3)),cv2.FONT_HERSHEY_SIMPLEX,.45,(0,255,0),1)
            cv2.imshow(title,canvas)
            key=cv2.waitKey(20)&0xFF
            if key in (ord('q'),ord('Q'),27) or cv2.getWindowProperty(title,cv2.WND_PROP_VISIBLE)<1:
                break
            if ord('1')<=key<=ord('7'):
                box=cv2.selectROI(title,original,showCrosshair=True,fromCenter=False)
                if min(box[2:])>=6:
                    pending=(LABELS[key-ord('1')],box)
                    print('G confirma etiqueta y recorte reales; X cancela.')
            if key in (ord('g'),ord('G')) and pending:
                add_box(root,identifier,*pending,approved=True)
                pending=None
            if key in (ord('x'),ord('X')):
                pending=None
            if key in (ord('v'),ord('V')):
                data['reviewed']=True
                data['fully_annotated_classes']=list(LABELS)
                save_json(Path(root)/'annotations'/f'{identifier}.json',data)
            if key in (ord('u'),ord('U')) and data['boxes']:
                data['boxes'].pop()
                data['reviewed']=False
                data['fully_annotated_classes']=[]
                save_json(Path(root)/'annotations'/f'{identifier}.json',data)
    finally:
        cv2.destroyAllWindows()


def box_metrics(predictions,truth,iou=.5):
    from physical_chest import box_iou
    if not 0<iou<=1:
        raise ValueError('IoU debe estar entre 0 y 1')
    matched={}
    def find(index,seen):
        choices=sorted(range(len(truth)),key=lambda j:box_iou(predictions[index],truth[j]),reverse=True)
        for j in choices:
            if j in seen or box_iou(predictions[index],truth[j])<iou:
                continue
            seen.add(j)
            if j not in matched or find(matched[j],seen):
                matched[j]=index
                return True
        return False
    tp=sum(find(index,set()) for index in range(len(predictions)))
    fp,fn=len(predictions)-tp,len(truth)-tp
    return {'tp':tp,'fp':fp,'fn':fn,'precision':tp/(tp+fp) if tp+fp else None,'recall':tp/(tp+fn) if tp+fn else None}


def evaluate_images(root,templates,include_calibration=False):
    from chest_indicator import ChestIndicatorDetector,load_templates
    from physical_chest import PhysicalChestDetector
    indicator=ChestIndicatorDetector(templates,roi=(0,0,1,1),inner_radius=0,outer_radius=2)
    physical=PhysicalChestDetector(templates,roi=(0,0,1,1))
    source_ids={t.source_asset for t in load_templates(templates) if t.source_asset}
    counts={label:{'tp':0,'fp':0,'fn':0,'images':0} for label in ('sound_chest','closed','open','highlighted')}
    records=[]
    for path in sorted((Path(root)/'assets').glob('*.json')):
        asset,media=load_asset(root,path.stem)
        if asset['media_type']!='image':
            continue
        annotation=json.loads((Path(root)/'annotations'/path.name).read_text(encoding='utf-8-sig'))
        overlap=asset['id'] in source_ids or asset['split']=='calibration'
        if overlap and not include_calibration:
            records.append({'asset_id':asset['id'],'excluded':'Referencia usada para calibración'})
            continue
        image=cv2.imread(str(media))
        detected=indicator.detect(image)
        objects=physical.detect(image)
        image_record={'asset_id':asset['id'],'source':asset['source'],'split':asset['split'],
                      'calibration_overlap':overlap,'sound':detected,'physical':objects,'metrics':{}}
        height,width=image.shape[:2]
        for label in counts:
            if not annotation.get('reviewed') or label not in annotation.get('fully_annotated_classes',[]):
                continue
            expected=[]
            for item in annotation['boxes']:
                if item['label']==label and item.get('approved'):
                    x,y,w,h=item['box'];expected.append((x/width,y/height,w/width,h/height))
            predictions=[d['box'] for d in detected] if label=='sound_chest' else [d['box'] for d in objects if d['state']==label]
            metrics=box_metrics(predictions,expected)
            image_record['metrics'][label]=metrics
            for key in ('tp','fp','fn'):
                counts[label][key]+=metrics[key]
            counts[label]['images']+=1
        records.append(image_record)
    metrics={}
    for label,count in counts.items():
        if count['images']==0:
            metrics[label]=None
            continue
        tp,fp,fn=(count[k] for k in ('tp','fp','fn'))
        metrics[label]={**count,'precision':tp/(tp+fp) if tp+fp else None,'recall':tp/(tp+fn) if tp+fn else None}
    return {'protocol':'Comprobación de referencias de una misma sesión; NO validación independiente',
            'include_calibration':include_calibration,'metrics':metrics,'images':records,
            'warning':'No mide conteo temporal ni destrucción. Clases no anotadas exhaustivamente tienen métricas null.'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=ROOT/'dataset'/'references')
    sub=parser.add_subparsers(dest='command',required=True)
    importer=sub.add_parser('import')
    importer.add_argument('files',type=Path,nargs='+')
    importer.add_argument('--split',choices=('calibration','evaluation','unassigned'),default='unassigned')
    label=sub.add_parser('annotate-image');label.add_argument('--id',required=True)
    video=sub.add_parser('annotate-video');video.add_argument('--id',required=True)
    export=sub.add_parser('export');export.add_argument('--templates',type=Path,default=ROOT/'calibration'/'templates')
    evaluation=sub.add_parser('evaluate')
    evaluation.add_argument('--templates',type=Path,default=ROOT/'calibration'/'templates')
    evaluation.add_argument('--include-calibration',action='store_true')
    evaluation.add_argument('--output',type=Path,default=ROOT/'diagnostics'/'reference_evaluation.json')
    args=parser.parse_args()
    try:
        if args.command=='import':
            for path in args.files: print(import_asset(path,args.root,args.split),path)
        elif args.command=='annotate-image':
            annotate_image(args.root,args.id)
        elif args.command=='annotate-video':
            _,path=load_asset(args.root,args.id)
            annotate(path,ROOT/'calibration'/'templates',Path(args.root)/'annotations'/f'{args.id}.events.json',source_asset=args.id)
        elif args.command=='export':
            print('Plantillas exportadas:',export_templates(args.root,args.templates))
        else:
            report=evaluate_images(args.root,args.templates,args.include_calibration)
            save_json(args.output,report)
            print(json.dumps(report['metrics'],indent=2,ensure_ascii=False))
        return 0
    except (OSError,ValueError,cv2.error) as exc:
        print(f'Error: {exc}');return 1


if __name__=='__main__':
    raise SystemExit(main())

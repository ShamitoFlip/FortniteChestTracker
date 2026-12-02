"""Anotación temporal de identidades y diagnóstico de asociaciones sobre vídeos externos."""
import argparse
import json
import math
from pathlib import Path
import cv2
import numpy as np

from observed_chests import ObservedDetector,KINDS
from physical_chest import box_iou
from visual_detector import build_detector
from indicator_tools import save_json
from yolo_dataset import ROOT,sha256


def prepare(video, target, sample_fps=2):
    if not math.isfinite(sample_fps) or not 0<sample_fps<=10:
        raise ValueError('Muestreo de anotación: 0 < FPS <= 10')
    target=Path(target)
    if target.exists():
        doc=json.loads(target.read_text(encoding='utf-8-sig'))
        if doc['source_sha256']!=sha256(video):
            raise ValueError('Las anotaciones pertenecen a otro vídeo')
        return doc
    capture=cv2.VideoCapture(str(video))
    try:
        fps=capture.get(cv2.CAP_PROP_FPS);count=int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if not capture.isOpened() or fps<=0 or count<1:
            raise ValueError('Vídeo ilegible')
        frames=[{'frame_index':i,'time':i/fps,'reviewed':False,'objects':[]}
                for i in range(0,count,max(1,round(fps/sample_fps)))]
        doc={'schema_version':1,'video':str(Path(video).resolve()),'source_sha256':sha256(video),
             'sample_fps':sample_fps,'reviewed_exhaustive':False,'frames':frames}
        save_json(target,doc)
        return doc
    finally:
        capture.release()


def annotate(video,target,sample_fps=2):
    doc=prepare(video,target,sample_fps)
    capture=cv2.VideoCapture(str(video))
    title='Tracker - identidades observadas (validacion)'
    index=0;identity=1;kind=0;loaded=-1;shown=False
    cv2.namedWindow(title,cv2.WINDOW_NORMAL);cv2.resizeWindow(title,1280,720)
    try:
        while True:
            if shown and cv2.getWindowProperty(title,cv2.WND_PROP_VISIBLE)<1:
                break
            row=doc['frames'][index]
            if loaded!=index:
                capture.set(cv2.CAP_PROP_POS_FRAMES,row['frame_index'])
                ok,frame=capture.read()
                if not ok:raise ValueError('Fotograma ilegible')
                loaded=index
            display=np.full((600,1280,3),25,np.uint8)
            display[:540,:960]=cv2.resize(frame,(960,540))
            for obj in row['objects']:
                x,y,w,h=obj['box']
                cv2.rectangle(display,(round(x*960),round(y*540)),(round((x+w)*960),round((y+h)*540)),(80,220,100),2)
                cv2.putText(display,obj['identity'],(round(x*960),max(15,round(y*540)-5)),0,.5,(80,220,100),1)
            lines=[f'Fotograma {index+1}/{len(doc["frames"])}',f't = {row["time"]:.2f}s',
                   f'ID REAL: cofre-{identity}',f'Clase: {KINDS[kind]}',
                   '1 fisico / 2 abierto','3 icono / 4 silueta','5 enterrado con evidencia',
                   '+ / - cambiar ID','B dibujar caja con ID actual','U quitar ultima',
                   'R revisar este fotograma','N / P navegar', 'Q / ESC salir',
                   f'Revisado: {row["reviewed"]}', 'Mismo ID para reapariciones',
                   'y evidencias del mismo cofre.']
            for i,text in enumerate(lines):cv2.putText(display,text,(975,26+i*28),0,.46,(220,220,220),1)
            cv2.putText(display,'Las cajas no revisadas no se usan para medir precision. Sin cajas + R = negativo.',(10,575),0,.55,(0,220,255),1)
            cv2.imshow(title,display);shown=True
            key=cv2.waitKey(30)&255
            if key in (27,ord('q')):break
            if ord('1')<=key<=ord('5'):kind=key-ord('1')
            if key in (ord('+'),ord('=')):identity+=1
            if key==ord('-'):identity=max(1,identity-1)
            if key==ord('n'):index=min(len(doc['frames'])-1,index+1)
            if key==ord('p'):index=max(0,index-1)
            if key==ord('b'):
                x,y,w,h=cv2.selectROI(title,frame,showCrosshair=True,fromCenter=False)
                if min(w,h)>=3:
                    height,width=frame.shape[:2]
                    row['objects'].append({'identity':f'cofre-{identity}','kind':KINDS[kind],
                                           'box':[x/width,y/height,w/width,h/height]})
                    row['reviewed']=False
            if key==ord('u') and row['objects']:
                row['objects'].pop();row['reviewed']=False
            if key==ord('r'):row['reviewed']=True
            doc['reviewed_exhaustive']=all(r['reviewed'] for r in doc['frames'])
            if key in (ord('b'),ord('u'),ord('r')):save_json(target,doc)
    finally:
        capture.release()
        try:cv2.destroyWindow(title)
        except cv2.error:pass


def association_metrics(predictions, frames):
    if len(predictions)!=len(frames):
        raise ValueError('Predicciones y etiquetas deben compartir fotogramas de muestreo')
    tp=fp=fn=switches=0
    previous={};assigned={};truth_ids=set()
    for prediction,frame in zip(predictions,frames,strict=True):
        expected=frame['objects']
        truth_ids.update(o['identity'] for o in expected)
        tracks=[t for t in prediction['tracks'] if t['visible'] and t['identity_confirmed'] and not t.get('merged_into')]
        choices={i:sorted([j for j,g in enumerate(expected) if box_iou(p['box'],g['box'])>=.5],
                         key=lambda j:box_iou(p['box'],expected[j]['box']),reverse=True) for i,p in enumerate(tracks)}
        assigned_boxes={}
        def augment(index,visited):
            for j in choices[index]:
                if j in visited:continue
                visited.add(j)
                if j not in assigned_boxes or augment(assigned_boxes[j],visited):
                    assigned_boxes[j]=index
                    return True
            return False
        for index in range(len(tracks)):augment(index,set())
        used_p=set(assigned_boxes.values());used_g=set(assigned_boxes);matches={}
        for j,i in assigned_boxes.items():
            matches.setdefault(expected[j]['identity'],set()).add(tracks[i]['id'])
        tp+=len(used_g);fp+=len(tracks)-len(used_p);fn+=len(expected)-len(used_g)
        for identity,ids in matches.items():
            if identity in previous and not (previous[identity]&ids):switches+=1
            previous[identity]=ids
            assigned.setdefault(identity,set()).update(ids)
    duplicates=sum(max(0,len(ids)-1) for ids in assigned.values())
    unique=predictions[-1]['unique'] if predictions else 0
    return {'sampled_observation_precision':tp/(tp+fp) if tp+fp else None,
        'sampled_observation_recall':tp/(tp+fn) if tp+fn else None,'tp':tp,'fp':fp,'fn':fn,
        'id_switches':switches,'duplicate_confirmed_identities':duplicates,
        'ground_truth_unique':len(truth_ids),'predicted_unique':unique,'unique_count_error':unique-len(truth_ids)}


def evaluate(video,output,truth=None,mode='hybrid',model=None,device='auto',area_ttl=8,final=False,dataset=ROOT/'dataset'):
    doc=json.loads(Path(truth).read_text(encoding='utf-8-sig')) if truth else None
    if doc and (doc.get('source_sha256')!=sha256(video) or not doc.get('reviewed_exhaustive') or
                not doc.get('frames') or not all(r.get('reviewed') for r in doc['frames'])):
        raise ValueError('Se requieren etiquetas del mismo vídeo y todos los fotogramas revisados')
    protocol='diagnostic_not_independent'
    if final:
        if mode not in ('yolo','hybrid-ai') or doc is None:
            raise ValueError('Prueba final requiere pesos específicos y etiquetas de identidades revisadas')
        from yolo_runtime import independent_video,checkpoint_metadata
        protocol=independent_video(dataset,video,checkpoint_metadata(model))
    capture=cv2.VideoCapture(str(video));backend=None
    try:
        fps=capture.get(cv2.CAP_PROP_FPS);count=int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if not capture.isOpened() or fps<=0:raise ValueError('Vídeo ilegible')
        frames=doc['frames'] if doc else [{'frame_index':i,'objects':[]} for i in range(0,count,max(1,round(fps/5)))]
        indices=[row['frame_index'] for row in frames]
        if indices!=sorted(set(indices)) or any(not 0<=i<count for i in indices):raise ValueError('Índices de fotogramas inválidos')
        options={}
        if mode in ('hybrid','yolo','hybrid-ai'):
            options.update(template_dir=ROOT/'calibration/templates',destruction_templates=ROOT/'calibration/destruction_templates')
        backend=ObservedDetector(build_detector(mode,model,device,**options),area_ttl=area_ttl,
                                 reid_seconds=max(60,area_ttl),diagnostic=True)
        backend.set_context('video')
        snapshots=[]
        cv2.setNumThreads(2)
        for row in frames:
            capture.set(cv2.CAP_PROP_POS_FRAMES,row['frame_index'])
            ok,frame=capture.read()
            if not ok:raise ValueError('No se pudo leer fotograma')
            backend.update(frame,row['frame_index']/fps)
            snapshots.append(backend.last_prediction.visual['observed'])
        report={'video':str(Path(video).resolve()),'protocol':protocol,'backend':mode,
            'metrics':association_metrics(snapshots,frames) if doc else None,'snapshots':snapshots,
            'warning':'Sin etiquetas de identidad no hay métricas reales. Las aperturas/destrucciones se evalúan aparte.'}
        save_json(output,report)
        return report
    finally:
        capture.release()
        if backend:backend.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    for name in ('prepare','annotate','evaluate'):
        child=sub.add_parser(name);child.add_argument('--video',type=Path,required=True)
        child.add_argument('--truth',type=Path,required=name!='evaluate')
        if name!='evaluate':child.add_argument('--sample-fps',type=float,default=2)
        else:
            child.add_argument('--output',type=Path,default=ROOT/'diagnostics/observed_evaluation.json')
            child.add_argument('--detector',choices=('hud','hybrid','yolo','hybrid-ai'),default='hybrid')
            child.add_argument('--model',type=Path);child.add_argument('--device',choices=('auto','cpu','cuda'),default='auto')
            child.add_argument('--observed-ttl',type=float,default=8)
            child.add_argument('--final-evaluation',action='store_true');child.add_argument('--dataset',type=Path,default=ROOT/'dataset')
    args=parser.parse_args()
    try:
        if args.command=='prepare':prepare(args.video,args.truth,args.sample_fps)
        elif args.command=='annotate':annotate(args.video,args.truth,args.sample_fps)
        else:
            report=evaluate(args.video,args.output,args.truth,args.detector,args.model,args.device,args.observed_ttl,args.final_evaluation,args.dataset)
            print(json.dumps({'metrics':report['metrics'],'protocol':report['protocol'],'report':str(args.output)},indent=2,ensure_ascii=False))
        return 0
    except KeyboardInterrupt:return 0
    except (OSError,ValueError,RuntimeError,KeyError,cv2.error) as exc:
        print(f'Error observados: {exc}');return 1


if __name__=='__main__':raise SystemExit(main())

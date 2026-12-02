"""Importación offline incremental. Selección visual NO significa detección de cofres."""
from collections import Counter,defaultdict
from datetime import datetime,timezone
import hashlib
import math
from pathlib import Path
from uuid import uuid4
import cv2
import numpy as np

from dataset_lock import dataset_lock
from indicator_tools import save_json
from reference_data import import_asset,load_asset
from media_paths import resolve_source_video
from yolo_dataset import ROOT,CLASSES,SPLITS,load,sha256,perceptual_hash,label_text,audit

KIND='smart_video'


def feature(frame,index,fps):
    """Descriptores baratos de apariencia, color e iluminación; sin semántica inventada."""
    thumb=cv2.resize(frame,(128,72),interpolation=cv2.INTER_AREA)
    gray=cv2.cvtColor(thumb,cv2.COLOR_BGR2GRAY)
    histogram=cv2.calcHist([thumb],[0,1,2],None,[4,4,4],[0,256]*3).flatten()
    histogram/=max(1,histogram.sum())
    vector=np.concatenate((cv2.resize(gray,(24,14)).flatten()/255.,histogram*3)).astype(np.float32)
    return {'index':index,'time':index/fps,'dhash':perceptual_hash(frame),'gray':gray,
            'hist':histogram,'vector':vector,'brightness':float(gray.mean()),
            'sharpness':float(cv2.Laplacian(gray,cv2.CV_32F).var()),
            'pixel_hash':hashlib.sha256(frame.tobytes()).hexdigest()}


def near(a,b):
    if a['pixel_hash']==b['pixel_hash']:return True
    if (a['dhash']^b['dhash']).bit_count()>2:return False
    difference=cv2.absdiff(a['gray'],b['gray'])
    # No basta un hash global: cambios locales/color pueden ser otro objeto pequeño.
    return (float(difference.mean())<=2 and int(difference.max())<=12 and
            float(np.abs(a['hist']-b['hist']).sum())<=.04)


def choose(candidates,maximum):
    """Diversidad de apariencia/tiempo más cambios y propuestas; deduplicación conservadora."""
    if not candidates:return []
    selected=[];active=np.ones(len(candidates),dtype=bool)
    duration=max(1,max(c['time'] for c in candidates))
    vectors=np.stack([c['vector'] for c in candidates]);times=np.array([c['time'] for c in candidates])
    bonus=np.array([.12*c['change']+.12*min(1,len(c.get('proposals',[])))+
                    .015*min(1,c['sharpness']/200) for c in candidates])
    novelty=np.full(len(candidates),.5)
    while active.any() and len(selected)<maximum:
        index=int(np.argmax(np.where(active,novelty+bonus,-np.inf)))
        best=candidates[index];active[index]=False
        if any(near(best,s) for s in selected):continue
        selected.append(best)
        distance=np.mean(np.abs(vectors-vectors[index]),axis=1)+.12*np.abs(times-times[index])/duration
        novelty=np.minimum(novelty,distance) if len(selected)>1 else distance
    return sorted(selected,key=lambda c:c['index'])


class ProposalEngine:
    """Reutiliza detectores existentes en CPU; ninguna caja se convierte en verdad."""
    def __init__(self,mode='visual',model=None,device='cpu',templates=ROOT/'calibration/templates'):
        self.mode=mode;self.network=None;self.status='Propuestas desactivadas'
        if mode=='visual':
            from physical_chest import PhysicalChestDetector
            from chest_indicator import ChestIndicatorDetector
            self.physical=PhysicalChestDetector(templates)
            self.indicators=ChestIndicatorDetector(templates)
            self.status=self.physical.status+' | '+self.indicators.status
        elif mode=='yolo':
            from yolo_detector import YoloObjects
            from model_registry import resolve_model
            if model is None:raise ValueError('--proposals yolo requiere --model entrenado')
            self.network=YoloObjects(resolve_model(model),device)
            self.status='Propuestas YOLO sin aprobar; puntuaciones sin calibrar'
        elif mode!='off':raise ValueError('Propuestas: visual, yolo u off')

    def __call__(self,frame):
        if self.mode=='off':return []
        detections=[]
        if self.network is not None:detections=self.network.update(frame)
        else:
            names={'closed':'chest_closed','open':'chest_open','highlighted':'chest_highlighted'}
            detections=[{**d,'class':names[d['state']],'source':'physical_orb'}
                        for d in self.physical.detect(frame) if d['state'] in names]
            detections.extend({**d,'class':'chest_sound_icon','source':'sound_reference'}
                              for d in self.indicators.detect(frame))
        result=[]
        for d in detections:
            x,y,w,h=d['box'];box=[CLASSES.index(d['class']),x+w/2,y+h/2,w,h]
            try:label_text([box])
            except ValueError:continue
            result.append({'box':box,'score':float(d['score']),'source':d['source'],
                           'requires_confirmation':True,'confidence_type':'sin_calibrar'})
        return result

    def close(self):
        if self.network is not None:self.network.model=None


def scan(video,interval,maximum,progress=print):
    cap=cv2.VideoCapture(str(video))
    try:
        fps=cap.get(cv2.CAP_PROP_FPS);total=int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if not cap.isOpened() or not math.isfinite(fps) or fps<=0 or total<=0:
            raise ValueError('Vídeo ilegible o sin FPS/duración válidos')
        stride=max(1,round(fps*interval));budget=max(60,maximum*6)
        buckets={};previous=None;sampled=0;consecutive=0;decoded=0
        # Memoria acotada: un representante por intervalo temporal del vídeo.
        for index in range(total):
            if not cap.grab():break
            decoded+=1
            if index%stride:continue
            ok,frame=cap.retrieve()
            if not ok:continue
            item=feature(frame,index,fps);sampled+=1
            item['change']=float(np.abs(item['gray'].astype(np.float32)-previous['gray']).mean()/255) if previous else 0
            duplicate=previous is not None and near(item,previous)
            previous=item
            if duplicate:consecutive+=1;continue
            bucket=min(budget-1,index*budget//total)
            rank=item['change']+.03*min(1,item['sharpness']/200)
            if bucket not in buckets or rank>buckets[bucket]['rank']:
                item['rank']=rank;buckets[bucket]=item
            if sampled%300==0:progress(f'  Explorando {index/fps:.0f}/{total/fps:.0f}s; muestras={sampled}')
        if decoded<total-max(2,round(fps)):
            raise ValueError(f'Lectura incompleta ({decoded}/{total} fotogramas); no se marca importado')
        if not buckets:raise ValueError('No se pudo leer ninguna muestra')
        return list(buckets.values()),{'fps':fps,'frame_count':total,'duration':total/fps,
            'sampled':sampled,'consecutive_duplicates':consecutive,'candidate_budget':budget,'decoded':decoded}
    finally:cap.release()


def session_for(path,inbox,override=None):
    if override is not None:
        if not override.strip():raise ValueError('La sesión no puede estar vacía')
        return override
    parts=Path(path).resolve().relative_to(Path(inbox).resolve()).parts
    return 'video-session:'+parts[0] if len(parts)>1 else 'video-inbox'


def duplicate_links(doc,limit=200):
    """Misma comprobación conservadora del auditor, incluyendo pendientes y descartados."""
    buckets=defaultdict(list);links=set();examples=[];count=0;cross_count=0
    # Las imágenes idénticas omitidas conservan procedencia para no ocultar fugas.
    items=list(doc['images'])
    for source_id,source in doc['sources'].items():
        items.extend({'id':f'duplicate_{source_id}_{ref["frame_index"]}',
                      'source_id':source_id,'dhash':ref['dhash']} for ref in source.get('duplicate_references',[]))
    for item in items:
        source=doc['sources'][item['source_id']]
        session=source['session_id'];split=source['split'];fingerprint=int(item['dhash'])
        candidates={pair for band in range(8) for pair in buckets[(band,(fingerprint>>(8*band))&255)]}
        for other,other_session,other_id,other_split in candidates:
            if session!=other_session and (fingerprint^other).bit_count()<=4:
                links.add(tuple(sorted((session,other_session))));count+=1
                cross=split in SPLITS and other_split in SPLITS and split!=other_split
                cross_count+=int(cross)
                if len(examples)<limit:examples.append({'a':other_id,'b':item['id'],'sessions':[other_session,session],
                                                       'partitions':[other_split,split],'cross_split':cross})
        for band in range(8):buckets[(band,(fingerprint>>(8*band))&255)].append((fingerprint,session,item['id'],split))
    return links,examples,{'total':count,'cross_split':cross_count}


def auto_split(root):
    """Asigna sesiones completas nuevas; nunca mueve fuentes antiguas o ya asignadas."""
    with dataset_lock(root):
        doc=load(root);links,examples,count=duplicate_links(doc)
        groups=defaultdict(list)
        for source in doc['sources'].values():groups[source['session_id']].append(source)
        parent={g:g for g in groups}
        def find(g):
            while parent[g]!=g:parent[g]=parent[parent[g]];g=parent[g]
            return g
        for a,b in links:parent[find(a)]=find(b)
        components=defaultdict(list)
        for g in groups:components[find(g)].append(g)
        assigned={split:set() for split in SPLITS}
        for group,sources in groups.items():
            for source in sources:
                if source['split'] in SPLITS:assigned[source['split']].add(find(group))
        warnings=[];changes={}
        for members in sorted(components.values(),key=lambda m:sorted(m)):
            sources=[s for g in members for s in groups[g]]
            pending=[s for s in sources if s.get('source_kind')==KIND and s['split']=='unassigned']
            if not pending:continue
            fixed={s['split'] for s in sources if s['split'] in SPLITS}
            # Un origen anterior sin partición también requiere decisión explícita.
            old_unassigned=any(s.get('source_kind')!=KIND and s['split']=='unassigned' for s in sources)
            if len(fixed)>1 or old_unassigned:
                warnings.append('No se asigna '+', '.join(sorted(members))+': duplicados relacionados con fuentes antiguas/conflictivas')
                continue
            if fixed:split=next(iter(fixed))
            elif len(assigned['train'])<2:split='train'
            elif not assigned['val']:split='val'
            elif not assigned['test']:split='test'
            else:split=min(SPLITS,key=lambda s:len(assigned[s])/{'train':.7,'val':.15,'test':.15}[s])
            for source in pending:source['split']=split;changes[source['session_id']]=split
            assigned[split].add(find(members[0]))
        # No reescribir el manifiesto si no hay cambios: respeta incluso los bytes previos.
        if changes:save_json(Path(root)/'yolo_manifest.json',doc)
        _,examples,count=duplicate_links(doc)
        if count['cross_split']:warnings.append('Hay posibles duplicados entre particiones ya asignadas; revisar antes de entrenar')
        report={'assignments':changes,'duplicate_pairs':examples,'duplicate_pair_count':count['total'],
                'cross_split_pair_count':count['cross_split'],'warnings':warnings}
        save_json(Path(root)/'video_imports/split_report.json',report)
        return report


def import_folder(root,inbox,maximum=60,interval=1.,session_id=None,engine=None,progress=print):
    root,inbox=Path(root).resolve(),Path(inbox).resolve()
    if not 1<=maximum<=1000 or not math.isfinite(interval) or not .1<=interval<=120:
        raise ValueError('--max-images 1–1000; --interval 0.1–120 segundos')
    if session_id is not None and not session_id.strip():raise ValueError('La sesión no puede estar vacía')
    inbox.mkdir(parents=True,exist_ok=True)
    report={'imported':[],'skipped':[],'errors':[]}
    for video in sorted(p for p in inbox.rglob('*') if p.is_file() and p.suffix.lower()=='.mp4'):
        try:
            digest=sha256(video)
            if digest in load(root)['sources']:
                report['skipped'].append(str(video));continue
            progress('Procesando '+str(video))
            # Copia con hash para que la revisión sobreviva a mover el original.
            identifier=import_asset(video,root/'yolo_sources')
            _,copied=load_asset(root/'yolo_sources',identifier)
            if sha256(copied)!=digest:raise ValueError('Copia del vídeo dañada o el original cambió durante la copia')
            pool,info=scan(copied,interval,maximum,progress)
            cap=cv2.VideoCapture(str(copied))
            try:
                for number,item in enumerate(pool):
                    cap.set(cv2.CAP_PROP_POS_FRAMES,item['index']);ok,frame=cap.read()
                    if not ok:raise ValueError('Fallo leyendo candidato; se puede reintentar la importación')
                    item['proposals']=engine(frame) if engine else []
                    if number and number%100==0:progress(f'  Propuestas {number}/{len(pool)}')
                selected=choose(pool,maximum);rows=[]
                for item in selected:
                    key=f'{digest}_{item["index"]:08d}'
                    cap.set(cv2.CAP_PROP_POS_FRAMES,item['index']);ok,frame=cap.read()
                    if not ok:raise ValueError('No se pudo extraer una imagen seleccionada')
                    image=root/'images/video_imports'/f'{key}.jpg';image.parent.mkdir(parents=True,exist_ok=True)
                    if not image.exists():
                        ok,jpeg=cv2.imencode('.jpg',frame,[cv2.IMWRITE_JPEG_QUALITY,95])
                        if not ok:raise OSError('No se pudo guardar fotograma')
                        temporary=image.with_name(image.name+'.'+uuid4().hex+'.tmp')
                        temporary.write_bytes(jpeg.tobytes());temporary.replace(image)
                    label=root/'labels/video_imports'/f'{key}.txt';label.parent.mkdir(parents=True,exist_ok=True)
                    try:
                        # Creación exclusiva: otro editor/importador nunca pierde sus cajas.
                        with label.open('x',encoding='utf-8'):pass
                    except FileExistsError:pass
                    decoded=cv2.imread(str(image))
                    rows.append({'id':key,'source_id':digest,'frame_index':item['index'],'time':item['time'],
                        'image':image.relative_to(root).as_posix(),'label':label.relative_to(root).as_posix(),
                        'image_sha256':sha256(image),'dhash':perceptual_hash(decoded),'boxes':[],
                        'reviewed':False,'width':frame.shape[1],'height':frame.shape[0],
                        'video_import':{'change':item['change'],'brightness':item['brightness'],
                            'sharpness':item['sharpness'],'proposals':item['proposals'],'discarded':False}})
            finally:cap.release()
            with dataset_lock(root):
                doc=load(root)
                if digest in doc['sources']:
                    report['skipped'].append(str(video));continue
                known={i['image_sha256']:i for i in doc['images']}
                kept=[];duplicates=[]
                for row in rows:
                    previous=known.get(row['image_sha256'])
                    if previous is not None:
                        duplicates.append({'image_id':previous['id'],'frame_index':row['frame_index'],
                            'time':row['time'],'dhash':row['dhash'],'image_sha256':row['image_sha256']})
                    else:kept.append(row);known[row['image_sha256']]=row
                doc['sources'][digest]={'video':str(copied),'source':str(video),
                    'session_id':session_for(video,inbox,session_id),'split':'unassigned','source_kind':KIND,
                    'duplicate_references':duplicates,
                    'imported_at':datetime.now(timezone.utc).isoformat(),'selection':{
                        **info,'selected':len(kept),'exact_duplicates_skipped':len(duplicates),
                        'selected_before_dataset_dedup':len(rows),'max_images':maximum,'interval':interval,
                        'method':'appearance_diversity_and_visual_proposals_not_chest_detection',
                        'proposal_status':getattr(engine,'status','Sin propuestas')}}
                doc['images'].extend(kept);save_json(root/'yolo_manifest.json',doc)
            report['imported'].append({'video':str(video),'id':digest,'frames':len(kept),'duplicates_skipped':len(duplicates)})
            progress(f'  Guardadas {len(kept)} imágenes PENDIENTES; {len(duplicates)} idénticas omitidas; ninguna caja aprobada')
        except (OSError,ValueError,cv2.error) as exc:
            report['errors'].append({'video':str(video),'error':str(exc)});progress('Error: '+str(exc))
    report['splits']=auto_split(root)
    save_json(root/'video_imports/last_import.json',report)
    return report


def discard(root,item_id,value=True,reason='manual_review'):
    """Retira del entrenamiento sin destruir imágenes ni etiquetas; siempre revisable."""
    with dataset_lock(root):
        doc=load(root);item=next(i for i in doc['images'] if i['id']==item_id)
        if 'video_import' not in item:raise ValueError('Solo se descartan elementos del importador')
        if item.get('reviewed'):raise ValueError('No se modifica una imagen confirmada')
        meta=item['video_import']
        if bool(meta.get('discarded'))==bool(value):return
        at=datetime.now(timezone.utc).isoformat()
        event={'action':'discard' if value else 'restore','kind':'manual','reason':reason,'at':at}
        if value:meta['discard_reason']={'kind':'manual','reason':reason,'at':at}
        else:
            if meta.get('discard_reason',{}).get('kind')=='auto_invalid' or meta.get('triage',{}).get('group')=='invalid':meta['invalid_restored']=True
            event['previous_reason']=meta.pop('discard_reason',{'kind':'legacy','reason':'not_recorded'})
        meta.setdefault('discard_history',[]).append(event)
        meta['discarded']=bool(value)
        save_json(Path(root)/'yolo_manifest.json',doc)


def summary(root):
    doc=load(root);items=doc['images'];reviewed=[i for i in items if i.get('reviewed')]
    imported=[i for i in items if 'video_import' in i]
    boxes=Counter(b[0] for i in reviewed for b in i['boxes'])
    _,pairs,count=duplicate_links(doc)
    return {'videos_processed':sum('video' in s for s in doc['sources'].values()),
        'videos_smart_imported':sum(s.get('source_kind')==KIND for s in doc['sources'].values()),
        'frames_extracted':len(items),'frames_smart_imported':len(imported),
        'exact_duplicates_skipped':sum(s.get('selection',{}).get('exact_duplicates_skipped',0) for s in doc['sources'].values()),
        'frames_pending':sum(not i.get('reviewed') and not i.get('video_import',{}).get('discarded') for i in items),
        'frames_discarded':sum(i['video_import'].get('discarded',False) for i in imported),
        'images_reviewed':len(reviewed),'boxes_by_class':{c:boxes[n] for n,c in enumerate(CLASSES)},
        'negatives':sum(not i['boxes'] for i in reviewed),
        'sessions_assigned':{s:sorted({v['session_id'] for v in doc['sources'].values() if v['split']==s}) for s in (*SPLITS,'unassigned')},
        'possible_duplicate_pairs':pairs,'possible_duplicate_pair_count':count['total'],
        'possible_cross_split_pair_count':count['cross_split'],'audit':audit(root)}


def save_sequence(root,source_id,at,kind,before=3.,after=3.,subtype=None):
    """Etiqueta humana temporal independiente de las cuatro clases YOLO y del contador."""
    if kind not in ('abierto','destruido','indeterminado','negativo'):raise ValueError('Evento inválido')
    if subtype not in (None,'DIRECTA','CONTENEDOR','SOPORTE') or subtype and kind!='destruido':
        raise ValueError('Subtipo solo para destrucciones')
    if any(not math.isfinite(v) for v in (at,before,after)) or at<0 or min(before,after)<0 or not 0<before+after<=60:
        raise ValueError('Tiempo/contexto inválidos: máximo 60s por secuencia')
    root=Path(root).resolve();doc=load(root);source=doc['sources'][source_id];video=resolve_source_video(root,source_id,source)
    cap=cv2.VideoCapture(str(video));writer=None;temporary=None
    try:
        fps=cap.get(cv2.CAP_PROP_FPS);total=int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if not cap.isOpened() or fps<=0 or not math.isfinite(fps) or at>=total/fps:raise ValueError('Tiempo fuera del vídeo')
        start=max(0,int((at-before)*fps));stop=min(total,math.ceil((at+after)*fps))
        if stop<=start:raise ValueError('El contexto solicitado no contiene fotogramas dentro del vídeo')
        payload={'source_id':source_id,'event_time':at,'start_frame':start,'stop_frame':stop,'kind':kind,'subtype':subtype}
        identifier=hashlib.sha256(str(sorted(payload.items())).encode()).hexdigest()
        target=root/'video_events'/f'{identifier}.avi';meta=target.with_suffix('.json')
        if meta.exists():
            if not target.is_file():raise ValueError('La secuencia anotada perdió su AVI; revisa el par de archivos')
            return meta
        target.parent.mkdir(parents=True,exist_ok=True);temporary=target.with_name(identifier+'.partial.avi')
        cap.set(cv2.CAP_PROP_POS_FRAMES,start);count=0;size=None
        for index in range(start,stop):
            ok,frame=cap.read()
            if not ok:raise ValueError('Secuencia incompleta; no se publica')
            scale=min(1,1280/frame.shape[1]);frame=cv2.resize(frame,(round(frame.shape[1]*scale),round(frame.shape[0]*scale)))
            if writer is None:
                size=(frame.shape[1]//2*2,frame.shape[0]//2*2)
                writer=cv2.VideoWriter(str(temporary),cv2.VideoWriter_fourcc(*'MJPG'),fps,size)
                if not writer.isOpened():raise OSError('No se pudo crear secuencia MJPG')
            writer.write(frame[:size[1],:size[0]]);count+=1
        writer.release();writer=None;temporary.replace(target)
        save_json(meta,{**payload,'id':identifier,'video':str(target),'source_video':str(video),
            'session_id':source['session_id'],'split_at_annotation':source['split'],
            'created_at':datetime.now(timezone.utc).isoformat(),'fps':fps,'resolution':list(size),
            'frames':count,'manual_review':True,'used_for_counters':False,'not_yolo_object_labels':True})
        return meta
    finally:
        cap.release()
        if writer is not None:writer.release()
        if temporary is not None:temporary.unlink(missing_ok=True)

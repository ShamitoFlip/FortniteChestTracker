"""Clasificación conservadora y reversible para organizar revisión, nunca verdad YOLO."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
import hashlib
import base64
import json
import math
import time
from copy import deepcopy
from contextlib import ExitStack
import cv2
import numpy as np
from auto_annotation import deduplicate, propagate, xywh
from physical_chest import box_iou
from dataset_lock import dataset_lock, DatasetBusyError
from indicator_tools import save_json
from yolo_dataset import load, sha256, label_text
from video_dataset import feature, near

VERSION=1
GROUPS=('possible_chest','uncertain','negative_candidate','invalid')


def now():return datetime.now(timezone.utc).isoformat()


def active_proposals(item):
    return [p for p in item.get('video_import',{}).get('proposals',[]) if p.get('state') not in ('rejected','accepted')]


def token(item):
    return hashlib.sha256(json.dumps(item,sort_keys=True).encode()).hexdigest()


def thumbnail(image):
    thumb=cv2.resize(image,(128,72),interpolation=cv2.INTER_AREA)
    ok,data=cv2.imencode('.jpg',thumb,[cv2.IMWRITE_JPEG_QUALITY,85])
    if not ok:raise ValueError('No se pudo crear descriptor visual')
    return base64.b64encode(data).decode('ascii')


def thumb_array(q):
    return cv2.imdecode(np.frombuffer(base64.b64decode(q['thumbnail']),dtype=np.uint8),cv2.IMREAD_COLOR)


def quality(image):
    if image is None:return {'invalid_reason':'decode_failed'}
    h,w=image.shape[:2]
    gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
    thumb=cv2.resize(image,(128,72),interpolation=cv2.INTER_AREA)
    small=cv2.cvtColor(thumb,cv2.COLOR_BGR2GRAY)
    metrics={'width':w,'height':h,'brightness':float(gray.mean()),'contrast':float(gray.std()),
             'dark_fraction':float((gray<8).mean()),'sharpness':float(cv2.Laplacian(small,cv2.CV_32F).var()),
             'thumbnail':thumbnail(image)}
    if min(h,w)<32:metrics['invalid_reason']='resolution_below_32px'
    elif metrics['dark_fraction']>.999 and gray.max()<12:metrics['invalid_reason']='uniform_black_frame'
    # Una escena oscura o borrosa conserva la duda, no se descarta automáticamente.
    contours,_=cv2.findContours(cv2.Canny(small,60,160),cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
    rectangles=0
    for contour in contours:
        poly=cv2.approxPolyDP(contour,.025*cv2.arcLength(contour,True),True)
        area=cv2.contourArea(poly)
        if len(poly)==4 and cv2.isContourConvex(poly) and 35<area<small.size*.4:rectangles+=1
    metrics['hard_negative_score']=min(1.,rectangles/8.)
    return metrics


def quality_ok(q):
    return not q.get('invalid_reason') and q.get('brightness',0)>35 and q.get('brightness',255)<225 and q.get('contrast',0)>20 and q.get('sharpness',0)>25


def classify(item,items,negative_refs=()):
    t=item['video_import']['triage'];q=t['quality'];ps=active_proposals(item)
    if q.get('invalid_reason'):return 'invalid',[q['invalid_reason']]
    if item.get('boxes'):return 'possible_chest',['existing_draft_boxes']
    if any(p['score']>=.6 for p in ps):return 'possible_chest',['visual_proposal_score_at_least_0.60']
    if ps:return 'uncertain',['weak_visual_proposals_hard_example']
    neighbors=[i for i in items if i['id']!=item['id'] and i['source_id']==item['source_id'] and abs(i.get('time',0)-item.get('time',0))<=3]
    if any(i.get('boxes') or active_proposals(i) for i in neighbors):
        return 'uncertain',['nearby_chest_evidence']
    if not quality_ok(q):return 'uncertain',['limited_visibility_or_quality']
    thumb=thumb_array(q).reshape(-1)
    for ref in negative_refs:
        if ref['source_id']!=item['source_id']:continue
        if np.abs(thumb.astype(float)-ref['thumbnail']).mean()<3:
            return 'negative_candidate',['similar_to_human_reviewed_negative',ref['id']]
    clean=[i for i in neighbors if i.get('video_import',{}).get('triage',{}).get('analysis_complete') and quality_ok(i['video_import']['triage']['quality']) and not active_proposals(i) and not i.get('boxes')]
    if any(i.get('time',0)<item.get('time',0) for i in clean) and any(i.get('time',0)>item.get('time',0) for i in clean):
        return 'negative_candidate',['good_visibility_and_analyzed_neighbors_without_evidence','requires_human_confirmation']
    return 'uncertain',['no_detection_is_not_proof_of_absence']


def descriptor(item):
    q=item['video_import']['triage']['quality']
    thumb=thumb_array(q)
    return feature(thumb,0,1)


def regroup(doc,negative_refs=(),exclude_ids=()):
    """No grupos entre videos/sesiones/particiones, ni herencia de decisiones humanas."""
    items=[i for i in doc['images'] if i['id'] not in exclude_ids and 'video_import' in i and not i.get('reviewed') and not i['video_import'].get('discarded') and i['video_import'].get('triage',{}).get('analysis_complete')]
    for item in items:
        t=item['video_import']['triage'];t['group'],t['reasons']=classify(item,doc['images'],negative_refs)
        t.pop('duplicate_of',None)
    buckets=defaultdict(list)
    for item in sorted(items,key=lambda i:(-i['video_import']['triage']['quality'].get('sharpness',0),i['id'])):
        t=item['video_import']['triage'];q=t['quality']
        if 'thumbnail' not in q:continue
        signature=tuple(sorted(tuple([p['box'][0]]+[round(v,1) for v in p['box'][1:]]) for p in active_proposals(item)))
        key=(item['source_id'],t['group'],signature,bool(item.get('boxes')))
        desc=descriptor(item)
        representative=next((other for other,other_desc in buckets[key] if near(desc,other_desc)),None)
        if representative is not None:t['duplicate_of']=representative['id']
        else:buckets[key].append((item,desc))


def triage_summary(root,document=None):
    # Reutilizar la instantánea de la bandeja sin volver a leer el manifiesto.
    doc=load(root) if document is None else document
    items=[i for i in doc['images'] if 'video_import' in i]
    pending=[i for i in items if not i.get('reviewed') and not i['video_import'].get('discarded')]
    counts=Counter(i['video_import'].get('triage',{}).get('group','not_analyzed') for i in pending)
    discards=[i for i in items if i['video_import'].get('discarded')]
    return {'groups_pending':{g:counts[g] for g in (*GROUPS,'not_analyzed')},'pending_review':len(pending),
            'classified':sum(bool(i['video_import'].get('triage',{}).get('analysis_complete')) for i in items),
            'proposals_pending':sum(len(active_proposals(i)) for i in pending),
            'negatives_confirmed':sum(bool(i.get('reviewed')) and not i['boxes'] for i in doc['images']),
            'discarded_reversible':len(discards),'auto_invalid_discarded':sum(i['video_import'].get('discard_reason',{}).get('kind')=='auto_invalid' for i in discards),
            'invalid_total':sum(i['video_import'].get('triage',{}).get('group')=='invalid' for i in items),
            'pending_errors':len(pending_errors(root)),
            'similar_frames_grouped':sum(bool(i['video_import'].get('triage',{}).get('duplicate_of')) for i in pending),
            'hard_negative_candidates':sum(i['video_import'].get('triage',{}).get('group')=='negative_candidate' and i['video_import']['triage']['quality'].get('hard_negative_score',0)>.25 for i in pending)}


class AnalysisConflict(ValueError):
    def __init__(self,message,**details):
        super().__init__(message);self.details=details


def changed_paths(before,after,prefix=''):
    if isinstance(before,dict) and isinstance(after,dict):
        result=[]
        for key in sorted(before.keys()|after.keys()):
            path=f'{prefix}.{key}' if prefix else key
            if key not in before or key not in after:result.append(path)
            else:result.extend(changed_paths(before[key],after[key],path))
        return result
    return [] if before==after else [prefix]


def context_token(doc,item,max_gap):
    neighbors=[i for i in doc['images'] if i.get('reviewed') and i['source_id']==item['source_id'] and 0<abs(i.get('time',0)-item.get('time',0))<=max_gap]
    return token({'source':doc['sources'].get(item['source_id']), 'neighbors':sorted(neighbors,key=lambda i:i['id'])})


def read_image(path):
    # Un solo buffer: la huella corresponde exactamente a los píxeles analizados.
    try:data=path.read_bytes()
    except FileNotFoundError:return 'missing',None
    digest=hashlib.sha256(data).hexdigest()
    image=cv2.imdecode(np.frombuffer(data,dtype=np.uint8),cv2.IMREAD_COLOR) if data else None
    return digest,image


def current_digest(path):
    try:return sha256(path)
    except FileNotFoundError:return 'missing'


def pending_errors(root):
    path=Path(root)/'video_imports/triage_pending_errors.json'
    if path.exists():return json.loads(path.read_text(encoding='utf-8')).get('items',{})
    # Recuperar fallos de informes anteriores sin alterar ese historial.
    history=Path(root)/'video_imports/triage_history.json';items={}
    for report in json.loads(history.read_text(encoding='utf-8')) if history.exists() else []:
        for row in report.get('results',[]):items.pop(row['id'],None)
        for error in report.get('errors',[]):items[error['id']]=error
    return items


def journal_outcome(root,identifier,error=None):
    # Lock de informes independiente: se puede registrar un fallo aunque el manifiesto esté ocupado.
    with dataset_lock(Path(root)/'video_imports/triage_reports'):
        items=pending_errors(root)
        if error is None:items.pop(identifier,None)
        else:
            old=items.get(identifier,{})
            items[identifier]=dict(error,first_seen=old.get('first_seen',now()),last_seen=now(),
                                  total_attempts=old.get('total_attempts',0)+error.get('attempts',1))
        save_json(Path(root)/'video_imports/triage_pending_errors.json',{'schema_version':1,'items':items})


def process_one(root,identifier,engine,analysis_key,repeat,discard_invalid,max_gap,run_id,force_retry,reject_missing=False):
    # Leer justo antes de inferir, no utilizar la instantánea del inicio del lote.
    snapshot=load(root)
    item=next((i for i in snapshot['images'] if i['id']==identifier),None)
    if item is None or item.get('reviewed') or item.get('video_import',{}).get('discarded'):
        return {'status':'concurrent_skipped'}
    item=deepcopy(item);expected=token(item);expected_context=context_token(snapshot,item,max_gap)
    path=root/item['image'];digest,image=read_image(path)
    if digest=='missing' and reject_missing:
        raise ValueError('El archivo desapareció durante un análisis anterior; restaurarlo antes de reintentar, no se descarta')
    if digest!='missing' and item.get('image_sha256') and digest!=item['image_sha256']:
        raise ValueError('La imagen cambió desde la importación; no se clasifica ni descarta')
    old=item['video_import'].get('triage',{})
    needs_discard=discard_invalid and old.get('group')=='invalid' and not item['video_import'].get('invalid_restored') and not item.get('boxes')
    cached_complete=not repeat and not force_retry and not needs_discard and old.get('analysis_key')==analysis_key and old.get('version')==VERSION and old.get('image_digest')==digest and old.get('analysis_complete')
    q=None;predictions=[]
    if not cached_complete:
        q=quality(image)
        if digest=='missing':q={'invalid_reason':'missing_file'}
        if not q.get('invalid_reason'):
            cached=item['video_import'].get('auto_annotation',{})
            compatible=cached and (cached.get('engine_signature')==getattr(engine,'signature',None) if cached.get('engine_signature') else cached.get('engine')==getattr(engine,'status','custom'))
            if repeat or not compatible:predictions=engine(image)
            predictions+=propagate(root,item,image,snapshot['images'],max_gap)
    with dataset_lock(root):
        doc=load(root);target=next((i for i in doc['images'] if i['id']==identifier),None)
        if target is None or target.get('reviewed') or target.get('video_import',{}).get('discarded'):
            return {'status':'concurrent_skipped'}
        if token(target)!=expected:
            raise AnalysisConflict('El estado del manifiesto cambió durante el análisis',kind='manifest_conflict',changed_fields=changed_paths(item,target)[:40],expected_token=expected,observed_token=token(target))
        if context_token(doc,target,max_gap)!=expected_context:
            raise AnalysisConflict('Cambió la sesión o una referencia temporal durante el análisis',kind='context_conflict')
        observed_digest=current_digest(path)
        if observed_digest!=digest:
            raise AnalysisConflict('El archivo de imagen cambió durante el análisis',kind='image_file_conflict',expected_digest=digest,observed_digest=observed_digest)
        if cached_complete:return {'status':'resumed_skipped'}
        meta=target['video_import'];ps=deduplicate(meta.get('proposals',[]));generated=0
        for p in deduplicate(predictions):
            if not any(p['box'][0]==o['box'][0] and box_iou(xywh(p['box']),xywh(o['box']))>.75 for o in ps):ps.append(p);generated+=1
        meta['proposals']=ps
        meta['triage']={'version':VERSION,'analysis_key':analysis_key,'at':now(),'image_digest':digest,'analysis_complete':True,'quality':q,'group':'invalid' if q.get('invalid_reason') else 'uncertain','reasons':[q['invalid_reason']] if q.get('invalid_reason') else ['awaiting_context'],'engine':getattr(engine,'status','custom')}
        if not q.get('invalid_reason'):meta['auto_annotation']={'at':now(),'engine':getattr(engine,'status','custom'),'engine_signature':getattr(engine,'signature',None)}
        if discard_invalid and q.get('invalid_reason') and not target.get('boxes') and not meta.get('invalid_restored'):
            meta['discarded']=True
            meta['discard_reason']={'kind':'auto_invalid','reason':q['invalid_reason'],'at':now(),'run_id':run_id}
            meta.setdefault('discard_history',[]).append(dict(meta['discard_reason'],action='discard'))
        save_json(root/'yolo_manifest.json',doc)
    return {'status':'processed','generated':generated,'time':item.get('time',0)}


def analyze(root,engine,limit=None,repeat=False,discard_invalid=False,max_gap=2.,progress=print,max_retries=2,ids=None,retry_errors_only=False):
    if limit is not None and limit<1:raise ValueError('--limit debe ser positivo')
    if not math.isfinite(max_gap) or max_gap<0:raise ValueError('--max-gap inválido')
    if type(max_retries) is not int or not 0<=max_retries<=5:raise ValueError('--max-retries debe estar entre 0 y 5')
    root=Path(root)
    with ExitStack() as stack:
        try:stack.enter_context(dataset_lock(root/'video_imports/classify_run'))
        except DatasetBusyError as exc:
            raise RuntimeError('Otra clasificación ya está en ejecución para este dataset; espera a que termine y reanuda con el mismo comando') from exc
        return analyze_locked(root,engine,limit,repeat,discard_invalid,max_gap,progress,max_retries,ids,retry_errors_only)


def analyze_locked(root,engine,limit,repeat,discard_invalid,max_gap,progress,max_retries,ids,retry_errors_only):
    snapshot=load(root);queued=pending_errors(root)
    report={'run_id':uuid4().hex,'at':now(),'processed':0,'resumed_skipped':0,'concurrent_skipped':0,'generated':0,'retries':0,'errors':[],'conflicts':[]}
    processed_ids=[];failed_ids=set()
    analysis_key=hashlib.sha256(repr((VERSION,max_gap,getattr(engine,'signature',getattr(engine,'status','custom')))).encode()).hexdigest()
    selected=set(ids) if ids is not None else None
    candidates=[i['id'] for i in snapshot['images'] if 'video_import' in i and (not i.get('reviewed') and not i['video_import'].get('discarded') or i['id'] in queued) and (selected is None or i['id'] in selected) and (not retry_errors_only or i['id'] in queued)]
    known={i['id'] for i in snapshot['images']}
    candidates.extend(identifier for identifier in queued if identifier not in known and (selected is None or identifier in selected))
    for identifier in candidates:
        if limit is not None and report['processed']>=limit:break
        for attempt in range(max_retries+1):
            try:
                physical_conflict=any(c.get('kind')=='image_file_conflict' for c in report['conflicts'] if c['id']==identifier) or any(c.get('kind')=='image_file_conflict' for c in queued.get(identifier,{}).get('conflicts',[]))
                result=process_one(root,identifier,engine,analysis_key,repeat,discard_invalid,max_gap,report['run_id'],identifier in queued,reject_missing=physical_conflict)
                report[result['status']]+=1
                report['generated']+=result.get('generated',0)
                journal_outcome(root,identifier)
                if result['status']=='processed':
                    processed_ids.append(identifier)
                    progress(f"Clasificadas {report['processed']}: {identifier[-18:]} · {result['time']:.2f}s")
                break
            except (OSError,ValueError,RuntimeError,cv2.error) as exc:
                retryable=isinstance(exc,(AnalysisConflict,DatasetBusyError))
                detail={'id':identifier,'attempt':attempt+1,**getattr(exc,'details',{})}
                if retryable:
                    detail['kind']=detail.get('kind','dataset_busy');report['conflicts'].append(detail)
                if retryable and attempt<max_retries:
                    report['retries']+=1
                    progress(f'Reintento {attempt+1}/{max_retries}: {identifier} ({exc})')
                    time.sleep(.05*(attempt+1));continue
                error={'id':identifier,'error':str(exc),'kind':detail.get('kind','analysis_error'),'attempts':attempt+1,'retryable':retryable,'run_id':report['run_id']}
                error['conflicts']=[c for c in report['conflicts'] if c['id']==identifier]
                if 'changed_fields' in detail:error['changed_fields']=detail['changed_fields']
                report['errors'].append(error);failed_ids.add(identifier)
                journal_outcome(root,identifier,error)
                progress(f'Error pendiente {identifier}: {exc}');break
    # Leer de nuevo las referencias humanas al agrupar; nunca reagrupar las filas fallidas.
    latest=load(root);negative_refs=[]
    for i in latest['images']:
        if i.get('reviewed') and not i['boxes']:
            image=cv2.imread(str(root/i['image']))
            if image is not None:negative_refs.append({'id':i['id'],'source_id':i['source_id'],'thumbnail':thumb_array({'thumbnail':thumbnail(image)}).reshape(-1).astype(float)})
    # Reintentos acotados también para el guardado final; lo ya guardado por imagen sobrevive.
    for attempt in range(max_retries+1):
        try:
            with dataset_lock(root):
                doc=load(root);regroup(doc,negative_refs,exclude_ids=set(pending_errors(root)));save_json(root/'yolo_manifest.json',doc)
                lookup={i['id']:i for i in doc['images']}
                report['results']=[]
                for identifier in processed_ids:
                    i=lookup.get(identifier)
                    if i is None:continue
                    meta=i['video_import'];t=meta.get('triage',{})
                    report['results'].append({'id':identifier,'group':t.get('group'),'reasons':t.get('reasons',[]),'discarded':meta.get('discarded',False),'duplicate_of':t.get('duplicate_of')})
                report['summary']=triage_summary(root)
                report['recommended_negative_sample']=[i['id'] for i in diverse_sample(doc['images'],12)]
            break
        except DatasetBusyError as exc:
            if attempt<max_retries:time.sleep(.05*(attempt+1));continue
            report['finalization_error']=str(exc);report['summary']=triage_summary(root)
    report['failed']=len(failed_ids);report['skipped']=report['resumed_skipped']+report['concurrent_skipped']
    report['deferred']=len(candidates)-report['processed']-report['skipped']-report['failed']
    report['pending_errors']=len(pending_errors(root))
    with dataset_lock(root/'video_imports/triage_reports'):
        path=root/'video_imports/triage_history.json'
        history=json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
        history.append(report);save_json(path,history)
        save_json(root/'video_imports/last_triage.json',report)
    return report


def diverse_sample(items,maximum=12):
    """Muestra de candidatos: novedad visual y contornos rectangulares difíciles."""
    pool=[i for i in items if not i.get('reviewed') and not i.get('boxes') and not i.get('video_import',{}).get('discarded') and i.get('video_import',{}).get('triage',{}).get('group')=='negative_candidate' and not i['video_import']['triage'].get('duplicate_of')]
    selected=[];vectors={i['id']:thumb_array(i['video_import']['triage']['quality']).astype(float).reshape(-1)/255 for i in pool}
    while pool and len(selected)<maximum:
        def score(i):
            novelty=min((float(np.abs(vectors[i['id']]-vectors[s['id']]).mean())+.15*(i['source_id']!=s['source_id']) for s in selected),default=1.)
            return novelty+.12*i['video_import']['triage']['quality'].get('hard_negative_score',0)
        best=max(pool,key=score);selected.append(best);pool.remove(best)
    return selected


def confirm_negatives(root,expected,preview_confirmed=False):
    """Commit bajo lock tras previsualización humana, sin confirmar duplicados ocultos."""
    if not preview_confirmed:raise ValueError('Se requiere vista previa y confirmación explícita')
    if not expected:raise ValueError('Lote vacío')
    root=Path(root)
    with dataset_lock(root):
        doc=load(root);lookup={i['id']:i for i in doc['images']};targets=[]
        for identifier,expected_token in expected.items():
            if identifier in pending_errors(root):raise ValueError('Hay un error de análisis pendiente; reintenta antes de confirmar un negativo')
            i=lookup[identifier];meta=i.get('video_import',{})
            if token(i)!=expected_token:raise ValueError('Cambió una imagen desde la vista previa. Abre el lote nuevamente')
            if 'video_import' not in i or i.get('reviewed') or meta.get('discarded') or i['boxes']:raise ValueError('El lote contiene imágenes protegidas o cajas existentes')
            if active_proposals(i):raise ValueError('Hay propuestas sin resolver: revisa la imagen individualmente')
            if meta.get('triage',{}).get('group','negative_candidate')!='negative_candidate':raise ValueError('Los dudosos/posibles cofres requieren revisión individual')
            path=root/i['image']
            if not path.is_file() or sha256(path)!=i['image_sha256'] or cv2.imread(str(path)) is None:raise ValueError('Imagen ilegible o modificada; no confirmar negativo')
            label=root/i['label']
            if not label.is_file() or label.read_text(encoding='utf-8-sig')!=label_text(i['boxes']):raise ValueError('Etiqueta modificada fuera de la interfaz')
            targets.append(i)
        # Todas las etiquetas ya están vacías: no reescribir archivos, solo la revisión explícita.
        for i in targets:
            i['reviewed']=True;meta=i['video_import'];meta['state']='reviewed'
            meta['negative_confirmation']={'at':now(),'previewed':True,'batch_size':len(targets)}
            for p in meta.get('proposals',[]):p['state']='rejected'
        save_json(root/'yolo_manifest.json',doc)
    return len(targets)

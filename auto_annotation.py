"""Propuestas offline: nunca escribe etiquetas ni aprueba imágenes."""
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
import hashlib
import math
import cv2
from dataset_lock import dataset_lock
from indicator_tools import save_json
from yolo_dataset import load, CLASSES, label_text
from physical_chest import PhysicalChestDetector, box_iou
from video_dataset import ProposalEngine


def xywh(b):
    return b[1]-b[3]/2,b[2]-b[4]/2,b[3],b[4]


def deduplicate(proposals):
    result=[]
    for p in sorted(proposals,key=lambda p:p['score'],reverse=True):
        label_text([p['box']])
        if not math.isfinite(p['score']) or not 0<=p['score']<=1:continue
        if any(p['box'][0]==q['box'][0] and box_iou(xywh(p['box']),xywh(q['box']))>.75 for q in result):continue
        p=dict(p,state=p.get('state','pending_review'),requires_confirmation=True)
        p.setdefault('confidence_type','sin_calibrar')
        p.setdefault('id',hashlib.sha256(repr((p['box'],p.get('source'))).encode()).hexdigest()[:20])
        result.append(p)
    return result


class ReferenceEngine:
    def __init__(self,root,mode='visual',model=None,device='auto'):
        if mode=='yolo' and str(model).lower()!='active':
            raise ValueError('Autoetiquetado YOLO requiere --model active, activado tras evaluación independiente con model_registry.py')
        self.base=ProposalEngine(mode,model,device)
        if self.base.network is not None:self.base.network.confidence=.15
        templates=[]
        kinds=('physical_closed','physical_open','physical_closed','physical_highlighted')
        self.icons=[]
        document=load(root)
        reference_signature=[]
        for item in document['images']:
            if not item.get('reviewed'):continue
            # Las etiquetas de evaluación no deben guiar las propuestas de entrenamiento.
            source=document['sources'][item['source_id']]
            if source.get('split') in ('val','test'):continue
            reference_signature.append((item['id'],item.get('image_sha256'),item['boxes']))
            image=cv2.imread(str(Path(root)/item['image']))
            if image is None:continue
            h,w=image.shape[:2]
            for n,b in enumerate(item['boxes']):
                x,y,bw,bh=xywh(b)
                crop=image[max(0,round(y*h)):min(h,round((y+bh)*h)),max(0,round(x*w)):min(w,round((x+bw)*w))].copy()
                if min(crop.shape[:2],default=0)<8:continue
                identifier=f'{item["id"]}:{n}'
                if b[0]==2:self.icons.append((identifier,crop));continue
                templates.append(SimpleNamespace(kind=kinds[b[0]],image=crop,id=identifier,source_asset=item['id']))
        self.references=PhysicalChestDetector('.',roi=(0,0,1,1),templates=templates)
        self.status=f'{self.base.status}; referencias: {len(templates)} objetos, {len(self.icons)} iconos'
        self.signature=hashlib.sha256(repr((reference_signature,mode,self.base.network.metadata['sha256'] if self.base.network else None)).encode()).hexdigest()

    def __call__(self,image):
        out=self.base(image)
        if self.base.network is not None:
            for p in out:p['model_sha256']=self.base.network.metadata['sha256']
        names={'closed':0,'open':1,'highlighted':3}
        for d in self.references.detect(image):
            if d['state'] not in names:continue
            x,y,w,h=d['box']
            out.append(dict(box=[names[d['state']],x+w/2,y+h/2,w,h],score=d['score'],source='reviewed_reference_orb',reference=d['template_id']))
        gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
        for identifier,crop in self.icons:
            for scale in (.8,1.,1.2):
                template=cv2.resize(cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY),None,fx=scale,fy=scale)
                h,w=template.shape
                if h>gray.shape[0] or w>gray.shape[1] or template.std()<8:continue
                scores=cv2.matchTemplate(gray,template,cv2.TM_CCOEFF_NORMED)
                for _ in range(4):
                    _,score,_,(x,y)=cv2.minMaxLoc(scores)
                    if score<.88:break
                    out.append(dict(box=[2,(x+w/2)/gray.shape[1],(y+h/2)/gray.shape[0],w/gray.shape[1],h/gray.shape[0]],score=score,source='reviewed_icon_template',reference=identifier))
                    scores[max(0,y-h//2):y+h//2+1,max(0,x-w//2):x+w//2+1]=-1
        return deduplicate(out)

    def close(self):self.base.close()


def propagate(root,item,image,items,max_gap):
    """Correspondencia local de apariencia desde vecinos confirmados, sin cadenas."""
    out=[];h,w=image.shape[:2];gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
    neighbors=sorted((i for i in items if i.get('reviewed') and i['source_id']==item['source_id'] and 0<abs(i.get('time',0)-item.get('time',0))<=max_gap),key=lambda i:abs(i['time']-item['time']))[:2]
    for previous in neighbors:
        frame=cv2.imread(str(Path(root)/previous['image']))
        if frame is None or frame.shape!=image.shape:continue
        for b in previous['boxes']:
            x,y,bw,bh=xywh(b);x,y,bw,bh=round(x*w),round(y*h),round(bw*w),round(bh*h)
            template=cv2.cvtColor(frame[max(0,y):y+bh,max(0,x):x+bw],cv2.COLOR_BGR2GRAY)
            if min(template.shape,default=0)<8 or template.std()<8:continue
            left,top=max(0,x-w//8),max(0,y-h//8)
            region=gray[top:min(h,y+bh+h//8),left:min(w,x+bw+w//8)]
            if any(a<b for a,b in zip(region.shape,template.shape)):continue
            scores=cv2.matchTemplate(region,template,cv2.TM_CCOEFF_NORMED)
            _,score,_,(dx,dy)=cv2.minMaxLoc(scores)
            if score<.9:continue
            th,tw=template.shape
            scores[max(0,dy-th//2):dy+th//2+1,max(0,dx-tw//2):dx+tw//2+1]=-1
            if scores.max()>score-.04:continue
            out.append(dict(box=[b[0],(left+dx+tw/2)/w,(top+dy+th/2)/h,tw/w,th/h],score=float(score)*.95,source='temporal_template',reference=previous['id'],gap_seconds=abs(previous['time']-item['time'])))
    return out


def auto_label(root,engine,limit=None,repeat=False,max_gap=2.,progress=print):
    if limit is not None and limit<1:raise ValueError('limit debe ser positivo')
    if not math.isfinite(max_gap) or max_gap<0:raise ValueError('max-gap debe ser finito y positivo')
    root=Path(root);snapshot=load(root);report=dict(processed=0,generated=0,errors=[])
    candidates=[i for i in snapshot['images'] if 'video_import' in i and not i.get('reviewed') and not i['video_import'].get('discarded') and (repeat or not i['video_import'].get('auto_annotation'))]
    for item in candidates[:limit]:
        try:
            image=cv2.imread(str(root/item['image']))
            if image is None:raise ValueError('Imagen ilegible')
            predictions=engine(image)+propagate(root,item,image,snapshot['images'],max_gap)
            with dataset_lock(root):
                doc=load(root);target=next(i for i in doc['images'] if i['id']==item['id'])
                if target.get('reviewed') or target['video_import'].get('discarded'):continue
                meta=target['video_import'];old=meta.get('proposals',[])
                merged=deduplicate(old)
                # Mantener decisiones humanas; registrar detectores coincidentes sin duplicar cajas.
                for p in deduplicate(predictions):
                    match=next((q for q in merged if p['box'][0]==q['box'][0] and box_iou(xywh(p['box']),xywh(q['box']))>.75),None)
                    if match is None:merged.append(p);report['generated']+=1
                    else:
                        evidence={k:p[k] for k in ('source','score','reference','model_sha256') if k in p}
                        evidence_list=match.setdefault('corroboration',[])
                        if evidence not in evidence_list:evidence_list.append(evidence)
                meta.update(proposals=merged,auto_annotation={'at':datetime.now(timezone.utc).isoformat(),'engine':getattr(engine,'status','custom'),'engine_signature':getattr(engine,'signature',None)},state='pending_review')
                save_json(root/'yolo_manifest.json',doc)
            report['processed']+=1
            if report['processed']%25==0:progress(f"Procesadas: {report['processed']}; propuestas nuevas: {report['generated']}")
        except (OSError,ValueError,cv2.error) as exc:report['errors'].append({'id':item['id'],'error':str(exc)})
    with dataset_lock(root):
        path=root/'video_imports/auto_history.json'
        import json
        history=json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
        history.append(dict(report,at=datetime.now(timezone.utc).isoformat()));save_json(path,history)
    return report


def priority(items,reference_items=None):
    """Incertidumbre, clases escasas y alternancia de videos/apariencias."""
    counts=Counter(b[0] for i in (reference_items if reference_items is not None else items) if i.get('reviewed') for b in i['boxes'])
    def rank(i):
        ps=[p for p in i.get('video_import',{}).get('proposals',[]) if p.get('state')!='rejected']
        return max((1-abs(p['score']-.5)+1/(1+counts[p['box'][0]]) for p in ps),default=1.5)
    ordered=sorted(items,key=lambda i:(-rank(i),i['id']));groups={}
    for i in ordered:groups.setdefault((i['source_id'],int(i.get('dhash',0))>>56),[]).append(i)
    result=[]
    while groups:
        for key in list(groups):
            result.append(groups[key].pop(0))
            if not groups[key]:del groups[key]
    return result


def annotation_stats(root):
    doc=load(root);items=doc['images'];ps=[p for i in items for p in i.get('video_import',{}).get('proposals',[])]
    accepted=sum(any(b[0]==p['box'][0] and box_iou(xywh(b),xywh(p['box']))>.75 for b in i['boxes']) for i in items if i.get('reviewed') for p in i.get('video_import',{}).get('proposals',[]) if p.get('state')!='rejected')
    path=Path(root)/'video_imports/auto_history.json'
    import json
    history=json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
    return dict(images_processed=sum(bool(i.get('video_import',{}).get('auto_annotation')) for i in items),proposals_generated=len(ps),proposals_accepted=accepted,errors=[e for r in history for e in r['errors']],runs=len(history))

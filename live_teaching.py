"""Capturas voluntarias pendientes. Nunca registra cofres en las estadísticas del juego."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time
from threading import BoundedSemaphore
from uuid import uuid4
import cv2

from hotkeys import BackgroundKeys
from indicator_tools import save_json
from yolo_dataset import CLASSES,load,label_text,sha256,perceptual_hash
from dataset_lock import dataset_lock

ACTIONS=(*CLASSES,'destruction_event','negative','undo')
DEFAULT_KEYS=dict(zip(('chest_closed','chest_sound_icon','chest_highlighted','chest_open',
                       'destruction_event','negative','undo'),range(0x75,0x7c)))


def key_bindings(overrides=()):
    mapping=dict(DEFAULT_KEYS)
    for entry in overrides:
        action,separator,key=entry.partition('=')
        if not separator or action not in ACTIONS or not re.fullmatch(r'F(?:[1-9]|1[0-9]|2[0-4])',key.upper()):
            raise ValueError('Tecla inválida; usa --teach-key chest_closed=F6 (F1–F24)')
        mapping[action]=0x70+int(key[1:])-1
    if len(set(mapping.values()))!=len(mapping):
        raise ValueError('Conflicto de enseñanza: dos acciones tienen la misma tecla')
    return mapping


class TeachingKeys(BackgroundKeys):
    def __init__(self,enabled=True,mapping=None):
        self.mapping=mapping or key_bindings()
        super().__init__(enabled=enabled,bindings={key:action for action,key in self.mapping.items()})
        self.active=True
        self.local_down=set();self.local_time={}

    def poll(self):
        pressed=super().poll()
        if self.read_state is not None:self.local_down.intersection_update(self.held)
        return pressed if self.active else []

    def local(self,key):
        if not self.active or key<=255:return None
        virtual=key>>16;action=self.bindings.get(virtual)
        if action is None:return None
        if self.read_state is not None:
            if virtual in self.local_down:return None
            self.local_down.add(virtual)
        else:
            now=time.monotonic();previous=self.local_time.get(virtual,-100)
            self.local_time[virtual]=now
            if now-previous<.25:return None
        return action


def suggestions(prediction,frame_time,max_age=1.5):
    """Solo propuestas para revisión: nunca son cajas aprobadas automáticamente."""
    if prediction is None or not 0<=frame_time-prediction.timestamp<=max_age:
        return []
    visual=prediction.visual
    candidates=[]
    for detection in visual.get('ai',{}).get('detections',[]):
        if detection['class'] in CLASSES and detection.get('score',0)>=.85:
            candidates.append((CLASSES.index(detection['class']),detection))
    for track in visual.get('physical',{}).get('tracks',[]):
        cls={'closed':0,'open':1,'highlighted':3}.get(track.get('physical_state'))
        if cls is not None and track.get('visible') and track.get('stable') and not track.get('uncertain') and track.get('score',0)>=.85:
            candidates.append((cls,track))
    for track in visual.get('tracks',[]):
        if track.get('visible') and track.get('stable') and not track.get('uncertain') and track.get('score',0)>=.85:
            candidates.append((2,track))
    result=[]
    for cls,source in candidates:
        x,y,w,h=source['box']
        box=[cls,x+w/2,y+h/2,w,h]
        try:label_text([box])
        except ValueError:continue
        if box not in [p['box'] for p in result]:
            result.append({'box':box,'score':float(source['score']),'prediction_time':prediction.timestamp,
                           'confidence_type':'sin_calibrar','requires_confirmation':True})
    return result


SCHEMA='''
CREATE TABLE IF NOT EXISTS images(id TEXT PRIMARY KEY,path TEXT NOT NULL,width INTEGER,height INTEGER,dhash TEXT);
CREATE TABLE IF NOT EXISTS requests(seq INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT UNIQUE NOT NULL,
 image_id TEXT NOT NULL,action TEXT NOT NULL,session_id TEXT NOT NULL,group_id TEXT NOT NULL,
 match_id INTEGER,created_at TEXT NOT NULL,state TEXT NOT NULL,metadata TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS teaching_pending ON requests(state,image_id);
'''


def annotation_digest(item):
    return hashlib.sha256(json.dumps({'boxes':item['boxes'],'reviewed':item['reviewed']},sort_keys=True).encode()).hexdigest() if item else None


class TeachingStore:
    def __init__(self,dataset):
        self.dataset=Path(dataset).resolve()
        self.root=self.dataset/'teaching'
        self.root.mkdir(parents=True,exist_ok=True)
        self.database=self.root/'teaching.sqlite3'
        with closing(self.connect()) as db,db:
            db.executescript(SCHEMA)

    def connect(self):
        db=sqlite3.connect(self.database,timeout=3)
        db.row_factory=sqlite3.Row
        return db

    def capture(self,frame,action,session_id,group_id,match_id,metadata=None):
        if action not in ACTIONS or action=='undo':raise ValueError('Acción de captura inválida')
        ok,png=cv2.imencode('.png',frame,[cv2.IMWRITE_PNG_COMPRESSION,3])
        if not ok:raise OSError('No se pudo codificar la captura')
        digest=hashlib.sha256(png.tobytes()).hexdigest()
        image=self.root/'captures'/f'{digest}.png';image.parent.mkdir(parents=True,exist_ok=True)
        if not image.exists():
            partial=image.with_name(digest+'.'+uuid4().hex+'.tmp');partial.write_bytes(png.tobytes());partial.replace(image)
        identifier=uuid4().hex
        details={'capture_resolution':[frame.shape[1],frame.shape[0]],'action':action,
                 'class':action if action in CLASSES else None,
                 'event':'destruido' if action=='destruction_event' else None,**(metadata or {})}
        with closing(self.connect()) as db,db:
            db.execute('INSERT OR IGNORE INTO images VALUES (?,?,?,?,?)',
                (digest,str(image),frame.shape[1],frame.shape[0],str(perceptual_hash(frame))))
            db.execute('INSERT INTO requests(id,image_id,action,session_id,group_id,match_id,created_at,state,metadata) VALUES (?,?,?,?,?,?,?,?,?)',
                (identifier,digest,action,session_id,group_id,match_id,details.get('captured_at',datetime.now(timezone.utc).isoformat()),'pending',json.dumps(details,ensure_ascii=False)))
        return identifier

    def pending(self):
        with closing(self.connect()) as db:
            return [dict(r) for r in db.execute('''SELECT i.*,r.group_id,COUNT(*) AS marks,MAX(r.seq) AS latest
                FROM images i JOIN requests r ON r.image_id=i.id WHERE r.state='pending'
                GROUP BY i.id,r.group_id ORDER BY latest DESC''')]

    def requests(self,image_id,group_id):
        with closing(self.connect()) as db:
            return [dict(r) for r in db.execute("SELECT * FROM requests WHERE image_id=? AND group_id=? AND state!='undone' ORDER BY seq",
                                              (image_id,group_id))]

    @staticmethod
    def item_id(image_id,group_id):
        return f'teach_{hashlib.sha256(group_id.encode()).hexdigest()[:16]}_{image_id}'

    def review(self,image_id,group_id):
        requests=self.requests(image_id,group_id)
        if not requests:raise ValueError('No hay solicitudes activas para esa imagen')
        with closing(self.connect()) as db:
            image=dict(db.execute('SELECT * FROM images WHERE id=?',(image_id,)).fetchone())
        if sha256(image['path'])!=image_id:raise ValueError('La captura original cambió; no reutilizar metadatos de otra imagen.')
        item_id=self.item_id(image_id,group_id)
        current=next((i for i in load(self.dataset)['images'] if i['id']==item_id),None)
        # Copia privada por imagen: el editor no tiene que cargar ni reescribir los 60 originales.
        stage=self.root/'reviews'/item_id/(annotation_digest(current) or 'new')
        if not (stage/'yolo_manifest.json').exists():
            row={'id':item_id,'image':image['path'],'label':'labels/example.txt',
                 'boxes':current['boxes'] if current else [],'reviewed':False,
                 'image_sha256':sha256(image['path']),'dhash':int(image['dhash']),
                 'source_id':group_id,'width':image['width'],'height':image['height'],'time':0}
            save_json(stage/'yolo_manifest.json',{'schema_version':1,'classes':list(CLASSES),'sources':{},'images':[row]})
        proposals=[]
        for request in requests:
            for proposal in json.loads(request['metadata']).get('proposals',[]):
                if request['action'] in CLASSES and proposal['box'][0]==CLASSES.index(request['action']) and proposal not in proposals:
                    proposals.append(proposal)
        return stage,requests,proposals,annotation_digest(current)

    def approve(self,image_id,group_id,boxes,expected_digest,allow_negative=False,keep_similar=False):
        label_text(boxes)
        if boxes and allow_negative:raise ValueError('La imagen tiene cajas: desmarca negativa o corrige las anotaciones.')
        if not boxes and not allow_negative:
            raise ValueError('Dibuja/acepta cajas o confirma explícitamente que la imagen es negativa.')
        requests=self.requests(image_id,group_id)
        if not requests:raise ValueError('La captura fue deshecha; actualiza la bandeja.')
        with closing(self.connect()) as db:
            image=dict(db.execute('SELECT * FROM images WHERE id=?',(image_id,)).fetchone())
        if sha256(image['path'])!=image_id:raise ValueError('La captura original fue modificada')
        item_id=self.item_id(image_id,group_id)
        with dataset_lock(self.dataset),closing(self.connect()) as pending_db,pending_db:
            pending_db.execute('BEGIN IMMEDIATE')
            requests=[dict(r) for r in pending_db.execute("SELECT * FROM requests WHERE image_id=? AND group_id=? AND state!='undone' ORDER BY seq",(image_id,group_id))]
            if not requests:raise ValueError('La captura fue deshecha; vuelve a abrir la bandeja.')
            doc=load(self.dataset)
            current=next((i for i in doc['images'] if i['id']==item_id),None)
            if annotation_digest(current)!=expected_digest:
                raise ValueError('El ejemplo cambió en otro editor; vuelve a abrir la revisión.')
            similar=[i['id'] for i in doc['images'] if i['id']!=item_id and
                     (int(i['dhash'])^int(image['dhash'])).bit_count()<=4]
            if similar and not keep_similar:
                raise ValueError('Imagen casi idéntica a otro ejemplo. Descártala o confirma que aporta objetos/variación válidos.')
            source='teach-session-'+hashlib.sha256(group_id.encode()).hexdigest()
            doc['sources'].setdefault(source,{'session_id':group_id,'split':'unassigned','source_kind':'live_teaching',
                                             'source':str(self.database)})
            row=current if current else {'id':item_id,'image':f'images/teaching/{item_id}.png',
                'label':f'labels/teaching/{item_id}.txt','source_id':source,'image_sha256':sha256(image['path']),
                'dhash':int(image['dhash']),'width':image['width'],'height':image['height'],'time':0}
            if row['source_id']!=source:raise ValueError('Origen incompatible; no reasignar sesiones existentes')
            target=self.dataset/row['image'];target.parent.mkdir(parents=True,exist_ok=True)
            if not target.exists():target.write_bytes(Path(image['path']).read_bytes())
            row.update(boxes=boxes,reviewed=True,teaching={'requests':[r['id'] for r in requests],
                'captures':[{'request_id':r['id'],'session_id':r['session_id'],'match_id':r['match_id'],
                             'created_at':r['created_at'],'action':r['action']} for r in requests],
                'sessions':sorted({r['session_id'] for r in requests}),
                'matches':sorted({r['match_id'] for r in requests if r['match_id'] is not None}),
                'manual_review':True,'similar_images':similar})
            label=self.dataset/row['label'];label.parent.mkdir(parents=True,exist_ok=True)
            partial=label.with_suffix('.tmp');partial.write_text(label_text(boxes),encoding='utf-8');partial.replace(label)
            if current is None:doc['images'].append(row)
            save_json(self.dataset/'yolo_manifest.json',doc)
            pending_db.execute("UPDATE requests SET state='approved' WHERE image_id=? AND group_id=? AND state='pending' AND action!='destruction_event'",
                       (image_id,group_id))
        return item_id

    def approve_event(self,image_id,group_id,subtype=None):
        if subtype not in (None,'DIRECTA','CONTENEDOR','SOPORTE'):raise ValueError('Subtipo inválido')
        with closing(self.connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            events=[dict(r) for r in db.execute("SELECT * FROM requests WHERE image_id=? AND group_id=? AND action='destruction_event' AND state='pending'",(image_id,group_id))]
            if not events:raise ValueError('No hay eventos F10 pendientes')
            for event in events:
                save_json(self.root/'events'/f'{event["id"]}.json',{**event,'state':'approved','kind':'destruido','subtype':subtype,
                    'manual_review':True,'used_for_counters':False,'not_a_yolo_class':True})
            for event in events:db.execute("UPDATE requests SET state='approved' WHERE id=?",(event['id'],))
        return len(events)

    def undo(self,session_id=None):
        # Orden uniforme de bloqueos entre revisión/undo: dataset y después SQLite.
        with dataset_lock(self.dataset),closing(self.connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            query="SELECT * FROM requests WHERE state!='undone'"
            row=db.execute(query+(' AND session_id=?' if session_id else '')+' ORDER BY seq DESC LIMIT 1',
                           (session_id,) if session_id else ()).fetchone()
            if row is None:return None
            request=dict(row)
            item_id=self.item_id(request['image_id'],request['group_id'])
            doc=load(self.dataset)
            item=next((i for i in doc['images'] if i['id']==item_id),None)
            if request['action']!='destruction_event' and item is not None and item.get('teaching'):
                item['reviewed']=False  # Conservar cajas y archivo; retirar solo su aprobación.
                save_json(self.dataset/'yolo_manifest.json',doc)
                db.execute("UPDATE requests SET state='pending' WHERE image_id=? AND group_id=? AND state='approved' AND action!='destruction_event'",
                           (request['image_id'],request['group_id']))
            db.execute("UPDATE requests SET state='undone' WHERE id=?",(request['id'],))
            event_file=self.root/'events'/f'{request["id"]}.json'
            if event_file.exists():
                data=json.loads(event_file.read_text(encoding='utf-8-sig'));data['state']='undone'
                save_json(event_file,data)
            return request['id']

    def discard(self,image_id,group_id):
        with closing(self.connect()) as db,db:
            db.execute("UPDATE requests SET state='undone' WHERE image_id=? AND group_id=? AND state='pending'",(image_id,group_id))


class LiveTeacher:
    """Un único escritor y cola limitada; PNG/SQLite nunca bloquean la captura."""
    def __init__(self,dataset,session_id,group_id=None,max_pending=4):
        self.store=TeachingStore(dataset)
        self.session_id=session_id;self.group_id=group_id or 'live-'+session_id
        self.slots=BoundedSemaphore(max_pending)
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='teaching-save')
        self.futures=[];self.status='Enseñanza activa; capturas pendientes de revisión';self.active=True
        self.closed=False

    def submit(self,action,frame,match_id,frame_time,prediction=None,monitor=1,fps=0):
        if not self.active:return False
        self.poll()
        if not self.slots.acquire(blocking=False):
            self.status='Cola de enseñanza llena: captura no aceptada; vuelve a pulsar.';return False
        image=frame.copy() if action!='undo' else None
        metadata={'frame_time':frame_time,'monitor':monitor,'capture_fps':fps,
                  'captured_at':datetime.now(timezone.utc).isoformat(),
                  'proposals':suggestions(prediction,frame_time) if action!='undo' else []}
        def work():
            try:
                return self.store.undo(self.session_id) if action=='undo' else self.store.capture(
                    image,action,self.session_id,self.group_id,match_id,metadata)
            finally:self.slots.release()
        self.futures.append(self.pool.submit(work))
        self.status=f'En cola: {action}; revisión posterior, sin modificar contadores.'
        return True

    def poll(self):
        for future in list(self.futures):
            if future.done():
                self.futures.remove(future)
                try:
                    result=future.result()
                    self.status=f'Enseñanza guardada: {result or "sin anotaciones que deshacer"}'
                except Exception as exc:self.status=f'Error guardando enseñanza: {exc}'

    def close(self):
        if self.closed:return
        self.closed=True
        self.active=False
        self.pool.shutdown(wait=True)
        self.poll()
        print(f'Enseñanza finalizada | grupo={self.group_id} | {self.status}',flush=True)

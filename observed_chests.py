"""Cofres observados: identidades de pantalla conservadoras, independientes de eventos.

Sin profundidad ni posición del jugador no se garantiza identidad en el mundo.
Los iconos solos no demuestran una identidad única; las coincidencias ambiguas
se conservan y no incrementan el contador único de la partida.
"""
from dataclasses import dataclass, field
import copy
import json
import math
from uuid import uuid4

import cv2
import numpy as np
from physical_chest import box_iou

KINDS = ('physical_visible', 'physical_open', 'sound_icon', 'revealed_silhouette', 'buried_candidate')
TERMINAL = ('ABIERTO', 'DESTRUIDO')


def similarity(a, b):
    if a is None or b is None:
        return None
    a, b = np.asarray(a, np.float32), np.asarray(b, np.float32)
    if a.shape != b.shape or not a.size:
        return None
    denominator = float(np.linalg.norm(a)*np.linalg.norm(b))
    return float(np.clip(np.dot(a, b)/denominator,-1,1)) if denominator>1e-8 else None


def appearance(frame, box, margin=0):
    h, w = frame.shape[:2]
    x,y,bw,bh = box
    left,top=max(0,int((x-bw*margin)*w)),max(0,int((y-bh*margin)*h))
    right,bottom=min(w,int((x+bw*(1+margin))*w)),min(h,int((y+bh*(1+margin))*h))
    patch=frame[top:bottom,left:right]
    if min(patch.shape[:2],default=0)<6:
        return None
    patch=cv2.resize(patch,(32,32),interpolation=cv2.INTER_AREA)
    hsv=cv2.cvtColor(patch,cv2.COLOR_BGR2HSV)
    hist=cv2.calcHist([hsv],[0,1],None,[8,4],[0,180,0,256]).ravel()
    hist=hist/max(float(np.linalg.norm(hist)),1e-6)
    gray=cv2.cvtColor(patch,cv2.COLOR_BGR2GRAY)
    edge=cv2.resize(cv2.Canny(gray,50,130),(8,8)).astype(np.float32).ravel()/255
    edge=edge/max(float(np.linalg.norm(edge)),1e-6)
    return np.concatenate((hist*.7,edge*.7)).tolist()


class ObservationExtractor:
    """Extrae apariencia y movimiento fuera del hilo de captura; nunca usa memoria del juego."""
    def __init__(self):
        self.previous=None

    def extract(self, frame, visual):
        observations=[]
        families=(('sound',visual.get('tracks',[])),('physical',visual.get('physical',{}).get('tracks',[])))
        for family,tracks in families:
            for track in tracks:
                if not track.get('visible'):
                    continue
                kind = ('sound_icon' if family=='sound' else
                        {'closed':'physical_visible','open':'physical_open','highlighted':'revealed_silhouette'}.get(track.get('physical_state')))
                if kind is None:
                    continue
                box=tuple(track['box'])
                observations.append({'source_ids':[track['id']],'kind':kind,'box':box,
                    'detector':family+'_detector',
                    'score':float(track.get('score',0)),'calibrated_confidence':None,
                    'appearance':appearance(frame,box),'context':appearance(frame,box,.6),
                    'uncertain':bool(track.get('uncertain',False)),
                    'transition':bool(track.get('transition'))})
        small=cv2.resize(cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY),(320,180))
        motion=None
        uncertain=bool(visual.get('camera_motion',False))
        if self.previous is not None:
            mask=np.zeros_like(small);mask[35:145,45:275]=255
            points=cv2.goodFeaturesToTrack(self.previous,80,.02,6,mask=mask)
            if points is not None and len(points)>=10:
                moved,status,_=cv2.calcOpticalFlowPyrLK(self.previous,small,points,None)
                if moved is not None and np.count_nonzero(status)>=10:
                    valid=status.ravel()>0
                    matrix,inliers=cv2.estimateAffinePartial2D(points[valid],moved[valid],method=cv2.RANSAC,ransacReprojThreshold=2)
                    if matrix is not None and inliers.mean()>=.65:
                        a,b,tx=matrix[0];c,d,ty=matrix[1]
                        if .9<math.hypot(a,b)<1.1 and math.hypot(tx/320,ty/180)<.18:
                            motion=[[float(a),float(b*180/320),float(tx/320)],
                                    [float(c*320/180),float(d),float(ty/180)]]
                        else:
                            uncertain=True
            if float(np.mean(cv2.absdiff(small,self.previous)))>40:
                uncertain=True
        self.previous=small
        return observations,motion,uncertain


@dataclass
class ObservedTrack:
    id: str
    first_seen: float
    last_seen: float
    box: tuple
    kind: str
    appearance: list | None
    context: list | None
    source_ids: set = field(default_factory=set)
    evidence_types: set = field(default_factory=set)
    hits: int = 1
    state: str = 'OBSERVADO'
    identity_confirmed: bool = False
    ambiguous: bool = False
    visible: bool = True
    score: float = 0
    merged_into: str | None = None
    resolved_event: str | None = None
    reliable_hits: int = 0


class ObservedChestManager:
    def __init__(self, match_id, area_ttl=8., reid_seconds=60., diagnostic=False):
        if not .2<=area_ttl<=120 or not area_ttl<=reid_seconds<=3600:
            raise ValueError('Memoria observada: 0.2 <= TTL <= 120; TTL <= reidentificación <= 3600')
        self.match_id,self.area_ttl,self.reid_seconds=match_id,area_ttl,reid_seconds
        self.diagnostic=diagnostic
        self.tracks={}
        self.co_visible=set()
        self.log=[]
        self.last_time=None
        self.event_ids=set()

    @staticmethod
    def family(kind):
        return 'sound' if kind=='sound_icon' else 'physical'

    def _log(self, state, reason, **data):
        self.log.append({'state':state,'reason':reason,**data})

    def _candidate(self, track, observation, timestamp):
        if track.merged_into or self.family(track.kind)!=self.family(observation['kind']):
            return None
        age=timestamp-track.last_seen
        if age>self.reid_seconds:
            return None
        app=similarity(track.appearance,observation.get('appearance'))
        context=similarity(track.context,observation.get('context'))
        if app is None or context is None:
            return None
        a,b=track.box,observation['box']
        distance=math.dist((a[0]+a[2]/2,a[1]+a[3]/2),(b[0]+b[2]/2,b[1]+b[3]/2))
        size=max(a[2]/max(b[2],1e-6),b[2]/max(a[2],1e-6),
                 a[3]/max(b[3],1e-6),b[3]/max(a[3],1e-6))
        alias=bool(track.source_ids & set(observation.get('source_ids',[])))
        transition=observation.get('transition') and alias and box_iou(a,b)>.5 and age<=2
        if not transition and (app<(.94 if age>2 else .84) or context<(.96 if age>2 else .82)):
            return None
        if distance>(.08 if age>self.area_ttl else .13) or size>1.8:
            return None
        return .36*app+.34*context+.25*max(0,1-distance/.13)+(.05 if alias else 0)

    def merge(self, survivor_id, other_id):
        """Fusionar únicamente tras prueba común de apariencia/contexto; nunca por cercanía sola."""
        a,b=self.tracks[survivor_id],self.tracks[other_id]
        if (a.id==b.id or a.merged_into or b.merged_into or frozenset((a.id,b.id)) in self.co_visible
                or self.family(a.kind)!=self.family(b.kind) or box_iou(a.box,b.box)<.75
                or (similarity(a.appearance,b.appearance) or 0)<.97
                or (similarity(a.context,b.context) or 0)<.97
                or a.resolved_event and b.resolved_event and a.resolved_event!=b.resolved_event):
            return False
        a.source_ids |= b.source_ids
        a.evidence_types |= b.evidence_types
        a.first_seen=min(a.first_seen,b.first_seen)
        a.identity_confirmed |= b.identity_confirmed
        if not a.resolved_event and b.resolved_event:
            a.resolved_event=b.resolved_event
            a.state=b.state
        b.merged_into=a.id
        b.visible=False
        self.co_visible={frozenset(a.id if key==b.id else key for key in pair) for pair in self.co_visible}
        self._log('FUSIONADO','Apariencia, contexto y superposición compatibles; sin presencia simultánea distinta',
                  track_id=b.id,merged_into=a.id)
        return True

    def update(self, observations, timestamp, motion=None, camera_uncertain=False):
        if not math.isfinite(timestamp) or self.last_time is not None and timestamp<=self.last_time:
            raise ValueError('Tiempos de observación deben ser crecientes')
        self.last_time=timestamp
        self.log=[]
        observations=[copy.deepcopy(o) for o in observations if o.get('kind') in KINDS and
            (o['kind']!='buried_candidate' or o.get('evidence_verified'))]
        for track in self.tracks.values():
            track.visible=False
            if motion is not None and not camera_uncertain:
                x,y,w,h=track.box
                corners=np.array([[x,y,1],[x+w,y,1],[x+w,y+h,1],[x,y+h,1]],np.float32)@np.array(motion,np.float32).T
                left,top=corners.min(axis=0);right,bottom=corners.max(axis=0)
                track.box=(float(left),float(top),float(right-left),float(bottom-top))
        # Duplicados de dos fuentes sobre el mismo objeto, no dos cajas cercanas.
        combined=[]
        for observation in observations:
            duplicate=next((o for o in combined if self.family(o['kind'])==self.family(observation['kind']) and
                o.get('detector') and observation.get('detector') and o['detector']!=observation['detector'] and
                o['kind']==observation['kind'] and box_iou(o['box'],observation['box'])>.85 and
                (similarity(o.get('appearance'),observation.get('appearance')) or 0)>.97 and
                (similarity(o.get('context'),observation.get('context')) or 0)>.97),None)
            if duplicate is None:
                combined.append(observation)
            else:
                duplicate['source_ids']=list(set(duplicate.get('source_ids',[])+observation.get('source_ids',[])))
                self._log('DUPLICADO','Dos fuentes coinciden en forma, contexto y extensión; una observación',sources=duplicate['source_ids'])
        candidates={}
        for index,observation in enumerate(combined):
            candidates[index]=sorted([(score,key) for key,t in self.tracks.items()
                if (score:=self._candidate(t,observation,timestamp)) is not None],reverse=True)
        used=set()
        visible=[]
        for index,observation in enumerate(combined):
            ranked=candidates[index]
            ambiguous = bool(observation.get('uncertain')) or camera_uncertain
            if len(ranked)>1 and ranked[0][0]-ranked[1][0]<.06:
                ambiguous=True
            target=ranked[0][1] if ranked else None
            if target is not None:
                competitors=[i for i,choices in candidates.items() if i!=index and choices and choices[0][1]==target]
                if competitors or target in used:
                    ambiguous=True
                    target=None
            if target is None and not ranked:
                linked=[t.id for t in self.tracks.values() if not t.merged_into and t.id not in used and
                        t.source_ids & set(observation.get('source_ids',[])) and timestamp-t.last_seen<=self.reid_seconds]
                if len(linked)==1:
                    # El backend conserva la misma hipótesis, pero cambió su apariencia:
                    # mantenerla como incierta, no crear otro cofre ni confirmar identidad.
                    target=linked[0];ambiguous=True;ranked=[(0.,target)]
            if target is None:
                # Una vista nueva parecida a un cofre perdido puede ser una reaparición,
                # no una identidad adicional. No incrementar automáticamente.
                confusing=any(not t.merged_into and not t.visible and t.id not in used and
                    timestamp-t.last_seen<=self.reid_seconds and self.family(t.kind)==self.family(observation['kind']) and
                    ((similarity(t.appearance,observation.get('appearance')) or 0)>.84 or
                     self.family(observation['kind'])=='sound' or t.kind!=observation['kind'])
                    for t in self.tracks.values())
                ambiguous |= confusing
                if len(self.tracks)>=512:
                    self._log('INDETERMINADO','Límite de memoria de pistas; no inventar más identidades')
                    continue
                key='obs-'+uuid4().hex
                track=ObservedTrack(key,timestamp,timestamp,tuple(observation['box']),observation['kind'],
                    observation.get('appearance'),observation.get('context'),ambiguous=ambiguous)
                self.tracks[key]=track
                self._log('OBSERVADO','Nueva hipótesis; requiere continuidad de apariencia y contexto',track_id=key)
                if ambiguous:
                    self._log('INDETERMINADO','Posible duplicado, cambio de representación o cámara incierta; no sumar único',track_id=key)
            else:
                track=self.tracks[target]
                used.add(target)
                track.hits+=1
                # Ambigüedad latente no se borra por repetir la misma caja.
                track.ambiguous |= ambiguous
                track.reliable_hits=track.reliable_hits+1 if not ambiguous and ranked[0][0]>=.95 else 0
                if track.ambiguous and track.reliable_hits>=3 and (track.identity_confirmed or not any(
                    t.id!=track.id and not t.merged_into and
                    (t.identity_confirmed or timestamp-t.last_seen<=self.area_ttl) and
                    self.family(t.kind)==self.family(track.kind) and
                    (similarity(t.appearance,observation.get('appearance')) or 0)>.84 and
                    frozenset((t.id,track.id)) not in self.co_visible for t in self.tracks.values())):
                    track.ambiguous=False
                reason=('Mismo ID de backend pero apariencia incompatible; conservar hipótesis incierta'
                        if ranked[0][0]==0 else 'Proximidad compensada + apariencia + contexto + continuidad')
                self._log('INDETERMINADO' if ambiguous else 'ASOCIADO',reason,
                          track_id=track.id,association_score=ranked[0][0])
            track.visible=True
            track.last_seen=timestamp
            track.box=tuple(observation['box'])
            track.kind=observation['kind']
            track.source_ids.update(observation.get('source_ids',[]))
            track.evidence_types.add(track.kind)
            track.score=float(observation.get('score',0))
            if observation.get('appearance') is not None:
                track.appearance=observation['appearance']
                track.context=observation.get('context')
            visible.append(track)
        # Una silueta y un cuerpo solo pueden compartir identidad con prueba visual
        # compatible. Un icono direccional jamás se fusiona con el cuerpo por posición.
        for track in visible:
            if not track.ambiguous or self.family(track.kind)=='sound':
                continue
            old=[t for t in self.tracks.values() if t.id!=track.id and t.identity_confirmed and not t.visible and
                 not t.merged_into and timestamp-t.last_seen<=self.reid_seconds and
                 self._candidate(t,{'box':track.box,'kind':track.kind,'appearance':track.appearance,
                     'context':track.context,'source_ids':list(track.source_ids)},timestamp) is not None]
            if len(old)==1 and not camera_uncertain and self.merge(old[0].id,track.id):
                old[0].visible=True;old[0].last_seen=timestamp;old[0].box=track.box
                old[0].ambiguous=False
        physical_memory=any(not t.merged_into and self.family(t.kind)=='physical' and timestamp-t.last_seen<=self.reid_seconds
                            for t in self.tracks.values())
        for track in self.tracks.values():
            if track.merged_into:
                continue
            if track.kind=='sound_icon' and physical_memory:
                track.ambiguous=True
            if track.state in TERMINAL:
                continue
            previous_state=track.state
            if track.ambiguous:
                track.state='INDETERMINADO'
            elif not track.visible:
                track.state='PERDIDO_DE_VISTA'
            else:
                track.state='RASTREADO' if track.hits>=3 and timestamp-track.first_seen>=.4 else 'OBSERVADO'
                if track.state=='RASTREADO' and self.family(track.kind)=='physical' and track.score>=.8 and track.appearance is not None and track.context is not None:
                    if not track.identity_confirmed:
                        self._log('IDENTIDAD_CONFIRMADA','Continuidad física con apariencia/contexto; cuenta única de partida',track_id=track.id)
                    track.identity_confirmed=True
            if track.state!=previous_state:
                self._log(track.state,'Cambio de estado de observación; ninguna desaparición genera un evento',track_id=track.id)
        current=[t for t in self.tracks.values() if t.visible and not t.merged_into]
        for index,a in enumerate(current):
            for b in current[index+1:]:
                if box_iou(a.box,b.box)<.5:
                    self.co_visible.add(frozenset((a.id,b.id)))
        return self.snapshot()

    def event_target(self, event):
        try:
            evidence=json.loads(event.evidence)
        except (ValueError,TypeError):
            return None
        if not isinstance(evidence,dict):
            return None
        proof=evidence.get('corroboration',{})
        source=proof.get('track_id') if isinstance(proof,dict) else None
        sources={source} if source else set()
        if not sources:
            for track in evidence.get('visual',{}).get('physical',{}).get('tracks',[]):
                transition=track.get('transition')
                if (transition and track.get('visible') and not track.get('uncertain') and track.get('score',0)>=.82
                        and abs(self.last_time-transition['open_at'])<=2):
                    sources.add(track['id'])
        sound_proof=(isinstance(proof,dict) and proof.get('kind')=='indicator_loss' and proof.get('stable') is True
                     and proof.get('ambiguous') is False and proof.get('camera_motion') is False)
        candidates=[t for t in self.tracks.values() if sources & t.source_ids and not t.merged_into and
                    (t.identity_confirmed or sound_proof and t.kind=='sound_icon') and
                    not t.ambiguous and self.last_time-t.last_seen<=3]
        return candidates[0] if len(candidates)==1 else None

    def resolve(self, track, event):
        if event.kind not in ('abierto','destruido'):
            return False
        if event.chest_id in self.event_ids:
            return False
        self.event_ids.add(event.chest_id)
        if track is None:
            return True  # Apertura OCR sin pista previa sigue siendo válida.
        if track.resolved_event:
            self._log('EVENTO_DUPLICADO','Identidad ya procesada; no incrementar nuevamente',track_id=track.id)
            return False
        track.state='ABIERTO' if event.kind=='abierto' else 'DESTRUIDO'
        track.resolved_event=event.chest_id
        self._log(track.state,'Evento confirmado por backend; observación no genera eventos',track_id=track.id)
        return True

    def snapshot(self):
        timestamp=self.last_time or 0
        tracks=[{'id':t.id,'first_seen':t.first_seen,'last_seen':t.last_seen,'box':list(t.box),
            'evidence_types':sorted(t.evidence_types),'state':t.state,'visible':t.visible,
            'identity_confirmed':t.identity_confirmed,'ambiguous':t.ambiguous,'score':t.score,
            'calibrated_confidence':None,'source_ids':sorted(t.source_ids),'merged_into':t.merged_into,
            'area_until':t.last_seen+self.area_ttl,
            'resolved_event':t.resolved_event,'in_area':not t.merged_into and not t.ambiguous and
                t.state not in TERMINAL and timestamp-t.last_seen<=self.area_ttl} for t in self.tracks.values()]
        return {'match_id':self.match_id,'timestamp':timestamp,'area':sum(t['in_area'] for t in tracks),
            'unique':sum(t['identity_confirmed'] and not t['merged_into'] for t in tracks),
            'tracks':tracks,'diagnostics':copy.deepcopy(self.log) if self.diagnostic else [],
            'status':'Identidad visual experimental; iconos aislados no confirman únicos; puntuaciones sin calibrar'}


class ObservedDetector:
    """Envoltorio del backend; contexto de partida fijado al enviar cada inferencia."""
    def __init__(self, backend, area_ttl=8., reid_seconds=60., diagnostic=False, draw=False):
        if not .2<=area_ttl<=120 or not area_ttl<=reid_seconds<=3600:
            raise ValueError('Configuración de memoria observada inválida')
        self.backend=backend
        self.extractor=ObservationExtractor()
        self.options=dict(area_ttl=area_ttl,reid_seconds=reid_seconds,diagnostic=diagnostic)
        self.draw=draw
        self.context=None
        self.managers={}
        self.last_prediction=backend.last_prediction

    def __getattr__(self,name):
        return getattr(self.backend,name)

    def set_context(self,match_id):
        if match_id!=self.context:
            self.extractor=ObservationExtractor()
        self.context=match_id
        if match_id is not None and match_id not in self.managers:
            self.managers[match_id]=ObservedChestManager(match_id,**self.options)
            while len(self.managers)>2:
                self.managers.pop(next(iter(self.managers)))

    def _attach(self,snapshot):
        self.last_prediction.visual['observed']={**snapshot,'draw':self.draw,'diagnostic':self.options['diagnostic']}

    def update(self,frame,timestamp):
        events=self.backend.update(frame,timestamp)
        self.last_prediction=self.backend.last_prediction
        if self.context is None:
            self._attach({'match_id':None,'timestamp':timestamp,'area':0,'unique':0,'tracks':[],'diagnostics':[]})
            return events
        observations,motion,uncertain=self.extractor.extract(frame,self.last_prediction.visual)
        manager=self.managers[self.context]
        manager.update(observations,timestamp,motion,uncertain)
        accepted=[]
        from dataclasses import replace
        for event in events:
            track=manager.event_target(event)
            if manager.resolve(track,event):
                try:
                    data=json.loads(event.evidence)
                except (ValueError,TypeError):
                    data={'original_evidence':event.evidence}
                if not isinstance(data,dict):
                    data={'original_evidence':data}
                data['observed_match_id']=self.context
                if track:
                    data['observed_track_id']=track.id
                accepted.append(replace(event,evidence=json.dumps(data,ensure_ascii=False)))
        self._attach(manager.snapshot())
        return accepted

    def finish(self):
        finish=getattr(self.backend,'finish',None)
        if finish:
            finish()
        self.last_prediction=self.backend.last_prediction
        if self.context in self.managers:
            self._attach(self.managers[self.context].snapshot())

    def close(self):
        try:
            self.backend.close()
        finally:
            self.last_prediction=self.backend.last_prediction
            if self.context in self.managers:
                self._attach(self.managers[self.context].snapshot())

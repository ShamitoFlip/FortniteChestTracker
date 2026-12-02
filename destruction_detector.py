"""Evidencia visual localizada y candidatos de destrucción. SIN validación independiente.

Las reglas producen propuestas revisables, no eventos contables. Ni botín ni halo
demuestran una rotura. Las referencias ORB no constituyen un modelo entrenado.
"""
from collections import deque
from dataclasses import replace
import copy
from pathlib import Path
import cv2
import numpy as np

from chest_indicator import IndicatorTracker, load_templates
from physical_chest import PhysicalChestDetector, box_iou

SUBTYPES = ('DIRECTA', 'CONTENEDOR', 'SOPORTE')
STRUCTURE_KINDS = {'structure_container':'CONTENEDOR', 'structure_support':'SOPORTE'}


def related(chest, structure, subtype):
    """Relación geométrica explícita; proximidad por sí sola no demuestra contención."""
    x,y,w,h = chest
    sx,sy,sw,sh = structure
    overlap = max(0,min(x+w,sx+sw)-max(x,sx))/max(w,1e-9)
    if subtype == 'CONTENEDOR':
        inside = (x >= sx and x+w <= sx+sw and y >= sy and y+h <= sy+sh)
        return inside and w*h < .8*sw*sh
    if subtype == 'SOPORTE':
        # La base del cofre toca la parte superior del soporte observado.
        return overlap >= .7 and abs(y+h-sy) <= max(.035,.25*h)
    return False


def contains(box, point, margin=.015):
    x,y,w,h = box
    return x-margin <= point[0] <= x+w+margin and y-margin <= point[1] <= y+h+margin


class DestructionMachine:
    """Asocia daño y pérdida a identidades físicas; abstención ante contradicciones."""
    def __init__(self, loss_seconds=.6, window=4):
        self.loss_seconds, self.window = loss_seconds, window
        self.cases = {}
        self.histories = {}
        self.last_time = None

    def update(self, observation, opened_ids=(), opening_notice=False):
        timestamp = observation['timestamp']
        if self.last_time is not None and timestamp <= self.last_time:
            raise ValueError('La evidencia de destrucción requiere tiempos crecientes')
        self.last_time = timestamp
        tracks = observation.get('physical',{}).get('tracks',[])
        structures = observation.get('structures',[])
        signals = observation.get('damage_signals',[])
        updates = []
        for track in tracks:
            identifier = track['id']
            history = self.histories.setdefault(identifier, {'closed':None,'relations':{},'damage':deque(maxlen=30),
                'last_bad':-100.,'opened':False,'lost':None,'box':track['box'],'last_contact':{},'notice':None})
            old = self.cases.get(identifier)
            if observation.get('camera_motion') or observation.get('color_shift') or track.get('uncertain'):
                history['last_bad'] = timestamp
                history['damage'].clear()
                history['relations'].clear()
            if track.get('visible'):
                history['box'] = track['box']
                history['lost'] = None
                if track.get('stable') and track.get('physical_state') == 'closed' and not track.get('uncertain'):
                    history['closed'] = timestamp
                    for structure in structures:
                        if (structure.get('visible') and structure.get('stable') and not structure.get('uncertain')
                                and related(track['box'],structure['box'],structure.get('subtype'))):
                            history['relations'][structure['id']] = copy.deepcopy(structure)
            elif history['lost'] is None:
                history['lost'] = track.get('missing_since') or timestamp
            if identifier in opened_ids or track.get('physical_state') == 'open' and track.get('visible'):
                history['opened'] = True
            # Un aviso OCR sin asociación no se adjudica a otro cofre, pero veta una rotura cercana.
            if opening_notice:
                history['notice'] = timestamp
            contradiction = history['opened'] or (history['notice'] is not None and timestamp-history['notice']<=self.window)
            for signal in signals:
                if signal.get('kind') not in ('damage','collapse') or not signal.get('localized'):
                    continue
                if signal.get('kind') == 'damage' and history['closed'] is not None:
                    targets = []
                    point = signal['point']
                    if contains(history['box'],point):
                        targets.append(('DIRECTA',identifier))
                    for sid,structure in history['relations'].items():
                        # La relación debe haberse observado antes del golpe y seguir reciente.
                        if timestamp-structure['last_seen'] <= self.window and contains(structure['box'],point):
                            targets.append((structure['subtype'],sid))
                    if len(targets) == 1:
                        subtype,target = targets[0]
                        previous = history['last_contact'].get(target)
                        # Un anillo persistente no son varios golpes independientes.
                        fresh = (previous is None or timestamp-previous[0]>.3 or
                                 np.linalg.norm(np.array(point)-previous[1])>.025)
                        history['last_contact'][target] = (timestamp,np.array(point))
                        if fresh:
                            history['damage'].append((timestamp,subtype,target))
            recent = [entry for entry in history['damage'] if timestamp-entry[0] <= self.window]
            groups = {(subtype,target) for _,subtype,target in recent}
            subtype = next(iter(groups))[0] if len(groups)==1 else None
            target = next(iter(groups))[1] if len(groups)==1 else None
            times = sorted({round(t,3) for t,kind,sid in recent if kind==subtype and sid==target})
            repeated = len(times)>=2 and times[-1]-times[0] >= .08
            loss = history['lost']
            persistent = loss is not None and timestamp-loss >= self.loss_seconds
            prior = history['closed'] is not None and (loss is None or 0 <= loss-history['closed'] <= 2)
            stable_view = (not observation.get('camera_motion') and not observation.get('color_shift')
                           and (not times or history['last_bad'] < times[0]-.2))
            # Una señal de cambio local debe estar vinculada al mismo objeto/estructura.
            collapse = any(s.get('kind')=='collapse' and s.get('localized') and
                           s.get('target_id')==target for s in signals)
            structure_lost = subtype=='DIRECTA' or any(s['id']==target and not s['visible'] and
                s.get('missing_since') is not None and timestamp-s['missing_since']>=self.loss_seconds
                for s in structures)
            proof = prior and repeated and persistent and collapse and structure_lost and stable_view and not contradiction
            if proof:
                state,reason = 'indeterminado','Evidencias reunidas; reconocimiento de rotura pendiente de validación independiente'
            elif contradiction:
                state,reason = 'indeterminado','Apertura o evidencia contradictoria: se veta destrucción; requiere revisión'
            elif not stable_view:
                state,reason = 'indeterminado','Movimiento, asociación ambigua o cambio global de color: no inferir rotura'
            elif persistent:
                state,reason = 'indeterminado','Pérdida sin daño, relación y rotura localizada suficientes'
            elif recent:
                state,reason = 'posible_destruccion','Daño localizado; esperando pérdida persistente y cambio estructural'
            else:
                state,reason = 'visible' if track.get('visible') else 'perdido','Sin evidencia concluyente de destrucción'
            case = {'track_id':identifier,'state':state,'reason':reason,'proposed_kind':'destruido' if repeated else None,
                'subtype':subtype,'structure_id':target if subtype!='DIRECTA' else None,'box':history['box'],
                'timestamp':timestamp,'evidence_complete':bool(proof),'validated':False,
                'evidence':{'prior_chest':prior,'repeated_damage':repeated,'persistent_loss':persistent,
                            'localized_collapse':collapse,'structure_lost':structure_lost,
                            'stable_view':stable_view,'opening_conflict':bool(contradiction),
                            'spatial_relation':subtype=='DIRECTA' or bool(history['relations'])},
                'diagnostics':{'closed_at':history['closed'],'missing_since':loss,
                    'relations':list(history['relations'].values()),'damage_observations':list(recent)}}
            self.cases[identifier] = case
            if old is None or any(old.get(k)!=case[k] for k in ('state','reason','subtype','evidence')):
                updates.append(copy.deepcopy(case))
        active = {t['id'] for t in tracks}
        for identifier in list(self.histories):
            if identifier not in active:
                self.histories.pop(identifier)
                self.cases.pop(identifier,None)
        return updates

    def finish(self):
        updates=[]
        for case in self.cases.values():
            if case['state'] in ('perdido','posible_destruccion'):
                case.update(state='indeterminado',reason='Secuencia terminada sin evidencia concluyente; revisar')
                updates.append(copy.deepcopy(case))
        return updates


class DestructionVision:
    """ORB para estructuras + anillos de golpe + cambio local en gris, vetando cámara.

    La pérdida de características es un cambio, NO una clasificación semántica de
    destrucción. Por ello todos los resultados siguen siendo propuestas revisables.
    """
    status = 'Destrucciones: EXPERIMENTAL, propuestas sin contar; falta validación independiente'

    def __init__(self, template_dir):
        bank = load_templates(template_dir)
        originals = [t for t in bank if t.kind in STRUCTURE_KINDS][:12]
        self.reference_templates = [t for t in bank if t.kind in STRUCTURE_KINDS or
                                    t.kind in ('physical_closed','damage_weakpoint')][:8]
        self.subtypes = {t.id:STRUCTURE_KINDS[t.kind] for t in originals}
        self.model = PhysicalChestDetector(template_dir,templates=[replace(t,kind='physical_closed') for t in originals])
        self.tracker = IndicatorTracker(prefix='structure')
        self.chest_tracker = IndicatorTracker(prefix='destruction_chest')
        self.machine = DestructionMachine()
        self.roles = {}
        self.reference_patches = {}
        self.previous = None
        self.previous_histogram = None
        self.previous_gray = None
        self.anchors = {}

    def follow_regions(self, gray, tracker, timestamp, detections, blocked=False):
        """KLT + RANSAC acotado a 2s desde una referencia real, con veto fotométrico.

        El flujo mantiene una identidad de pantalla; no demuestra por sí solo que
        el cofre continúe cerrado ni que una estructura haya sido destruida.
        """
        if self.previous_gray is None or blocked:
            return []
        followed=[]
        for track in tracker.tracks.values():
            if (not track.visible or timestamp-track.last_seen>.5 or
                    timestamp-self.anchors.get(track.id,-100)>2 or
                    any(box_iou(track.box,d['box'])>.4 for d in detections)):
                continue
            x,y,w,h=track.box
            mask=np.zeros_like(gray)
            left,top,right,bottom=max(0,int(x*960)),max(0,int(y*540)),min(960,int((x+w)*960)),min(540,int((y+h)*540))
            mask[top:bottom,left:right]=255
            points=cv2.goodFeaturesToTrack(self.previous_gray,60,.02,4,mask=mask)
            if points is None or len(points)<8:
                continue
            moved,status,_=cv2.calcOpticalFlowPyrLK(self.previous_gray,gray,points,None)
            if moved is None:
                continue
            returned,back_status,_=cv2.calcOpticalFlowPyrLK(gray,self.previous_gray,moved,None)
            if returned is None:
                continue
            valid=(status.ravel()>0)&(back_status.ravel()>0)&(np.linalg.norm(returned-points,axis=2).ravel()<1.5)
            if np.count_nonzero(valid)<8:
                continue
            matrix,inliers=cv2.estimateAffinePartial2D(points[valid],moved[valid],method=cv2.RANSAC,ransacReprojThreshold=2)
            if matrix is None or inliers.mean()<.7:
                continue
            scale=float(np.hypot(matrix[0,0],matrix[0,1]))
            if not .9<scale<1.1 or np.linalg.norm(matrix[:,2])>45:
                continue
            corners=cv2.transform(np.float32([[[left,top],[right,bottom]]]),matrix)[0]
            nx,ny=np.floor(corners[0]).astype(int)
            nr,nb=np.ceil(corners[1]).astype(int)
            if nx<0 or ny<0 or nr>=960 or nb>=540 or nr-nx<8 or nb-ny<8:
                continue
            before=self.previous_gray[top:bottom,left:right]
            aligned=cv2.warpAffine(gray,matrix,(960,540),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP)
            after=aligned[top:bottom,left:right]
            similarity=float(cv2.matchTemplate(after,before,cv2.TM_CCOEFF_NORMED)[0,0])
            if not np.isfinite(similarity) or similarity<.70:
                continue
            followed.append({'box':(nx/960,ny/540,(nr-nx)/960,(nb-ny)/540),
                'score':min(track.score,similarity),'template_id':self.roles.get(track.id),
                'source':'bounded_klt_geometry_texture'})
        return followed

    @staticmethod
    def impact_rings(frame):
        """Candidato de punto débil: anillo circular cian y núcleo claro/naranja."""
        hsv = cv2.cvtColor(frame,cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv,(80,70,140),(135,255,255))
        contours,_ = cv2.findContours(mask,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
        found = []
        for contour in contours:
            area = cv2.contourArea(contour)
            perimeter = cv2.arcLength(contour,True)
            if not 25 <= area <= 2200 or perimeter<=0 or 4*np.pi*area/perimeter**2 < .55:
                continue
            (x,y),radius = cv2.minEnclosingCircle(contour)
            if not 4<=radius<=28 or area/(np.pi*radius**2)<.45:
                continue
            x,y = int(x),int(y)
            core=hsv[max(0,y-3):y+4,max(0,x-3):x+4]
            if core.size and np.mean((core[:,:,2]>190)&((core[:,:,1]<90)|(core[:,:,0]<35)))>.2:
                point=(x/frame.shape[1],y/frame.shape[0])
                if not .18<point[0]<.82 or not .18<point[1]<.8:
                    continue  # Minimapa, inventario y munición nunca son daño localizado.
                if not any(np.linalg.norm(np.array(point)-s['point'])<.02 for s in found):
                    found.append({'kind':'damage','localized':True,'point':point,'source':'cyan_ring_shape_core'})
        gray = cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
        circles = cv2.HoughCircles(cv2.GaussianBlur(gray,(5,5),0),cv2.HOUGH_GRADIENT,
            1.2,24,param1=100,param2=23,minRadius=7,maxRadius=28)
        if circles is not None:
            for x,y,radius in circles[0]:
                point = (float(x/frame.shape[1]),float(y/frame.shape[0]))
                if not .18<point[0]<.82 or not .18<point[1]<.8:
                    continue
                angles = np.linspace(0,2*np.pi,48,endpoint=False)
                xs = np.clip((x+radius*np.cos(angles)).astype(int),0,frame.shape[1]-1)
                ys = np.clip((y+radius*np.sin(angles)).astype(int),0,frame.shape[0]-1)
                ring = hsv[ys,xs]
                blue = (ring[:,0]>=80)&(ring[:,0]<=135)&(ring[:,1]>65)&(ring[:,2]>130)
                white = (ring[:,1]<100)&(ring[:,2]>200)
                core = hsv[max(0,int(y)-3):int(y)+4,max(0,int(x)-3):int(x)+4]
                center = core.size and np.mean((core[:,:,2]>180)&((core[:,:,1]<90)|(core[:,:,0]<40)))>.35
                if center and np.mean(blue)>.12 and np.mean(blue|white)>.55:
                    if not any(np.linalg.norm(np.array(point)-s['point'])<.025 for s in found):
                        found.append({'kind':'damage','localized':True,'point':point,'source':'ring_geometry_blue_white_core'})
        return found[:12]

    def reference_detections(self, frame):
        """Alternativa verificable para referencias pequeñas sin suficientes puntos ORB.

        NCC de textura Y bordes a tres escalas. Solo reconoce apariencias del banco;
        una coincidencia no prueba la función estructural fuera de ese contexto.
        """
        small = cv2.resize(frame,(960,540))
        gray = cv2.cvtColor(small,cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray,60,140)
        result = []
        for template in self.reference_templates:
            reference = cv2.cvtColor(template.image,cv2.COLOR_BGR2GRAY)
            if np.std(reference)<8:
                continue
            for factor in (.8,1.,1.2):
                scale = 960/template.reference_width*factor
                ref = cv2.resize(reference,(max(8,round(reference.shape[1]*scale)),max(8,round(reference.shape[0]*scale))))
                if ref.shape[0]>=540 or ref.shape[1]>=960:
                    continue
                edge = cv2.Canny(ref,60,140)
                if np.count_nonzero(edge)<25:
                    continue
                values = cv2.matchTemplate(gray,ref,cv2.TM_CCOEFF_NORMED)
                _,score,_,point = cv2.minMaxLoc(values)
                x,y = point
                h,w = ref.shape
                shape = float(cv2.matchTemplate(edges[y:y+h,x:x+w],edge,cv2.TM_CCOEFF_NORMED)[0,0])
                if score>=.90 and np.isfinite(shape) and shape>=.55:
                    box = (x/960,y/540,w/960,h/540)
                    if box[0]<.15 or box[1]<.17 or box[0]+box[2]>.85 or box[1]+box[3]>.85:
                        continue
                    result.append({'box':box,'score':float((score+shape)/2),
                        'template_id':template.id,'role':template.kind,'source':'gray_and_edge_reference'})
        selected = []
        for item in sorted(result,key=lambda d:d['score'],reverse=True):
            if not any(item['role']==other['role'] and box_iou(item['box'],other['box'])>.4 for other in selected):
                selected.append(item)
        return selected[:12]

    def update(self, frame, observation, opened_ids=(), opening_notice=False):
        timestamp = observation['timestamp']
        small = cv2.resize(frame,(960,540))
        gray = cv2.cvtColor(small,cv2.COLOR_BGR2GRAY)
        blocked = observation.get('camera_motion',False)
        detected = self.model.detect(frame) if self.subtypes else []
        matched = self.reference_detections(frame)
        detected += [d for d in matched if d['role'] in STRUCTURE_KINDS and not
                     any(box_iou(d['box'],other['box'])>.5 for other in detected)]
        detected += self.follow_regions(gray,self.tracker,timestamp,detected,blocked)
        tracks,transitions = self.tracker.update(detected,timestamp,blocked)
        for track in tracks:
            match = max(detected,key=lambda d:box_iou(d['box'],track['box']),default=None)
            if track['visible'] and match and box_iou(match['box'],track['box'])>.5:
                if match.get('source')!='bounded_klt_geometry_texture':
                    self.roles[track['id']] = self.subtypes[match['template_id']]
                    self.anchors[track['id']] = timestamp
            track['subtype'] = self.roles.get(track['id'])
        hsv = cv2.cvtColor(small,cv2.COLOR_BGR2HSV)
        mean_color = np.mean(hsv[:,:,1:],axis=(0,1))
        histogram=cv2.calcHist([hsv[95:430,170:790]],[0,1],None,[18,8],[0,180,0,256])
        cv2.normalize(histogram,histogram,alpha=1,norm_type=cv2.NORM_L1)
        hue_shift=(self.previous_histogram is not None and
                   cv2.compareHist(histogram,self.previous_histogram,cv2.HISTCMP_BHATTACHARYYA)>.45)
        color_shift = hue_shift or (self.previous is not None and np.max(np.abs(mean_color-self.previous))>28)
        self.previous = mean_color
        self.previous_histogram = histogram
        signals = self.impact_rings(small)
        for match in matched:
            if match['role']=='damage_weakpoint':
                x,y,w,h = match['box']
                point = (x+w/2,y+h/2)
                if not any(np.linalg.norm(np.array(point)-s['point'])<.025 for s in signals):
                    signals.append({'kind':'damage','localized':True,'point':point,
                                    'source':'real_weakpoint_gray_and_edge_reference','score':match['score']})
        # Guardar textura del mismo objeto visible; no comparar regiones arbitrarias.
        original_physical = observation.get('physical',{}).get('tracks',[])
        chest_detections = [d for d in matched if d['role']=='physical_closed']
        chest_detections += [{'box':t['box'],'score':t['score'],'source':'physical_detector'} for t in original_physical
                             if t['visible'] and t.get('physical_state')=='closed' and not t['uncertain'] and not
                             any(box_iou(t['box'],d['box'])>.4 for d in chest_detections)]
        chest_detections += self.follow_regions(gray,self.chest_tracker,timestamp,chest_detections,blocked)
        supplemental,_ = self.chest_tracker.update(chest_detections,timestamp,blocked)
        for track in supplemental:
            track['physical_state'] = 'closed'
            if any(d.get('source')!='bounded_klt_geometry_texture' and box_iou(d['box'],track['box'])>.4 for d in chest_detections):
                self.anchors[track['id']]=timestamp
            if any(t['visible'] and t.get('physical_state')=='open' and box_iou(t['box'],track['box'])>.4 for t in original_physical):
                track['physical_state']='open'
        physical = supplemental
        targets = list(tracks)+physical
        for track in targets:
            x,y,w,h = track['box']
            x1,y1,x2,y2 = max(0,int(x*960)),max(0,int(y*540)),min(960,int((x+w)*960)),min(540,int((y+h)*540))
            patch = gray[y1:y2,x1:x2]
            if patch.size<64:
                continue
            patch = cv2.resize(patch,(64,64))
            if track['visible'] and track['stable'] and not observation.get('camera_motion') and not track.get('uncertain'):
                self.reference_patches[track['id']] = patch
            elif not track['visible'] and track['id'] in self.reference_patches:
                score = float(cv2.matchTemplate(patch,self.reference_patches[track['id']],cv2.TM_CCOEFF_NORMED)[0,0])
                if np.isfinite(score) and score<.25 and not color_shift and not observation.get('camera_motion'):
                    signals.append({'kind':'collapse','localized':True,'target_id':track['id'],
                                    'point':(x+w/2,y+h/2),'source':'local_texture_change','similarity':score})
        active={t['id'] for t in targets}
        self.reference_patches={k:v for k,v in self.reference_patches.items() if k in active}
        self.roles={k:v for k,v in self.roles.items() if k in active}
        self.anchors={k:v for k,v in self.anchors.items() if k in active}
        self.previous_gray = gray
        context={**observation,'physical':{'tracks':physical},'structures':tracks,'damage_signals':signals,'color_shift':color_shift}
        updates=self.machine.update(context,opened_ids,opening_notice)
        return {'status':self.status,'structures':tracks,'chests':physical,'transitions':transitions,'signals':signals,
                'case_updates':updates,'cases':list(self.machine.cases.values()),'color_shift':bool(color_shift)}

"""Indicadores de sonido: glifo blanco + resplandor + negativos + seguimiento.

Las plantillas amarillas antiguas se conservan por compatibilidad. El banco real
usa el símbolo blanco y negativos de otros indicadores/marcadores físicos.
Los IDs describen pistas de pantalla, no identidades físicas del mundo del juego.
"""
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np

INDICATOR_ROI = (.20, .10, .80, .90)
DAMAGE_ROI = (.25, .25, .75, .85)
TEMPLATE_KINDS = ('chest', 'other_sound', 'other_indicator', 'physical_marker',
                  'physical_closed','physical_open','physical_highlighted','physical_negative',
                  'impact', 'breakage', 'loot', 'structure_container', 'structure_support', 'damage_weakpoint')


def valid_roi(roi):
    return len(roi) == 4 and 0 <= roi[0] < roi[2] <= 1 and 0 <= roi[1] < roi[3] <= 1


def yellow_mask(image, low=(15, 100, 130), high=(42, 255, 255)):
    return cv2.inRange(cv2.cvtColor(image, cv2.COLOR_BGR2HSV), np.array(low, np.uint8), np.array(high, np.uint8))


def silhouette_score(a, b):
    a, b = a > 0, b > 0
    union = np.count_nonzero(a | b)
    return np.count_nonzero(a & b) / union if union else 0.0


@dataclass
class Template:
    id: str
    kind: str
    image: np.ndarray
    reference_width: int
    profile: str = 'yellow_legacy'
    scale_mode: str = 'screen_width'
    source_asset: str = ''


def load_templates(root):
    templates = []
    root = Path(root).resolve()
    for path in sorted(root.glob('*.json')):
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        if not data.get('approved') or data.get('source_kind') != 'real_gameplay':
            continue
        if data.get('kind') not in TEMPLATE_KINDS or data.get('id') != path.stem:
            raise ValueError(f'Plantilla incompatible: {path.name}')
        image_path = path.with_suffix('.png')
        image_path.resolve().relative_to(root)
        image = cv2.imread(str(image_path))
        if image is None or min(image.shape[:2]) < 6:
            raise ValueError(f'Plantilla ilegible o demasiado pequeña: {path.name}')
        width = data.get('reference_resolution', {}).get('width', 0)
        if not isinstance(width, int) or width < 1:
            raise ValueError('Falta resolución de referencia en la plantilla')
        templates.append(Template(path.stem, data['kind'], image, width,
            data.get('profile','yellow_legacy'),data.get('scale_mode','screen_width'),data.get('source_asset','')))
    if len(templates) > 40:
        raise ValueError('Máximo 40 plantillas activas para limitar el coste de inferencia')
    return templates


@dataclass
class IndicatorTrack:
    id: str
    box: tuple
    first_seen: float
    last_seen: float
    hits: int = 1
    stable: bool = False
    visible: bool = True
    missing_since: float | None = None
    score: float = 0
    uncertain: bool = False
    streak: int = 1
    streak_since: float = 0
    stable_since: float | None = None


class IndicatorTracker:
    def __init__(self, ttl=6, max_distance=.13,prefix='indicator'):
        self.ttl, self.max_distance = ttl, max_distance
        self.prefix=prefix
        self.tracks = {}

    def update(self, detections, timestamp, camera_motion=False):
        transitions, available = [], set(self.tracks)
        for detection in detections[:16]:
            box = detection['box']
            center = (box[0] + box[2] / 2, box[1] + box[3] / 2)
            choices = []
            for key in available:
                track = self.tracks[key]
                if timestamp - track.last_seen > self.ttl:
                    continue
                previous = (track.box[0] + track.box[2] / 2, track.box[1] + track.box[3] / 2)
                distance = math.dist(center, previous)
                size_ratio = max(box[2] / max(track.box[2], 1e-6), track.box[2] / max(box[2], 1e-6))
                if distance <= self.max_distance and size_ratio <= 1.8:
                    choices.append((distance, key))
            choices.sort()
            ambiguous = len(choices) > 1 and choices[1][0] - choices[0][0] < .02
            if choices:
                track = self.tracks[choices[0][1]]
                available.remove(track.id)
                reappeared = not track.visible
                # El OCR real puede tardar ~1s. Admitir huecos acotados sin relajar
                # forma, color ni asociación espacial; una pausa larga reinicia la racha.
                if reappeared or timestamp-track.last_seen>2.0:
                    track.streak,track.streak_since=1,timestamp
                else:
                    track.streak+=1
                track.box, track.last_seen = tuple(box), timestamp
                track.hits += 1
                if not track.stable and track.streak>=3 and timestamp-track.streak_since>=.3:
                    track.stable=True
                    track.stable_since=timestamp
                track.visible, track.missing_since = True, None
                track.score = detection['score']
                # Una asociación ambigua nunca sirve de corroboración independiente.
                track.uncertain = ambiguous or camera_motion or detection.get('uncertain',False)
                if reappeared:
                    transitions.append({'track_id': track.id, 'state': 'reaparece', 'time': timestamp})
            elif len(self.tracks) < 32:
                track = IndicatorTrack(self.prefix+'-' + uuid4().hex, tuple(box), timestamp, timestamp,
                                       score=detection['score'], uncertain=camera_motion or detection.get('uncertain',False),streak_since=timestamp)
                self.tracks[track.id] = track
                transitions.append({'track_id': track.id, 'state': 'aparece', 'time': timestamp})
        for key in available:
            track = self.tracks[key]
            if track.visible:
                track.visible = False
                track.missing_since = timestamp
                transitions.append({'track_id': key, 'state': 'perdido', 'time': timestamp})
            track.uncertain = track.uncertain or camera_motion
            if timestamp - track.last_seen > self.ttl:
                transitions.append({'track_id': key, 'state': 'retirado', 'time': timestamp})
                del self.tracks[key]
        return [asdict(track) for track in self.tracks.values()], transitions


class ChestIndicatorDetector:
    def __init__(self, template_dir, roi=INDICATOR_ROI, hud_scale=1, templates=None,
                 hsv_low=(15,100,130), hsv_high=(42,255,255), inner_radius=.045, outer_radius=.43):
        if not valid_roi(roi) or not math.isfinite(hud_scale) or not .25 <= hud_scale <= 4:
            raise ValueError('ROI o escala HUD inválida')
        if not 0<=inner_radius<outer_radius<=2:
            raise ValueError('Radios de indicadores inválidos')
        if (len(hsv_low) != 3 or len(hsv_high) != 3 or
                any(not 0 <= lo <= hi <= bound for lo, hi, bound in zip(hsv_low, hsv_high, (179,255,255)))):
            raise ValueError('Rango HSV inválido')
        self.roi, self.hud_scale = tuple(roi), hud_scale
        self.low, self.high = tuple(hsv_low), tuple(hsv_high)
        self.inner_radius, self.outer_radius = inner_radius, outer_radius
        self.templates = load_templates(template_dir) if templates is None else templates
        self._mask_cache={}
        self._scaled_cache={}
        self.positive = [t for t in self.templates if t.kind == 'chest']
        self.negative = [t for t in self.templates if t.kind in ('other_sound','other_indicator','physical_marker')]
        self.enabled = bool(self.positive and self.negative)
        self.status = ('EXPERIMENTAL: plantillas calibradas, sin precisión validada' if self.enabled else
                       'PENDIENTE CALIBRACIÓN: falta plantilla de cofre y/o de otro sonido')
        if self.enabled and any(t.profile=='white_gold' for t in self.positive):
            self.status='EXPERIMENTAL: glifo blanco + resplandor; faltan más negativos de pasos/disparos'
        self.tracker = IndicatorTracker()
        self.previous = None
        self.last_time = None
        self.motion_until = -1

    def _mask(self,template):
        key=id(template)
        if key not in self._mask_cache:
            self._mask_cache[key]=yellow_mask(template.image,self.low,self.high)
        return self._mask_cache[key]

    def _scaled_mask(self,template,size):
        key=(id(template),size)
        if key not in self._scaled_cache:
            if len(self._scaled_cache)>=256:
                self._scaled_cache.clear()
            self._scaled_cache[key]=cv2.resize(self._mask(template),size,interpolation=cv2.INTER_NEAREST)
        return self._scaled_cache[key]

    def _motion(self, frame, timestamp):
        small = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (160,90)).astype(np.float32)
        unstable = self.last_time is not None and timestamp - self.last_time > 1.5
        if self.previous is not None:
            shift, response = cv2.phaseCorrelate(self.previous, small)
            changed = float(np.mean(np.abs(small - self.previous)))
            unstable |= ((response > .1 and math.hypot(shift[0]/160, shift[1]/90) > .06)
                         or changed > 45 or response < .08 and changed > 18)
        self.previous, self.last_time = small, timestamp
        if unstable:
            self.motion_until = timestamp + 1.5
        return timestamp < self.motion_until

    def detect(self, frame):
        if not self.enabled:
            return []
        white=[t for t in self.positive if t.profile=='white_gold']
        if white:
            from white_icon import detect_white_gold
            return detect_white_gold(frame,white,self.negative,self.roi,self.hud_scale,self.inner_radius,self.outer_radius)
        height, width = frame.shape[:2]
        x1,y1,x2,y2 = self.roi
        left,top = int(x1*width),int(y1*height)
        crop = frame[top:int(y2*height),left:int(x2*width)]
        reduction = min(1, 800 / crop.shape[1])
        if reduction < 1:
            crop = cv2.resize(crop, (round(crop.shape[1]*reduction),round(crop.shape[0]*reduction)))
        mask = yellow_mask(crop,self.low,self.high)
        if np.count_nonzero(mask)<10:
            return []
        candidates = []
        for template in self.positive:
            for factor in (.85,1,1.15):
                scale = width / template.reference_width * self.hud_scale * factor * reduction
                tw,th = round(template.image.shape[1]*scale),round(template.image.shape[0]*scale)
                if min(tw,th) < 6 or tw > mask.shape[1] or th > mask.shape[0]:
                    continue
                target = self._scaled_mask(template,(tw,th))
                fraction = np.count_nonzero(target) / target.size
                if not .08 < fraction < .90:
                    continue  # Un rectángulo amarillo sólido no describe un símbolo.
                similarity = cv2.matchTemplate(mask,target,cv2.TM_CCORR_NORMED)
                similarity = np.nan_to_num(similarity,nan=0,posinf=0,neginf=0)
                for _ in range(5):
                    _, score, _, (x,y) = cv2.minMaxLoc(similarity)
                    if score < .82:
                        break
                    patch = mask[y:y+th,x:x+tw]
                    shape = silhouette_score(patch,target)
                    negative = max((silhouette_score(patch,self._scaled_mask(t,(tw,th))) for t in self.negative),default=0)
                    box = ((left+x/reduction)/width,(top+y/reduction)/height,tw/reduction/width,th/reduction/height)
                    radius = math.hypot((box[0]+box[2]/2-.5)*width,(box[1]+box[3]/2-.5)*height)/min(width,height)
                    if shape >= .62 and shape-negative >= .12 and self.inner_radius <= radius <= self.outer_radius:
                        candidates.append({'box':box,'score':float((score+shape)/2),'template_id':template.id,
                                           'shape_iou':float(shape),'negative_margin':float(shape-negative)})
                    similarity[max(0,y-th//2):y+th//2+1,max(0,x-tw//2):x+tw//2+1] = 0
        # Supresión de repeticiones entre escalas/plantillas.
        selected = []
        for candidate in sorted(candidates,key=lambda c:c['score'],reverse=True):
            box=candidate['box']
            center=(box[0]+box[2]/2,box[1]+box[3]/2)
            if all(math.dist(center,(s['box'][0]+s['box'][2]/2,s['box'][1]+s['box'][3]/2))
                   > max(box[2],box[3])*.65 for s in selected):
                selected.append(candidate)
        return selected[:16]

    def damage_evidence(self, frame):
        """Plantillas visuales opcionales; una coincidencia NO prueba destrucción."""
        if not any(t.kind in ('impact','breakage','loot') for t in self.templates):
            return []
        height,width=frame.shape[:2]
        x1,y1,x2,y2=DAMAGE_ROI
        gray=cv2.cvtColor(frame[int(y1*height):int(y2*height),int(x1*width):int(x2*width)],cv2.COLOR_BGR2GRAY)
        shrink=min(1,640/gray.shape[1])
        gray=cv2.resize(gray,(round(gray.shape[1]*shrink),round(gray.shape[0]*shrink)))
        edges=cv2.Canny(gray,80,160)
        signals=[]
        for template in self.templates:
            if template.kind not in ('impact','breakage','loot'):
                continue
            scale=width/template.reference_width*self.hud_scale*shrink
            tw,th=round(template.image.shape[1]*scale),round(template.image.shape[0]*scale)
            if min(tw,th)<6 or tw>edges.shape[1] or th>edges.shape[0]:
                continue
            target=cv2.Canny(cv2.cvtColor(cv2.resize(template.image,(tw,th)),cv2.COLOR_BGR2GRAY),80,160)
            if np.count_nonzero(target)<10:
                continue
            result=cv2.matchTemplate(edges,target,cv2.TM_CCORR_NORMED)
            _,score,_,loc=cv2.minMaxLoc(np.nan_to_num(result,nan=0,posinf=0,neginf=0))
            x,y=loc
            shape=silhouette_score(edges[y:y+th,x:x+tw],target)
            if score>=.90 and shape>=.50:
                signals.append({'kind':template.kind,'score':float(score),'template_id':template.id})
        return signals

    def update(self, frame, timestamp):
        motion=self._motion(frame,timestamp) if self.enabled else False
        detections=self.detect(frame)
        tracks,transitions=self.tracker.update(detections,timestamp,motion)
        return {'timestamp':timestamp,'enabled':self.enabled,'status':self.status,'roi':list(self.roi),
                'radii':[self.inner_radius,self.outer_radius],
                'tracks':tracks,'transitions':transitions,'camera_motion':motion,
                'signals':self.damage_evidence(frame),'detections':detections}

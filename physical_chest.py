"""Reconocimiento de referencias de cofres físicos mediante ORB/RANSAC.

Prototipo por correspondencias geométricas, no red entrenada. Si compiten estados
con puntuaciones próximas se abstiene. Un objeto oculto sin píxeles no se detecta.
"""
import math
import cv2
import numpy as np

from chest_indicator import IndicatorTracker,load_templates,valid_roi

PHYSICAL_ROI=(.05,.10,.95,.90)
KINDS={'physical_closed':'closed','physical_open':'open','physical_highlighted':'highlighted','physical_negative':'negative'}


def box_iou(a,b):
    x1,y1=max(a[0],b[0]),max(a[1],b[1])
    x2,y2=min(a[0]+a[2],b[0]+b[2]),min(a[1]+a[3],b[1]+b[3])
    intersection=max(0,x2-x1)*max(0,y2-y1)
    union=a[2]*a[3]+b[2]*b[3]-intersection
    return intersection/union if union>0 else 0


class PhysicalChestDetector:
    def __init__(self,template_dir,roi=PHYSICAL_ROI,templates=None):
        if not valid_roi(roi):
            raise ValueError('Región física inválida')
        self.roi=tuple(roi)
        self.orb=cv2.ORB_create(nfeatures=1800,edgeThreshold=9,patchSize=19,fastThreshold=10)
        self.matcher=cv2.BFMatcher(cv2.NORM_HAMMING)
        self.references=[]
        for template in load_templates(template_dir) if templates is None else templates:
            if template.kind not in KINDS:
                continue
            scale=min(1,256/template.image.shape[1],256/template.image.shape[0])
            image=cv2.resize(template.image,(round(template.image.shape[1]*scale),round(template.image.shape[0]*scale)))
            gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
            points,descriptors=self.orb.detectAndCompute(gray,None)
            if descriptors is not None and len(points)>=10:
                self.references.append((template,gray,points,descriptors))
        self.enabled=any(t.kind!='physical_negative' for t,_,_,_ in self.references)
        self.status=('EXPERIMENTAL: referencias ORB de objetos, no clasificador entrenado' if self.enabled else
                     'PENDIENTE: referencias físicas anotadas con suficiente textura')
        self.tracker=IndicatorTracker(prefix='physical')
        self.history={}

    def detect(self,frame):
        if not self.enabled:
            return []
        height,width=frame.shape[:2]
        x1,y1,x2,y2=self.roi
        left,top=int(x1*width),int(y1*height)
        crop=frame[top:int(y2*height),left:int(x2*width)]
        scale=min(1,960/crop.shape[1])
        gray=cv2.cvtColor(cv2.resize(crop,(round(crop.shape[1]*scale),round(crop.shape[0]*scale))),cv2.COLOR_BGR2GRAY)
        points,descriptors=self.orb.detectAndCompute(gray,None)
        if descriptors is None or len(points)<10:
            return []
        candidates=[]
        for template,reference,ref_points,ref_descriptors in self.references:
            pairs=self.matcher.knnMatch(ref_descriptors,descriptors,k=2)
            good=[pair[0] for pair in pairs if len(pair)==2 and pair[0].distance<.70*pair[1].distance]
            unique={m.trainIdx:m for m in sorted(good,key=lambda item:item.distance,reverse=True)}
            good=list(unique.values())
            if len(good)<10:
                continue
            src=np.float32([ref_points[m.queryIdx].pt for m in good]).reshape(-1,1,2)
            dst=np.float32([points[m.trainIdx].pt for m in good]).reshape(-1,1,2)
            transform,inliers=cv2.findHomography(src,dst,cv2.RANSAC,3.0)
            if transform is None or inliers is None:
                continue
            ratio=float(inliers.mean())
            if int(inliers.sum())<10 or ratio<.55:
                continue
            rh,rw=reference.shape
            corners=np.float32([[0,0],[rw,0],[rw,rh],[0,rh]]).reshape(-1,1,2)
            polygon=cv2.perspectiveTransform(corners,transform)
            if not np.isfinite(polygon).all() or not cv2.isContourConvex(polygon):
                continue
            area=abs(cv2.contourArea(polygon))
            if not .001*gray.size<area<.75*gray.size:
                continue
            x,y,w,h=cv2.boundingRect(polygon)
            if x<-.05*gray.shape[1] or y<-.05*gray.shape[0] or x+w>1.05*gray.shape[1] or y+h>1.05*gray.shape[0]:
                continue
            try:
                aligned=cv2.warpPerspective(gray,np.linalg.inv(transform),(rw,rh))
            except np.linalg.LinAlgError:
                continue
            appearance=float(cv2.matchTemplate(aligned,reference,cv2.TM_CCOEFF_NORMED)[0,0])
            if not math.isfinite(appearance) or appearance<.50:
                continue
            candidates.append({'box':((left+x/scale)/width,(top+y/scale)/height,w/scale/width,h/scale/height),
                'state':KINDS[template.kind],'score':float((ratio+appearance)/2),'template_id':template.id,
                'inliers':int(inliers.sum()),'appearance':appearance,'source_asset':template.source_asset})
        selected=[]
        for candidate in sorted(candidates,key=lambda item:item['score'],reverse=True):
            if candidate['state']=='negative':
                continue
            if any(box_iou(candidate['box'],item['box'])>.35 for item in selected):
                continue
            rivals=[other for other in candidates if other['state']!=candidate['state'] and box_iou(other['box'],candidate['box'])>.35]
            if any(r['state']=='negative' and candidate['score']-r['score']<.08 for r in rivals):
                continue
            if rivals and candidate['score']-max(r['score'] for r in rivals)<.08:
                candidate={**candidate,'state':'indeterminate','reason':'Estados de referencia en conflicto'}
            selected.append(candidate)
        return selected[:12]

    def update(self,frame,timestamp,camera_motion=False):
        detections=self.detect(frame)
        tracks,changes=self.tracker.update(detections,timestamp,camera_motion)
        for track in tracks:
            history=self.history.setdefault(track['id'],{'label':None,'hits':0,'label_since':timestamp,
                'closed_seen_at':None,'transition':None})
            if camera_motion or track['uncertain']:
                history['closed_seen_at']=None
                history['transition']=None
            if track['visible']:
                match=max(detections,key=lambda d:box_iou(d['box'],track['box']),default=None)
                label=(match['state'] if match is not None and match['score']>=.80
                       and box_iou(match['box'],track['box'])>.5 else 'indeterminate')
                if label==history['label']:
                    history['hits']+=1
                else:
                    history.update(label=label,hits=1,label_since=timestamp)
                if (label=='closed' and history['hits']>=2 and timestamp-history['label_since']>=.2-1e-6
                        and not camera_motion and not track['uncertain']):
                    history['closed_seen_at']=timestamp
                if (label=='open' and history['hits']>=2 and timestamp-history['label_since']>=.2-1e-6
                        and history['closed_seen_at'] is not None and timestamp-history['closed_seen_at']<=5
                        and history['transition'] is None
                        and not track['uncertain'] and not camera_motion):
                    history['transition']={'closed_at':history['closed_seen_at'],'open_at':timestamp}
            track.update(physical_state=history['label'],closed_seen_at=history['closed_seen_at'],
                         transition=history['transition'])
        active={track['id'] for track in tracks}
        for key in list(self.history):
            if key not in active:
                del self.history[key]
        return {'enabled':self.enabled,'status':self.status,'roi':list(self.roi),
                'detections':detections,'tracks':tracks,'transitions':changes}

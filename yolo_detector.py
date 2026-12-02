"""Inferencia YOLO real opcional y adaptación a las máquinas temporales existentes."""
from pathlib import Path
from dataclasses import asdict,replace
import json
import math

from chest_indicator import ChestIndicatorDetector,IndicatorTracker
from physical_chest import PhysicalChestDetector
from hybrid_detector import HybridDetector
from yolo_dataset import CLASSES,ROOT
from yolo_runtime import runtime,check_classes,checkpoint_metadata


def convert_boxes(coordinates,scores,classes,width,height,minimum=.5):
    detections=[]
    for xyxy,score,cls in zip(coordinates,scores,classes,strict=True):
        values=[*xyxy,score,cls]
        if any(not math.isfinite(float(v)) for v in values):
            continue
        if not float(cls).is_integer() or not 0<=int(cls)<len(CLASSES) or not minimum<=score<=1:
            continue
        x1,y1,x2,y2=xyxy
        x1,x2=max(0,min(width,x1)),max(0,min(width,x2))
        y1,y2=max(0,min(height,y1)),max(0,min(height,y2))
        if x2<=x1 or y2<=y1:
            continue
        detections.append({'box':(x1/width,y1/height,(x2-x1)/width,(y2-y1)/height),
                           'score':float(score),'class':CLASSES[int(cls)],'source':'yolo'})
    return detections


class YoloObjects:
    def __init__(self,path,device='auto',imgsz=640,confidence=.5):
        if not 320<=imgsz<=1920 or imgsz%32 or not .05<=confidence<=.95:
            raise ValueError('YOLO: imgsz 320–1920 múltiplo de 32 y confianza 0.05–0.95')
        self.metadata=checkpoint_metadata(path)
        self.torch,YOLO,self.device=runtime(device)
        self.model=YOLO(str(Path(path).resolve()),task='detect')
        check_classes(self.model.names)
        self.imgsz,self.confidence=imgsz,confidence
        self.detections=[]

    def update(self,frame):
        with self.torch.inference_mode():
            results=self.model.predict(source=frame,imgsz=self.imgsz,conf=self.confidence,
                iou=.5,max_det=32,device=self.device,half=self.device!='cpu',verbose=False,stream=False)
        result=results[0]
        boxes=result.boxes
        self.detections=[] if boxes is None else convert_boxes(boxes.xyxy.detach().cpu().tolist(),
            boxes.conf.detach().cpu().tolist(),boxes.cls.detach().cpu().tolist(),
            frame.shape[1],frame.shape[0],self.confidence)
        return self.detections


class YoloPhysical(PhysicalChestDetector):
    def __init__(self,objects):
        self.objects=objects
        self.roi=(0,0,1,1)
        self.tracker=IndicatorTracker(prefix='ai-physical')
        self.history={}
        self.enabled=True
        self.status='YOLO: localización entrenada; transiciones temporales experimentales'

    def detect(self,frame):
        labels={'chest_closed':'closed','chest_open':'open','chest_highlighted':'highlighted'}
        return [{**d,'state':labels[d['class']]} for d in self.objects.detections if d['class'] in labels]


class YoloIndicators(ChestIndicatorDetector):
    def __init__(self,objects,legacy):
        super().__init__('.',templates=[])
        self.objects,self.legacy=objects,legacy
        self.enabled=True
        self.status='YOLO: clase específica chest_sound_icon, no todos los símbolos blancos'
        self.tracker=IndicatorTracker(prefix='ai-indicator')

    def detect(self,frame):
        return [d for d in self.objects.detections if d['class']=='chest_sound_icon']

    def damage_evidence(self,frame):
        return self.legacy.damage_evidence(frame)


class NoOCR:
    def recognize_regions(self,images):
        return {'reward':[],'interaction':[]}
    def close(self):
        pass


class YoloHybridDetector(HybridDetector):
    def __init__(self,path,device='auto',with_ocr=True,imgsz=640,confidence=.5,**options):
        # Fallar antes de abrir OCR si faltan pesos/dependencias; nunca usar pesos aleatorios.
        self.objects=YoloObjects(path,device,imgsz,confidence)
        options.setdefault('template_dir',ROOT/'calibration'/'templates')
        options.setdefault('destruction_templates',ROOT/'calibration'/'destruction_templates')
        if not with_ocr:
            options['ocr']=NoOCR()
        super().__init__(**options)
        self.physical=YoloPhysical(self.objects)
        self.indicators=YoloIndicators(self.objects,self.indicators)

    def update(self,frame,timestamp):
        self.objects.update(frame)  # Una inferencia, compartida por ambos adaptadores.
        events=super().update(frame,timestamp)
        self.last_prediction.visual['ai']={'device':self.objects.device,'detections':self.objects.detections,
            'confidence_type':'yolo_sin_calibrar','checkpoint_sha256':self.objects.metadata['sha256'],
            'temporal_events_validated':False}
        return [replace(event,evidence=json.dumps(asdict(self.last_prediction),ensure_ascii=False)) for event in events]

    def close(self):
        try:
            super().close()
        finally:
            self.objects.model=None
            self.objects.detections=[]

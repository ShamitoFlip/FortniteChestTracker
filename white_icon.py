"""Forma blanca del símbolo + contexto dorado, separados del objeto amarillo."""
import math
import cv2
import numpy as np


def white_mask(image):
    hsv=cv2.cvtColor(image,cv2.COLOR_BGR2HSV)
    # El brillo dorado no debe fusionarse con la geometría blanca del glifo.
    return cv2.inRange(hsv,np.array((0,0,215),np.uint8),np.array((179,55,255),np.uint8))


def symbol_feature(image):
    mask=white_mask(image)
    count,labels,stats,_=cv2.connectedComponentsWithStats(mask)
    if count<2:
        return None
    index=1+int(np.argmax(stats[1:,cv2.CC_STAT_AREA]))
    x,y,w,h,area=stats[index]
    if min(w,h)<5 or area<12:
        return None
    core=(labels[y:y+h,x:x+w]==index).astype(np.uint8)*255
    return cv2.resize(core,(32,32),interpolation=cv2.INTER_NEAREST),(int(w),int(h))


def compare(a,b):
    aa,bb=a>0,b>0
    intersection=np.count_nonzero(aa&bb)
    union=np.count_nonzero(aa|bb)
    cosine=intersection/max(1,math.sqrt(np.count_nonzero(aa)*np.count_nonzero(bb)))
    return .5*(intersection/max(1,union)+cosine)


def detect_white_gold(frame,positive,negative,roi,hud_scale,inner_radius,outer_radius):
    height,width=frame.shape[:2]
    x1,y1,x2,y2=roi
    left,top,right,bottom=int(x1*width),int(y1*height),int(x2*width),int(y2*height)
    crop=frame[top:bottom,left:right]
    white=white_mask(crop)
    hsv=cv2.cvtColor(crop,cv2.COLOR_BGR2HSV)
    bar_mask=cv2.inRange(hsv,np.array((0,0,180),np.uint8),np.array((179,110,255),np.uint8))
    warm=cv2.inRange(hsv,np.array((12,35,90),np.uint8),np.array((48,255,255),np.uint8))
    # La tormenta tiñe el arco: conservar la forma blanca y comprobar también
    # el resplandor pálido/rosado observado en las referencias, no solo H amarillo.
    tinted=cv2.inRange(hsv,np.array((130,30,170),np.uint8),np.array((179,150,255),np.uint8))
    pale=cv2.inRange(hsv,np.array((0,10,185),np.uint8),np.array((179,65,255),np.uint8))
    gold=warm|tinted|pale
    count,labels,stats,_=cv2.connectedComponentsWithStats(white)
    features=[(t,symbol_feature(t.image)) for t in positive]
    features=[(t,value) for t,value in features if value is not None]
    negatives=[value[0] for t in negative if (value:=symbol_feature(t.image)) is not None]
    if not features or not negatives:
        return []
    candidates=[]
    for index in range(1,count):
        x,y,w,h,area=map(int,stats[index])
        if not 5*hud_scale<=min(w,h) or max(w,h)>100*hud_scale or area<12:
            continue
        core=(labels[y:y+h,x:x+w]==index).astype(np.uint8)*255
        feature=cv2.resize(core,(32,32),interpolation=cv2.INTER_NEAREST)
        best=None
        for template,(target,size) in features:
            scale=hud_scale*(width/template.reference_width if template.scale_mode=='screen_width' else 1)
            if not .55*size[0]*scale<=w<=1.65*size[0]*scale or not .55*size[1]*scale<=h<=1.65*size[1]*scale:
                continue
            if not .8*(size[0]/size[1])<=w/h<=1.25*(size[0]/size[1]):
                continue
            score=compare(feature,target)
            if best is None or score>best[0]:
                best=(score,template.id)
        if best is None or best[0]<.87:
            continue
        neg=max(compare(feature,target) for target in negatives)
        if best[0]-neg<.07:
            continue
        # El glifo de estas referencias tiene una barra blanca separada debajo.
        below=bar_mask[y+h+1:min(white.shape[0],y+h+max(7,round(h*.7))),x:x+w]
        rows=[i for i,row in enumerate(below) if np.count_nonzero(row)/w>=.55]
        if below.size==0 or not rows:
            continue
        pad=round(max(w,h)*2.4)
        xa,ya=max(0,x-pad),max(0,y-pad)
        xb,yb=min(gold.shape[1],x+w+pad),min(gold.shape[0],y+round(h*.7))
        context=gold[ya:yb,xa:xb].copy()
        context[max(0,y-ya):min(context.shape[0],y+h-ya),max(0,x-xa):min(context.shape[1],x+w-xa)]=0
        fraction=np.count_nonzero(context)/max(1,context.size)
        if fraction<.012:
            continue
        symbol_height=h+2+rows[-1]
        # Incluir el borde suavizado del glifo, que el umbral blanco deja fuera.
        border=max(1,round(2*hud_scale))
        bx,by=max(0,left+x-border),max(0,top+y-border)
        ex,ey=min(width,left+x+w+border),min(height,top+y+symbol_height+border)
        box=(bx/width,by/height,(ex-bx)/width,(ey-by)/height)
        radius=math.hypot((box[0]+box[2]/2-.5)*width,(box[1]+box[3]/2-.5)*height)/min(width,height)
        if inner_radius<=radius<=outer_radius:
            candidates.append({'box':box,'score':float(best[0]),'template_id':best[1],
                'negative_margin':float(best[0]-neg),'gold_fraction':float(fraction),
                'uncertain':bool(fraction>.75),
                'profile':'white_gold','reason':'Forma blanca específica y contexto dorado; no contorno del objeto'})
    return sorted(candidates,key=lambda item:item['score'],reverse=True)[:16]

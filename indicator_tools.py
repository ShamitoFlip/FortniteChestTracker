"""Captura y anotación local de secuencias, indicadores y evidencias visuales."""
import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import time
from uuid import uuid4

import cv2

from capture import LatestCapture
from chest_indicator import TEMPLATE_KINDS

ROOT=Path(__file__).resolve().parent
SEQUENCE_LABELS=('abierto','destruido','fuera_de_rango','cambio_camara','otro_sonido','negativo')


def save_json(path,data):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf-8')
    temporary.replace(path)


def save_template(root,frame,box,kind,video,at,approved=False,profile=None,scale_mode='pixel',source_asset=''):
    if kind not in TEMPLATE_KINDS:
        raise ValueError('Tipo de plantilla inválido')
    x,y,width,height=map(int,box)
    if min(width,height)<6 or x<0 or y<0 or x+width>frame.shape[1] or y+height>frame.shape[0]:
        raise ValueError('Recorte inválido: mínimo 6x6 y dentro de la imagen')
    root=Path(root)
    root.mkdir(parents=True,exist_ok=True)
    identifier=uuid4().hex
    path=root/f'{identifier}.png'
    if not cv2.imwrite(str(path),frame[y:y+height,x:x+width]):
        raise OSError('No se pudo guardar la plantilla')
    data={'schema_version':1,'id':identifier,'kind':kind,'approved':bool(approved),
          'profile':profile or ('white_gold' if kind in ('chest','other_sound','other_indicator','physical_marker') else 'physical'),
          'scale_mode':scale_mode,'source_asset':source_asset,
          'source_kind':'real_gameplay' if approved else 'unverified',
          'source_video':str(Path(video).resolve()),'source_time':at,'box':list(map(int,box)),
          'reference_resolution':{'width':frame.shape[1],'height':frame.shape[0]},
          'created_at':datetime.now(timezone.utc).isoformat()}
    try:
        save_json(path.with_suffix('.json'),data)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def record_sequence(root,monitor=1,seconds=30,fps=15,width=1280):
    cv2.setNumThreads(2)
    if not math.isfinite(seconds) or not 1<=seconds<=3600 or not 1<=fps<=60 or width<64:
        raise ValueError('Grabación: duración 1–3600s, FPS 1–60, ancho >=64')
    root=Path(root)
    root.mkdir(parents=True,exist_ok=True)
    identifier=uuid4().hex
    target=root/f'{identifier}.avi'
    partial=root/f'{identifier}.partial.avi'
    writer=None
    samples=[]
    output_count=0
    interrupted=False
    started=None
    previous=None
    try:
        with LatestCapture(monitor,fps) as capture:
            print('Grabando pantalla externa. Ctrl+C termina y conserva la secuencia disponible.',flush=True)
            while True:
                frame=capture.read()
                timestamp=capture.read_timestamp
                if started is None:
                    started=timestamp
                elapsed=timestamp-started
                if elapsed>=seconds:
                    break
                scale=min(1,width/frame.shape[1])
                size=(int(frame.shape[1]*scale)//2*2,int(frame.shape[0]*scale)//2*2)
                frame=cv2.resize(frame,size)
                if writer is None:
                    writer=cv2.VideoWriter(str(partial),cv2.VideoWriter_fourcc(*'MJPG'),fps,size)
                    if not writer.isOpened():
                        raise OSError('No se pudo crear el AVI de secuencia')
                slot=int(elapsed*fps)
                # Repetir la última muestra mantiene la escala temporal si cae la captura.
                while output_count<slot and previous is not None:
                    writer.write(previous)
                    output_count+=1
                if output_count<=slot:
                    writer.write(frame)
                    output_count+=1
                previous=frame
                samples.append(elapsed)
    except KeyboardInterrupt:
        interrupted=True
    finally:
        if writer is not None:
            writer.release()
    if not samples:
        partial.unlink(missing_ok=True)
        raise ValueError('No se capturó ninguna muestra')
    partial.replace(target)
    save_json(target.with_suffix('.sequence.json'),{'schema_version':1,'id':identifier,
        'video':str(target.resolve()),'fps':fps,'resolution':list(size),'frames':output_count,
        'duration_seconds':output_count/fps,'source_frame_times':samples,
        'interrupted':interrupted,'created_at':datetime.now(timezone.utc).isoformat()})
    print(f'Secuencia guardada: {target}')
    return target


def annotation_document(video):
    return {'schema_version':1,'video':str(Path(video).resolve()),'events':[],
            'observations':[],'reviewed_exhaustive':False}


def add_annotation(document,kind,timestamp,subtype=None):
    if kind not in SEQUENCE_LABELS or not math.isfinite(timestamp) or timestamp<0:
        raise ValueError('Etiqueta o tiempo inválidos')
    if subtype is not None and (kind!='destruido' or subtype not in ('DIRECTA','CONTENEDOR','SOPORTE')):
        raise ValueError('Subtipo de destrucción inválido')
    item={'kind':kind,'time':float(timestamp)}
    if subtype:
        item['subtype']=subtype
    document['observations'].append(item)
    document['events']=[dict(item) for item in document['observations'] if item['kind'] in ('abierto','destruido')]
    # Cualquier edición exige volver a declarar la revisión exhaustiva.
    document['reviewed_exhaustive']=False


def annotate(video,templates,output=None,source_asset=''):
    video=Path(video)
    output=Path(output) if output else video.with_suffix('.events.json')
    data=json.loads(output.read_text(encoding='utf-8-sig')) if output.exists() else annotation_document(video)
    if data.get('video')!=str(video.resolve()) or not isinstance(data.get('observations'),list):
        raise ValueError('Las anotaciones existentes pertenecen a otro vídeo/formato')
    # Compatibilidad con importaciones que separaban eventos y observaciones.
    # Una edición de metadatos nunca debe borrar eventos ya etiquetados.
    for event in data.get('events',[]):
        if not any(item.get('kind')==event['kind'] and item.get('time')==event['time'] and
                   item.get('subtype')==event.get('subtype') for item in data['observations']):
            data['observations'].append(dict(event))
    title='Fortnite Chest Tracker - anotacion hibrida'
    capture=cv2.VideoCapture(str(video))
    try:
        if not capture.isOpened():
            raise OSError('No se pudo abrir la secuencia')
        fps=capture.get(cv2.CAP_PROP_FPS)
        if not math.isfinite(fps) or fps<=0:
            raise ValueError('FPS inválidos')
        cv2.namedWindow(title,cv2.WINDOW_NORMAL)
        cv2.resizeWindow(title,1120,700)
        cv2.waitKey(1)
        paused=False
        frame=None
        pending=None
        next_frame=time.perf_counter()
        print('1 apertura, 2 destrucción, 3 sale de rango, 4 cámara, 5 otro sonido, 6 negativo. '
              'T/O/H/B/L recorta cofre/otro/impacto/rotura/botín; G aprueba gameplay real. '
              'C/A/Y recorta cerrado/abierto/resaltado. '
              'V revisión exhaustiva; U deshacer; Espacio pausa; flechas +/-1s; Q/ESC/X salir.')
        print('7 destrucción DIRECTA, 8 CONTENEDOR, 9 SOPORTE; I/Z recortar contenedor/soporte. '
              'R anotar relación cofre-estructura (dos regiones, subtipo del último evento).')
        while True:
            if cv2.getWindowProperty(title,cv2.WND_PROP_VISIBLE)<1:
                break
            if frame is None or not paused and time.perf_counter()>=next_frame:
                ok,new=capture.read()
                if not ok:
                    paused=True
                    if frame is None:
                        raise ValueError('Vídeo sin fotogramas')
                else:
                    frame=new
                next_frame=time.perf_counter()+1/fps
            at=max(0,(capture.get(cv2.CAP_PROP_POS_FRAMES)-1)/fps)
            display=cv2.resize(frame,(1120,630))
            lines=['1 abierto | 2 destruido | 3 rango | 4 camara | 5 otro sonido | 6 negativo',
                   'T/O/H/B/L recortar plantilla | G aprobar recorte real | V revision completa | U deshacer',
                   f't={at:.2f}s | anotaciones={len(data["observations"])} | exhaustivo={data["reviewed_exhaustive"]}']
            if pending:
                lines.append('G: confirmar que el recorte es gameplay REAL y la etiqueta es correcta (X cancela)')
            for index,text in enumerate(lines):
                cv2.putText(display,text,(10,25+index*24),cv2.FONT_HERSHEY_SIMPLEX,.5,(0,255,255),1)
            cv2.imshow(title,display)
            key=cv2.waitKeyEx(10)
            if key in (ord('q'),ord('Q'),27) or cv2.getWindowProperty(title,cv2.WND_PROP_VISIBLE)<1:
                break
            if ord('1')<=key<=ord('6'):
                add_annotation(data,SEQUENCE_LABELS[key-ord('1')],at)
                save_json(output,data)
            if ord('7')<=key<=ord('9'):
                add_annotation(data,'destruido',at,('DIRECTA','CONTENEDOR','SOPORTE')[key-ord('7')])
                save_json(output,data)
            if key in (ord('r'),ord('R')):
                subtype=next((e.get('subtype') for e in reversed(data['observations']) if e.get('subtype')),None)
                if subtype not in ('CONTENEDOR','SOPORTE'):
                    print('Marca antes 8/9 para indicar el subtipo; U permite corregir el tiempo del evento.')
                else:
                    paused=True
                    chest_box=cv2.selectROI(title,frame,showCrosshair=True,fromCenter=False)
                    structure_box=cv2.selectROI(title,frame,showCrosshair=True,fromCenter=False)
                    if min(chest_box[2:])>=6 and min(structure_box[2:])>=6:
                        data.setdefault('relations',[]).append({'time':at,'subtype':subtype,
                            'chest_box':list(map(int,chest_box)),'structure_box':list(map(int,structure_box)),
                            'coordinate_space':'pixels','resolution':[frame.shape[1],frame.shape[0]]})
                        data['reviewed_exhaustive']=False
                        save_json(output,data)
            if key in (ord('v'),ord('V')):
                data['reviewed_exhaustive']=True
                save_json(output,data)
            if key in (ord('u'),ord('U')) and data['observations']:
                data['observations'].pop()
                data['events']=[dict(item) for item in data['observations'] if item['kind'] in ('abierto','destruido')]
                data['reviewed_exhaustive']=False
                save_json(output,data)
            if key==32:
                paused=not paused
            if key in (0x250000,0x270000):
                capture.set(cv2.CAP_PROP_POS_MSEC,max(0,at+(-1 if key==0x250000 else 1))*1000)
                frame=None
            kinds={ord('t'):'chest',ord('o'):'other_sound',ord('h'):'impact',ord('b'):'breakage',ord('l'):'loot',
                   ord('c'):'physical_closed',ord('a'):'physical_open',ord('y'):'physical_highlighted',
                   ord('i'):'structure_container',ord('z'):'structure_support'}
            lower=key+32 if ord('A')<=key<=ord('Z') else key
            if lower in kinds:
                paused=True
                box=cv2.selectROI(title,frame,showCrosshair=True,fromCenter=False)
                if min(box[2:])>=6:
                    pending=(frame.copy(),box,kinds[lower],at)
            if key in (ord('x'),ord('X')):
                pending=None
            if key in (ord('g'),ord('G')) and pending:
                image,box,kind,position=pending
                saved=save_template(templates,image,box,kind,video,position,approved=True,source_asset=source_asset)
                print(f'Plantilla aprobada (aún sin validar precisión): {saved}',flush=True)
                pending=None
        save_json(output,data)
        return output
    finally:
        capture.release()
        cv2.destroyAllWindows()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    record=sub.add_parser('record')
    record.add_argument('--output',type=Path,default=ROOT/'dataset'/'hybrid_sequences')
    record.add_argument('--monitor',type=int,default=1)
    record.add_argument('--seconds',type=float,default=30)
    record.add_argument('--fps',type=float,default=15)
    record.add_argument('--width',type=int,default=1280)
    label=sub.add_parser('annotate')
    label.add_argument('--video',type=Path,required=True)
    label.add_argument('--templates',type=Path,default=ROOT/'calibration'/'templates')
    label.add_argument('--output',type=Path)
    template=sub.add_parser('template')
    template.add_argument('--video',type=Path,required=True)
    template.add_argument('--time',type=float,required=True)
    template.add_argument('--box',type=int,nargs=4,required=True,metavar=('X','Y','W','H'))
    template.add_argument('--kind',choices=TEMPLATE_KINDS,required=True)
    template.add_argument('--templates',type=Path,default=ROOT/'calibration'/'templates')
    template.add_argument('--approve-real-gameplay',action='store_true')
    args=parser.parse_args()
    try:
        if args.command=='record':
            record_sequence(args.output,args.monitor,args.seconds,args.fps,args.width)
        elif args.command=='annotate':
            print(annotate(args.video,args.templates,args.output))
        else:
            if not math.isfinite(args.time) or args.time<0:
                raise ValueError('Tiempo de recorte inválido')
            capture=cv2.VideoCapture(str(args.video))
            try:
                capture.set(cv2.CAP_PROP_POS_MSEC,args.time*1000)
                ok,frame=capture.read()
                if not ok:
                    raise OSError('No se pudo leer el fotograma solicitado')
                print(save_template(args.templates,frame,args.box,args.kind,args.video,args.time,args.approve_real_gameplay))
            finally:
                capture.release()
        return 0
    except KeyboardInterrupt:
        return 0
    except (OSError,ValueError,cv2.error) as exc:
        print(f'Error: {exc}')
        return 1


if __name__=='__main__':
    raise SystemExit(main())

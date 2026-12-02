"""Ventana OpenCV y exclusión de la captura en Windows."""
import ctypes
from collections import deque
import sys
import textwrap
import unicodedata
import cv2
import numpy as np

TITLE = 'Fortnite Chest Tracker - captura'
_fallback_source = None


def exclude_from_capture():
    if sys.platform != 'win32':
        return False
    from ctypes import wintypes
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
    hwnd = user32.FindWindowW(None, TITLE)
    # WDA_EXCLUDEFROMCAPTURE requiere Windows 10 2004 o posterior.
    return bool(hwnd and user32.SetWindowDisplayAffinity(hwnd, 0x11))


def create(height=540):
    cv2.namedWindow(TITLE, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(TITLE, 960, height)
    cv2.waitKey(1)
    return exclude_from_capture()


def is_open():
    try:
        return cv2.getWindowProperty(TITLE, cv2.WND_PROP_VISIBLE) >= 1
    except cv2.error:
        return False


def safe_alternative(captured_monitor, requested=None, height=730):
    """Ubica la vista previa fuera del monitor capturado si no se puede excluir."""
    global _fallback_source
    from capture import monitors
    displays = monitors()
    source = displays[captured_monitor - 1]
    _fallback_source = (captured_monitor, source)
    candidates = [requested] if requested is not None else list(range(1, len(displays) + 1))
    for index in candidates:
        if not 1 <= index <= len(displays) or index == captured_monitor:
            continue
        target = displays[index - 1]
        overlap = not (target['left'] + target['width'] <= source['left']
            or source['left'] + source['width'] <= target['left']
            or target['top'] + target['height'] <= source['top']
            or source['top'] + source['height'] <= target['top'])
        if overlap or target['width'] < 400 or target['height'] < 300:
            continue
        cv2.moveWindow(TITLE, target['left'] + 20, target['top'] + 20)
        cv2.resizeWindow(TITLE, min(960, target['width'] - 80), min(height, target['height'] - 100))
        cv2.waitKey(1)
        if safely_outside(captured_monitor):
            return index
    return None


def safely_outside(captured_monitor):
    from capture import monitors
    try:
        source = (_fallback_source[1] if _fallback_source and _fallback_source[0] == captured_monitor
                  else monitors()[captured_monitor - 1])
        x, y, width, height = cv2.getWindowImageRect(TITLE)
        return width > 0 and height > 0 and (x + width <= source['left']
            or x >= source['left'] + source['width'] or y + height <= source['top']
            or y >= source['top'] + source['height'])
    except (cv2.error, IndexError):
        return False


def _text(image, value, x, y, color=(255, 255, 255), size=.48):
    value = ''.join(c for c in unicodedata.normalize('NFKD', str(value)) if not unicodedata.combining(c))
    cv2.putText(image, value, (x, y), cv2.FONT_HERSHEY_SIMPLEX, size, color, 1, cv2.LINE_AA)


def draw_status(image, prediction, rois, session, accumulated, capture_fps, inference_fps,
                display_fps, inference_ms=0, age_ms=0, waiting=False):
    height, width = image.shape[:2]
    visual=prediction.visual
    if visual:
        observed=visual.get('observed',{})
        sources=visual if not observed.get('draw') or observed.get('diagnostic') else {}
        for detection in sources.get('ai',{}).get('detections',[]):
            x,y,w,h=detection['box']
            left,top=int(x*width),int(y*height)
            cv2.rectangle(image,(left,top),(int((x+w)*width),int((y+h)*height)),(220,220,50),1)
            _text(image,f'{detection["class"]} {detection["score"]:.2f}',left,max(15,top-18),(220,220,50),.4)
        roi=visual.get('roi')
        if roi:
            cv2.rectangle(image,(int(roi[0]*width),int(roi[1]*height)),
                          (int(roi[2]*width),int(roi[3]*height)),(190,80,220),1)
        for radius in visual.get('radii',[]):
            cv2.circle(image,(width//2,height//2),int(radius*min(width,height)),(130,60,150),1)
        for track in sources.get('tracks',[]):
            x,y,w,h=track['box']
            state=track.get('state','visible')
            color=(0,255,0) if state=='visible' else (0,170,255) if state in ('perdido','posible_apertura') else (220,80,220)
            if track.get('uncertain'):
                color=(0,140,255)
            left,top=int(x*width),int(y*height)
            cv2.rectangle(image,(left,top),(int((x+w)*width),int((y+h)*height)),color,2)
            _text(image,f'{track["id"][-6:]} {state}',max(0,left-30),max(15,top-5),color,.42)
        for track in sources.get('physical',{}).get('tracks',[]):
            x,y,w,h=track['box']
            left,top=int(x*width),int(y*height)
            cv2.rectangle(image,(left,top),(int((x+w)*width),int((y+h)*height)),(255,180,50),2)
            labels={'closed':'cerrado','open':'abierto','highlighted':'resaltado/oculto','indeterminate':'indeterminado'}
            name=labels.get(track.get('physical_state'),'?')
            _text(image,f'{track["id"][-6:]} {name}',max(0,left),max(15,top-4),(255,180,50),.44)
        for structure in visual.get('destruction',{}).get('structures',[]):
            x,y,w,h = structure['box']
            left,top = int(x*width),int(y*height)
            cv2.rectangle(image,(left,top),(int((x+w)*width),int((y+h)*height)),(60,150,255),1)
            state='visible' if structure['visible'] else 'perdido'
            _text(image,f'{structure["id"][-6:]} {structure.get("subtype", "estructura")} {state}',left,max(15,top-6),(60,150,255),.4)
        for signal in visual.get('destruction',{}).get('signals',[]):
            if signal.get('kind')=='damage' and signal.get('point'):
                x,y=signal['point']
                cv2.circle(image,(int(x*width),int(y*height)),10,(30,80,255),2)
        for case in visual.get('destruction',{}).get('cases',[]):
            if case.get('proposed_kind'):
                _text(image,f'{case["track_id"][-6:]} {case.get("subtype")} {case["state"]}',10,45,(60,150,255),.45)
        observed=visual.get('observed',{})
        if observed.get('draw'):
            colors={'OBSERVADO':(0,230,255),'RASTREADO':(50,220,80),'PERDIDO_DE_VISTA':(140,140,140),
                    'ABIERTO':(255,190,50),'DESTRUIDO':(50,50,230),'INDETERMINADO':(210,70,210)}
            for track in observed.get('tracks',[]):
                if track.get('merged_into') or not (track['visible'] or track.get('in_area')):
                    continue
                now=observed.get('timestamp',0)+age_ms/1000
                if now>track.get('area_until',float('inf')):
                    continue
                x,y,w,h=track['box']
                left,top=int(x*width),int(y*height)
                state=track['state']
                if (waiting or age_ms>2000) and state not in ('ABIERTO','DESTRUIDO','INDETERMINADO'):
                    state='PERDIDO_DE_VISTA'
                color=colors.get(state,(180,180,180))
                cv2.rectangle(image,(left,top),(int((x+w)*width),int((y+h)*height)),color,2)
                _text(image,f'{track["id"][-6:]} {state}',max(0,left),max(15,top-30),color,.4)
    for name, roi, color in (('XP/COFRE', rois[0], (0, 230, 255)),
                             ('Interaccion', rois[1], (255, 220, 0))):
        x1, y1, x2, y2 = roi
        left, top, right, bottom = int(x1 * width), int(y1 * height), int(x2 * width), int(y2 * height)
        cv2.rectangle(image, (left, top), (right, bottom), color, 2)
        _text(image, name, left, max(65, top - 7), color)
    # Panel debajo de la captura para que no oculte ninguna región del HUD.
    extra=30 if 'observados_area' in session else 0
    canvas = np.full((height + (270 if visual else 190) + extra, width, 3), 20, dtype=image.dtype)
    canvas[:height] = image
    image = canvas
    offset = height
    _text(image, f'FPS captura {capture_fps:.1f} | inf/OCR {inference_fps:.1f} | vista {display_fps:.1f} '
          f'| inf {inference_ms:.0f}ms | edad {age_ms:.0f}ms', 10, offset + 21, (0, 255, 0))
    _text(image, f'Sesion: COFRES ABIERTOS {session["abiertos"]} | DESTRUIDOS {session["destruidos"]} | '
          f'TOTAL PROCESADOS {session["abiertos"]+session["destruidos"]} | Casos evento indet. {session.get("indeterminados",0)}', 10, offset + 44)
    if extra:
        _text(image,f'COFRES OBSERVADOS EN EL AREA: {session["observados_area"]} | '
              f'UNICOS OBSERVADOS EN LA PARTIDA: {session.get("observados_unicos",0)}',10,offset+68,(120,240,180))
        offset+=30
    state = 'Esperando Fortnite con foco' if waiting else f'{prediction.state} | reglas {prediction.confidence:.2f}'
    _text(image, f'Estado: {state} | ID: {prediction.candidate_id[-12:]}', 10, offset + 66, (0, 255, 255))
    for index, line in enumerate(textwrap.wrap(prediction.reason, width=115)[:2]):
        _text(image, line, 10, offset + 87 + index * 18)
    reward_text = prediction.text or '(sin texto)'
    interaction = prediction.regions.get('interaction', {}).get('lines', [])
    prompt_text = ' | '.join(item.get('text', '') if isinstance(item, dict) else str(item) for item in interaction)
    _text(image, f'OCR recompensa: {reward_text}'[:130], 10, offset + 132)
    _text(image, f'OCR interaccion: {prompt_text or "(sin texto)"}'[:130], 10, offset + 154)
    _text(image, 'Q/q/ESC/X: salir | Puntuacion de reglas sin calibrar; no es precision medida', 10, offset + 177)
    if visual:
        _text(image,visual.get('status','Indicadores sin calibrar')[:125],10,offset+199,(190,120,255))
        states=' | '.join(f'{t["id"][-6:]}:{t.get("state","visible")}' for t in visual.get('tracks',[]))
        _text(image,f'Pistas: {states or "ninguna"}'[:125],10,offset+221)
        status = visual.get('destruction',{}).get('status') or visual.get('physical',{}).get('status','Sin referencias físicas')
        _text(image,status[:125],10,offset+246,(255,180,50))
    return image


class LabelControls:
    """Alternativa local: botones que solo actúan dentro de esta ventana."""
    def __init__(self):
        self.labels = deque(maxlen=8)
        cv2.setMouseCallback(TITLE, self.on_mouse)

    def on_mouse(self, event, x, y, flags, parameter):
        if event == cv2.EVENT_LBUTTONDOWN and 485 <= y < 535 and 10 <= x < 730:
            self.labels.append(('abiertos', 'destruidos', 'negativos')[(x - 10) // 240])

    def take(self):
        labels = list(self.labels)
        self.labels.clear()
        return labels

    def draw(self, image, status):
        cv2.putText(image, status, (12, 465), cv2.FONT_HERSHEY_SIMPLEX, .6, (0, 255, 255), 1)
        for index, text in enumerate(('F6 / 1: Abierto', 'F7 / 2: Destruido', 'F8 / 3: Negativo')):
            left = 10 + index * 240
            cv2.rectangle(image, (left, 485), (left + 235, 534), (50, 50, 50), -1)
            cv2.putText(image, text, (left + 10, 516), cv2.FONT_HERSHEY_SIMPLEX, .6, (255, 255, 255), 1)

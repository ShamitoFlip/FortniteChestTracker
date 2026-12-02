"""Punto de entrada; importar este módulo no inicia la captura."""
import argparse
from collections import deque
from contextlib import ExitStack
from datetime import datetime
import math
import json
from pathlib import Path
import time
import signal

import cv2
from capture import ScreenCapture, LatestCapture, monitors, game_is_foreground
from detector import TemporalDetector
from storage import Statistics
from session_report import recover
from recorder import EventRecorder
from hotkeys import BackgroundKeys, local_label
from visual_detector import AsyncInference, build_detector
from hud_rules import REWARD_ROI, PROMPT_ROI
from chest_indicator import INDICATOR_ROI, valid_roi
from physical_chest import PHYSICAL_ROI
from observed_chests import ObservedDetector
from live_teaching import LiveTeacher,TeachingKeys,key_bindings
import preview

ROOT = Path(__file__).resolve().parent


def arguments():
    parser = argparse.ArgumentParser(description='Captura externa y etiquetado manual de cofres.')
    parser.add_argument('--monitor', type=int, default=1)
    parser.add_argument('--list-monitors', action='store_true')
    parser.add_argument('--fps', type=float, default=30)
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--no-preview', action='store_true')
    view.add_argument('--preview', dest='no_preview', action='store_false')
    parser.set_defaults(no_preview=False)
    parser.add_argument('--preview-fps', type=float, default=15, help='Frecuencia máxima de dibujo de la ventana.')
    parser.add_argument('--preview-monitor', type=int, help='Monitor alternativo de la vista previa.')
    parser.add_argument('--sync-capture', action='store_true', help='Diagnóstico: captura en el hilo principal.')
    parser.add_argument('--allow-preview-capture', action='store_true',
                        help='Compatibilidad: si no se excluye, solo se permite otro monitor seguro.')
    parser.add_argument('--duration', type=float, default=0, help='Segundos; 0 = sin límite.')
    parser.add_argument('--database', type=Path, default=ROOT / 'stats.sqlite3')
    parser.add_argument('--report-dir', type=Path, default=ROOT / 'reportes')
    parser.add_argument('--dataset', type=Path, default=ROOT / 'dataset')
    parser.add_argument('--collect', action='store_true', help='Recopilar clips manuales de 5s antes y 3s después.')
    parser.add_argument('--teach',action='store_true',help='Enseñanza voluntaria: capturas pendientes, sin entrenar.')
    parser.add_argument('--teach-no-global-keys',action='store_true',help='Enseñanza solo con teclas locales de la vista previa.')
    parser.add_argument('--teach-key',action='append',default=[],metavar='ACCION=F6',help='Reasignar una tecla de enseñanza F1–F24.')
    parser.add_argument('--teach-session',help='Agrupar toda una sesión de juego, incluso si reinicias el tracker.')
    parser.add_argument('--teach-any-window',action='store_true',help='Permitir enseñanza global fuera de Fortnite (captura igualmente el monitor seleccionado).')
    parser.add_argument('--background-keys', action='store_true',
                        help='Consultar F6/F7/F8 en segundo plano en Windows, sin hooks.')
    parser.add_argument('--clip-fps', type=float, default=15, help='FPS máximos del búfer y FPS de salida del AVI.')
    parser.add_argument('--clip-width', type=int, default=1280, help='Ancho máximo del clip (no amplía).')
    parser.add_argument('--buffer-mb', type=int, default=64, help='Límite de memoria JPEG del búfer circular.')
    parser.add_argument('--detector', choices=('hud', 'hybrid', 'torch', 'yolo', 'hybrid-ai', 'off'), default='hud',
                        help='hud=prototipo OCR automático; torch=modelo entrenado; off=solo captura.')
    parser.add_argument('--model', type=Path, help='Pesos del clasificador temporal entrenado.')
    parser.add_argument('--device', choices=('auto', 'cpu', 'cuda'), default='auto')
    parser.add_argument('--infer-fps','--ai-infer-fps', dest='infer_fps', type=float, default=5, help='Máximo de inferencias por segundo, independiente de captura.')
    parser.add_argument('--yolo-imgsz',type=int,default=640)
    parser.add_argument('--yolo-conf',type=float,default=.5)
    parser.add_argument('--observed-ttl',type=float,default=8,help='Memoria de observados en el área, segundos.')
    parser.add_argument('--observed-memory',type=float,default=60,help='Ventana de reidentificación, segundos.')
    parser.add_argument('--observed-boxes',action='store_true',help='Dibujar identidades observadas y estados.')
    parser.add_argument('--observed-debug',action='store_true',help='Registrar asociaciones y duplicados observados.')
    parser.add_argument('--confirm-window', type=float, default=3, help='Segundos para reunir evidencia intermitente.')
    parser.add_argument('--confirm-hits', type=int, default=2, help='Observaciones positivas separadas, mínimo 2.')
    parser.add_argument('--prompt-window', type=float, default=5, help='Memoria de la interacción previa, en segundos.')
    parser.add_argument('--dedup-gap', type=float, default=1, help='Ausencia mínima del aviso para volver a armarlo.')
    parser.add_argument('--allow-desktop-inference', action='store_true',
                        help='Solo depuración: inferir aunque la ventana activa no se llame Fortnite.')
    parser.add_argument('--ocr-roi', type=float, nargs=4, default=REWARD_ROI,
                        metavar=('X1', 'Y1', 'X2', 'Y2'), help='Región de recompensa COFRE/XP.')
    parser.add_argument('--prompt-roi', type=float, nargs=4, default=PROMPT_ROI, help='Región del prompt de interacción.')
    parser.add_argument('--indicator-templates',type=Path,default=ROOT/'calibration'/'templates')
    parser.add_argument('--destruction-templates',type=Path,default=ROOT/'calibration'/'destruction_templates')
    parser.add_argument('--indicator-roi',type=float,nargs=4,default=INDICATOR_ROI)
    parser.add_argument('--hud-scale',type=float,default=1)
    parser.add_argument('--indicator-hsv-low',type=int,nargs=3,default=(15,100,130))
    parser.add_argument('--indicator-hsv-high',type=int,nargs=3,default=(42,255,255))
    parser.add_argument('--indicator-radii',type=float,nargs=2,default=(.045,.43),metavar=('MIN','MAX'))
    parser.add_argument('--physical-roi',type=float,nargs=4,default=PHYSICAL_ROI)
    args = parser.parse_args()
    try:teach_mapping=key_bindings(args.teach_key)
    except ValueError as exc:parser.error(str(exc))
    if args.teach and args.collect and set(teach_mapping.values()) & {0x75,0x76,0x77}:
        parser.error('--teach y --collect comparten F6/F7/F8. Desactiva --collect o reasigna las teclas de enseñanza.')
    if args.teach_session is not None and not args.teach_session.strip():parser.error('--teach-session no puede estar vacío')
    if not math.isfinite(args.fps) or args.fps <= 0:
        parser.error('--fps debe ser finito y mayor que cero')
    if not math.isfinite(args.duration) or args.duration < 0:
        parser.error('--duration debe ser finita y no negativa')
    if not math.isfinite(args.clip_fps) or args.clip_fps <= 0 or args.clip_width < 2 or args.buffer_mb < 1:
        parser.error('--clip-fps debe ser positivo y finito; --clip-width >= 2; --buffer-mb >= 1')
    if args.background_keys and not args.collect:
        parser.error('--background-keys requiere --collect')
    if not math.isfinite(args.infer_fps) or not 0 < args.infer_fps <= 30:
        parser.error('--infer-fps debe estar entre 0 (excluido) y 30')
    for name in ('ocr_roi', 'prompt_roi'):
        x1, y1, x2, y2 = getattr(args, name)
        if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
            parser.error(f'--{name.replace("_", "-")} debe cumplir 0 <= X1 < X2 <= 1 y 0 <= Y1 < Y2 <= 1')
    if not math.isfinite(args.preview_fps) or not 0 < args.preview_fps <= 60:
        parser.error('--preview-fps debe ser positivo y <= 60')
    if (not math.isfinite(args.confirm_window) or not .2 <= args.confirm_window <= 30
            or not 2 <= args.confirm_hits <= 10 or not math.isfinite(args.prompt_window)
            or not .2 <= args.prompt_window <= 30 or not math.isfinite(args.dedup_gap)
            or not .2 <= args.dedup_gap <= 30):
        parser.error('Ventanas temporales: 0.2–30s; --confirm-hits: 2–10')
    if args.preview_monitor is not None and args.preview_monitor < 1:
        parser.error('--preview-monitor debe ser >= 1')
    if args.detector in ('torch','yolo','hybrid-ai') and args.model is None:
        parser.error(f'--detector {args.detector} requiere --model')
    if not 320<=args.yolo_imgsz<=1920 or args.yolo_imgsz%32 or not .05<=args.yolo_conf<=.95:
        parser.error('--yolo-imgsz debe ser 320–1920 múltiplo de 32 y --yolo-conf 0.05–0.95')
    if not .2<=args.observed_ttl<=120 or not args.observed_ttl<=args.observed_memory<=3600:
        parser.error('Observados: 0.2 <= TTL <= 120; TTL <= memoria <= 3600 segundos')
    if not valid_roi(args.indicator_roi) or not math.isfinite(args.hud_scale) or not .25<=args.hud_scale<=4:
        parser.error('Región de indicadores inválida o escala HUD fuera de 0.25–4')
    if any(not 0<=low<=high<=bound for low,high,bound in zip(args.indicator_hsv_low,args.indicator_hsv_high,(179,255,255))):
        parser.error('Límites HSV inválidos')
    if not 0<=args.indicator_radii[0]<args.indicator_radii[1]<=2:
        parser.error('Radios de indicadores: 0 <= MIN < MAX <= 2')
    if not valid_roi(args.physical_roi):
        parser.error('Región física inválida')
    return args


def handle_key(key, frame, dataset):
    if key in (ord('q'), ord('Q'), 27):
        return False
    label = {ord('a'): 'abiertos', ord('d'): 'destruidos', ord('n'): 'normales',
             ord('A'): 'abiertos', ord('D'): 'destruidos', ord('N'): 'normales'}.get(key)
    if label:
        filename = dataset / label / f'{datetime.now():%Y%m%d_%H%M%S_%f}.jpg'
        if not cv2.imwrite(str(filename), frame):
            raise OSError(f'No se pudo guardar {filename}')
        print(f'Ejemplo manual guardado: {filename}')
    return True


def run(args):
    show = not args.no_preview
    try:
        # Limitar el paralelismo de OpenCV para dejar CPU disponible al juego.
        cv2.setNumThreads(2)
        if args.list_monitors:
            for index, region in enumerate(monitors(), 1):
                print(f'Monitor {index}: {region}')
            return 0
        threaded = not getattr(args, 'sync_capture', True)
        source = LatestCapture(args.monitor, args.fps) if threaded else ScreenCapture(args.monitor)
        if Path(args.database).is_file():
            for recovered in recover(args.database):
                print(f'CSV recuperado (fin desconocido): {recovered}')
        with source as capture, Statistics(args.database, getattr(args,'report_dir',None)) as stats, ExitStack() as resources:
            unexcluded_preview = False
            preview_height = 840 if getattr(args,'detector','off')!='off' else 540
            if show and not preview.create(height=preview_height):
                print('No se pudo excluir la ventana de captura; buscando un monitor fuera de la captura.')
                alternative = preview.safe_alternative(args.monitor, getattr(args, 'preview_monitor', None), height=preview_height)
                if alternative is None:
                    cv2.destroyAllWindows()
                    show = False
                    print('Vista previa desactivada para evitar recursión. Alternativa segura: segundo monitor '
                          'con --preview-monitor 2, o --no-preview. No se forzará en el monitor capturado.')
                else:
                    unexcluded_preview = True
                    print(f'Vista previa segura en monitor {alternative}; no la muevas al monitor capturado.')
            elif show and hasattr(args, 'preview_monitor'):
                alternative = preview.safe_alternative(args.monitor, args.preview_monitor, height=preview_height)
                if alternative:
                    print(f'Vista previa excluida y ubicada en monitor {alternative}, fuera de la captura.')
                else:
                    print('Vista previa excluida. Evita cubrir el HUD; usa otro monitor si está disponible.')
            for label in ('abiertos', 'destruidos', 'normales'):
                (args.dataset / label).mkdir(parents=True, exist_ok=True)
            recorder = None
            controls = None
            keys = BackgroundKeys(enabled=getattr(args, 'background_keys', False))
            if getattr(args, 'collect', False):
                recorder = resources.enter_context(EventRecorder(
                    args.dataset, stats.session_id, fps=args.clip_fps, width=args.clip_width,
                    buffer_mb=args.buffer_mb, source_fps_limit=args.fps, monitor=args.monitor))
                if show:
                    controls = preview.LabelControls()
                print('Clips: F6/1=abierto; F7/2=destruido; F8/3=negativo. Espera 5s antes de marcar.')
                if not show and keys.read_state is None:
                    print('Sin controles disponibles para marcar: usa vista previa o --background-keys en Windows.')
            mode = getattr(args, 'detector', 'off')
            teacher=teach_keys=None
            if getattr(args,'teach',False):
                teacher=LiveTeacher(args.dataset,stats.session_id,getattr(args,'teach_session',None))
                resources.callback(teacher.close)
                teach_keys=TeachingKeys(enabled=not getattr(args,'teach_no_global_keys',False),
                                       mapping=key_bindings(getattr(args,'teach_key',[])))
                print('ENSEÑANZA: '+', '.join(f'F{key-0x70+1}={action}' for action,key in teach_keys.mapping.items()))
                print('Capturas pendientes; no se abren ventanas ni se entrena al pulsar. T en terminal/vista previa pausa o reanuda.')
                print('Grupo de datos de enseñanza: '+teacher.group_id)
                print('Sin hooks ni reserva exclusiva: revisa conflictos con Fortnite/capturadores, especialmente F12.')
                if teach_keys.read_state is None and not show:print('Sin teclas globales/vista previa: usa controles numéricos 1–7 en esta terminal.')
            inference = None
            last_logged = None
            session_counts, accumulated_counts = stats.totals(True), {}
            session_counts.update(stats.observed_totals())
            if mode in ('hybrid','yolo','hybrid-ai'):
                session_counts.update(stats.hybrid_totals(True))
                pass  # El historial no forma parte del contador activo.

            def consume(events):
                nonlocal last_logged
                for event in events:
                    if inference and event.kind == 'destruido':
                        print('Rechazado: destrucción NO IMPLEMENTADA en el detector actual.', flush=True)
                        continue
                    if stats.record(event):
                        session_counts.update(stats.totals(True))
                        pass  # Contador exclusivamente de esta sesión.
                        print(f'AUTOMÁTICO: {event.kind} | {event.chest_id} | puntuación={event.confidence:.2f}', flush=True)
                if inference and inference.last_prediction.timestamp > 0:
                    prediction = inference.last_prediction
                    signature = (prediction.timestamp, prediction.state, prediction.reason, prediction.accepted,
                                 json.dumps(prediction.visual.get('case_updates',[]),sort_keys=True),
                                 prediction.visual.get('observed',{}).get('timestamp'))
                    if signature != last_logged:
                        stats.record_observed(prediction.visual.get('observed',{}))
                        stats.record_prediction(prediction, mode)
                        session_counts.update(stats.observed_totals())
                        last_logged = signature
                        for item in prediction.visual.get('observed',{}).get('diagnostics',[]):
                            print(f'Observado: {item["state"]} | {item["reason"]}',flush=True)
                        if mode in ('hybrid','yolo','hybrid-ai'):
                            session_counts.update(stats.hybrid_totals(True))
                            pass  # El historial no forma parte del contador activo.
                            for case in prediction.visual.get('case_updates',[]):
                                print(f'Pista {case["track_id"]}: {case["state"]} | {case["reason"]}',flush=True)
                        for transition in prediction.transitions:
                            print(f'Candidato {transition["candidate_id"]}: {transition["state"]} | '
                                  f'{transition["reason"]}', flush=True)

            def teach_action(action,frame,frame_time):
                if teacher and teacher.active:
                    accepted=teacher.submit(action,frame,stats.active_match,frame_time,
                        inference.last_prediction if inference else None,args.monitor,capture.fps if threaded else args.fps)
                    print(('Enseñanza: ' if accepted else 'Enseñanza no aceptada: ')+teacher.status,flush=True)

            def toggle_teaching():
                if teacher:
                    teacher.active=not teacher.active;teach_keys.active=teacher.active
                    print('Enseñanza '+('ACTIVA' if teacher.active else 'PAUSADA'),flush=True)

            if mode != 'off':
                options=dict(
                    prompt_roi=tuple(getattr(args, 'prompt_roi', PROMPT_ROI)),
                    confirm_window=getattr(args, 'confirm_window', 3),
                    confirmations=getattr(args, 'confirm_hits', 2),
                    prompt_seconds=getattr(args, 'prompt_window', 5), reset_seconds=getattr(args, 'dedup_gap', 1))
                if mode in ('hybrid','yolo','hybrid-ai'):
                    options.update(template_dir=args.indicator_templates,indicator_roi=tuple(args.indicator_roi),
                                   hud_scale=args.hud_scale,indicator_low=tuple(args.indicator_hsv_low),
                                   indicator_high=tuple(args.indicator_hsv_high),indicator_radii=tuple(args.indicator_radii),
                                   physical_roi=tuple(args.physical_roi),
                                   destruction_templates=getattr(args,'destruction_templates',None))
                if mode in ('yolo','hybrid-ai'):
                    options.update(yolo_imgsz=args.yolo_imgsz,yolo_conf=args.yolo_conf)
                backend=build_detector(mode,args.model,args.device,tuple(args.ocr_roi),**options)
                backend=ObservedDetector(backend,area_ttl=getattr(args,'observed_ttl',8),
                    reid_seconds=getattr(args,'observed_memory',60),diagnostic=getattr(args,'observed_debug',False),
                    draw=getattr(args,'observed_boxes',False))
                inference = AsyncInference(backend,args.infer_fps)
                # Se drena la última inferencia antes de cerrar la conexión SQLite.
                resources.callback(lambda: consume(inference.close()))
                print(f'Detector automático: {mode} EXPERIMENTAL; inferencia sin teclas. '
                      'Puntuaciones sin calibrar; revisar resultados.')
                print('Destrucciones: propuestas EXPERIMENTALES sin incrementar contadores; falta validación independiente.')
                if mode in ('hybrid','yolo','hybrid-ai'):
                    print(inference.detector.indicators.status)
                    print(inference.detector.physical.status)
            else:
                print('Detector automático desactivado (--detector off).')
            print('Partida 1 iniciada como segmento manual (no se detectan límites del juego).')
            print('P = nueva partida; F = finalizar partida, con foco en vista previa o terminal. Eventos posteriores abren un segmento nuevo.')
            print('Los ejemplos manuales no incrementan el contador.')
            print('Vista previa: A/D/N=guardar ejemplo; Q/q/ESC/X=salir. Terminal: Ctrl+C.', flush=True)
            detector = TemporalDetector()
            started = report = time.perf_counter()
            next_checkpoint = started + 15
            count = 0
            fps = 0.0
            running = True
            next_preview = 0
            display_times = deque(maxlen=60)
            view_rate = getattr(args, 'preview_fps', 15)
            while running:
                tick = time.perf_counter()
                pending_console_teach=None
                if tick >= next_checkpoint:
                    stats.checkpoint()
                    next_checkpoint = tick + 15
                # Lectura de consola local, sin hooks ni interacción con Fortnite.
                import msvcrt
                if msvcrt.kbhit():
                    command = msvcrt.getwch().lower()
                    if command == 'p':
                        print(f'Partida {stats.start_match()} iniciada manualmente.')
                    elif command == 'f':
                        stats.end_match()
                        stats.checkpoint()
                    elif command=='t':toggle_teaching()
                    elif teacher and command in '1234567':
                        # Se procesa después de leer el fotograma actual; no capturar una referencia vieja.
                        pending_console_teach=('chest_closed','chest_sound_icon','chest_highlighted','chest_open','destruction_event','negative','undo')[int(command)-1]
                if args.duration and tick - started >= args.duration:
                    break
                # Antes de imshow: evita recrear una ventana cerrada con X.
                if show and not preview.is_open():
                    break
                if show and unexcluded_preview and not preview.safely_outside(args.monitor):
                    cv2.destroyWindow(preview.TITLE)
                    show = False
                    print('Vista previa cerrada: entró en el monitor capturado sin exclusión.')
                frame = capture.read()
                frame_time = capture.read_timestamp if threaded else tick
                if teacher:
                    teacher.poll()
                    if pending_console_teach is not None:
                        teach_action(pending_console_teach,frame,frame_time)
                if recorder:
                    recorder.add_frame(frame, frame_time)
                if inference:
                    waiting_for_game = not (args.allow_desktop_inference or game_is_foreground())
                    consume(inference.poll() if waiting_for_game else inference.update(frame, frame_time, context=stats.active_match))
                else:
                    # Conservar el contrato anterior para extensiones y modo de captura.
                    small = cv2.resize(frame, (640, 360))
                    for event in detector.update(small, tick):
                        stats.record(event)
                count += 1
                current = time.perf_counter()
                session_counts.update(stats.observed_totals(at_time=current))
                if current - report >= 1:
                    fps = capture.fps if threaded else count / (current - report)
                    print(f'Capturando | monitor={args.monitor} | FPS captura={fps:.1f} | '
                          f'Sesión={session_counts} | '
                          f'{recorder.status if recorder else "Clips desactivados"}', flush=True)
                    if teacher:print(('Enseñanza activa: ' if teacher.active else 'Enseñanza pausada: ')+teacher.status,flush=True)
                    report, count = current, 0
                    if inference:
                        prediction = inference.last_prediction
                        print(f'Predicción={prediction.label} | puntuación={prediction.confidence:.2f} '
                              f'({prediction.confidence_type}) | '
                              f'{"Esperando ventana Fortnite con foco" if waiting_for_game else prediction.reason} | '
                              f'FPS OCR={inference.inference_fps:.1f} | OCR={prediction.text}', flush=True)
                if show and current >= next_preview:
                    next_preview = current + 1 / view_rate
                    display_times.append(current)
                    display_fps = ((len(display_times) - 1) / (display_times[-1] - display_times[0])
                                   if len(display_times) > 1 else 0)
                    image = cv2.resize(frame, (960, 540))
                    if not inference:
                        cv2.putText(image, f'FPS {fps:.1f} | Detector {mode} | A/D/N ejemplos | Q/ESC salir',
                                    (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 0), 1)
                    if inference:
                        prediction = inference.last_prediction
                        observed=prediction.visual.get('observed',{})
                        if observed.get('match_id')!=stats.active_match:
                            from dataclasses import replace
                            prediction=replace(prediction,visual={**prediction.visual,'observed':{}})
                        image = preview.draw_status(image, prediction,
                            (tuple(args.ocr_roi), tuple(getattr(args, 'prompt_roi', PROMPT_ROI))),
                            session_counts, accumulated_counts, capture.fps if threaded else fps,
                            inference.inference_fps, display_fps, inference.last_duration_ms,
                            max(0, (current - prediction.timestamp) * 1000) if prediction.timestamp > 0 else 0,
                            waiting_for_game)
                    if controls:
                        controls.draw(image, recorder.status)
                    cv2.imshow(preview.TITLE, image)
                # Procesar controles incluso a FPS bajos; no acumular trabajo de captura.
                deadline = tick + 1 / args.fps
                if args.duration:
                    deadline = min(deadline, started + args.duration)
                while True:
                    global_teach_allowed=False
                    if teacher:
                        actions=teach_keys.poll()
                        global_teach_allowed=game_is_foreground() or getattr(args,'teach_any_window',False)
                        if global_teach_allowed:
                            for action in actions:teach_action(action,frame,frame_time)
                    if recorder:
                        labels = keys.poll()
                        if controls:
                            labels.extend(controls.take())
                        for label in labels:
                            recorder.mark(label)
                    if show:
                        key = cv2.waitKeyEx(1) if recorder or teacher else cv2.waitKey(1)
                        if teacher:
                            action=teach_keys.local(key)
                            if action and not (teach_keys.read_state is not None and global_teach_allowed):
                                teach_action(action,frame,frame_time)
                        label = local_label(key) if recorder else None
                        # Si el sondeo está activo, evitar contar también el mismo F6/F7/F8 local.
                        if label and not (key > 255 and keys.read_state is not None):
                            recorder.mark(label)
                        key &= 0xFF
                        if key in (ord('t'),ord('T')):toggle_teaching()
                        if key in (ord('p'),ord('P')):
                            print(f'Partida {stats.start_match()} iniciada manualmente.')
                        elif key in (ord('f'),ord('F')):
                            stats.end_match()
                            stats.checkpoint()
                        if not handle_key(key, frame, args.dataset) or not preview.is_open():
                            running = False
                            break
                    remaining = deadline - time.perf_counter()
                    if remaining <= 0:
                        break
                    time.sleep(min(remaining, 0.01 if show else 0.05))
            resources.close()
            print(f'Sesión final: {session_counts}')
        return 0
    except KeyboardInterrupt:
        print('\nCaptura detenida mediante Ctrl+C.')
        return 0
    except Exception as exc:
        print(f'Error: {exc}')
        return 1
    finally:
        cv2.destroyAllWindows()


if __name__ == '__main__':
    def stop_requested(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop_requested)
    if hasattr(signal, 'SIGBREAK'):
        signal.signal(signal.SIGBREAK, stop_requested)
    raise SystemExit(run(arguments()))

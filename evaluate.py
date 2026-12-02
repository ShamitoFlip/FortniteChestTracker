"""Inferencia sobre vídeos y métricas de eventos con anotaciones explícitas."""
import argparse
from contextlib import ExitStack
from dataclasses import asdict
import json
import math
from pathlib import Path

import cv2

from storage import Statistics
from visual_detector import build_detector
from hud_rules import REWARD_ROI, PROMPT_ROI
from chest_indicator import INDICATOR_ROI
from physical_chest import PHYSICAL_ROI

ROOT = Path(__file__).resolve().parent
KINDS = ('abierto', 'destruido')


def event_metrics(predictions, truth, tolerance=2.0):
    """Emparejamiento uno a uno máximo por clase y tolerancia temporal.

    Una clase equivocada produce FP y FN. Las predicciones duplicadas son FP.
    La lista de verdad debe contener TODOS los eventos del vídeo.
    """
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError('Tolerancia inválida')
    if not isinstance(predictions, list) or not isinstance(truth, list):
        raise ValueError('Predicciones y verdad deben ser listas de eventos')
    for event in predictions + truth:
        if (not isinstance(event, dict) or event.get('kind') not in KINDS or not isinstance(event.get('time'), (int, float))
                or not math.isfinite(event['time']) or event['time'] < 0):
            raise ValueError('Cada evento requiere kind abierto/destruido y time finito no negativo')
    result = {}
    for kind in KINDS:
        predicted = [e for e in predictions if e['kind'] == kind]
        expected = [e for e in truth if e['kind'] == kind]
        matches = {}

        def match(index, visited):
            choices = sorted(range(len(expected)), key=lambda i: abs(expected[i]['time'] - predicted[index]['time']))
            for i in choices:
                if i in visited or abs(expected[i]['time'] - predicted[index]['time']) > tolerance:
                    continue
                visited.add(i)
                if i not in matches or match(matches[i], visited):
                    matches[i] = index
                    return True
            return False

        tp = sum(match(index, set()) for index in range(len(predicted)))
        fp, fn = len(predicted) - tp, len(expected) - tp
        result[kind] = {'tp': tp, 'fp': fp, 'fn': fn,
                        'precision': tp / (tp + fp) if tp + fp else None,
                        'recall': tp / (tp + fn) if tp + fn else None}
    return result


def evaluate_video(video, detector, infer_fps=3):
    capture = cv2.VideoCapture(str(video))
    predictions, events = [], []
    try:
        if not capture.isOpened():
            raise OSError(f'No se pudo abrir el vídeo: {video}')
        fps = capture.get(cv2.CAP_PROP_FPS)
        if not math.isfinite(fps) or fps <= 0:
            raise ValueError('FPS del vídeo inválidos')
        index, next_time = 0, 0
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            timestamp = index / fps
            index += 1
            if timestamp + 1e-6 < next_time:
                continue
            next_time = timestamp + 1 / infer_fps
            confirmed = detector.update(frame, timestamp)
            predictions.append(asdict(detector.last_prediction))
            for event in confirmed:
                events.append({'time': timestamp, 'kind': event.kind, 'confidence': event.confidence,
                               'chest_id': event.chest_id, 'evidence': event.evidence})
        if index == 0:
            raise ValueError('El vídeo no contiene fotogramas')
        processed_frames = len(predictions)
        if hasattr(detector, 'finish'):
            detector.finish()
            final = asdict(detector.last_prediction)
            if not predictions or final != predictions[-1]:
                predictions.append(final)
        return {'video': str(video), 'duration_seconds': index / fps,
                'processed_frames': processed_frames, 'events': events, 'predictions': predictions}
    finally:
        capture.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--video', type=Path, required=True)
    parser.add_argument('--truth', type=Path, help='JSON exhaustivo: {"events":[{"time":5,"kind":"abierto"}]}')
    parser.add_argument('--final-evaluation',action='store_true',help='Exige vídeo/sesión test independientes para YOLO.')
    parser.add_argument('--dataset',type=Path,default=ROOT/'dataset')
    parser.add_argument('--output', type=Path, default=ROOT / 'evaluation.json')
    parser.add_argument('--detector', choices=('hud', 'hybrid', 'torch', 'yolo', 'hybrid-ai'), default='hud')
    parser.add_argument('--yolo-imgsz',type=int,default=640)
    parser.add_argument('--yolo-conf',type=float,default=.5)
    parser.add_argument('--model', type=Path)
    parser.add_argument('--device', choices=('auto', 'cpu', 'cuda'), default='auto')
    parser.add_argument('--infer-fps', type=float, default=3)
    parser.add_argument('--tolerance', type=float, default=2)
    parser.add_argument('--ocr-roi', type=float, nargs=4, default=REWARD_ROI)
    parser.add_argument('--prompt-roi', type=float, nargs=4, default=PROMPT_ROI)
    parser.add_argument('--confirm-window', type=float, default=3)
    parser.add_argument('--confirm-hits', type=int, default=2)
    parser.add_argument('--prompt-window', type=float, default=5)
    parser.add_argument('--dedup-gap', type=float, default=1)
    parser.add_argument('--indicator-templates',type=Path,default=ROOT/'calibration'/'templates')
    parser.add_argument('--destruction-templates',type=Path,default=ROOT/'calibration'/'destruction_templates')
    parser.add_argument('--indicator-roi',type=float,nargs=4,default=INDICATOR_ROI)
    parser.add_argument('--hud-scale',type=float,default=1)
    parser.add_argument('--indicator-hsv-low',type=int,nargs=3,default=(15,100,130))
    parser.add_argument('--indicator-hsv-high',type=int,nargs=3,default=(42,255,255))
    parser.add_argument('--indicator-radii',type=float,nargs=2,default=(.045,.43))
    parser.add_argument('--physical-roi',type=float,nargs=4,default=PHYSICAL_ROI)
    parser.add_argument('--database', type=Path, help='Opcional: guardar sesión de replay en una BD separada.')
    args = parser.parse_args()
    try:
        if not math.isfinite(args.infer_fps) or not 0 < args.infer_fps <= 30:
            raise ValueError('--infer-fps debe estar entre 0 (excluido) y 30')
        for roi in (args.ocr_roi, args.prompt_roi):
            x1, y1, x2, y2 = roi
            if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
                raise ValueError('ROI inválida')
        truth = None
        protocol={'protocol':'diagnostic_not_independent'}
        if args.truth:
            document=json.loads(args.truth.read_text(encoding='utf-8-sig'))
            if document.get('reviewed_exhaustive') is False:
                raise ValueError('Anotaciones incompletas: revisa todos los eventos y confirma V en indicator_tools.py annotate')
            truth = document['events']
            event_metrics([], truth, args.tolerance)
        if args.final_evaluation:
            if args.detector not in ('yolo','hybrid-ai') or truth is None or document.get('reviewed_exhaustive') is not True:
                raise ValueError('Evaluación final requiere YOLO/hybrid-ai y etiquetas exhaustivamente revisadas')
            from yolo_runtime import checkpoint_metadata,independent_video
            from yolo_dataset import sha256
            truth_video=Path(document.get('video',''))
            if not truth_video.is_file() or sha256(truth_video)!=sha256(args.video):
                raise ValueError('Las etiquetas de evaluación final deben identificar el mismo vídeo mediante su campo video')
            protocol=independent_video(args.dataset,args.video,checkpoint_metadata(args.model))
        with ExitStack() as resources:
            options=dict(
                prompt_roi=tuple(args.prompt_roi), confirm_window=args.confirm_window,
                confirmations=args.confirm_hits, prompt_seconds=args.prompt_window, reset_seconds=args.dedup_gap)
            if args.detector in ('hybrid','yolo','hybrid-ai'):
                options.update(template_dir=args.indicator_templates,indicator_roi=tuple(args.indicator_roi),
                               hud_scale=args.hud_scale,indicator_low=tuple(args.indicator_hsv_low),
                               indicator_high=tuple(args.indicator_hsv_high),indicator_radii=tuple(args.indicator_radii),
                               physical_roi=tuple(args.physical_roi),destruction_templates=args.destruction_templates)
            if args.detector in ('yolo','hybrid-ai'):
                options.update(yolo_imgsz=args.yolo_imgsz,yolo_conf=args.yolo_conf)
            detector = build_detector(args.detector,args.model,args.device,tuple(args.ocr_roi),**options)
            resources.callback(detector.close)
            report = evaluate_video(args.video, detector, args.infer_fps)
            report.update(backend=args.detector, model=str(args.model) if args.model else None,
                          evaluation_protocol=protocol,
                          tolerance=args.tolerance, metrics=event_metrics(report['events'], truth, args.tolerance)
                          if truth is not None else None,
                          warning='Prototipo sin precisión validada. Las puntuaciones no están calibradas.')
            if args.detector in ('hybrid','yolo','hybrid-ai'):
                cases={}
                for prediction in report['predictions']:
                    for case in prediction.get('visual',{}).get('case_updates',[]):
                        cases[case['track_id']]=case
                report['hybrid_cases']=list(cases.values())
                report['indeterminate_count']=sum(c['state']=='indeterminado' for c in cases.values())
                report['destruction_status']='PENDIENTE DE VALIDACIÓN REAL; no se emiten destrucciones'
            if args.database:
                from detector import ChestEvent
                with Statistics(args.database) as stats:
                    for event in report['events']:
                        stats.record(ChestEvent(event['chest_id'], event['kind'], event['confidence'], event['evidence']))
                    for prediction in report['predictions']:
                        from visual_detector import Prediction
                        stats.record_prediction(Prediction(**prediction), args.detector)
                    report['replay_session_id'] = stats.session_id
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
            print(json.dumps({'events': report['events'], 'metrics': report['metrics'],
                              'report': str(args.output)}, indent=2, ensure_ascii=False))
        return 0
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        print(f'Error de evaluación: {exc}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())

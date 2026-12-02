"""Reproductor local para revisar, corregir etiquetas y retirar clips erróneos."""
import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import time

import cv2

from recorder import LABELS

TITLE = 'Fortnite Chest Tracker - revision'
ROOT = Path(__file__).resolve().parent


def load_example(root, metadata_path):
    root, path = Path(root).resolve(), Path(metadata_path).resolve()
    path.relative_to(root)  # Nunca operar fuera del dataset seleccionado.
    if path.parent.parent != root or path.parent.name not in LABELS:
        raise ValueError('El ejemplo no pertenece a las carpetas activas del dataset')
    if not re.fullmatch(r'[0-9a-f]{32}', path.stem) or path.suffix != '.json':
        raise ValueError('Identificador o extensión inválidos')
    metadata = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(metadata, dict):
        raise ValueError('Los metadatos deben ser un objeto JSON')
    if metadata.get('id') != path.stem or metadata.get('label') != path.parent.name:
        raise ValueError('Metadatos y ubicación no coinciden')
    for name in ('fps', 'event_offset_seconds'):
        value = metadata.get(name)
        if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError(f'Metadato inválido: {name}')
    if metadata['fps'] == 0:
        raise ValueError('FPS debe ser mayor que cero')
    video = path.with_suffix('.avi')
    video.resolve().relative_to(root)
    if not video.is_file():
        raise ValueError('Falta el vídeo del ejemplo')
    return path, video, metadata


def list_examples(root):
    examples = []
    for label in LABELS:
        for path in sorted((Path(root) / label).glob('*.json')):
            try:
                checked, _, _ = load_example(root, path)
                examples.append(checked)
            except (ValueError, OSError) as exc:
                print(f'Ejemplo omitido {path.name}: {exc}')
    return sorted(examples, key=lambda path: path.name)


def revise_example(root, metadata_path, label=None, discard=False, training_approved=None):
    """Mueve el par AVI/JSON y revierte el movimiento si ocurre un error normal.

    Descartar retira el ejemplo de las carpetas de entrenamiento sin borrarlo
    permanentemente: se puede recuperar desde _discarded.
    """
    path, video, metadata = load_example(root, metadata_path)
    if label is not None and label not in LABELS:
        raise ValueError('Etiqueta inválida')
    previous_label = metadata['label']
    label = label or previous_label
    folder = Path(root).resolve() / ('_discarded' if discard else label)
    folder.resolve().relative_to(Path(root).resolve())
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / path.name
    destination_video = folder / video.name
    if destination != path and (destination.exists() or destination_video.exists()):
        raise FileExistsError('Ya existe un ejemplo con este identificador en el destino')
    metadata.update(label=label, reviewed=True, reviewed_at=datetime.now(timezone.utc).isoformat())
    metadata.setdefault('review_history', []).append({
        'at': metadata['reviewed_at'], 'previous_label': previous_label,
        'label': label, 'action': 'discard' if discard else 'review',
    })
    metadata['discarded'] = discard
    if training_approved is not None:
        metadata['training_approved'] = bool(training_approved)
    elif discard or label != previous_label:
        metadata['training_approved'] = False
    temporary = destination.with_suffix('.review.tmp')
    moved = False
    try:
        temporary.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding='utf-8')
        if destination_video != video:
            video.replace(destination_video)
            moved = True
        temporary.replace(destination)
    except BaseException:
        if moved:
            destination_video.replace(video)
        raise
    finally:
        temporary.unlink(missing_ok=True)
    if destination != path:
        path.unlink()
    return destination


def play(root):
    examples = list_examples(root)
    if not examples:
        print('No hay clips AVI/JSON válidos para revisar.')
        return 0
    print('1/2/3=abierto/destruido/negativo | V=revisado | G=aprobar gameplay para entrenar | D,D=descartar | '
          'N/P=siguiente/anterior | Espacio=pausa | R=reinicio | Q/ESC/X=salir')
    index = 0
    cv2.namedWindow(TITLE, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(TITLE, 960, 540)
    cv2.waitKey(1)
    while examples:
        path, video, metadata = load_example(root, examples[index])
        capture = cv2.VideoCapture(str(video))
        try:
            if not capture.isOpened():
                raise OSError(f'No se pudo abrir {video}')
            fps = float(metadata['fps'])
            paused = False
            discard_confirm = False
            frame = None
            next_frame_at = time.perf_counter()
            while True:
                if cv2.getWindowProperty(TITLE, cv2.WND_PROP_VISIBLE) < 1:
                    return 0
                now = time.perf_counter()
                if (not paused and now >= next_frame_at) or frame is None:
                    ok, next_frame = capture.read()
                    if not ok:
                        capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        ok, next_frame = capture.read()
                        if not ok:
                            raise OSError(f'El clip no contiene fotogramas reproducibles: {video}')
                    frame = next_frame
                    next_frame_at = now + 1 / fps
                image = cv2.resize(frame, (960, 540))
                position = capture.get(cv2.CAP_PROP_POS_FRAMES) / fps
                info = (f'{index + 1}/{len(examples)} {metadata["label"]} | '
                        f'{position:.1f}s | evento {metadata["event_offset_seconds"]:.1f}s | '
                        f'{"COMPLETO" if metadata.get("complete") else "INCOMPLETO"}')
                cv2.putText(image, info, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, .55, (0, 255, 255), 1)
                instructions = ('D otra vez para descartar (se puede recuperar)' if discard_confirm else
                                '1/2/3 etiqueta | V validar | D descartar | N/P clips | Espacio pausa | Q salir')
                cv2.putText(image, instructions, (12, 520), cv2.FONT_HERSHEY_SIMPLEX, .5, (255, 255, 255), 1)
                cv2.imshow(TITLE, image)
                key = cv2.waitKey(10) & 0xFF
                if key in (ord('q'), ord('Q'), 27) or cv2.getWindowProperty(TITLE, cv2.WND_PROP_VISIBLE) < 1:
                    return 0
                if key == 255:
                    continue
                if key in (ord('d'), ord('D')):
                    if not discard_confirm:
                        discard_confirm = True
                        continue
                    # Windows no permite mover un AVI mientras VideoCapture lo mantiene abierto.
                    capture.release()
                    revise_example(root, path, discard=True)
                    examples.pop(index)
                    index = min(index, len(examples) - 1)
                    break
                discard_confirm = False
                if key in (ord('1'), ord('2'), ord('3'), ord('v'), ord('V'), ord('g'), ord('G')):
                    label = {ord('1'): 'abiertos', ord('2'): 'destruidos', ord('3'): 'negativos'}.get(key)
                    capture.release()
                    examples[index] = revise_example(root, path, label=label,
                        training_approved=True if key in (ord('g'), ord('G')) else None)
                    break
                if key in (ord('n'), ord('N'), ord('p'), ord('P')):
                    index = (index + (1 if key in (ord('n'), ord('N')) else -1)) % len(examples)
                    break
                if key == ord(' '):
                    paused = not paused
                if key in (ord('r'), ord('R')):
                    capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    frame = None
        finally:
            capture.release()
    return 0


def main():
    parser = argparse.ArgumentParser(description='Revisar clips manuales del dataset.')
    parser.add_argument('--dataset', type=Path, default=ROOT / 'dataset')
    args = parser.parse_args()
    try:
        return play(args.dataset)
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        print(f'Error de revisión: {exc}')
        return 1
    finally:
        cv2.destroyAllWindows()


if __name__ == '__main__':
    raise SystemExit(main())

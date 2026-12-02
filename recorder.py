"""Búfer temporal JPEG y exportación de ejemplos manuales, sin predicciones."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import time
from uuid import uuid4

import cv2
import numpy as np

LABELS = ('abiertos', 'destruidos', 'negativos')


@dataclass(frozen=True)
class Sample:
    timestamp: float
    jpeg: bytes


class FrameBuffer:
    """Retiene cinco segundos y una muestra de frontera; limita bytes también."""
    def __init__(self, seconds=5.0, max_bytes=64 * 1024 * 1024):
        if seconds <= 0 or max_bytes <= 0:
            raise ValueError('El tiempo y la memoria del búfer deben ser positivos')
        self.seconds, self.max_bytes = seconds, max_bytes
        self.samples = deque()
        self.byte_count = 0

    def append(self, sample):
        if self.samples and sample.timestamp <= self.samples[-1].timestamp:
            raise ValueError('Las marcas de tiempo deben ser crecientes')
        self.samples.append(sample)
        self.byte_count += len(sample.jpeg)
        cutoff = sample.timestamp - self.seconds
        while (len(self.samples) > 1 and self.samples[1].timestamp <= cutoff
               or self.byte_count > self.max_bytes):
            self.byte_count -= len(self.samples.popleft().jpeg)

    def snapshot(self, timestamp):
        # Conserva la muestra inmediatamente anterior al inicio solicitado.
        samples = list(self.samples)
        while len(samples) > 1 and samples[1].timestamp <= timestamp - self.seconds:
            samples.pop(0)
        return samples


@dataclass
class Recording:
    id: str
    label: str
    trigger: float
    marked_at: str
    samples: list[Sample]
    metadata: dict
    byte_count: int = 0


def write_clip(root, recording, fps, post_seconds, interrupted=False):
    """Publica JSON al final: un AVI sin JSON no es un ejemplo listo para revisar."""
    samples = recording.samples
    if not samples:
        raise ValueError('No hay fotogramas para guardar')
    folder = Path(root) / recording.label
    folder.mkdir(parents=True, exist_ok=True)
    video = folder / f'{recording.id}.avi'
    metadata_path = video.with_suffix('.json')
    temporary = folder / f'{recording.id}.partial.avi'
    json_temp = folder / f'{recording.id}.partial.json'
    first = cv2.imdecode(np.frombuffer(samples[0].jpeg, np.uint8), cv2.IMREAD_COLOR)
    if first is None:
        raise OSError('No se pudo decodificar el fotograma')
    height, width = first.shape[:2]
    writer = None
    try:
        writer = cv2.VideoWriter(str(temporary), cv2.VideoWriter_fourcc(*'MJPG'), fps, (width, height))
        if not writer.isOpened():
            raise OSError('No se pudo abrir el codificador MJPG/AVI')
        # Remuestreo por tiempo: las caídas de FPS no aceleran la reproducción.
        start, end = samples[0].timestamp, samples[-1].timestamp
        output_count = max(1, math.floor((end - start) * fps + 1e-6) + 1)
        index = 0
        decoded_index = -1
        decoded = first
        for number in range(output_count):
            target = start + number / fps
            while index + 1 < len(samples) and samples[index + 1].timestamp <= target:
                index += 1
            if index != decoded_index:
                decoded = cv2.imdecode(np.frombuffer(samples[index].jpeg, np.uint8), cv2.IMREAD_COLOR)
                decoded_index = index
            if decoded is None or decoded.shape[:2] != (height, width):
                raise OSError('Fotograma inválido o resolución variable')
            writer.write(decoded)
        writer.release()
        writer = None
        # Verificar que el archivo generado puede abrirse antes de publicarlo.
        check = cv2.VideoCapture(str(temporary))
        try:
            valid, _ = check.read()
            if not valid:
                raise OSError('El vídeo generado no se puede reproducir')
        finally:
            check.release()
        offsets = [sample.timestamp - recording.trigger for sample in samples]
        pre = max(0.0, -offsets[0])
        post = max(0.0, offsets[-1])
        metadata = {
            **recording.metadata,
            'schema_version': 1, 'id': recording.id, 'label': recording.label,
            'marked_at': recording.marked_at, 'saved_at': datetime.now(timezone.utc).isoformat(),
            'manual_label': True, 'video_file': video.name, 'codec': 'MJPG',
            'fps': fps, 'resolution': {'width': width, 'height': height},
            'source_frame_count': len(samples), 'video_frame_count': output_count,
            'observed_fps': (len(samples) - 1) / (end - start) if end > start else 0,
            'duration_seconds': output_count / fps,
            'requested_pre_seconds': 5.0, 'requested_post_seconds': post_seconds,
            'actual_pre_seconds': pre, 'actual_post_seconds': post,
            'event_offset_seconds': recording.trigger - start,
            'source_frame_offsets_seconds': offsets,
            'max_source_gap_seconds': max((b.timestamp - a.timestamp
                                           for a, b in zip(samples, samples[1:])), default=0),
            'complete': pre >= 5.0 - 1e-6 and post >= post_seconds - 1e-6,
            'interrupted': interrupted, 'reviewed': False,
        }
        json_temp.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding='utf-8')
        temporary.replace(video)
        json_temp.replace(metadata_path)
        return metadata_path
    except BaseException:
        # No dejar pares aparentemente válidos si falla el guardado.
        if writer is not None:
            writer.release()
        for path in (temporary, json_temp, video):
            path.unlink(missing_ok=True)
        raise


class EventRecorder:
    def __init__(self, root, session_id, fps=15, width=1280, buffer_mb=64,
                 source_fps_limit=30, monitor=1):
        if not math.isfinite(fps) or fps <= 0 or width < 2 or buffer_mb <= 0:
            raise ValueError('Configuración de grabación inválida')
        self.root = Path(root)
        self.session_id, self.fps, self.width = session_id, fps, width
        self.source_fps_limit, self.monitor = source_fps_limit, monitor
        self.buffer = FrameBuffer(max_bytes=int(buffer_mb * 1024 * 1024))
        self.post_seconds = 3.0
        self.pending = []
        self.futures = []
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='guardar-clips')
        self.last_sample = None
        self.source_resolution = None
        self.last_mark = {}
        self.closed = False
        for label in LABELS:
            (self.root / label).mkdir(parents=True, exist_ok=True)

    def check_finished(self):
        for future in list(self.futures):
            if future.done():
                self.futures.remove(future)
                print(f'Clip guardado: {future.result()}', flush=True)

    def add_frame(self, frame, timestamp):
        self.check_finished()
        if self.last_sample is not None and timestamp - self.last_sample < 1 / self.fps - 1e-6:
            return
        height, width = frame.shape[:2]
        self.source_resolution = {'width': width, 'height': height}
        scale = min(1, self.width / width)
        # Dimensiones pares para el codificador; el original A/D/N no se modifica.
        size = (max(2, int(width * scale) // 2 * 2), max(2, int(height * scale) // 2 * 2))
        image = cv2.resize(frame, size)
        ok, encoded = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, 80])
        if not ok:
            raise OSError('No se pudo comprimir el fotograma del búfer')
        sample = Sample(timestamp, encoded.tobytes())
        self.buffer.append(sample)
        self.last_sample = timestamp
        for recording in list(self.pending):
            recording.samples.append(sample)
            recording.byte_count += len(sample.jpeg)
            if recording.byte_count > 2 * self.buffer.max_bytes:
                raise MemoryError('Clip demasiado grande: reduce --clip-width o --clip-fps')
            if timestamp >= recording.trigger + self.post_seconds:
                self._submit(recording)

    def mark(self, label, timestamp=None):
        if label not in LABELS:
            raise ValueError('Etiqueta de evento inválida')
        timestamp = time.perf_counter() if timestamp is None else timestamp
        self.check_finished()
        if timestamp - self.last_mark.get(label, -math.inf) < 0.5:
            return None  # Evita repeticiones de teclado de una misma pulsación.
        samples = self.buffer.snapshot(timestamp)
        if not samples or timestamp - samples[0].timestamp < 5 - 1e-6:
            print('Búfer aún sin 5 segundos completos; espera o reduce resolución/FPS del clip.')
            return None
        if timestamp - samples[-1].timestamp > max(0.5, 2 / self.fps):
            print('Sin captura reciente; evento rechazado.')
            return None
        if len(self.pending) + len(self.futures) >= 2:
            print('Hay dos clips en curso; espera a que se guarden antes de marcar otro.')
            return None
        recording = Recording(uuid4().hex, label, timestamp,
                              datetime.now(timezone.utc).isoformat(), samples,
                              {'session_id': self.session_id, 'monitor': self.monitor,
                               'source_resolution': self.source_resolution,
                               'source_fps_limit': self.source_fps_limit},
                              sum(len(sample.jpeg) for sample in samples))
        self.pending.append(recording)
        self.last_mark[label] = timestamp
        print(f'Evento manual {label}: {recording.id}; recopilando 3 segundos posteriores.', flush=True)
        return recording.id

    def _submit(self, recording, interrupted=False):
        future = self.pool.submit(write_clip, self.root, recording, self.fps, self.post_seconds, interrupted)
        self.futures.append(future)
        self.pending.remove(recording)

    @property
    def status(self):
        samples = self.buffer.samples
        seconds = min(5, samples[-1].timestamp - samples[0].timestamp) if samples else 0
        return f'Buffer {seconds:.1f}/5s | clips {len(self.pending) + len(self.futures)}/2'

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            for recording in list(self.pending):
                # Al salir no inventar los segundos que aún no se capturaron.
                self._submit(recording, interrupted=True)
        finally:
            self.pool.shutdown(wait=True)
            self.buffer.samples.clear()
            self.buffer.byte_count = 0
        self.check_finished()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

"""Inferencia OCR real y reglas temporales conservadoras sobre el HUD.

La puntuación mide reglas satisfechas, NO probabilidad ni precisión validada.
No existe una regla de destrucción por desaparición del objeto.
"""
from concurrent.futures import ThreadPoolExecutor
import base64
from dataclasses import asdict, replace
import json
from pathlib import Path
from queue import Queue, Empty
import subprocess
import sys
from threading import Thread

import cv2

from collections import deque
import time
from hud_rules import HUDRules, Prediction, normalize, REWARD_ROI, PROMPT_ROI


class WindowsOCR:
    """Un proceso OCR local persistente con límites de espera y cierre explícito."""
    def __init__(self):
        if sys.platform != 'win32':
            raise RuntimeError('El prototipo OCR usa Windows. En otros sistemas usa --detector off o un modelo entrenado.')
        self.responses = Queue()
        self.process = None
        self.reader = None
        try:
            script = Path(__file__).with_name('windows_ocr.ps1').read_text(encoding='utf-8')
            # Código local fijo, sin shell ni interpolación de datos recibidos.
            self.process = subprocess.Popen(
                ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding='utf-8', creationflags=subprocess.CREATE_NO_WINDOW)
            self.reader = Thread(target=self._read, name='ocr-respuestas')
            self.reader.start()
            ready = self._response(20)
            if not ready.get('ready'):
                raise RuntimeError(f'No se inició OCR: {ready}')
            self.language = ready['language']
        except BaseException:
            self.close()
            raise

    def _read(self):
        try:
            for line in self.process.stdout:
                self.responses.put(line)
        finally:
            self.responses.put(None)

    def _response(self, timeout=5):
        try:
            line = self.responses.get(timeout=timeout)
        except Empty:
            raise RuntimeError('Tiempo de espera OCR agotado') from None
        if line is None:
            raise RuntimeError('El proceso OCR terminó inesperadamente')
        response = json.loads(line)
        if 'error' in response:
            raise RuntimeError(f'OCR: {response["error"]}')
        return response

    def recognize(self, frame):
        return [line['text'] for line in self.recognize_regions({'reward': frame})['reward']]

    def recognize_regions(self, images):
        encoded_images = {}
        for name, frame in images.items():
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
            ok, encoded = cv2.imencode('.png', gray, [cv2.IMWRITE_PNG_COMPRESSION, 1])
            if not ok:
                raise OSError('No se pudo preparar la región para OCR')
            encoded_images[name] = base64.b64encode(encoded).decode('ascii')
        self.process.stdin.write(json.dumps({'images': encoded_images}) + '\n')
        self.process.stdin.flush()
        return self._response().get('regions', {})

    def close(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=3)
            if self.reader:
                self.reader.join(timeout=3)
            for stream in (self.process.stdin, self.process.stdout):
                if stream:
                    stream.close()
            self.process = None


class VisualDetector:
    def __init__(self, roi=REWARD_ROI, ocr=None, prompt_roi=PROMPT_ROI,
                 confirm_window=3.0, confirmations=2, prompt_seconds=5.0, reset_seconds=1.0):
        self.roi, self.prompt_roi = tuple(roi), tuple(prompt_roi)
        self.ocr = ocr if ocr is not None else WindowsOCR()
        self.rules = HUDRules(confirmations, prompt_seconds, reset_seconds, confirm_window)
        self.last_prediction = Prediction(0, reason='Esperando observaciones OCR del HUD')

    def update(self, frame, timestamp, corroboration=None):
        height, width = frame.shape[:2]
        images = {}
        for name, roi in (('reward', self.roi), ('interaction', self.prompt_roi)):
            left, top, right, bottom = roi
            image = frame[int(top * height):int(bottom * height), int(left * width):int(right * width)]
            if image.size == 0:
                raise ValueError('ROI OCR vacía')
            if image.shape[1] > 960:
                image = cv2.resize(image, (960, round(image.shape[0] * 960 / image.shape[1])))
            images[name] = image
        if hasattr(self.ocr, 'recognize_regions'):
            readings = self.ocr.recognize_regions(images)
        else:
            readings = {name: self.ocr.recognize(image) for name, image in images.items()}
        events = self.rules.update_text(readings.get('reward', []), timestamp, readings.get('interaction', []),corroboration)
        self.last_prediction = self.rules.last_prediction
        self.last_prediction.regions = {
            name: {'roi': list(roi), 'lines': readings.get(name, [])}
            for name, roi in (('reward', self.roi), ('interaction', self.prompt_roi))}
        return [replace(event, evidence=json.dumps(asdict(self.last_prediction), ensure_ascii=False)) for event in events]

    def close(self):
        self.finish()
        self.ocr.close()

    def finish(self):
        self.rules.finish()
        self.last_prediction = self.rules.last_prediction


class AsyncInference:
    """Solo un trabajo en curso: descarta frames ocupados, nunca acumula retraso."""
    def __init__(self, detector, fps=3):
        self.detector, self.fps = detector, fps
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='inferencia')
        self.future = None
        self.next_time = 0
        self.last_prediction = Prediction(0, reason='Inicializando inferencia')
        self.completed = deque(maxlen=120)
        self.last_duration_ms = 0

    def _run(self, frame, timestamp, context=None):
        started = time.perf_counter()
        set_context=getattr(self.detector,'set_context',None)
        if set_context:
            set_context(context)
        events = self.detector.update(frame, timestamp)
        return events, self.detector.last_prediction, (time.perf_counter() - started) * 1000

    def update(self, frame, timestamp, context=None):
        events = self.poll()
        if self.future is None and timestamp >= self.next_time:
            self.future = self.pool.submit(self._run, frame.copy(), timestamp, context)
            self.next_time = timestamp + 1 / self.fps
        return events

    def poll(self):
        if self.future is None or not self.future.done():
            return []
        future, self.future = self.future, None
        events, self.last_prediction, self.last_duration_ms = future.result()
        self.completed.append(time.perf_counter())
        return events

    @property
    def inference_fps(self):
        now = time.perf_counter()
        recent = [t for t in self.completed if now - t <= 2]
        return (len(recent) - 1) / (recent[-1] - recent[0]) if len(recent) >= 2 else 0.0

    def close(self):
        self.pool.shutdown(wait=True)
        try:
            return self.poll()
        finally:
            self.detector.close()
            self.last_prediction = self.detector.last_prediction


def build_detector(mode='hud', model=None, device='auto', roi=REWARD_ROI, **options):
    if mode in ('yolo','hybrid-ai'):
        from yolo_detector import YoloHybridDetector
        from model_registry import resolve_model
        model=resolve_model(model)
        return YoloHybridDetector(model,device,with_ocr=mode=='hybrid-ai',roi=roi,
            imgsz=options.pop('yolo_imgsz',640),confidence=options.pop('yolo_conf',.5),**options)
    if mode=='hybrid':
        from hybrid_detector import HybridDetector
        return HybridDetector(roi=roi,**options)
    if mode == 'hud':
        return VisualDetector(roi, **options)
    if mode == 'torch':
        from temporal_model import TrainedDetector
        return TrainedDetector(model, device)
    raise ValueError('Backend de inferencia inválido')

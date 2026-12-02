"""CNN+GRU supervisada opcional. Nunca se usa una red con pesos aleatorios."""
from collections import deque
import json
from pathlib import Path

import cv2
import numpy as np

from detector import ChestEvent
from visual_detector import Prediction

CLASSES = ('negativo', 'abierto', 'destruido')
CONFIG = {'frames': 12, 'seconds': 3.0, 'width': 96, 'height': 64}


def torch_runtime(device='auto'):
    try:
        import torch
    except ImportError as exc:
        raise RuntimeError('PyTorch no está instalado. Consulta requirements-ml.txt y README; '
                           'el OCR no necesita PyTorch.') from exc
    if device == 'cuda' and not torch.cuda.is_available():
        raise RuntimeError('CUDA solicitada pero no disponible para PyTorch')
    selected = 'cuda' if device == 'cuda' or device == 'auto' and torch.cuda.is_available() else 'cpu'
    torch.set_num_threads(2)
    return torch, selected


def make_network(torch):
    class TemporalCNN(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.encoder = torch.nn.Sequential(
                torch.nn.Conv2d(3, 16, 5, stride=2, padding=2), torch.nn.ReLU(),
                torch.nn.Conv2d(16, 32, 3, stride=2, padding=1), torch.nn.ReLU(),
                torch.nn.AdaptiveAvgPool2d((2, 3)), torch.nn.Flatten())
            self.temporal = torch.nn.GRU(192, 64, batch_first=True)
            self.head = torch.nn.Linear(64, len(CLASSES))

        def forward(self, inputs):
            batch, frames, channels, height, width = inputs.shape
            encoded = self.encoder(inputs.reshape(batch * frames, channels, height, width))
            output, _ = self.temporal(encoded.reshape(batch, frames, -1))
            return self.head(output[:, -1])
    return TemporalCNN()


def prepare_frame(frame):
    image = cv2.resize(frame, (CONFIG['width'], CONFIG['height']))
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB).transpose(2, 0, 1).astype(np.float32) / 255


def load_window(video, end):
    capture = cv2.VideoCapture(str(video))
    try:
        if not capture.isOpened():
            raise OSError(f'No se pudo abrir {video}')
        frames = []
        for timestamp in np.linspace(end - CONFIG['seconds'], end, CONFIG['frames']):
            capture.set(cv2.CAP_PROP_POS_MSEC, max(0, timestamp) * 1000)
            ok, frame = capture.read()
            if not ok:
                raise OSError(f'No se puede leer la ventana temporal de {video}')
            frames.append(prepare_frame(frame))
        return np.stack(frames)
    finally:
        capture.release()


class TrainedDetector:
    def __init__(self, path, device='auto'):
        if path is None or not Path(path).is_file():
            raise ValueError('Falta un checkpoint entrenado: --model archivo.pt')
        self.torch, self.device = torch_runtime(device)
        checkpoint = self.torch.load(path, map_location=self.device, weights_only=True)
        if (checkpoint.get('architecture') != 'chest-cnn-gru-v1'
                or checkpoint.get('classes') != list(CLASSES)
                or checkpoint.get('config') != CONFIG or checkpoint.get('trained_samples', 0) < 1):
            raise ValueError('Checkpoint incompatible o sin entrenamiento registrado')
        self.model = make_network(self.torch).to(self.device)
        self.model.load_state_dict(checkpoint['state_dict'], strict=True)
        self.model.eval()
        self.frames = deque(maxlen=120)
        self.last_prediction = Prediction(0, reason=f'Calentando CNN+GRU en {self.device}')
        self.pending_label = None
        self.hits = 0
        self.latched = False
        self.negative_hits = 0
        self.last_event = -1000
        self.last_time = None

    def update(self, frame, timestamp):
        if self.last_time is not None and timestamp <= self.last_time:
            raise ValueError('Los tiempos del modelo deben ser crecientes')
        if self.last_time is not None and timestamp - self.last_time > 1.5:
            self.frames.clear()
            self.hits = 0
        self.last_time = timestamp
        self.frames.append((timestamp, prepare_frame(frame)))
        if timestamp - self.frames[0][0] < CONFIG['seconds']:
            self.last_prediction = Prediction(timestamp, reason='Faltan 3 segundos de contexto CNN+GRU')
            return []
        history = list(self.frames)
        indices = [min(range(len(history)), key=lambda i: abs(history[i][0] - t))
                   for t in np.linspace(timestamp - CONFIG['seconds'], timestamp, CONFIG['frames'])]
        inputs = self.torch.from_numpy(np.stack([history[i][1] for i in indices])).unsqueeze(0).to(self.device)
        with self.torch.inference_mode():
            probabilities = self.model(inputs).softmax(-1)[0].cpu().numpy()
        index = int(probabilities.argmax())
        label, confidence = CLASSES[index], float(probabilities[index])
        self.negative_hits = self.negative_hits + 1 if label == 'negativo' and confidence >= .8 else 0
        if self.negative_hits >= 2 and timestamp - self.last_event >= 4:
            self.latched = False
        self.hits = (self.hits + 1 if label == self.pending_label else 1) if confidence >= .9 and label != 'negativo' else 0
        self.pending_label = label
        accepted = label != 'negativo' and confidence >= .9 and self.hits >= 2 and not self.latched
        reason = ('Clasificación negativa' if label == 'negativo' else
                  'Confianza inferior a 0.90' if confidence < .9 else
                  'Evento ya contado; esperando fondo negativo' if self.latched else
                  'Esperando segunda confirmación temporal' if self.hits < 2 else
                  'CNN+GRU: dos ventanas positivas; confianza softmax sin calibrar')
        if label == 'destruido':
            accepted = False
            reason = 'Destrucción NO IMPLEMENTADA: falta validar evidencia visual; no se suma'
        self.last_prediction = Prediction(timestamp, label, confidence, reason, accepted=accepted,
                                          confidence_type='softmax_sin_calibrar')
        if not accepted:
            return []
        self.latched, self.last_event = True, timestamp
        return [ChestEvent('ml-' + __import__('uuid').uuid4().hex, label, confidence,
                           json.dumps({'backend': 'cnn-gru', 'reason': reason, 'frame_time': timestamp}))]

    def close(self):
        self.frames.clear()

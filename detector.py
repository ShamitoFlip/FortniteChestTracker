"""Contrato para un futuro modelo temporal; no se inventan predicciones."""
from collections import deque
from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class ChestEvent:
    # El mismo cofre debe conservar su ID durante toda la sesión.
    chest_id: str
    kind: Literal['abierto', 'destruido']
    confidence: float
    evidence: str  # Evidencia positiva de apertura/rotura; nunca desaparición.


class Detector(Protocol):
    def detect(self, frames: tuple, timestamps: tuple[float, ...]) -> list[ChestEvent]: ...


class NoDetector:
    def detect(self, frames, timestamps):
        return []


class TemporalDetector:
    """Exige evidencia repetida y deduplica por cofre durante toda la sesión.

    El futuro adaptador debe asignar IDs estables y clasificar apertura/rotura
    con evidencia positiva. Una caja YOLO o su desaparición no bastan.
    """
    def __init__(self, model=None, window=12, confirmations=3, threshold=0.8):
        if window < 2 or not 2 <= confirmations <= window or not 0 <= threshold <= 1:
            raise ValueError('Configuración temporal inválida')
        self.model = model if model is not None else NoDetector()
        self.frames = deque(maxlen=window)
        self.timestamps = deque(maxlen=window)
        self.votes = deque(maxlen=window)
        self.seen = set()
        self.confirmations = confirmations
        self.threshold = threshold

    def update(self, frame, timestamp):
        self.frames.append(frame)
        self.timestamps.append(timestamp)
        predictions = self.model.detect(tuple(self.frames), tuple(self.timestamps))
        valid = {(e.chest_id, e.kind): e for e in predictions
                 if e.chest_id and e.kind in ('abierto', 'destruido')
                 and e.evidence.strip() and self.threshold <= e.confidence <= 1}
        self.votes.append(valid)
        result = []
        for key, event in valid.items():
            if event.chest_id in self.seen:
                continue
            if sum(key in votes for votes in self.votes) >= self.confirmations:
                self.seen.add(event.chest_id)
                result.append(event)
        return result

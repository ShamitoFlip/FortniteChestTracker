"""Candidatos de apertura con evidencia persistente y asociación espacial del HUD."""
from collections import deque
from dataclasses import asdict, dataclass, field
import json
import math
import re
import unicodedata
from uuid import uuid4

from detector import ChestEvent

REWARD_ROI = (.30, .25, .82, .65)
PROMPT_ROI = (.25, .35, .80, .80)


def normalize(text):
    text = ''.join(c for c in unicodedata.normalize('NFKD', text.upper()) if not unicodedata.combining(c))
    return re.sub(r'[^A-Z0-9+ ]', ' ', text)


@dataclass
class Prediction:
    timestamp: float
    label: str = 'negativo'
    confidence: float = 0.0
    reason: str = 'Sin evidencia positiva'
    text: str = ''
    accepted: bool = False
    confidence_type: str = 'fraccion_de_reglas_no_probabilidad'
    state: str = 'sin_candidato'
    candidate_id: str = ''
    transitions: list = field(default_factory=list)
    regions: dict = field(default_factory=dict)
    visual: dict = field(default_factory=dict)
    corroboration: dict = field(default_factory=dict)


def text_of(line):
    return line['text'] if isinstance(line, dict) else str(line)


def canonical_label(text):
    # Lista corta de confusiones de glifos: no convertir COBRE en COFRE.
    tokens = normalize(text).split()
    tokens = [{'C0FRE': 'COFRE', 'COFR3': 'COFRE', 'CHE5T': 'CHEST'}.get(t, t) for t in tokens]
    label = ' '.join(tokens)
    allowed = {'COFRE', 'COFRE RARO', 'COFRE EPICO', 'COFRE LEGENDARIO',
               'COFRE REGISTRADO', 'COFRE ABIERTO', 'CHEST', 'RARE CHEST',
               'EPIC CHEST', 'CHEST SEARCHED', 'SEARCHED CHEST'}
    return label if label in allowed else None


XP = re.compile(r'(?:\+?\s*(\d{1,7})\s*(?:XP|PE|EXP)\b|\b(?:XP|PE|EXP)\s*\+?\s*(\d{1,7}))')


def nearby(a, b):
    if not isinstance(a, dict) or not isinstance(b, dict) or 'box' not in a or 'box' not in b:
        return True  # Compatibilidad con adaptadores de prueba sin coordenadas.
    ax, ay, aw, ah = a['box']
    bx, by, bw, bh = b['box']
    return (abs((ax + aw / 2) - (bx + bw / 2)) <= .23
            and abs((ay + ah / 2) - (by + bh / 2)) <= max(.12, 2.5 * max(ah, bh)))


def reward_signal(lines):
    """Exige etiqueta exacta y XP en la misma línea o líneas vecinas alineadas."""
    texts = [' '.join(normalize(text_of(line)).split()) for line in lines]
    ambiguous = re.compile(r'\b(QUEST|CHALLENGE|MISION|DESAFIO|ESCUDO|SHIELD|ELIMINACION|ELIMINATION)\b')
    for i, text in enumerate(texts):
        match = XP.search(text)
        if not match:
            continue
        remaining = (text[:match.start()] + ' ' + text[match.end():]).strip()
        amount = int(match.group(1) or match.group(2))
        if amount <= 0 or ambiguous.search(text):
            continue
        if canonical_label(remaining):
            return amount, 'Etiqueta y XP en una línea'
        if remaining:
            continue  # Texto de objeto/misión mezclado con XP: no emparejarlo.
        for j in (i - 1, i + 1):
            if not 0 <= j < len(lines) or not canonical_label(texts[j]) or not nearby(lines[i], lines[j]):
                continue
            # El XP de escudo/eliminación no pertenece al COFRE aunque esté cerca.
            neighbors = texts[max(0, min(i, j) - 1):min(len(texts), max(i, j) + 2)]
            if any(ambiguous.search(value) for value in neighbors):
                continue
            return amount, 'Etiqueta y XP adyacentes y alineados'
    return None, 'Sin pareja local de COFRE + XP; objetos y XP ajenos no se combinan'


def interaction_signal(lines):
    for line in lines:
        text = ' '.join(normalize(text_of(line)).split())
        # No tomar "SEARCH CHESTS" o instrucciones de misión como interacción.
        if re.fullmatch(r'(?:(?:[A-Z0-9]|HOLD|MANTENER|PULSAR)\s+){0,3}(SEARCH|BUSCAR|REGISTRAR)', text):
            return True
    return False


@dataclass
class Candidate:
    id: str
    created: float
    amount: int
    prompt_epoch: int
    hits: list
    association: str


class HUDRules:
    def __init__(self, confirmations=2, prompt_seconds=5.0, reset_seconds=1.0,
                 confirm_window=3.0, min_separation=.2):
        if (confirmations < 2 or any(not math.isfinite(x) or x <= 0
                for x in (prompt_seconds, reset_seconds, confirm_window, min_separation))
                or confirm_window < min_separation):
            raise ValueError('Configuración temporal inválida: se requieren al menos dos observaciones')
        self.confirmations, self.prompt_seconds = confirmations, prompt_seconds
        self.reset_seconds, self.confirm_window = reset_seconds, confirm_window
        self.min_separation = min_separation
        self.prompt_times = deque()
        self.prompt_epoch = 0
        self.prompt_confirmed_at = None
        self.consumed_epoch = -1
        self.prompt_absent = False
        self.last_reward = None
        self.reward_absent = False
        self.last_confirmed = None
        self.candidate = None
        self.last_time = None
        self.last_prediction = Prediction(0)

    def update_text(self, lines, timestamp, prompt_lines=None, corroboration=None):
        if not math.isfinite(timestamp) or self.last_time is not None and timestamp <= self.last_time:
            raise ValueError('OCR debe procesar fotogramas con tiempos crecientes')
        self.last_time = timestamp
        transitions = []
        state, identifier = 'sin_candidato', ''

        def log(status, candidate, reason):
            transitions.append({'candidate_id': candidate.id, 'state': status,
                                'reason': reason, 'amount': candidate.amount, 'hits': len(candidate.hits)})

        if self.candidate and timestamp - self.candidate.created > self.confirm_window+1e-6:
            log('expirado', self.candidate,
                f'Expiró ventana de {self.confirm_window:g}s con {len(self.candidate.hits)}/{self.confirmations} observaciones')
            state, identifier = 'expirado', self.candidate.id
            self.candidate = None

        amount, association = reward_signal(lines)
        prompt = interaction_signal(lines if prompt_lines is None else prompt_lines)
        if not prompt:
            self.prompt_absent = True
        else:
            if not self.prompt_times or (self.prompt_epoch == self.consumed_epoch and self.prompt_absent):
                self.prompt_epoch += 1
                self.prompt_times.clear()
                self.prompt_confirmed_at = None
                self.prompt_absent = False
            self.prompt_times.append(timestamp)
        while self.prompt_times and timestamp - self.prompt_times[0] > self.prompt_seconds:
            self.prompt_times.popleft()
        if (prompt and len(self.prompt_times) >= 2
                and self.prompt_times[-1] - self.prompt_times[0] >= self.min_separation-1e-6):
            self.prompt_confirmed_at = timestamp
        recent_prompt = (self.prompt_confirmed_at is not None
                         and timestamp - self.prompt_confirmed_at <= self.prompt_seconds
                         and self.prompt_epoch != self.consumed_epoch)
        clear = (self.reward_absent and self.last_reward is not None
                 and timestamp - self.last_reward >= self.reset_seconds)
        if amount is None:
            self.reward_absent = True
        accepted = False
        used_proof = {}
        events = []
        if amount is not None:
            if self.last_confirmed and not self.candidate:
                fresh_prompt = recent_prompt and self.prompt_epoch != self.last_confirmed.prompt_epoch
                refreshed_reward = clear or amount != self.last_confirmed.amount
                if not fresh_prompt or not refreshed_reward:
                    state, identifier = 'duplicado', self.last_confirmed.id
                    association = 'Aviso ya contado; falta nueva interacción y un aviso renovado'
                else:
                    self.last_confirmed = None
            if state != 'duplicado':
                if self.candidate and self.candidate.amount != amount:
                    log('descartado', self.candidate, 'Cambió el valor XP antes de confirmar; no mezclar recompensas')
                    self.candidate = None
                if self.candidate is None:
                    identifier = 'hud-' + uuid4().hex
                    proposed = Candidate(identifier, timestamp, amount, self.prompt_epoch, [timestamp], association)
                    if recent_prompt:
                        self.candidate = proposed
                        log('creado', proposed, 'Interacción temporal válida y pareja espacial COFRE + XP')
                    else:
                        state = 'descartado'
                        log(state, proposed, 'Sin interacción previa confirmada; no se acepta solo COFRE + XP')
                elif timestamp - self.candidate.hits[-1] >= self.min_separation-1e-6:
                    self.candidate.hits.append(timestamp)
            self.last_reward, self.reward_absent = timestamp, False
        if self.candidate:
            current = self.candidate
            state, identifier = 'pendiente', current.id
            association = (f'Evidencia retenida {timestamp - current.created:.1f}/{self.confirm_window:g}s; '
                           f'{len(current.hits)}/{self.confirmations} observaciones')
            physical_proof=(isinstance(corroboration,dict) and corroboration.get('kind')=='physical_open_transition'
                and all(isinstance(corroboration.get(k),(int,float)) and math.isfinite(corroboration[k])
                        for k in ('closed_at','open_at','observed_at','first_seen'))
                and corroboration.get('candidate_id')==current.id and corroboration.get('track_id')
                and corroboration.get('stable') is True and corroboration.get('ambiguous') is False
                and corroboration.get('camera_motion') is False and corroboration['observed_at']==timestamp
                and corroboration['closed_at']<=current.created and corroboration['closed_at']<corroboration['open_at']
                and current.created-1<=corroboration['open_at']<=timestamp
                and timestamp-current.created<=self.confirm_window+1e-6)
            independent = physical_proof or (isinstance(corroboration,dict) and corroboration.get('kind')=='indicator_loss'
                and all(isinstance(corroboration.get(key),(int,float)) and math.isfinite(corroboration[key])
                        for key in ('observed_at','first_seen','missing_since'))
                and corroboration.get('candidate_id')==current.id and corroboration.get('track_id')
                and corroboration.get('stable') is True and corroboration.get('ambiguous') is False
                and corroboration.get('camera_motion') is False
                and timestamp-current.created<=self.confirm_window+1e-6
                and corroboration.get('observed_at')==timestamp
                and corroboration.get('first_seen',timestamp)<=current.created-.3
                and current.created-.5<=corroboration.get('missing_since',-1000)<=timestamp-.6+1e-6)
            if len(current.hits) >= self.confirmations or independent:
                accepted = True
                state = 'confirmado'
                association = f'Confirmado: interacción previa y {self.confirmations} parejas COFRE + XP asociadas temporalmente'
                if independent and len(current.hits)<self.confirmations:
                    association=('Confirmado HÍBRIDO: interacción + OCR único + cambio físico cerrado→abierto'
                                 if physical_proof else 'Confirmado HÍBRIDO: interacción + OCR fuerte único + pérdida de indicador calibrado')
                    used_proof=dict(corroboration)
                log(state, current, association)
                self.consumed_epoch = current.prompt_epoch
                self.last_confirmed = current
                self.candidate = None
        # El contexto se conserva en el candidato aunque el prompt ya haya caducado.
        context = self.candidate is not None or accepted or recent_prompt
        repeated = accepted or self.candidate is not None and len(self.candidate.hits) >= self.confirmations
        paired_evidence = amount is not None or self.candidate is not None or accepted
        score = sum((paired_evidence, paired_evidence, context, bool(repeated))) / 4
        reason = '; '.join(t['reason'] for t in transitions) if transitions else association
        label = 'abierto' if amount is not None or self.candidate else 'negativo'
        self.last_prediction = Prediction(timestamp, label, score, reason,
            ' | '.join(text_of(line) for line in lines), accepted, state=state,
            candidate_id=identifier, transitions=transitions, corroboration=used_proof)
        if accepted:
            events.append(ChestEvent(identifier, 'abierto', score,
                                    json.dumps(asdict(self.last_prediction), ensure_ascii=False)))
        return events

    def finish(self):
        """Auditar candidatos sin confirmar cuando termina un vídeo o la aplicación."""
        if self.candidate is not None:
            candidate, self.candidate = self.candidate, None
            self.last_prediction.accepted = False
            self.last_prediction.state = 'descartado'
            self.last_prediction.reason = 'Captura finalizada antes de confirmar el candidato'
            self.last_prediction.transitions = [{'candidate_id': candidate.id, 'state': 'descartado',
                'reason': self.last_prediction.reason, 'amount': candidate.amount, 'hits': len(candidate.hits)}]

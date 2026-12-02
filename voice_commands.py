"""Comandos de voz voluntarios: contador de sesión, sin audio ni persistencia."""
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
import re
import math
from threading import RLock
import unicodedata

MAX_BATCH_SIZE = 10


@dataclass(frozen=True)
class VoiceCommandResult:
    accepted: bool
    action: str
    count: int
    reason: str


def normalize_command(text):
    """Normalizar acentos y puntuación sin buscar palabras dentro de una conversación."""
    decomposed = unicodedata.normalize('NFKD', text.casefold())
    letters = ''.join(character for character in decomposed
                      if not unicodedata.combining(character))
    words = ''.join(' ' if unicodedata.category(character).startswith('P') else character
                    for character in letters)
    return ' '.join(words.split())



# Formas canónicas: el parser no busca números dentro de conversación libre.
_SMALL = (
    'cero', 'uno', 'dos', 'tres', 'cuatro', 'cinco', 'seis', 'siete', 'ocho', 'nueve',
    'diez', 'once', 'doce', 'trece', 'catorce', 'quince', 'dieciséis', 'diecisiete',
    'dieciocho', 'diecinueve', 'veinte', 'veintiuno', 'veintidós', 'veintitrés',
    'veinticuatro', 'veinticinco', 'veintiséis', 'veintisiete', 'veintiocho', 'veintinueve',
)
_TENS = {30: 'treinta', 40: 'cuarenta', 50: 'cincuenta', 60: 'sesenta',
         70: 'setenta', 80: 'ochenta', 90: 'noventa'}
_HUNDREDS = {100: 'ciento', 200: 'doscientos', 300: 'trescientos', 400: 'cuatrocientos',
             500: 'quinientos', 600: 'seiscientos', 700: 'setecientos',
             800: 'ochocientos', 900: 'novecientos'}


def _canonical_number(number):
    if number < 30:
        return _SMALL[number]
    if number < 100:
        tens, rest = divmod(number, 10)
        return _TENS[tens * 10] + (' y ' + _SMALL[rest] if rest else '')
    if number == 100:
        return 'cien'
    if number < 1000:
        hundreds, rest = divmod(number, 100)
        return _HUNDREDS[hundreds * 100] + (' ' + _canonical_number(rest) if rest else '')
    thousands, rest = divmod(number, 1000)
    prefix = 'mil' if thousands == 1 else _canonical_number(thousands) + ' mil'
    return prefix + (' ' + _canonical_number(rest) if rest else '')


@lru_cache(maxsize=1)
def _number_map():
    mapping = {normalize_command(_canonical_number(number)): number for number in range(10001)}
    return mapping, max(len(phrase.split()) for phrase in mapping)


def parse_number_sequence(text):
    """Devolver números completos 0–10000; None ante texto ajeno o formatos ambiguos.

    Los compuestos se resuelven por la coincidencia canónica más larga: «mil uno»
    significa 1001; «uno dos tres» son tres números. No se admiten decimales ni signos.
    Una frase puede usar palabras o dígitos separados, pero no mezclar ambos formatos.
    """
    if not isinstance(text, str):
        return None
    width_normalized = unicodedata.normalize('NFKC', text)
    if re.search(r'\d[.,]\d|[+-]\s*\d', width_normalized):
        return None
    words = ['uno' if word == 'un' else word for word in normalize_command(text).split()]
    if not words:
        return None
    numeric = [word.isascii() and word.isdecimal() for word in words]
    if any(numeric):
        if not all(numeric):
            return None
        # Evitar convertir cadenas gigantes recibidas de una fuente no controlada.
        if any(len(word) > 5 for word in words):
            return None
        values = [int(word) for word in words]
        return values if all(value <= 10000 for value in values) else None
    mapping, maximum = _number_map()

    def longest(start):
        for stop in range(min(len(words), start + maximum), start, -1):
            value = mapping.get(' '.join(words[start:stop]))
            if value is not None:
                return value, stop
        return None

    result = []
    position = 0
    while position < len(words):
        match = longest(position)
        if match is None:
            return None
        value, stop = match
        # «once mil» o «treinta y uno mil» son cantidades fuera de rango,
        # no dos comandos independientes. «diez mil uno» tampoco es 10000 seguido de 1.
        if stop < len(words) and words[stop] == 'mil' and 10 <= value < 1000:
            return None
        if value == 10000 and stop < len(words):
            following = longest(stop)
            if following is not None and 1 <= following[0] < 1000:
                return None
        result.append(value)
        position = stop
    return result


def _relative_amount(text):
    """Leer una sola cantidad tras «más» conservando signos y decimales originales."""
    parts = text.strip().split(maxsplit=1)
    if len(parts) != 2 or normalize_command(parts[0]) not in ('mas', 'sumar'):
        return None
    original = unicodedata.normalize('NFKC', parts[1])
    # No convertir «más -2» en +2 ni «más 1,5» en dos números al normalizar.
    if re.search(r'[+\-\u2212\u2013\u2014]|(?<!\w)[.,]\s*\d', original):
        return None
    values = parse_number_sequence(original)
    if values is None or len(values) != 1 or not 1 <= values[0] <= 10000:
        return None
    return values[0]

def _validate_mode(mode):
    if mode not in ('words', 'consecutive'):
        raise ValueError('El modo debe ser words o consecutive.')
    return mode


def grammar_phrases(mode='words'):
    """Vocabulario acotado: cantidades relativas en ambos modos, sin miles de frases."""
    _validate_mode(mode)
    vocabulary = ['cofre', 'bóveda', 'boveda'] + sorted(set(_SMALL) | set(_TENS.values()) | set(_HUNDREDS.values())
                                  | {'cien', 'mil', 'y', 'un'})
    # Frases cortas frecuentes; cantidades mayores se forman con este vocabulario.
    for amount in range(1, 11):
        vocabulary.extend((f'más {_SMALL[amount]}', f'mas {_SMALL[amount]}', f'sumar {_SMALL[amount]}'))
    vocabulary.extend(('más un', 'mas un', 'sumar un'))
    if mode == 'consecutive':
        for size in range(2, MAX_BATCH_SIZE + 1):
            vocabulary.append(' '.join(_SMALL[1:size + 1]))
            vocabulary.append('un ' + ' '.join(_SMALL[2:size + 1]))
    vocabulary.extend(('deshacer', 'reiniciar contador', 'guardar', 'ver excel', 'ver csv',
                       'ver ce ese uve', 'ver ce ese ve', 'ver ce ese be',
                       'abrir excel', 'abrir guardado', '[unk]'))
    return list(dict.fromkeys(vocabulary))

def _valid_confidence(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and 0 <= value <= 1 and math.isfinite(value))


class VoiceCounter:
    """Solo frases finales exactas; no detecta cofres ni modifica estadísticas.

    La memoria de deduplicación conserva los últimos 256 identificadores distintos.
    Una emisión rechazada también consume su identificador, para impedir que una
    repetición del mismo resultado termine aceptándose después con otros valores.
    Sin identificador, cada llamada se considera una emisión nueva.
    """
    MAX_REMEMBERED_UTTERANCES = 256
    MAX_BATCH_SIZE = MAX_BATCH_SIZE

    def __init__(self, min_confidence=.80, mode='words', *, initial_count=0):
        if not _valid_confidence(min_confidence):
            raise ValueError('El umbral de confianza debe ser finito y estar entre 0 y 1.')
        if (not isinstance(initial_count, int) or isinstance(initial_count, bool)
                or not 0 <= initial_count <= 100000):
            raise ValueError('El total inicial debe ser un entero entre 0 y 100000.')
        self._mode = _validate_mode(mode)
        self._min_confidence = float(min_confidence)
        self._value = initial_count
        # Equivale a N sumas de uno: Deshacer sigue quitando una por pulsación.
        self._history = [1] * initial_count
        self._seen = OrderedDict()
        self._lock = RLock()

    @property
    def value(self):
        with self._lock:
            return self._value

    @property
    def min_confidence(self):
        return self._min_confidence

    @property
    def mode(self):
        with self._lock:
            return self._mode

    def set_mode(self, mode):
        """Cambiar de vocabulario manteniendo contador, historial y deduplicación."""
        _validate_mode(mode)
        with self._lock:
            self._mode = mode

    def _result(self, accepted, action, reason):
        return VoiceCommandResult(accepted, action, self._value, reason)

    def add(self, amount=1):
        """Sumar una cantidad positiva; preparada para una futura entrada de cantidades."""
        if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
            raise ValueError('La cantidad debe ser un entero positivo.')
        with self._lock:
            self._value += amount
            self._history.append(amount)
            return self._result(True, 'add', 'Cofre añadido.' if amount == 1 else 'Cantidad añadida.')

    def reset(self):
        """Volver a cero sin permitir recuperar sumas ni repetir emisiones antiguas."""
        with self._lock:
            self._value = 0
            self._history.clear()
            # La memoria de emisiones se conserva para no recontar audio anterior.
            return self._result(True, 'reset', 'Contador reiniciado a cero.')

    def undo(self):
        """Deshacer la última suma completa; deshacer no crea una nueva suma."""
        with self._lock:
            if not self._history:
                return self._result(False, 'undo', 'No hay ninguna suma que deshacer.')
            self._value -= self._history.pop()
            return self._result(True, 'undo', 'Última suma deshecha.')

    def process(self, text, utterance_id=None, confidence=1.0):
        """Procesar exclusivamente un resultado final del reconocedor de voz."""
        with self._lock:
            if utterance_id is not None:
                try:
                    hash(utterance_id)
                except TypeError:
                    return self._result(False, 'rejected', 'El identificador de la emisión no es válido.')
                if utterance_id in self._seen:
                    self._seen.move_to_end(utterance_id)
                    return self._result(False, 'rejected', 'Esta emisión ya fue procesada.')
                self._seen[utterance_id] = None
                if len(self._seen) > self.MAX_REMEMBERED_UTTERANCES:
                    self._seen.popitem(last=False)
            if not _valid_confidence(confidence):
                return self._result(False, 'rejected', 'La confianza debe ser finita y estar entre 0 y 1.')
            if confidence < self._min_confidence:
                return self._result(False, 'rejected', 'Confianza insuficiente; no se modifica el contador.')
            if not isinstance(text, str):
                return self._result(False, 'rejected', 'El texto reconocido no es válido.')
            command = normalize_command(text)
            if command in ('ver excel', 'ver csv', 'ver ce ese uve', 'ver ce ese ve', 'ver ce ese be', 'abrir excel', 'abrir guardado'):
                # La interfaz decide qué informe abrir; el núcleo no realiza I/O.
                return self._result(True, 'open_report', 'Apertura del informe solicitada; el contador no cambia.')
            if command == 'guardar':
                # La interfaz exporta primero; el núcleo no escribe ni reinicia.
                return self._result(True, 'save', 'Guardado solicitado; el contador se mantiene hasta completar la exportación.')
            if command == 'reiniciar contador':
                return self.reset()
            if command == 'deshacer':
                return self.undo()
            if command == 'cofre':
                return self.add()
            if command == 'boveda':
                return self.add(5)
            if command.startswith(('mas ', 'sumar ')):
                amount = _relative_amount(text)
                if amount is None:
                    return self._result(False, 'rejected', 'Di «más» o «sumar» y una sola cantidad entera de 1 a 10000.')
                return self.add(amount)
            if self._mode == 'words':
                return self._result(False, 'rejected', 'Di únicamente «cofre», «bóveda», «más uno» o «deshacer».')
            values = parse_number_sequence(text)
            if values is None:
                return self._result(False, 'rejected', 'Di números consecutivos, «bóveda», «más uno» o «deshacer».')
            # Una tanda explícita empieza por uno y sigue sin saltos. Las
            # repeticiones adyacentes no añaden unidades; no se infieren huecos.
            series = []
            for value in values:
                if not series or value != series[-1]:series.append(value)
            if len(series) >= 2 and series[0] == 1:
                if any(value != index for index,value in enumerate(series,1)):
                    return self._result(False, 'rejected', 'La tanda debe seguir uno, dos, tres sin saltos.')
                amount = len(series)
                if amount > MAX_BATCH_SIZE:
                    return self._result(False, 'rejected',
                                        f'Las tandas admiten como máximo {MAX_BATCH_SIZE} números; no se cambia el contador.')
                self.add(amount)
                return self._result(True, 'add', f'Tanda de {amount} añadida. Total: {self._value}.')
            candidate = self._value
            additions = 0
            for value in values:
                if value <= candidate:
                    continue
                if value != candidate + 1:
                    return self._result(False, 'rejected',
                                        f'Salto de numeración: se esperaba {candidate + 1}; no se cambia el contador.')
                candidate = value
                additions += 1
            if not additions:
                return self._result(False, 'rejected', 'Esos números ya están contados.')
            # Confirmación atómica: cada número es una suma independiente para deshacer de uno en uno.
            self._value = candidate
            self._history.extend([1] * additions)
            return self._result(True, 'add', f'Contador actualizado a {candidate}.')

"""Diagnóstico local acotado: solo vocabulario de órdenes; sin audio ni texto libre."""
from functools import lru_cache
import math
import re
import unicodedata
from voice_commands import grammar_phrases, normalize_command

OUTSIDE_VOCABULARY = 'Voz fuera del vocabulario de comandos'
OTHER_WORD = '[otra palabra]'
MAX_WORDS = 16
MAX_CHARACTERS = 100


@lru_cache(maxsize=1)
def _vocabulary():
    words = {'sumar'}
    for mode in ('words', 'consecutive'):
        for phrase in grammar_phrases(mode):
            if phrase == '[unk]':
                continue
            words.update(normalize_command(phrase).split())
    return frozenset(words)


def _known_word(word):
    if word in _vocabulary():
        return True
    return word.isascii() and word.isdecimal() and len(word) <= 5 and int(word) <= 10000


def command_preview(text):
    """Mostrar solo una frase corta formada íntegramente por palabras de órdenes.

    Esto no valida la orden ni la autoriza: la decisión sigue en VoiceCounter.
    Toda frase con vocabulario ajeno se sustituye por un aviso fijo sin su texto.
    """
    if not isinstance(text, str):
        return OUTSIDE_VOCABULARY
    original = unicodedata.normalize('NFKC', text)
    if re.search(r'\d[.,]\d|[+-]\s*\d|(?<!\w)[.,]\s*\d', original):
        return OUTSIDE_VOCABULARY
    normalized = normalize_command(text)
    words = normalized.split()
    if (not words or len(words) > MAX_WORDS or len(normalized) > MAX_CHARACTERS
            or not all(_known_word(word) for word in words)):
        return OUTSIDE_VOCABULARY
    return normalized


def word_diagnostics(words):
    """Sanear como máximo 16 palabras y sus confianzas; nunca alterar el resultado ASR."""
    if not isinstance(words, list):
        return []
    result = []
    for entry in words[:MAX_WORDS]:
        entry = entry if isinstance(entry, dict) else {}
        source = entry.get('word')
        normalized = normalize_command(source) if isinstance(source, str) else ''
        safe = (normalized if normalized and ' ' not in normalized and len(normalized) <= MAX_CHARACTERS
                and command_preview(source) == normalized else OTHER_WORD)
        confidence = entry.get('conf')
        if type(confidence) not in (int, float) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            confidence = 0.
        result.append({'word': safe, 'confidence': confidence})
    return result

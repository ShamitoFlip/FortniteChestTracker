"""Vocabulario de bóveda sin inventar resultados acústicos."""
import unittest
from voice_microphone import decoder_grammar
from voice_diagnostics import command_preview


class Model:
    def __init__(self, absent=()):self.absent=set(absent)
    def vosk_model_find_word(self, word):return -1 if word in self.absent else 1


class VaultGrammarTests(unittest.TestCase):
    def test_both_spellings_use_one_canonical_asr_word(self):
        grammar = decoder_grammar(Model(), 'consecutive')
        self.assertIn('bóveda', grammar)
        self.assertNotIn('boveda', grammar)
        self.assertEqual(grammar.count('bóveda'), 1)

    def test_unaccented_model_has_fallback(self):
        grammar = decoder_grammar(Model(('bóveda',)), 'words')
        self.assertIn('boveda', grammar)
        self.assertNotIn('bóveda', grammar)

    def test_missing_word_is_not_fabricated(self):
        grammar = decoder_grammar(Model(('bóveda', 'boveda')), 'words')
        self.assertNotIn('bóveda', grammar)
        self.assertNotIn('boveda', grammar)

    def test_safe_diagnostics_include_vault(self):
        self.assertEqual(command_preview('BÓVEDA'), 'boveda')


if __name__ == '__main__':unittest.main()

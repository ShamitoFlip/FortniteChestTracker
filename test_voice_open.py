"""Abrir un guardado es una solicitud pura: sin I/O ni cambios al contador."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import unittest
from unittest.mock import patch
from voice_commands import VoiceCounter, VoiceCommandResult, grammar_phrases


class VoiceOpenTests(unittest.TestCase):
    def test_both_exact_commands_in_both_modes_return_open_report(self):
        for mode in ('words', 'consecutive'):
            for phrase in ('abrir Excel', 'abrir guardado'):
                with self.subTest(mode=mode, phrase=phrase):
                    counter = VoiceCounter(mode=mode)
                    counter.add(7)
                    result = counter.process(phrase, 'open', confidence=.99)
                    self.assertIsInstance(result, VoiceCommandResult)
                    self.assertTrue(result.accepted)
                    self.assertEqual((result.action, result.count), ('open_report', 7))
                    self.assertEqual(counter.value, 7)
                    self.assertEqual(counter.mode, mode)
                    self.assertIn('solicitada', result.reason)

    def test_open_preserves_complete_undo_history_and_does_not_reset(self):
        for phrase in ('abrir Excel', 'abrir guardado'):
            with self.subTest(phrase=phrase):
                counter = VoiceCounter()
                counter.add(2)
                counter.add(3)
                counter.process(phrase, 'open')
                self.assertEqual(counter.value, 5)
                self.assertEqual(counter.undo().count, 2)
                self.assertEqual(counter.undo().count, 0)
                self.assertFalse(counter.undo().accepted)

    def test_open_can_be_requested_at_zero(self):
        counter = VoiceCounter()
        for identifier, phrase in enumerate(('abrir Excel', 'abrir guardado')):
            result = counter.process(phrase, identifier)
            self.assertTrue(result.accepted)
            self.assertEqual((result.action, result.count), ('open_report', 0))
        self.assertFalse(counter.undo().accepted)

    def test_case_whitespace_and_punctuation_normalization(self):
        for phrase in ('ABRIR EXCEL', '  abrir   Excel.  ', '¡Abrir guardado!', 'Abrir Guardado'):
            with self.subTest(phrase=phrase):
                counter = VoiceCounter()
                counter.add(4)
                result = counter.process(phrase)
                self.assertTrue(result.accepted)
                self.assertEqual((result.action, result.count), ('open_report', 4))

    def test_substrings_negation_and_other_phrases_do_not_open(self):
        phrases = ('abrir', 'excel', 'guardado', 'abrir el Excel', 'abrir el guardado',
                   'quiero abrir Excel', 'no abrir Excel', 'abrir Excel ahora',
                   'por favor abrir guardado', 'guardar abrir Excel', 'abrir archivo',
                   'abrir guardados', 'abrir Excel abrir guardado', 'abre Excel',
                   'uno dos abrir Excel', 'cofre abrir guardado')
        for mode in ('words', 'consecutive'):
            for phrase in phrases:
                with self.subTest(mode=mode, phrase=phrase):
                    counter = VoiceCounter(mode=mode)
                    counter.add(3)
                    self.assertFalse(counter.process(phrase).accepted)
                    self.assertEqual(counter.value, 3)
                    self.assertEqual(counter.undo().count, 0)

    def test_low_confidence_and_replayed_id_do_not_request_open(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                counter = VoiceCounter(mode=mode)
                counter.add(6)
                self.assertFalse(counter.process('abrir Excel', 'low', confidence=.79).accepted)
                self.assertFalse(counter.process('abrir Excel', 'low', confidence=.99).accepted)
                self.assertEqual(counter.value, 6)
                self.assertTrue(counter.process('abrir Excel', 'accepted', confidence=.8).accepted)
                self.assertFalse(counter.process('abrir guardado', 'accepted', confidence=.99).accepted)
                self.assertEqual(counter.value, 6)

    def test_invalid_values_do_not_request_open_or_change_total(self):
        for confidence in (None, True, float('nan'), float('inf'), -1, 1.1):
            with self.subTest(confidence=confidence):
                counter = VoiceCounter()
                counter.add(2)
                self.assertFalse(counter.process('abrir Excel', confidence=confidence).accepted)
                self.assertEqual(counter.value, 2)
        counter = VoiceCounter()
        counter.add(2)
        self.assertFalse(counter.process('abrir Excel', utterance_id=[]).accepted)
        self.assertFalse(counter.process(None).accepted)
        self.assertEqual(counter.value, 2)

    def test_open_request_has_no_file_or_process_io(self):
        counter = VoiceCounter()
        counter.add(8)
        with patch('builtins.open', side_effect=AssertionError('No abrir archivos desde el núcleo')), \
                patch.object(Path, 'write_text', side_effect=AssertionError('No escribir archivos desde el núcleo')), \
                patch('subprocess.Popen', side_effect=AssertionError('No lanzar aplicaciones desde el núcleo')):
            for phrase in ('ver Excel', 'ver CSV', 'ver ce ese uve', 'ver ce ese ve', 'ver ce ese be', 'abrir Excel', 'abrir guardado'):
                result = counter.process(phrase)
                self.assertTrue(result.accepted)
        self.assertTrue(result.accepted)
        self.assertEqual(counter.value, 8)

    def test_existing_save_reset_batch_and_undo_remain_available(self):
        counter = VoiceCounter(mode='consecutive')
        self.assertEqual(counter.process('un dos tres', 'batch').count, 3)
        self.assertEqual(counter.process('abrir Excel', 'open').action, 'open_report')
        self.assertEqual(counter.process('guardar', 'save').action, 'save')
        self.assertEqual(counter.value, 3)
        self.assertEqual(counter.process('más uno', 'plus').count, 4)
        self.assertEqual(counter.process('deshacer', 'undo').count, 3)
        self.assertEqual(counter.process('reiniciar contador', 'reset').count, 0)
        self.assertEqual(counter.process('abrir guardado', 'open-zero').count, 0)
        self.assertEqual(counter.process('uno', 'next').count, 1)

    def test_both_grammars_include_both_phrases_once_and_remain_independent(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                phrases = grammar_phrases(mode)
                self.assertEqual(phrases.count('abrir excel'), 1)
                self.assertEqual(phrases.count('abrir guardado'), 1)
                self.assertNotIn('abrir', phrases)
                self.assertIn('guardar', phrases)
                phrases.remove('abrir excel')
                self.assertIn('abrir excel', grammar_phrases(mode))

    def test_duplicate_concurrent_final_produces_one_open_request(self):
        counter = VoiceCounter()
        counter.add(5)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: counter.process('abrir Excel', 'same-final'), range(12)))
        self.assertEqual(sum(result.accepted for result in results), 1)
        self.assertEqual(sum(result.action == 'open_report' for result in results), 1)
        self.assertEqual(counter.value, 5)
        self.assertEqual(counter.undo().count, 0)


    def test_ver_aliases_in_both_modes_return_open_report_without_reset(self):
        phrases = ('ver Excel', 'ver CSV', 'ver ce ese uve', 'ver ce ese ve', 'ver ce ese be',
                   '¡VER EXCEL!', '  Ver   ce ese uve.  ')
        for mode in ('words', 'consecutive'):
            for phrase in phrases:
                with self.subTest(mode=mode, phrase=phrase):
                    counter = VoiceCounter(mode=mode)
                    counter.add(2)
                    counter.add(3)
                    result = counter.process(phrase, 'open', confidence=.99)
                    self.assertTrue(result.accepted)
                    self.assertEqual((result.action, result.count), ('open_report', 5))
                    self.assertEqual(counter.value, 5)
                    self.assertEqual(counter.mode, mode)
                    self.assertEqual(counter.undo().count, 2)

    def test_ver_aliases_keep_confidence_and_cross_alias_id_protection(self):
        counter = VoiceCounter()
        counter.add(4)
        self.assertFalse(counter.process('ver Excel', 'low', confidence=.2).accepted)
        self.assertFalse(counter.process('ver CSV', 'low', confidence=.99).accepted)
        self.assertTrue(counter.process('ver ce ese uve', 'open', confidence=.8).accepted)
        self.assertFalse(counter.process('ver ce ese ve', 'open', confidence=.99).accepted)
        self.assertFalse(counter.process('ver ce ese be', 'open', confidence=.99).accepted)
        self.assertEqual(counter.value, 4)

    def test_ver_conversation_negation_and_incomplete_spelling_are_rejected(self):
        phrases = ('ver', 'CSV', 'ce ese uve', 'ver el Excel', 'ver el CSV',
                   'quiero ver Excel', 'no ver CSV', 'ver CSV ahora',
                   'ver ce ese', 'ver ce ese uve ahora', 'ver Excel y guardar',
                   'ver guardado', 'ver be', 'ver Excel ver CSV')
        for mode in ('words', 'consecutive'):
            for phrase in phrases:
                with self.subTest(mode=mode, phrase=phrase):
                    counter = VoiceCounter(mode=mode)
                    counter.add(3)
                    self.assertFalse(counter.process(phrase).accepted)
                    self.assertEqual(counter.value, 3)

    def test_ver_grammar_preserves_existing_open_aliases_and_all_spellings(self):
        expected = ('ver excel', 'ver csv', 'ver ce ese uve', 'ver ce ese ve', 'ver ce ese be',
                    'abrir excel', 'abrir guardado')
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                phrases = grammar_phrases(mode)
                for phrase in expected:
                    self.assertEqual(phrases.count(phrase), 1)
                self.assertNotIn('ver', phrases)
                phrases.remove('ver excel')
                self.assertIn('ver excel', grammar_phrases(mode))

if __name__ == '__main__':
    unittest.main()

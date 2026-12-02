"""Solicitud de guardar: sin I/O, reinicio ni pérdida del historial de deshacer."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import unittest
from unittest.mock import patch
from voice_commands import VoiceCounter, VoiceCommandResult, grammar_phrases


class VoiceSaveTests(unittest.TestCase):
    def test_save_request_in_both_modes_preserves_total_and_mode(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                counter = VoiceCounter(mode=mode)
                counter.add(7)
                result = counter.process('guardar', 'save', confidence=.99)
                self.assertIsInstance(result, VoiceCommandResult)
                self.assertTrue(result.accepted)
                self.assertEqual(result.action, 'save')
                self.assertEqual(result.count, 7)
                self.assertEqual(counter.value, 7)
                self.assertEqual(counter.mode, mode)
                self.assertIn('solicitado', result.reason)

    def test_request_never_resets_or_changes_undo_history(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                counter = VoiceCounter(mode=mode)
                counter.add(2)
                counter.add(3)
                counter.process('guardar', 'save')
                self.assertEqual(counter.value, 5)
                self.assertEqual(counter.undo().count, 2)
                self.assertEqual(counter.undo().count, 0)
                self.assertFalse(counter.undo().accepted)

    def test_zero_can_request_save_and_independent_requests_are_allowed(self):
        counter = VoiceCounter()
        for identifier in ('zero-1', 'zero-2', None):
            result = counter.process('guardar', identifier)
            self.assertTrue(result.accepted)
            self.assertEqual((result.action, result.count), ('save', 0))
        self.assertFalse(counter.undo().accepted)

    def test_confidence_threshold_is_respected_before_request(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                counter = VoiceCounter(mode=mode)
                counter.add(5)
                self.assertFalse(counter.process('guardar', 'low', confidence=.79).accepted)
                self.assertEqual(counter.value, 5)
                self.assertFalse(counter.process('guardar', 'low', confidence=.99).accepted)
                self.assertEqual(counter.value, 5)
                result = counter.process('guardar', 'inclusive', confidence=.8)
                self.assertTrue(result.accepted)
                self.assertEqual(result.count, 5)

    def test_duplicate_or_invalid_identifier_never_requests_another_save(self):
        counter = VoiceCounter()
        counter.add(4)
        self.assertTrue(counter.process('guardar', 'save').accepted)
        counter.add()
        duplicate = counter.process('guardar', 'save')
        self.assertFalse(duplicate.accepted)
        self.assertEqual(duplicate.count, 5)
        self.assertEqual(counter.value, 5)
        self.assertFalse(counter.process('guardar', utterance_id=[]).accepted)
        self.assertEqual(counter.value, 5)
        counter.reset()
        self.assertFalse(counter.process('guardar', 'save').accepted)
        self.assertEqual(counter.value, 0)

    def test_only_complete_normalized_command_is_accepted(self):
        for phrase in ('guardar', 'GUARDAR', '  guardar  ', '¡Guardar!', 'guardar.'):
            with self.subTest(phrase=phrase):
                counter = VoiceCounter()
                counter.add(2)
                result = counter.process(phrase)
                self.assertTrue(result.accepted)
                self.assertEqual((result.action, result.count), ('save', 2))
        for mode in ('words', 'consecutive'):
            for phrase in ('no guardar', 'quiero guardar', 'guardar contador', 'guardar ahora',
                           'por favor guardar', 'guardar y reiniciar', 'guardar guardar',
                           'guardado', 'guardaré', 'cofre guardar', 'uno dos guardar', 'guar-dar'):
                with self.subTest(mode=mode, phrase=phrase):
                    counter = VoiceCounter(mode=mode)
                    counter.add(2)
                    self.assertFalse(counter.process(phrase).accepted)
                    self.assertEqual(counter.value, 2)

    def test_invalid_confidence_does_not_request_save_or_modify_total(self):
        for confidence in (None, True, -1, 1.1, float('nan'), float('inf')):
            with self.subTest(confidence=confidence):
                counter = VoiceCounter()
                counter.add(3)
                self.assertFalse(counter.process('guardar', confidence=confidence).accepted)
                self.assertEqual(counter.value, 3)

    def test_save_does_not_read_or_write_files(self):
        counter = VoiceCounter(mode='consecutive')
        counter.add(8)
        with patch('builtins.open', side_effect=AssertionError('El núcleo no debe abrir archivos')), \
                patch.object(Path, 'write_text', side_effect=AssertionError('El núcleo no debe guardar archivos')):
            result = counter.process('guardar', 'save')
        self.assertTrue(result.accepted)
        self.assertEqual(counter.value, 8)
        self.assertEqual(counter.undo().count, 0)

    def test_batch_more_one_reset_and_next_sequence_still_work(self):
        counter = VoiceCounter(mode='consecutive')
        self.assertEqual(counter.process('un dos tres', 'batch').count, 3)
        result = counter.process('guardar', 'save')
        self.assertEqual((result.action, result.count), ('save', 3))
        self.assertEqual(counter.process('más uno', 'plus').count, 4)
        self.assertEqual(counter.process('deshacer', 'undo').count, 3)
        self.assertEqual(counter.process('reiniciar contador', 'reset').count, 0)
        self.assertEqual(counter.process('uno', 'new-one').count, 1)

    def test_grammar_includes_save_in_both_modes_without_shared_mutation(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                phrases = grammar_phrases(mode)
                self.assertEqual(phrases.count('guardar'), 1)
                self.assertIn('reiniciar contador', phrases)
                self.assertIn('deshacer', phrases)
                phrases.remove('guardar')
                self.assertIn('guardar', grammar_phrases(mode))

    def test_concurrent_duplicate_result_produces_one_request(self):
        counter = VoiceCounter()
        counter.add(6)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: counter.process('guardar', 'same-final'), range(12)))
        self.assertEqual(sum(result.accepted for result in results), 1)
        self.assertEqual(sum(result.action == 'save' for result in results), 1)
        self.assertEqual(counter.value, 6)
        self.assertEqual(counter.undo().count, 0)


if __name__ == '__main__':
    unittest.main()

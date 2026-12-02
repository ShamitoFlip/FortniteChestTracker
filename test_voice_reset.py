"""Reinicio voluntario: no persiste datos ni recupera emisiones o sumas anteriores."""
import unittest
from voice_commands import VoiceCounter, VoiceCommandResult, grammar_phrases


class VoiceResetTests(unittest.TestCase):
    def test_exact_reset_command_works_in_both_modes_and_preserves_mode(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                counter = VoiceCounter(mode=mode)
                counter.add(7)
                result = counter.process('reiniciar contador', 'reset', confidence=.99)
                self.assertIsInstance(result, VoiceCommandResult)
                self.assertTrue(result.accepted)
                self.assertEqual(result.action, 'reset')
                self.assertEqual(result.count, 0)
                self.assertEqual(counter.value, 0)
                self.assertEqual(counter.mode, mode)
                self.assertIn('reiniciado', result.reason)

    def test_reset_at_zero_is_idempotent(self):
        counter = VoiceCounter()
        for _ in range(3):
            result = counter.reset()
            self.assertTrue(result.accepted)
            self.assertEqual((result.action, result.count), ('reset', 0))
        self.assertFalse(counter.undo().accepted)
        self.assertEqual(counter.value, 0)

    def test_reset_clears_all_undo_history(self):
        counter = VoiceCounter()
        counter.add(2)
        counter.add(5)
        counter.reset()
        result = counter.undo()
        self.assertFalse(result.accepted)
        self.assertEqual(result.count, 0)
        self.assertEqual(counter.value, 0)
        counter.add()
        self.assertEqual(counter.undo().count, 0)
        self.assertFalse(counter.undo().accepted)

    def test_seen_final_results_remain_deduplicated_after_direct_or_spoken_reset(self):
        for mode, phrase in (('words', 'cofre'), ('consecutive', '1')):
            for spoken in (False, True):
                with self.subTest(mode=mode, spoken=spoken):
                    counter = VoiceCounter(mode=mode)
                    self.assertTrue(counter.process(phrase, 'before-reset').accepted)
                    if spoken:
                        counter.process('reiniciar contador', 'reset')
                    else:
                        counter.reset()
                    self.assertFalse(counter.process(phrase, 'before-reset').accepted)
                    self.assertEqual(counter.value, 0)
                    self.assertTrue(counter.process(phrase, 'after-reset').accepted)
                    self.assertEqual(counter.value, 1)

    def test_low_confidence_reset_and_repeated_id_do_not_change_total(self):
        counter = VoiceCounter()
        counter.add(4)
        result = counter.process('reiniciar contador', 'uncertain-reset', confidence=.2)
        self.assertFalse(result.accepted)
        self.assertEqual(counter.value, 4)
        self.assertFalse(counter.process('reiniciar contador', 'uncertain-reset', confidence=1.).accepted)
        self.assertEqual(counter.value, 4)
        self.assertTrue(counter.process('reiniciar contador', 'certain-reset', confidence=1.).accepted)
        counter.add()
        self.assertFalse(counter.process('reiniciar contador', 'certain-reset', confidence=1.).accepted)
        self.assertEqual(counter.value, 1)

    def test_invalid_confidence_or_identifier_rejects_before_reset(self):
        for confidence in (None, True, float('nan'), float('inf'), -1, 1.1):
            with self.subTest(confidence=confidence):
                counter = VoiceCounter()
                counter.add(3)
                self.assertFalse(counter.process('reiniciar contador', confidence=confidence).accepted)
                self.assertEqual(counter.value, 3)
        counter = VoiceCounter()
        counter.add(3)
        self.assertFalse(counter.process('reiniciar contador', utterance_id=[]).accepted)
        self.assertEqual(counter.value, 3)

    def test_only_whole_normalized_phrase_resets(self):
        for phrase in ('REINICIAR CONTADOR', '  reiniciar   contador.  ', '¡Reiniciar contador!'):
            with self.subTest(phrase=phrase):
                counter = VoiceCounter()
                counter.add(3)
                self.assertTrue(counter.process(phrase).accepted)
                self.assertEqual(counter.value, 0)

    def test_substrings_negation_and_conversation_never_reset(self):
        phrases = ('reiniciar', 'reinicia', 'reinicia contador', 'reiniciar el contador',
                   'no reiniciar contador', 'quiero reiniciar contador',
                   'reiniciar contador ahora', 'cofre reiniciar contador',
                   'reiniciar contadores', 'por favor reiniciar contador',
                   'reiniciar contador deshacer', 'reiniciar-contador-ahora')
        for mode in ('words', 'consecutive'):
            for phrase in phrases:
                with self.subTest(mode=mode, phrase=phrase):
                    counter = VoiceCounter(mode=mode)
                    counter.add(3)
                    self.assertFalse(counter.process(phrase).accepted)
                    self.assertEqual(counter.value, 3)
                    self.assertEqual(counter.undo().count, 0)

    def test_consecutive_mode_starts_again_at_one_after_reset(self):
        counter = VoiceCounter(mode='consecutive')
        self.assertEqual(counter.process('un dos tres', 'old-batch').count, 3)
        self.assertTrue(counter.process('reiniciar contador', 'reset').accepted)
        self.assertFalse(counter.process('2', 'future').accepted)
        self.assertEqual(counter.value, 0)
        self.assertEqual(counter.process('uno', 'new-one').count, 1)
        self.assertEqual(counter.process('dos', 'new-two').count, 2)
        self.assertEqual(counter.process('deshacer', 'undo').count, 1)

    def test_words_mode_commands_keep_working_after_reset(self):
        counter = VoiceCounter()
        counter.process('cofre', 'old')
        counter.process('reiniciar contador', 'reset')
        self.assertEqual(counter.process('cofre', 'new').count, 1)
        self.assertEqual(counter.process('más uno', 'plus').count, 2)
        self.assertEqual(counter.process('deshacer', 'undo').count, 1)

    def test_both_grammars_include_exact_phrase_without_standalone_reset(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                phrases = grammar_phrases(mode)
                self.assertIn('reiniciar contador', phrases)
                self.assertNotIn('reiniciar', phrases)
                self.assertIn('deshacer', phrases)
                phrases.remove('reiniciar contador')
                self.assertIn('reiniciar contador', grammar_phrases(mode))


if __name__ == '__main__':
    unittest.main()

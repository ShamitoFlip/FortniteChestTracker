"""Contrato de «bóveda»; no prueba micrófono, ASR ni reconocimiento real."""
from concurrent.futures import ThreadPoolExecutor
import math
import unittest

from voice_commands import VoiceCounter, grammar_phrases


class VoiceVaultTests(unittest.TestCase):
    def test_exact_vault_aliases_add_five_in_both_modes(self):
        for mode in ('words', 'consecutive'):
            for text in ('bóveda', 'boveda', 'BÓVEDA', '  ¡Bóveda!  ', 'bo\u0301veda'):
                with self.subTest(mode=mode, text=text):
                    counter = VoiceCounter(mode=mode)
                    result = counter.process(text)
                    self.assertTrue(result.accepted)
                    self.assertEqual(result.action, 'add')
                    self.assertEqual(result.count, 5)
                    self.assertEqual(counter.value, 5)

    def test_vault_is_one_addition_and_undo_removes_all_five(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                counter = VoiceCounter(mode=mode)
                counter.add(2)
                self.assertEqual(counter.process('bóveda').count, 7)
                self.assertEqual(counter.process('cofre').count, 8)
                self.assertEqual(counter.process('deshacer').count, 7)
                self.assertEqual(counter.process('deshacer').count, 2)
                self.assertEqual(counter.process('deshacer').count, 0)
                self.assertFalse(counter.process('deshacer').accepted)

    def test_conversation_plurals_and_command_chains_do_not_change_history(self):
        invalid = (
            'mira esa bóveda', 'una bóveda', 'la boveda', 'bóvedas', 'bovedas',
            'bóveda abierta', 'bóveda cinco', 'boveda 5', 'cinco bóvedas',
            'bóveda bóveda', 'bóveda, bóveda', 'bóveda\ncofre', 'cofre bóveda',
            'bóveda deshacer', 'más bóveda', 'sumar boveda', 'bóveda uno dos',
            'bo-veda', 'bóveda🎮', '[unk]',
        )
        for mode in ('words', 'consecutive'):
            counter = VoiceCounter(mode=mode)
            counter.add(2)
            for text in invalid:
                with self.subTest(mode=mode, text=text):
                    result = counter.process(text)
                    self.assertFalse(result.accepted)
                    self.assertEqual(result.action, 'rejected')
                    self.assertEqual(result.count, 2)
            self.assertEqual(counter.undo().count, 0)
            self.assertFalse(counter.undo().accepted)

    def test_confidence_gate_and_inclusive_threshold_apply_to_vault(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                counter = VoiceCounter(min_confidence=.8, mode=mode)
                for confidence in (0, .799999, math.nan, math.inf, -1, 1.1, None, True):
                    self.assertFalse(counter.process('bóveda', confidence=confidence).accepted)
                self.assertEqual(counter.value, 0)
                self.assertFalse(counter.undo().accepted)
                self.assertEqual(counter.process('bóveda', confidence=.8).count, 5)
                self.assertEqual(counter.process('boveda', confidence=1).count, 10)

    def test_duplicate_id_cannot_add_again_with_other_spelling(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                counter = VoiceCounter(mode=mode)
                self.assertEqual(counter.process('bóveda', 'vault-1').count, 5)
                self.assertFalse(counter.process('boveda', 'vault-1').accepted)
                self.assertEqual(counter.value, 5)
                self.assertEqual(counter.process('boveda', 'vault-2').count, 10)
                self.assertEqual(counter.undo().count, 5)
                self.assertEqual(counter.undo().count, 0)

    def test_rejected_and_invalid_ids_cannot_bypass_existing_gates(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                counter = VoiceCounter(mode=mode)
                self.assertFalse(counter.process('bóveda', [], 1).accepted)
                self.assertFalse(counter.process('bóveda', 'low', .2).accepted)
                self.assertFalse(counter.process('bóveda', 'low', 1).accepted)
                self.assertFalse(counter.process('mira la bóveda', 'conversation').accepted)
                self.assertFalse(counter.process('boveda', 'conversation').accepted)
                self.assertEqual(counter.value, 0)
                self.assertFalse(counter.undo().accepted)

    def test_each_emission_without_an_id_can_add_another_five(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                counter = VoiceCounter(mode=mode)
                self.assertEqual(counter.process('bóveda').count, 5)
                self.assertEqual(counter.process('bóveda').count, 10)
                self.assertEqual(counter.undo().count, 5)
                self.assertEqual(counter.undo().count, 0)

    def test_concurrent_duplicate_final_utterance_adds_five_once(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                counter = VoiceCounter(mode=mode)
                with ThreadPoolExecutor(max_workers=8) as pool:
                    results = list(pool.map(lambda _: counter.process('bóveda', 'same-final'), range(32)))
                self.assertEqual(sum(result.accepted for result in results), 1)
                self.assertEqual(counter.value, 5)
                self.assertEqual(counter.undo().count, 0)
                self.assertFalse(counter.undo().accepted)

    def test_consecutive_numbers_and_relative_amounts_continue_from_new_total(self):
        counter = VoiceCounter(mode='consecutive')
        self.assertEqual(counter.process('bóveda').count, 5)
        self.assertEqual(counter.process('seis').count, 6)
        self.assertEqual(counter.process('más dos').count, 8)
        self.assertEqual(counter.process('sumar tres').count, 11)
        self.assertEqual(counter.process('12').count, 12)
        for expected in (11, 8, 6, 5, 0):
            self.assertEqual(counter.undo().count, expected)
        counter.set_mode('words')
        self.assertFalse(counter.process('5').accepted)
        self.assertEqual(counter.value, 0)

    def test_save_open_and_reset_keep_their_contract_after_vault(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                counter = VoiceCounter(mode=mode)
                counter.process('bóveda', 'counted')
                saved = counter.process('guardar')
                self.assertTrue(saved.accepted)
                self.assertEqual(saved.action, 'save')
                self.assertEqual(saved.count, 5)
                for text in ('ver excel', 'ver csv', 'ver ce ese uve', 'ver ce ese ve',
                             'ver ce ese be', 'abrir excel', 'abrir guardado'):
                    opened = counter.process(text)
                    self.assertTrue(opened.accepted)
                    self.assertEqual(opened.action, 'open_report')
                    self.assertEqual(opened.count, 5)
                self.assertEqual(counter.process('reiniciar contador').count, 0)
                self.assertFalse(counter.process('boveda', 'counted').accepted)
                self.assertFalse(counter.undo().accepted)

    def test_switching_mode_keeps_vault_history_and_deduplication(self):
        counter = VoiceCounter(mode='words')
        self.assertEqual(counter.process('bóveda', 'counted').count, 5)
        counter.set_mode('consecutive')
        self.assertFalse(counter.process('boveda', 'counted').accepted)
        self.assertEqual(counter.undo().count, 0)
        self.assertEqual(counter.process('boveda', 'new').count, 5)
        counter.set_mode('words')
        self.assertEqual(counter.undo().count, 0)

    def test_both_grammars_include_each_alias_and_remain_independent(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                phrases = grammar_phrases(mode)
                self.assertEqual(phrases.count('bóveda'), 1)
                self.assertEqual(phrases.count('boveda'), 1)
                self.assertLess(len(phrases), 128)
                phrases.remove('bóveda')
                self.assertIn('bóveda', grammar_phrases(mode))


if __name__ == '__main__':
    unittest.main()

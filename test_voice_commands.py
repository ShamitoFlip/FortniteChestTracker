"""Contratos del contador; no prueban micrófono, ASR ni precisión de voz real."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, is_dataclass
import math
import unittest

from voice_commands import VoiceCounter, VoiceCommandResult, grammar_phrases, parse_number_sequence


class VoiceCounterTests(unittest.TestCase):
    def test_new_instances_start_at_zero_and_do_not_share_history(self):
        first, second = VoiceCounter(), VoiceCounter()
        self.assertEqual(first.value, 0)
        first.add()
        self.assertEqual(second.value, 0)
        self.assertFalse(second.undo().accepted)
        self.assertEqual(first.value, 1)

    def test_exact_commands_normalize_case_accents_and_surrounding_punctuation(self):
        counter = VoiceCounter()
        for text in ('cofre', 'COFRE', '  ¡CÓFRE!  ', '¿cofré?', '"CoFrE".'):
            with self.subTest(text=text):
                result = counter.process(text)
                self.assertTrue(result.accepted)
                self.assertEqual(result.action, 'add')
        self.assertEqual(counter.value, 5)
        result = counter.process('¡DESHÁCER!')
        self.assertTrue(result.accepted)
        self.assertEqual(result.action, 'undo')
        self.assertEqual(result.count, 4)

    def test_conversation_numbers_and_multiple_commands_do_not_count(self):
        counter = VoiceCounter()
        for text in ('', '   ', 'mira ese cofre', 'un cofre', 'cofres', 'cofre dos',
                     'dos cofres', 'cofre 2', '2', 'deshacer 1', 'cofre deshacer',
                     'cofre, cofre', 'abre cofre', 'co-fre', 'cofre🎮', 'deshacer ahora'):
            with self.subTest(text=text):
                result = counter.process(text)
                self.assertFalse(result.accepted)
                self.assertEqual(result.action, 'rejected')
                self.assertEqual(result.count, 0)
        self.assertEqual(counter.value, 0)

    def test_undo_removes_last_addition_instead_of_creating_a_new_history_item(self):
        counter = VoiceCounter()
        counter.add(2)
        counter.add(3)
        self.assertEqual(counter.value, 5)
        self.assertEqual(counter.undo().count, 2)
        self.assertEqual(counter.undo().count, 0)
        for _ in range(3):
            result = counter.undo()
            self.assertFalse(result.accepted)
            self.assertEqual(result.count, 0)
        self.assertEqual(counter.add().count, 1)
        self.assertEqual(counter.undo().count, 0)

    def test_add_requires_positive_integer_and_rejects_boolean(self):
        counter = VoiceCounter()
        for amount in (0, -1, 1.0, 2.5, True, False, None, '2', math.nan, math.inf):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                counter.add(amount)
        self.assertEqual(counter.value, 0)
        self.assertFalse(counter.undo().accepted)

    def test_confidence_threshold_is_inclusive_and_low_confidence_does_not_create_history(self):
        counter = VoiceCounter(.8)
        for value in (0, .1, .799999):
            self.assertFalse(counter.process('cofre', confidence=value).accepted)
        self.assertEqual(counter.value, 0)
        self.assertFalse(counter.undo().accepted)
        self.assertTrue(counter.process('cofre', confidence=.8).accepted)
        self.assertTrue(counter.process('cofre', confidence=1).accepted)
        self.assertEqual(counter.value, 2)
        self.assertFalse(counter.process('deshacer', confidence=.5).accepted)
        self.assertEqual(counter.value, 2)

    def test_invalid_confidence_is_rejected_without_changing_value(self):
        counter = VoiceCounter()
        counter.add()
        for value in (math.nan, math.inf, -math.inf, -0.1, 1.01, 10**1000, None, '0.9', True, False):
            with self.subTest(confidence=value):
                result = counter.process('cofre', confidence=value)
                self.assertFalse(result.accepted)
                self.assertEqual(result.count, 1)
        self.assertEqual(counter.undo().count, 0)

    def test_invalid_threshold_raises_and_valid_endpoints_work(self):
        for value in (math.nan, math.inf, -math.inf, -1, 1.1, 10**1000, None, '0.8', True, False):
            with self.subTest(threshold=value), self.assertRaises(ValueError):
                VoiceCounter(value)
        self.assertTrue(VoiceCounter(0).process('cofre', confidence=0).accepted)
        self.assertTrue(VoiceCounter(1).process('cofre', confidence=1).accepted)
        self.assertFalse(VoiceCounter(1).process('cofre', confidence=.99).accepted)

    def test_same_utterance_id_is_only_processed_once_for_both_add_and_undo(self):
        counter = VoiceCounter()
        self.assertTrue(counter.process('cofre', 'first').accepted)
        self.assertFalse(counter.process('cofre', 'first').accepted)
        self.assertTrue(counter.process('cofre', 'second').accepted)
        self.assertTrue(counter.process('deshacer', 'undo').accepted)
        self.assertFalse(counter.process('deshacer', 'undo').accepted)
        self.assertEqual(counter.value, 1)

    def test_rejected_utterance_id_cannot_be_reused_with_a_different_transcript_or_confidence(self):
        counter = VoiceCounter()
        self.assertFalse(counter.process('cofre', 'low', .2).accepted)
        self.assertFalse(counter.process('cofre', 'low', 1).accepted)
        self.assertFalse(counter.process('conversación', 'other').accepted)
        self.assertFalse(counter.process('cofre', 'other').accepted)
        self.assertEqual(counter.value, 0)

    def test_bounded_deduplication_evicts_old_ids_but_keeps_recent_ones(self):
        counter = VoiceCounter()
        for identifier in range(counter.MAX_REMEMBERED_UTTERANCES + 1):
            self.assertTrue(counter.process('cofre', identifier).accepted)
        self.assertTrue(counter.process('cofre', 0).accepted)
        self.assertFalse(counter.process('cofre', counter.MAX_REMEMBERED_UTTERANCES).accepted)

    def test_omitting_id_allows_distinct_repetitions_of_the_same_command(self):
        counter = VoiceCounter()
        for _ in range(4):
            self.assertTrue(counter.process('cofre').accepted)
        self.assertEqual(counter.value, 4)

    def test_invalid_text_or_unhashable_id_are_rejected(self):
        counter = VoiceCounter()
        for text in (None, 5, [], b'cofre'):
            self.assertFalse(counter.process(text).accepted)
        self.assertFalse(counter.process('cofre', []).accepted)
        self.assertEqual(counter.value, 0)

    def test_result_is_immutable_dataclass_with_session_total(self):
        counter = VoiceCounter()
        result = counter.add()
        self.assertIsInstance(result, VoiceCommandResult)
        self.assertTrue(is_dataclass(result))
        self.assertEqual(result.count, counter.value)
        self.assertIsInstance(result.reason, str)
        with self.assertRaises(FrozenInstanceError):
            result.count = 999

    def test_concurrent_delivery_of_one_final_utterance_counts_once(self):
        counter = VoiceCounter()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: counter.process('cofre', 'same-final'), range(64)))
        self.assertEqual(sum(result.accepted for result in results), 1)
        self.assertEqual(counter.value, 1)



class ConsecutiveVoiceTests(unittest.TestCase):
    def test_validated_modes_and_compatible_default(self):
        self.assertEqual(VoiceCounter().mode, 'words')
        counter = VoiceCounter(mode='consecutive')
        self.assertEqual(counter.mode, 'consecutive')
        for invalid in ('numbers', '', None, [], True):
            with self.subTest(mode=invalid):
                with self.assertRaises(ValueError):
                    VoiceCounter(mode=invalid)
                with self.assertRaises(ValueError):
                    grammar_phrases(invalid)
                with self.assertRaises(ValueError):
                    counter.set_mode(invalid)
        self.assertEqual(counter.mode, 'consecutive')

    def test_consecutive_single_numbers_duplicates_and_future_gap(self):
        counter = VoiceCounter(mode='consecutive')
        self.assertTrue(counter.process('uno').accepted)
        self.assertEqual(counter.value, 1)
        self.assertFalse(counter.process('uno').accepted)
        self.assertFalse(counter.process('cinco').accepted)
        self.assertEqual(counter.value, 1)
        self.assertTrue(counter.process('dos').accepted)
        self.assertEqual(counter.value, 2)
        self.assertTrue(counter.process('cofre').accepted)
        self.assertEqual(counter.value, 3)
        self.assertEqual(counter.undo().count, 2)

    def test_sequence_four_then_seven_and_undo_each_unit(self):
        counter = VoiceCounter(mode='consecutive')
        self.assertEqual(counter.process('uno').count, 1)
        self.assertEqual(counter.process('dos tres cuatro').count, 4)
        self.assertEqual(counter.process('cinco seis siete').count, 7)
        for expected in range(6, -1, -1):
            self.assertEqual(counter.process('deshacer').count, expected)
        self.assertFalse(counter.undo().accepted)

    def test_already_counted_prefixes_and_intermediate_repeats_are_ignored(self):
        counter = VoiceCounter(mode='consecutive')
        self.assertEqual(counter.process('uno dos tres').count, 3)
        self.assertEqual(counter.process('dos tres cuatro cuatro dos cinco').count, 5)
        self.assertFalse(counter.process('dos tres cuatro cinco').accepted)
        self.assertEqual(counter.undo().count, 4)

    def test_gap_or_unknown_word_rejects_entire_phrase_without_provisional_additions(self):
        counter = VoiceCounter(mode='consecutive')
        for text in ('uno tres', 'uno dos cinco', 'uno dos y tres', 'uno dos cofre', 'uno dos gracias'):
            with self.subTest(text=text):
                self.assertFalse(counter.process(text).accepted)
                self.assertEqual(counter.value, 0)
                self.assertFalse(counter.undo().accepted)
        counter.process('uno dos')
        self.assertFalse(counter.process('dos tres cinco').accepted)
        self.assertEqual(counter.value, 2)
        self.assertEqual(counter.undo().count, 0)

    def test_digit_sequences_are_numbers_not_concatenated_digits(self):
        counter = VoiceCounter(mode='consecutive')
        self.assertEqual(counter.process('1 2 3 4').count, 4)
        self.assertEqual(counter.process('4, 5').count, 5)
        self.assertFalse(counter.process('123').accepted)
        self.assertEqual(counter.value, 5)
        self.assertEqual(parse_number_sequence('uno dos tres'), [1, 2, 3])
        self.assertEqual(parse_number_sequence('123'), [123])

    def test_canonical_spanish_compounds_accents_and_upper_limit(self):
        for text, target in (
            ('dieciséis', 16), ('veintidos', 22), ('VEINTITRÉS', 23),
            ('treinta y uno', 31), ('noventa y nueve', 99), ('cien', 100),
            ('ciento uno', 101), ('doscientos', 200), ('quinientos', 500),
            ('setecientos treinta y uno', 731), ('mil', 1000), ('mil uno', 1001),
            ('dos mil quinientos treinta y dos', 2532),
            ('nueve mil novecientos noventa y nueve', 9999), ('diez mil', 10000),
        ):
            with self.subTest(text=text):
                counter = VoiceCounter(mode='consecutive')
                counter.add(target - 1)
                self.assertTrue(counter.process(text).accepted)
                self.assertEqual(counter.value, target)
                self.assertEqual(counter.undo().count, target - 1)

    def test_greedy_compound_sequences_remain_separate_numbers(self):
        counter = VoiceCounter(mode='consecutive')
        counter.add(30)
        self.assertEqual(counter.process('treinta y uno treinta y dos treinta y tres').count, 33)
        self.assertEqual(counter.undo().count, 32)
        self.assertEqual(parse_number_sequence('mil uno mil dos'), [1001, 1002])

    def test_out_of_range_signs_decimals_and_conversation_do_not_count(self):
        counter = VoiceCounter(mode='consecutive')
        for text in ('10001', '-1', '+1', '1.5', '1,5', 'menos uno', 'ciento cero',
                     'diez mil uno', 'once mil', 'treinta y uno mil',
                     'uno y dos', 'vamos uno dos tres', 'cofre uno', 'más uno dos',
                     '1 dos 3', 'treinta y 1', 'deshacer uno'):
            with self.subTest(text=text):
                self.assertFalse(counter.process(text).accepted)
                self.assertEqual(counter.value, 0)
        counter.add(999)
        self.assertFalse(counter.process('once mil').accepted)
        self.assertEqual(counter.value, 999)

    def test_explicit_more_one_in_either_mode_and_undo(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                counter = VoiceCounter(mode=mode)
                self.assertEqual(counter.process('¡MÁS UNO!').count, 1)
                self.assertEqual(counter.process('mas uno').count, 2)
                self.assertEqual(counter.process('deshacer').count, 1)

    def test_changing_mode_preserves_history_confidence_and_seen_ids(self):
        counter = VoiceCounter()
        counter.process('cofre', 'already-seen')
        counter.set_mode('consecutive')
        self.assertEqual(counter.value, 1)
        self.assertFalse(counter.process('dos', 'already-seen').accepted)
        self.assertEqual(counter.process('dos').count, 2)
        counter.set_mode('words')
        self.assertEqual(counter.undo().count, 1)
        self.assertEqual(counter.undo().count, 0)

    def test_confidence_and_deduplication_still_apply_to_whole_sequences(self):
        counter = VoiceCounter(mode='consecutive')
        self.assertFalse(counter.process('uno dos tres', 'low', .3).accepted)
        self.assertFalse(counter.process('uno dos tres', 'low', 1).accepted)
        self.assertEqual(counter.value, 0)
        self.assertTrue(counter.process('uno dos tres', 'final', .8).accepted)
        self.assertFalse(counter.process('uno dos tres cuatro', 'final').accepted)
        self.assertEqual(counter.value, 3)

    def test_compact_grammar_contains_canonical_words_and_can_not_be_mutated_globally(self):
        words = grammar_phrases('words')
        numbers = grammar_phrases('consecutive')
        self.assertIn('cofre', words)
        self.assertIn('cofre', numbers)
        for token in ('uno', 'dieciséis', 'veintidós', 'treinta', 'y', 'cien', 'ciento',
                      'doscientos', 'mil', 'más uno', 'mas uno', 'deshacer', '[unk]'):
            self.assertIn(token, numbers)
        self.assertLess(len(numbers), 128)
        numbers.append('incorrecto')
        self.assertNotIn('incorrecto', grammar_phrases('consecutive'))

if __name__ == '__main__':
    unittest.main()
"""Tandas relativas de voz; contratos deterministas, sin micrófono ni métricas ASR."""
import unittest

from voice_commands import VoiceCounter, grammar_phrases, parse_number_sequence


class VoiceBatchTests(unittest.TestCase):
    def counter_at(self, value):
        counter = VoiceCounter(mode='consecutive')
        if value:
            counter.add(value)
        return counter

    def test_seven_plus_batch_three_then_undo_returns_to_seven(self):
        counter = self.counter_at(7)
        result = counter.process('uno dos tres', 'batch')
        self.assertTrue(result.accepted)
        self.assertEqual(result.action, 'add')
        self.assertEqual(result.count, 10)
        undone = counter.process('deshacer', 'undo-batch')
        self.assertTrue(undone.accepted)
        self.assertEqual(undone.count, 7)
        self.assertEqual(counter.undo().count, 0)

    def test_batch_four_adds_four_to_any_existing_total(self):
        for starting in (0, 7, 20):
            with self.subTest(starting=starting):
                counter = self.counter_at(starting)
                self.assertEqual(counter.process('uno dos tres cuatro').count, starting + 4)
                self.assertEqual(counter.undo().count, starting)

    def test_replayed_id_does_not_count_but_new_emission_of_same_batch_does(self):
        counter = self.counter_at(7)
        self.assertEqual(counter.process('uno dos tres', 'first').count, 10)
        self.assertFalse(counter.process('uno dos tres', 'first').accepted)
        self.assertEqual(counter.value, 10)
        self.assertEqual(counter.process('uno dos tres', 'second').count, 13)
        self.assertEqual(counter.undo().count, 10)
        self.assertEqual(counter.undo().count, 7)

    def test_distinct_calls_without_ids_can_repeat_the_same_batch(self):
        counter = self.counter_at(7)
        self.assertEqual(counter.process('uno dos tres').count, 10)
        self.assertEqual(counter.process('uno dos tres').count, 13)

    def test_adjacent_repeats_do_not_add_extra_units_to_a_batch(self):
        counter = self.counter_at(7)
        result = counter.process('uno uno dos dos tres tres')
        self.assertTrue(result.accepted)
        self.assertEqual(result.count, 10)
        self.assertEqual(counter.undo().count, 7)

    def test_repeated_one_alone_is_not_a_batch(self):
        counter = self.counter_at(7)
        self.assertFalse(counter.process('uno uno').accepted)
        self.assertEqual(counter.value, 7)
        empty = self.counter_at(0)
        self.assertEqual(empty.process('uno uno').count, 1)
        self.assertFalse(empty.process('uno uno').accepted)

    def test_gaps_and_backtracking_reject_the_entire_batch(self):
        for phrase in ('uno tres', 'uno dos cuatro', 'uno dos uno tres',
                       'uno dos tres dos', 'uno dos cero tres'):
            with self.subTest(phrase=phrase):
                counter = self.counter_at(7)
                self.assertFalse(counter.process(phrase).accepted)
                self.assertEqual(counter.value, 7)
                self.assertEqual(counter.undo().count, 0)

    def test_single_numbers_keep_the_previous_consecutive_rule(self):
        counter = self.counter_at(7)
        for phrase in ('uno', '7', 'siete', 'nueve'):
            with self.subTest(phrase=phrase):
                self.assertFalse(counter.process(phrase).accepted)
                self.assertEqual(counter.value, 7)
        self.assertEqual(counter.process('ocho').count, 8)
        self.assertFalse(counter.process('ocho').accepted)
        self.assertEqual(counter.process('9').count, 9)
        self.assertEqual(counter.undo().count, 8)
        self.assertEqual(counter.undo().count, 7)

    def test_first_single_one_counts_once_from_zero(self):
        counter = self.counter_at(0)
        self.assertEqual(counter.process('uno', 'first').count, 1)
        self.assertFalse(counter.process('uno', 'repeat').accepted)
        self.assertEqual(counter.process('dos').count, 2)
        self.assertEqual(counter.undo().count, 1)
        self.assertEqual(counter.undo().count, 0)

    def test_absolute_sequences_starting_above_one_still_undo_by_unit(self):
        counter = self.counter_at(7)
        self.assertEqual(counter.process('seis siete ocho nueve').count, 9)
        self.assertEqual(counter.undo().count, 8)
        self.assertEqual(counter.undo().count, 7)
        self.assertFalse(counter.process('siete ocho diez').accepted)
        self.assertEqual(counter.value, 7)

    def test_digits_and_colloquial_un_are_complete_batches(self):
        counter = self.counter_at(7)
        self.assertEqual(counter.process('1 2 3', 'digits').count, 10)
        self.assertEqual(counter.process('un dos tres', 'colloquial').count, 13)
        self.assertEqual(parse_number_sequence('un dos tres'), [1, 2, 3])
        self.assertIn('un', grammar_phrases('consecutive'))
        self.assertEqual(counter.undo().count, 10)

    def test_conversation_and_mixed_commands_never_extract_an_embedded_batch(self):
        counter = self.counter_at(7)
        for phrase in ('mira uno dos tres', 'uno dos tres gracias', 'cofre uno dos',
                       'deshacer uno dos', 'más uno dos', 'un dos tres cofres'):
            with self.subTest(phrase=phrase):
                self.assertFalse(counter.process(phrase).accepted)
                self.assertEqual(counter.value, 7)

    def test_low_confidence_replay_and_more_one_remain_safe(self):
        counter = self.counter_at(7)
        self.assertFalse(counter.process('uno dos tres', 'low', .3).accepted)
        self.assertFalse(counter.process('uno dos tres', 'low', 1).accepted)
        self.assertEqual(counter.value, 7)
        self.assertEqual(counter.process('uno dos tres', 'new', .8).count, 10)
        self.assertEqual(counter.process('más uno', 'plus').count, 11)
        self.assertFalse(counter.process('mas uno', 'plus').accepted)
        self.assertEqual(counter.undo().count, 10)
        self.assertEqual(counter.undo().count, 7)

    def test_words_mode_does_not_gain_number_batches(self):
        counter = VoiceCounter()
        self.assertFalse(counter.process('uno dos tres').accepted)
        self.assertFalse(counter.process('un dos tres').accepted)
        self.assertEqual(counter.value, 0)
        self.assertEqual(counter.process('cofre').count, 1)
        self.assertEqual(counter.process('más uno').count, 2)


if __name__ == '__main__':
    unittest.main()
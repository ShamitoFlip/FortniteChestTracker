"""Contratos de tandas hasta diez; no prueban velocidad ni precisión del micrófono."""
import unittest

from voice_commands import MAX_BATCH_SIZE, VoiceCounter, grammar_phrases


WORDS = ('uno', 'dos', 'tres', 'cuatro', 'cinco', 'seis', 'siete', 'ocho', 'nueve', 'diez', 'once')


def phrase(size, colloquial=False):
    words = list(WORDS[:size])
    if colloquial:
        words[0] = 'un'
    return ' '.join(words)


class FastVoiceBatchTests(unittest.TestCase):
    def counter_at(self, count):
        counter = VoiceCounter(mode='consecutive')
        if count:
            counter.add(count)
        return counter

    def test_limit_is_ten_and_each_complete_prefix_adds_its_size_then_undo(self):
        self.assertEqual(MAX_BATCH_SIZE, 10)
        self.assertEqual(VoiceCounter.MAX_BATCH_SIZE, 10)
        for size in range(2, 11):
            for colloquial in (False, True):
                with self.subTest(size=size, colloquial=colloquial):
                    counter = self.counter_at(7)
                    result = counter.process(phrase(size, colloquial))
                    self.assertTrue(result.accepted)
                    self.assertEqual(result.count, 7 + size)
                    self.assertEqual(counter.undo().count, 7)

    def test_batch_eleven_is_rejected_atomically_without_changing_history(self):
        counter = self.counter_at(7)
        counter.process('uno dos tres')
        self.assertEqual(counter.value, 10)
        self.assertFalse(counter.process(phrase(11)).accepted)
        self.assertEqual(counter.value, 10)
        self.assertEqual(counter.undo().count, 7)
        self.assertEqual(counter.undo().count, 0)
        for colloquial in (False, True):
            fresh = self.counter_at(7)
            self.assertFalse(fresh.process(phrase(11, colloquial)).accepted)
            self.assertEqual(fresh.value, 7)
            self.assertEqual(fresh.undo().count, 0)

    def test_limit_counts_unique_adjacent_steps_not_raw_repeated_tokens(self):
        counter = self.counter_at(7)
        repeated = ' '.join(word for word in WORDS[:10] for _ in range(2))
        self.assertEqual(counter.process(repeated).count, 17)
        self.assertEqual(counter.undo().count, 7)
        for invalid in ('uno dos cuatro', 'uno dos tres dos cuatro', 'uno tres'):
            self.assertFalse(counter.process(invalid).accepted)
            self.assertEqual(counter.value, 7)

    def test_ten_does_not_limit_total_or_valid_individual_numbers(self):
        counter = self.counter_at(10)
        self.assertEqual(counter.process('once').count, 11)
        self.assertEqual(counter.process(phrase(10)).count, 21)
        self.assertEqual(counter.undo().count, 11)
        maximum = self.counter_at(9999)
        self.assertEqual(maximum.process('diez mil').count, 10000)
        self.assertEqual(maximum.process('más uno').count, 10001)

    def test_long_absolute_sequence_above_one_is_not_a_relative_batch(self):
        counter = self.counter_at(10)
        words = 'once doce trece catorce quince dieciséis diecisiete dieciocho diecinueve veinte veintiuno'
        self.assertEqual(counter.process(words).count, 21)
        self.assertEqual(counter.undo().count, 20)

    def test_grammar_contains_both_complete_prefixes_and_existing_vocabulary(self):
        numbers = grammar_phrases('consecutive')
        for size in range(2, 11):
            self.assertIn(phrase(size), numbers)
            self.assertIn(phrase(size, True), numbers)
        self.assertNotIn(phrase(11), numbers)
        for previous in ('uno', 'un', 'once', 'treinta', 'mil', 'y', 'doscientos',
                         'más uno', 'mas uno', 'deshacer', 'reiniciar contador', '[unk]'):
            self.assertIn(previous, numbers)
        words = grammar_phrases('words')
        for previous in ('cofre', 'más uno', 'mas uno', 'deshacer', 'reiniciar contador', '[unk]'):
            self.assertIn(previous, words)
        self.assertNotIn('uno dos', words)
        self.assertEqual(len(numbers), len(set(numbers)))

    def test_confidence_and_same_emission_protection_are_unchanged(self):
        counter = self.counter_at(7)
        self.assertFalse(counter.process(phrase(5), 'low', .799999).accepted)
        self.assertFalse(counter.process(phrase(5), 'low', 1).accepted)
        self.assertEqual(counter.value, 7)
        self.assertEqual(counter.process(phrase(10), 'first', .8).count, 17)
        self.assertFalse(counter.process(phrase(10), 'first').accepted)
        self.assertEqual(counter.process(phrase(10), 'second').count, 27)
        self.assertEqual(counter.undo().count, 17)
        self.assertEqual(counter.undo().count, 7)

    def test_reset_command_remains_available_and_does_not_reset_deduplication(self):
        counter = self.counter_at(7)
        counter.process(phrase(5), 'batch')
        self.assertEqual(counter.process('reiniciar contador', 'reset').count, 0)
        self.assertFalse(counter.process(phrase(5), 'batch').accepted)
        self.assertFalse(counter.undo().accepted)
        self.assertEqual(counter.process(phrase(5), 'fresh').count, 5)


if __name__ == '__main__':
    unittest.main()
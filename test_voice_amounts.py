"""Una orden por frase: cofre +1 o más N relativo y reversible en ambos modos."""
import unittest
from voice_commands import VoiceCounter, grammar_phrases


class VoiceAmountTests(unittest.TestCase):
    def test_cofre_adds_one_in_both_modes_and_undo_reverts_one(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                counter = VoiceCounter(mode=mode)
                counter.add(7)
                result = counter.process('cofre', 'one')
                self.assertTrue(result.accepted)
                self.assertEqual((result.action, result.count), ('add', 8))
                self.assertEqual(counter.undo().count, 7)
                self.assertEqual(counter.mode, mode)

    def test_small_word_and_digit_amounts_in_both_modes(self):
        for mode in ('words', 'consecutive'):
            for phrase, amount in (('más uno', 1), ('mas un', 1), ('más un', 1),
                                   ('más dos', 2), ('mas tres', 3), ('más 1', 1),
                                   ('mas 2', 2), ('más 3', 3), ('  ¡MÁS TRES!  ', 3)):
                with self.subTest(mode=mode, phrase=phrase):
                    counter = VoiceCounter(mode=mode)
                    counter.add(10)
                    result = counter.process(phrase, 'amount')
                    self.assertTrue(result.accepted)
                    self.assertEqual(result.count, 10 + amount)
                    self.assertEqual(counter.undo().count, 10)

    def test_compound_and_upper_limit_amounts_are_relative(self):
        phrases = (('más treinta y tres', 33), ('mas 33', 33), ('más ciento uno', 101),
                   ('más mil uno', 1001), ('más diez mil', 10000), ('mas 10000', 10000))
        for mode in ('words', 'consecutive'):
            for phrase, amount in phrases:
                with self.subTest(mode=mode, phrase=phrase):
                    counter = VoiceCounter(mode=mode)
                    counter.add(7)
                    self.assertTrue(counter.process(phrase).accepted)
                    self.assertEqual(counter.value, 7 + amount)
                    self.assertEqual(counter.undo().count, 7)

    def test_zero_out_of_range_signs_and_decimals_never_change_total(self):
        phrases = ('más cero', 'mas 0', 'mas 10001', 'más once mil', 'más diez mil uno',
                   'mas -2', 'mas +2', 'mas −2', 'mas -dos', 'mas +dos', 'más menos uno',
                   'mas 1,5', 'más 1.5', 'mas .5', 'mas ,5', 'más . 5',
                   'mas １,５', 'mas 1e3', 'más 2 3', 'mas uno dos', 'más treinta y 3')
        for mode in ('words', 'consecutive'):
            for phrase in phrases:
                with self.subTest(mode=mode, phrase=phrase):
                    counter = VoiceCounter(mode=mode)
                    counter.add(9)
                    self.assertFalse(counter.process(phrase).accepted)
                    self.assertEqual(counter.value, 9)
                    self.assertEqual(counter.undo().count, 0)

    def test_conversation_negation_and_multiple_orders_are_rejected_atomically(self):
        phrases = ('no más dos', 'quiero más tres', 'mas un cofre', 'más dos cofres',
                   'más tres por favor', 'mas uno mas dos', 'más dos más tres',
                   'cofre cofre', 'cofre, cofre', 'cofre mas dos', 'más dos cofre',
                   'cofre dos', 'dos cofres', 'cofre guardar', 'más uno dos', 'mas', 'más')
        for mode in ('words', 'consecutive'):
            for phrase in phrases:
                with self.subTest(mode=mode, phrase=phrase):
                    counter = VoiceCounter(mode=mode)
                    counter.add(4)
                    self.assertFalse(counter.process(phrase).accepted)
                    self.assertEqual(counter.value, 4)
                    self.assertEqual(counter.undo().count, 0)

    def test_amount_is_one_atomic_undo_entry(self):
        counter = VoiceCounter(mode='consecutive')
        counter.add(7)
        self.assertEqual(counter.process('más treinta y tres', 'amount').count, 40)
        self.assertEqual(counter.process('deshacer', 'undo').count, 7)
        self.assertEqual(counter.undo().count, 0)
        self.assertFalse(counter.undo().accepted)

    def test_absolute_numbers_and_batches_keep_existing_rules(self):
        counter = VoiceCounter(mode='consecutive')
        counter.add(7)
        self.assertFalse(counter.process('diez').accepted)
        self.assertEqual(counter.process('más dos').count, 9)
        self.assertEqual(counter.process('diez').count, 10)
        self.assertEqual(counter.process('uno dos tres').count, 13)
        self.assertEqual(counter.undo().count, 10)
        self.assertEqual(counter.process('cofre').count, 11)
        self.assertEqual(counter.process('doce').count, 12)
        words = VoiceCounter(mode='words')
        self.assertFalse(words.process('uno dos tres').accepted)
        self.assertTrue(words.process('más tres').accepted)

    def test_confidence_and_emission_ids_still_apply_to_whole_amount(self):
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                counter = VoiceCounter(mode=mode)
                counter.add(5)
                self.assertFalse(counter.process('más tres', 'uncertain', .79).accepted)
                self.assertFalse(counter.process('más tres', 'uncertain', .99).accepted)
                self.assertEqual(counter.value, 5)
                self.assertTrue(counter.process('mas 3', 'confirmed', .8).accepted)
                self.assertFalse(counter.process('más dos', 'confirmed', .99).accepted)
                self.assertEqual(counter.value, 8)
                self.assertEqual(counter.undo().count, 5)
                self.assertFalse(counter.process('cofre', 'low-cofre', .2).accepted)
                self.assertEqual(counter.value, 5)

    def test_distinct_cofre_and_amount_emissions_can_repeat(self):
        counter = VoiceCounter(mode='consecutive')
        self.assertEqual(counter.process('cofre', 'one').count, 1)
        self.assertFalse(counter.process('cofre', 'one').accepted)
        self.assertEqual(counter.process('cofre', 'two').count, 2)
        self.assertEqual(counter.process('más dos', 'amount1').count, 4)
        self.assertEqual(counter.process('más dos', 'amount2').count, 6)
        self.assertEqual(counter.undo().count, 4)

    def test_guardar_open_and_reset_do_not_lose_their_actions(self):
        counter = VoiceCounter(mode='words')
        self.assertEqual(counter.process('más 33', 'amount').count, 33)
        self.assertEqual(counter.process('guardar', 'save').action, 'save')
        self.assertEqual(counter.process('ver Excel', 'open').action, 'open_report')
        self.assertEqual(counter.value, 33)
        self.assertEqual(counter.process('reiniciar contador', 'reset').count, 0)
        self.assertFalse(counter.undo().accepted)
        self.assertFalse(counter.process('más 33', 'amount').accepted)
        self.assertEqual(counter.process('cofre', 'new').count, 1)

    def test_grammar_has_numbers_cofre_and_short_amount_phrases_in_both_modes(self):
        words = ('uno', 'dos', 'tres', 'cuatro', 'cinco', 'seis', 'siete', 'ocho', 'nueve', 'diez')
        for mode in ('words', 'consecutive'):
            with self.subTest(mode=mode):
                phrases = grammar_phrases(mode)
                for token in ('cofre', 'un', 'treinta', 'y', 'ciento', 'mil', 'guardar', 'reiniciar contador'):
                    self.assertIn(token, phrases)
                for word in words:
                    self.assertIn(f'más {word}', phrases)
                    self.assertIn(f'mas {word}', phrases)
                self.assertIn('más un', phrases)
                self.assertEqual(len(phrases), len(set(phrases)))
                self.assertLess(len(phrases), 128)
                self.assertNotIn('cofre cofre', phrases)
                phrases.append('incorrecto')
                self.assertNotIn('incorrecto', grammar_phrases(mode))


if __name__ == '__main__':
    unittest.main()

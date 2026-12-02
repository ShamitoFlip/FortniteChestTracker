"""Prefijo alternativo explícito; nunca reconstruye una palabra no reconocida."""
import unittest
from voice_commands import VoiceCounter,grammar_phrases


class SumAliasesTests(unittest.TestCase):
    def test_sum_relative_in_both_modes_and_atomic_undo(self):
        for mode in ('words','consecutive'):
            for phrase,amount in (('sumar uno',1),('sumar dos',2),('sumar tres',3),('sumar un',1),('sumar treinta y tres',33),('sumar 5',5)):
                with self.subTest(mode=mode,phrase=phrase):
                    counter=VoiceCounter(mode=mode);counter.add(11)
                    self.assertEqual(counter.process(phrase).count,11+amount)
                    self.assertEqual(counter.undo().count,11)

    def test_invalid_amounts_and_conversation_do_not_count(self):
        for phrase in ('sumar cero','sumar -2','sumar 1,5','sumar uno dos','sumar dos sumar tres','no sumar dos','sumar un cofre','sumar dos gracias'):
            with self.subTest(phrase=phrase):
                counter=VoiceCounter(mode='consecutive');counter.add(7)
                self.assertFalse(counter.process(phrase).accepted)
                self.assertEqual(counter.value,7)

    def test_confidence_and_duplicate_ids_apply_to_sum_alias(self):
        counter=VoiceCounter()
        self.assertFalse(counter.process('sumar dos','low',.7).accepted)
        self.assertFalse(counter.process('sumar dos','low',1).accepted)
        self.assertEqual(counter.process('sumar dos','yes',.99).count,2)
        self.assertFalse(counter.process('sumar dos','yes',.99).accepted)
        self.assertEqual(counter.value,2)

    def test_short_sum_phrases_are_in_bounded_grammar(self):
        for mode in ('words','consecutive'):
            phrases=grammar_phrases(mode)
            self.assertIn('sumar dos',phrases)
            self.assertIn('sumar tres',phrases)
            self.assertLess(len(phrases),128)


if __name__=='__main__':unittest.main()

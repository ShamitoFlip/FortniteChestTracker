"""Diagnóstico útil y acotado sin exponer conversación ni sumar rechazos."""
import tkinter as tk
import unittest
from voice_commands import VoiceCounter
from voice_overlay import VoiceOverlay
from test_voice_overlay import FakeListener


class VoiceFeedbackTests(unittest.TestCase):
    def setUp(self):
        try:self.window=tk.Tk()
        except tk.TclError as exc:self.skipTest(str(exc))
        self.window.withdraw()
        self.counter=VoiceCounter(mode='consecutive')
        self.counter.add(2)
        self.listener=FakeListener()
        self.app=VoiceOverlay(self.window,self.counter,self.listener)
        self.app.toggle_listening()

    def tearDown(self):
        if hasattr(self,'app'):self.app.close()
        elif hasattr(self,'window'):self.window.destroy()

    def test_low_score_shows_heard_command_but_never_counts(self):
        self.listener.push(text='más dos',utterance_id='low',confidence=.73,word_diagnostics=[{'word':'más','confidence':.73},{'word':'dos','confidence':.99}])
        self.app.pump()
        self.assertEqual(self.counter.value,2)
        self.assertIn('Oído:',self.app.status_var.get())
        self.assertIn('Confianza',self.app.status_var.get())
        self.assertFalse(self.app.last_recognition['accepted'])
        self.assertIsNone(self.app.last_recognition['amount'])
        self.assertEqual(len(self.app.recognition_history),1)
        if self.app.compact_delta is not None:self.assertEqual(self.app.compact_delta.cget('text'),'?')

    def test_new_alias_counts_then_undo_reverts_whole_amount(self):
        self.listener.push(text='sumar tres',utterance_id='sum',confidence=.99)
        self.app.pump()
        self.assertEqual(self.counter.value,5)
        self.assertEqual(self.app.last_recognition['amount'],3)
        self.listener.push(text='deshacer',utterance_id='undo',confidence=.99)
        self.app.pump()
        self.assertEqual(self.counter.value,2)

    def test_history_is_bounded_and_never_keeps_free_conversation(self):
        secret='esta conversación privada no es una orden'
        self.listener.push(text=secret,utterance_id='private',confidence=.99)
        self.app.pump()
        self.assertNotIn(secret,self.app.status_var.get())
        self.assertNotIn(secret,repr(list(self.app.recognition_history)))
        for index in range(20):self.listener.push(text='cofre',utterance_id=f'cofre-{index}',confidence=.99)
        self.app.pump()
        self.assertEqual(len(self.app.recognition_history),12)
        self.assertEqual(self.counter.value,22)

    def test_partial_and_stale_events_do_not_enter_history(self):
        self.listener.push('partial',text='sumar dos',utterance_id='partial',confidence=.99)
        self.listener.push(text='sumar dos',utterance_id='stale',confidence=.99,generation=0)
        self.app.pump()
        self.assertEqual(len(self.app.recognition_history),0)
        self.assertEqual(self.counter.value,2)


if __name__=='__main__':unittest.main()

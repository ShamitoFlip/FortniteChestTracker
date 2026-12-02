"""Pruebas de transporte con dobles explícitos; no precisión acústica real."""
import json
from pathlib import Path
import tempfile
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from voice_microphone import decode_final,MicrophoneRecognizer

class DecodeTests(unittest.TestCase):
    def test_partial_never_emits_a_command(self):
        rec=SimpleNamespace(AcceptWaveform=lambda data:False,Result=lambda:self.fail('No leer resultado parcial'))
        self.assertIsNone(decode_final(rec,b'pcm'))

    def test_final_confidence_is_conservative_and_missing_confidence_is_zero(self):
        for payload,expected in [({'text':'cofre','result':[{'conf':.91}]},.91),
                                 ({'text':'deshacer','result':[{'conf':.95},{'conf':.75}]},.75),
                                 ({'text':'cofre'},0),({'text':'cofre','result':[{'conf':float('nan')}]},0)]:
            rec=SimpleNamespace(AcceptWaveform=lambda data:True,Result=lambda:json.dumps(payload))
            self.assertEqual(decode_final(rec,b'pcm')['confidence'],expected)

    def test_fast_series_with_one_uncertain_word_is_rejected_not_silently_counted(self):
        from voice_commands import VoiceCounter
        scores=[.99,.97,.95,.76,.98]
        payload={'text':'uno dos tres cuatro cinco','result':[{'conf':v} for v in scores]}
        rec=SimpleNamespace(AcceptWaveform=lambda data:True,Result=lambda:json.dumps(payload))
        decoded=decode_final(rec,b'pcm')
        self.assertEqual(decoded['word_count'],5)
        self.assertEqual(decoded['confidence'],.76)
        self.assertAlmostEqual(decoded['mean_confidence'],sum(scores)/5)
        counter=VoiceCounter(mode='consecutive')
        self.assertFalse(counter.process(decoded['text'],'final',decoded['confidence']).accepted)
        self.assertEqual(counter.value,0)

class LifecycleTests(unittest.TestCase):
    def test_worker_closes_stream_after_stop_and_does_not_save_audio(self):
        ready=Event();decoded=Event();closed=Event()
        class Recognizer:
            def SetWords(self,value):pass
            def AcceptWaveform(self,data):decoded.set();return True
            def Result(self):return json.dumps({'text':'cofre','result':[{'conf':.99}]})
        class Stream:
            def __init__(self,**kwargs):self.callback=kwargs['callback']
            def __enter__(self):self.callback(b'\0'*100,100,None,False);ready.set();return self
            def __exit__(self,*args):closed.set()
        sound=SimpleNamespace(query_devices=lambda *a:{'name':'fake unit microphone','default_samplerate':16000},
            check_input_settings=lambda **k:None,RawInputStream=Stream,PortAudioError=RuntimeError)
        vosk=SimpleNamespace(SetLogLevel=lambda level:None,Model=lambda path:object(),KaldiRecognizer=lambda *a:Recognizer())
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'am').mkdir();(root/'conf').mkdir()
            (root/'am/final.mdl').write_text('unit fixture, not a speech model');(root/'conf/model.conf').write_text('unit')
            before=set(root.rglob('*'));listener=MicrophoneRecognizer(root)
            with patch.dict('sys.modules',{'sounddevice':sound,'vosk':vosk}):
                try:
                    self.assertTrue(listener.start());self.assertTrue(ready.wait(2));self.assertTrue(decoded.wait(2))
                finally:listener.close()
                events=listener.poll()
            self.assertTrue(closed.is_set());self.assertFalse(listener._thread.is_alive())
            results=[e for e in events if e['kind']=='result']
            self.assertEqual(len(results),1);self.assertEqual(results[0]['text'],'cofre')
            self.assertEqual(results[0]['generation'],listener.generation)
            self.assertEqual(set(root.rglob('*')),before)

    def test_pending_speech_is_visible_but_pause_never_flushes_a_command(self):
        partial_ready=Event();closed=Event()
        class Recognizer:
            def SetWords(self,value):pass
            def AcceptWaveform(self,data):return False
            def PartialResult(self):
                partial_ready.set();return json.dumps({'partial':'uno dos tres cuatro cinco'})
            def FinalResult(self):raise AssertionError('No confirmar al pausar')
        class Stream:
            def __init__(self,**kwargs):self.callback=kwargs['callback']
            def __enter__(self):self.callback(b'\0'*100,100,None,False);return self
            def __exit__(self,*args):closed.set()
        sound=SimpleNamespace(query_devices=lambda *a:{'name':'unit microphone','default_samplerate':16000},
            check_input_settings=lambda **k:None,RawInputStream=Stream,PortAudioError=RuntimeError)
        vosk=SimpleNamespace(SetLogLevel=lambda value:None,Model=lambda path:object(),KaldiRecognizer=lambda *a:Recognizer())
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'am').mkdir();(root/'conf').mkdir()
            (root/'am/final.mdl').write_text('unit fixture');(root/'conf/model.conf').write_text('unit')
            listener=MicrophoneRecognizer(root,mode='consecutive')
            with patch.dict('sys.modules',{'sounddevice':sound,'vosk':vosk}):
                listener.start();self.assertTrue(partial_ready.wait(2));listener.close()
            events=listener.poll()
            self.assertTrue(any(e['kind']=='speech' for e in events))
            self.assertFalse(any(e['kind']=='result' for e in events))
            self.assertTrue(closed.is_set())

    def test_missing_model_reports_error_without_opening_microphone(self):
        sound=SimpleNamespace(query_devices=lambda *a:self.fail('No abrir micrófono'))
        with tempfile.TemporaryDirectory() as directory,patch.dict('sys.modules',{'sounddevice':sound,'vosk':SimpleNamespace()}):
            listener=MicrophoneRecognizer(directory);listener.start();listener.close()
            self.assertTrue(any(e['kind']=='error' for e in listener.poll()))

class AccentGrammarTests(unittest.TestCase):
    def test_both_mas_tokens_prefer_accented_form_without_duplicate_phrases(self):
        from voice_microphone import decoder_grammar
        model=SimpleNamespace(vosk_model_find_word=lambda word:19886 if word=='más' else 19884 if word=='mas' else 1)
        phrases=decoder_grammar(model,'consecutive')
        self.assertIn('más uno',phrases)
        self.assertIn('más dos',phrases)
        self.assertNotIn('mas uno',phrases)
        self.assertNotIn('mas dos',phrases)
        self.assertEqual(len(phrases),len(set(phrases)))

    def test_model_without_accented_token_keeps_plain_mas(self):
        from voice_microphone import decoder_grammar
        model=SimpleNamespace(vosk_model_find_word=lambda word:-1 if word=='más' else 1)
        phrases=decoder_grammar(model,'words')
        self.assertIn('mas uno',phrases)
        self.assertIn('mas tres',phrases)
        self.assertNotIn('más uno',phrases)
        self.assertEqual(len(phrases),len(set(phrases)))

    def test_canonicalization_does_not_change_decoder_confidence_or_counter_threshold(self):
        from voice_microphone import decoder_grammar
        from voice_commands import VoiceCounter
        model=SimpleNamespace(vosk_model_find_word=lambda word:1)
        for word in ('mas','más'):
            payload={'text':word+' tres','result':[{'word':word,'conf':.95},{'word':'tres','conf':.72}]}
            rec=SimpleNamespace(AcceptWaveform=lambda _:True,Result=lambda p=payload:json.dumps(p))
            decoded=decode_final(rec,b'fake-pcm')
            self.assertEqual(decoded['confidence'],.72)
            self.assertAlmostEqual(decoded['mean_confidence'],(.95+.72)/2)
            self.assertFalse(VoiceCounter().process(decoded['text'],confidence=decoded['confidence']).accepted)
        self.assertIn('más tres',decoder_grammar(model,'words'))

if __name__=='__main__':unittest.main()

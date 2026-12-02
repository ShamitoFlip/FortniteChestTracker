"""Vistas de diagnóstico sin texto libre, sin audio real y sin cambios de confianza."""
import json
from pathlib import Path
import tempfile
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from voice_commands import VoiceCounter
from voice_diagnostics import command_preview, word_diagnostics, OUTSIDE_VOCABULARY, OTHER_WORD
from voice_microphone import decode_final, MicrophoneRecognizer


class PreviewTests(unittest.TestCase):
    def test_command_words_numbers_and_sumar_are_normalized(self):
        pairs = (('¡MÁS TRES!', 'mas tres'), ('mas 33', 'mas 33'),
                 ('más treinta y tres', 'mas treinta y tres'), ('sumar dos', 'sumar dos'),
                 ('UNO DOS TRES', 'uno dos tres'), ('más diez mil', 'mas diez mil'),
                 ('abrir Excel', 'abrir excel'), ('ver ce ese uve', 'ver ce ese uve'),
                 ('reiniciar contador', 'reiniciar contador'), ('guardar', 'guardar'),
                 ('  cofre.  ', 'cofre'))
        for source, expected in pairs:
            with self.subTest(source=source):
                self.assertEqual(command_preview(source), expected)

    def test_any_unrelated_word_hides_the_entire_phrase(self):
        for text in ('mi nombre secreto', 'hola cofre', 'cofre después', 'más dos mañana',
                     'usuario privado guardar', 'contacto@example.com', '[unk]', 'cofre🎮'):
            with self.subTest(text=text):
                result = command_preview(text)
                self.assertEqual(result, OUTSIDE_VOCABULARY)
                self.assertNotEqual(result, text)

    def test_length_limits_empty_values_and_numeric_formats(self):
        for text in (None, 42, '', '   ', 'cofre ' * 17, 'doscientos ' * 10,
                     'mas 1,5', 'más -2', 'mas .5', 'mas 10001', 'mas 999999999999999999'):
            with self.subTest(text=text):
                self.assertEqual(command_preview(text), OUTSIDE_VOCABULARY)
        self.assertEqual(command_preview('mas 10000'), 'mas 10000')
        self.assertLessEqual(len(command_preview('uno dos tres cuatro cinco')), 100)

    def test_preview_does_not_authorize_a_command(self):
        self.assertEqual(command_preview('mas uno dos'), 'mas uno dos')
        self.assertFalse(VoiceCounter().process('mas uno dos').accepted)


class WordDiagnosticTests(unittest.TestCase):
    def test_only_command_words_and_valid_confidence_values_are_exposed(self):
        source = [{'word':'MÁS','conf':.95}, {'word':'tres','conf':.71},
                  {'word':'secreto','conf':.92}, {'word':'mi nombre','conf':.8},
                  {'word':'sumar','conf':True}, {'word':'33','conf':float('nan')},
                  {'word':'cofre','conf':1.1}, {'word':'guardar','conf':'0.9'}]
        result = word_diagnostics(source)
        self.assertEqual(result[0], {'word':'mas','confidence':.95})
        self.assertEqual(result[1], {'word':'tres','confidence':.71})
        self.assertEqual(result[2], {'word':OTHER_WORD,'confidence':.92})
        self.assertEqual(result[3]['word'], OTHER_WORD)
        self.assertNotIn('secreto', str(result))
        self.assertNotIn('mi nombre', str(result))
        self.assertTrue(all(entry['confidence']==0 for entry in result[4:]))

    def test_missing_malformed_and_large_word_lists_are_bounded(self):
        self.assertEqual(word_diagnostics(None), [])
        result = word_diagnostics([None, 'private', {'conf':.9}])
        self.assertEqual([entry['word'] for entry in result], [OTHER_WORD]*3)
        self.assertNotIn('private', str(result))
        result = word_diagnostics([{'word':'uno','conf':.99}]*30)
        self.assertEqual(len(result), 16)

    def test_decode_preserves_full_text_and_all_scores_while_diagnostics_are_sanitized(self):
        text = 'mas tres secreto'
        payload = {'text':text,'result':[{'word':'mas','conf':.99},
                   {'word':'tres','conf':.72},{'word':'secreto','conf':.95}]}
        recognizer = SimpleNamespace(AcceptWaveform=lambda _:True,Result=lambda:json.dumps(payload))
        result = decode_final(recognizer,b'fake-pcm')
        self.assertEqual(result['text'],text)
        self.assertEqual(result['confidence'],.72)
        self.assertAlmostEqual(result['mean_confidence'],(.99+.72+.95)/3)
        self.assertEqual(result['word_count'],3)
        self.assertEqual(result['word_diagnostics'][2]['word'],OTHER_WORD)
        self.assertNotIn('secreto',str(result['word_diagnostics']))
        self.assertEqual(command_preview(result['text']),OUTSIDE_VOCABULARY)
        self.assertFalse(VoiceCounter().process(result['text'],confidence=result['confidence']).accepted)

    def test_low_score_outside_visible_word_limit_still_rejects_final(self):
        words = [{'word':'uno','conf':.99}]*16+[{'word':'dos','conf':.1}]
        recognizer=SimpleNamespace(AcceptWaveform=lambda _:True,Result=lambda:json.dumps({'text':'uno','result':words}))
        result=decode_final(recognizer,b'fake-pcm')
        self.assertEqual(result['word_count'],17)
        self.assertEqual(len(result['word_diagnostics']),16)
        self.assertEqual(result['confidence'],.1)
        self.assertAlmostEqual(result['mean_confidence'],(16*.99+.1)/17)


class DeviceMetadataTests(unittest.TestCase):
    def test_unstarted_listener_has_no_active_device_metadata(self):
        listener = MicrophoneRecognizer('unused-path')
        self.assertIsNone(listener.device_name)
        self.assertIsNone(listener.sample_rate)
        listener.close()

    def test_worker_records_name_and_fallback_rate_without_opening_second_stream(self):
        ready = Event()
        closed = Event()
        streams = []
        queries = []
        class Recognizer:
            def SetWords(self,value):pass
            def AcceptWaveform(self,data):
                ready.set()
                return True
            def Result(self):
                return json.dumps({'text':'mas dos','result':[{'word':'mas','conf':.98},{'word':'dos','conf':.9}]})
        class Stream:
            def __init__(self,**kwargs):
                streams.append(kwargs)
                self.callback=kwargs['callback']
            def __enter__(self):
                self.callback(b'\0'*80,40,None,False)
                return self
            def __exit__(self,*args):closed.set()
        def query(*args):
            queries.append(args)
            return {'name':'Micrófono de prueba','default_samplerate':48000}
        sound=SimpleNamespace(query_devices=query,
            check_input_settings=lambda **kwargs:(_ for _ in ()).throw(RuntimeError('fallback')),
            RawInputStream=Stream,PortAudioError=RuntimeError)
        vosk=SimpleNamespace(SetLogLevel=lambda _:None,Model=lambda _:object(),KaldiRecognizer=lambda *args:Recognizer())
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'am').mkdir();(root/'conf').mkdir()
            (root/'am/final.mdl').write_text('unit fixture, not a speech model')
            (root/'conf/model.conf').write_text('unit')
            before=set(root.rglob('*'))
            listener=MicrophoneRecognizer(root)
            with patch.dict('sys.modules',{'sounddevice':sound,'vosk':vosk}):
                try:
                    listener.start()
                    self.assertTrue(ready.wait(2))
                finally:listener.close()
            self.assertEqual(listener.device_name,'Micrófono de prueba')
            self.assertEqual(listener.sample_rate,48000)
            self.assertEqual(len(streams),1)
            self.assertEqual(streams[0]['samplerate'],48000)
            self.assertEqual(len(queries),1)
            self.assertTrue(closed.is_set())
            self.assertFalse(listener._thread.is_alive())
            self.assertEqual(set(root.rglob('*')),before)


if __name__=='__main__':unittest.main()

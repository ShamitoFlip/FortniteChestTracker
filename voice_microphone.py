"""Micrófono local Vosk: solo resultados finales, colas acotadas y cierre explícito."""
import json
import math
import time
import unicodedata
from pathlib import Path
from queue import Queue,Empty,Full
from threading import Event,Thread
from uuid import uuid4
from voice_setup import model_ready
from voice_diagnostics import word_diagnostics


def decode_final(recognizer,data):
    # Las hipótesis parciales nunca producen incrementos del contador.
    if not recognizer.AcceptWaveform(data):return None
    payload=json.loads(recognizer.Result())
    text=payload.get('text','')
    words=payload.get('result',[])
    values=[word.get('conf') if isinstance(word,dict) else None for word in words] if isinstance(words,list) else []
    valid=bool(values) and all(type(v) in (int,float) and math.isfinite(v) and 0<=v<=1 for v in values)
    return {'text':text if isinstance(text,str) else '',
            'confidence':min(values) if valid else 0.,
            'mean_confidence':sum(values)/len(values) if valid else 0.,
            'word_count':len(words) if isinstance(words,list) else 0,
            'word_diagnostics':word_diagnostics(words)}


def decoder_grammar(model,mode):
    """Vocabulario compacto; adaptar acentos solo cuando el modelo conoce la variante."""
    from voice_commands import grammar_phrases
    phrases=grammar_phrases(mode)
    finder=getattr(model,'vosk_model_find_word',None)
    if finder is None:return phrases
    required=('cofre','deshacer') if mode=='words' else ('uno','dos','tres','cuatro','cinco','seis','siete','ocho','nueve','diez','deshacer')
    if any(finder(word)<0 for word in required):raise ValueError('El modelo no conoce los comandos necesarios')
    result=[]
    for phrase in phrases:
        if phrase=='[unk]':result.append(phrase);continue
        tokens=[]
        for word in phrase.split():
            variant=''.join(c for c in unicodedata.normalize('NFKD',word) if not unicodedata.combining(c))
            aliases = {'mas': ('más', 'mas'), 'boveda': ('bóveda', 'boveda')}.get(variant)
            if aliases is not None:
                canonical = next((candidate for candidate in aliases if finder(candidate) >= 0), None)
                if canonical is None:break
                tokens.append(canonical)
            elif finder(word)>=0:tokens.append(word)
            elif finder(variant)>=0:tokens.append(variant)
            else:break
        else:
            value=' '.join(tokens)
            if value not in result:result.append(value)
    return result


class MicrophoneRecognizer:
    def __init__(self,model_path,device=None,mode='words'):
        if mode not in ('words','consecutive'):raise ValueError('Modo de voz inválido')
        self.model_path=Path(model_path);self.device=device;self.mode=mode;self.generation=0
        self._events=Queue(maxsize=64);self._audio=Queue(maxsize=16)
        self._stop=Event();self._audio_lost=Event();self._event_lost=Event()
        self._thread=None;self._model=None
        self.audio_resets=0;self.queue_overflows=0;self.last_decode_ms=0.
        self.device_name=None;self.sample_rate=None

    def _emit(self,kind,generation,**details):
        try:self._events.put_nowait({'kind':kind,'generation':generation,**details})
        except Full:self._event_lost.set();self._stop.set()

    def start(self):
        if self._thread is not None and self._thread.is_alive():return False
        self.generation+=1;generation=self.generation
        self.audio_resets=0;self.queue_overflows=0;self.last_decode_ms=0.
        self.device_name=None;self.sample_rate=None
        self._stop.clear();self._audio_lost.clear();self._event_lost.clear()
        for queue in (self._events,self._audio):
            while True:
                try:queue.get_nowait()
                except Empty:break
        self._thread=Thread(target=self._run,args=(generation,self.mode),name='voice-microphone',daemon=True)
        self._thread.start();return True

    def stop(self):self._stop.set()

    def close(self):
        self.stop()
        if self._thread is not None:self._thread.join(timeout=3)

    def poll(self):
        events=[]
        if self._event_lost.is_set():
            self._event_lost.clear()
            events.append({'kind':'error','generation':self.generation,
                           'detail':'La interfaz se retrasó. Pulsa Escuchar de nuevo y comprueba el contador.'})
        while True:
            try:events.append(self._events.get_nowait())
            except Empty:return events

    def _run(self,generation,mode):
        try:
            import sounddevice as sd
            import vosk
            if not model_ready(self.model_path):raise ValueError('Falta preparar el modelo local de voz con voice_setup.py')
            self._emit('loading',generation,detail='Preparando voz local…')
            if self._model is None:
                vosk.SetLogLevel(-1);self._model=vosk.Model(str(self.model_path))
            if self._stop.is_set():return
            info=sd.query_devices(self.device,'input')
            rate=16000
            try:sd.check_input_settings(device=self.device,channels=1,dtype='int16',samplerate=rate)
            except sd.PortAudioError:rate=int(info['default_samplerate'])
            self.active_phrases=decoder_grammar(self._model,mode)
            recognizer=vosk.KaldiRecognizer(self._model,rate,json.dumps(self.active_phrases,ensure_ascii=False))
            recognizer.SetWords(True)
            speech_pending=False
            def callback(data,frames,timing,status):
                if self._stop.is_set():return
                if status:self._audio_lost.set()
                try:self._audio.put_nowait(bytes(data))
                except Full:
                    self.queue_overflows+=1
                    self._audio_lost.set()
            if self._stop.is_set():return
            with sd.RawInputStream(device=self.device,samplerate=rate,blocksize=max(1,round(rate*.2)),
                                   dtype='int16',channels=1,callback=callback):
                self.device_name=str(info['name']);self.sample_rate=rate
                self._emit('listening',generation,detail='Escuchando: '+str(info['name']))
                while not self._stop.is_set():
                    try:data=self._audio.get(timeout=.1)
                    except Empty:continue
                    if self._audio_lost.is_set():
                        self.audio_resets+=1
                        self._audio_lost.clear();recognizer.Reset()
                        if speech_pending:self._emit('speech_end',generation)
                        speech_pending=False
                        while True:
                            try:self._audio.get_nowait()
                            except Empty:break
                        self._emit('notice',generation,detail='Se perdió audio. Repite el último comando.')
                        continue
                    started=time.perf_counter()
                    result=decode_final(recognizer,data)
                    if result is None:
                        # Solo informar que hay voz. Nunca sumar hipótesis parciales.
                        partial=getattr(recognizer,'PartialResult',None)
                        if partial is not None and not speech_pending:
                            try:has_speech=bool(json.loads(partial()).get('partial'))
                            except (ValueError,TypeError):has_speech=False
                            if has_speech:
                                speech_pending=True
                                self._emit('speech',generation)
                    else:
                        self.last_decode_ms=(time.perf_counter()-started)*1000
                        if speech_pending:self._emit('speech_end',generation)
                        speech_pending=False
                        if result['text']:
                            self._emit('result',generation,utterance_id=uuid4().hex,**result)
        except Exception as exc:
            self._emit('error',generation,detail='No se pudo iniciar la voz: '+str(exc))
        finally:self._emit('stopped',generation,detail='Micrófono en pausa')

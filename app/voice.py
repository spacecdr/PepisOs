"""Offline Italian command grammar. PCM stays in bounded in-memory queues."""
import ctypes as C
from datetime import datetime
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time
import unicodedata
import uuid
import language

RUNTIME=Path('/opt/pepisos/voice-runtime')
DRIFT_ACTIVE=Path('/run/pepisos-drift-active')
COMMAND_CONFIDENCE=0.85
# Keep the speaker-output veto sensitive even when microphone acceptance is stricter.
PLAYBACK_VETO_CONFIDENCE=0.78
COMMANDS={
    'retro':('Retrogaming / Giochiamo',('retrogaming','retro gaming','retrò gaming','giochiamo'),{'home'}),
    'browser':('Chrome',('chrome',),{'home'}),
    # Use distinct Italian pronunciations: duplicate Vosk spellings split confidence.
    'iptv':('IPTV / TV',('tivù','ti vi','i pi tivù','i pi ti vi'),{'home'}),
    'cast':('AirPlay / Trasmetti schermo',('airplay','trasmetti schermo','trasmetti lo schermo'),{'home'}),
    'brightness_up':('Alza luminosità',('alza luminosità','alza la luminosità'),None),
    'brightness_down':('Abbassa luminosità',('abbassa luminosità','abbassa la luminosità'),None),
    'next':('Canale avanti',('canale avanti',),{'iptv'}),
    'previous':('Canale indietro',('canale indietro',),{'iptv'}),
    'up':('Alza volume',('alza volume',),None),
    'down':('Abbassa volume',('abbassa volume',),None),
    'mute':('Muto',('muto',),None),
    'poweroff':('Spegni / Arresta',('spegni','arresta'),None),
    'suspend':('Sospendi',('sospendi',),None),
    'reboot':('Riavvia',('riavvia',),None),
    'exit':('Esci / Stop / Chiudi',('esci','stop','chiudi'),{'iptv','retro','browser','drift','cast','remote'}),
    'aliases':('Parole dei canali IPTV',(),{'home','iptv'}),
}
DESCRIPTIONS={
    "cast": "Apre Ricezione dalla console per ricevere audio e video da un altro dispositivo.",
    "retro": "Apre la sala giochi dalla console.",
    "browser": "Apre il browser dalla console.",
    "iptv": "Dalla console, con Internet disponibile, pronuncia «Pepis tivù» o «Pepis tivì».",
    "mute": "Ripeti il comando per riattivare l’audio.",
    "poweroff": "Spegne completamente il computer.",
    "suspend": "Mette in pausa il computer. Al risveglio ritrovi la sessione.",
    "reboot": "Riavvia il computer e ricarica PepisOs.",
    "exit": "Chiude la sessione Desktop remoto o torna alla console da un’app o da Deriva.",
    "aliases": "Apre il canale associato alla frase dalla console o da IPTV."
}
ENGLISH={
    'browser':('chrome',),'retro':('retro gaming',"let's play",'play games'),'iptv':('i p t v','watch tv','tv','t v'),
    'cast':('air play','cast screen'),'brightness_up':('brightness up',),'brightness_down':('brightness down',),
    'next':('next channel',),'previous':('previous channel',),'up':('volume up',),'down':('volume down',),
    'mute':('mute',),'poweroff':('shut down','power off'),'suspend':('sleep',),'reboot':('restart',),'exit':('exit','stop','close'),'aliases':(),
}
MODELS={'it':'vosk-model-small-it-0.22','en':'vosk-model-small-en-us-0.15'}
RESERVED={'air play','iptv','ip tv','i pi ti vu','ti vu','tivvù'} | {p for phrases in ENGLISH.values() for p in phrases} | {p for _,phrases,_ in COMMANDS.values() for p in phrases}

def normalize(text):
    return ' '.join(unicodedata.normalize('NFC',text).lower().split())

WAKE_WORD='pepis'

def alias_phrase(text):
    return normalize(text).removeprefix(WAKE_WORD+' ')

def context():
    for name,file in [('iptv','pepisos-iptv.sock'),('retro','pepisos-retro.json'),
                      ('browser','pepisos-browser.json'),('cast','pepisos-cast.json'),
                      ('remote','pepisos-remote'),('other','pepisos-terminal')]:
        if (Path('/run')/file).exists():return name
    return 'home'

def speech_context():
    app=context()
    return 'drift' if app=='home' and DRIFT_ACTIVE.exists() else app

class SpeechResampler:
    """Keep the internal codec at 48 kHz, as required for simultaneous playback."""
    def __init__(self):
        self.lib=C.CDLL('libspeexdsp.so.1')
        p=C.c_void_p;u=C.c_uint32
        self.lib.speex_resampler_init.argtypes=[u,u,u,C.c_int,C.POINTER(C.c_int)]
        self.lib.speex_resampler_init.restype=p
        self.lib.speex_resampler_process_int.argtypes=[p,u,p,C.POINTER(u),p,C.POINTER(u)]
        self.lib.speex_resampler_destroy.argtypes=[p]
        error=C.c_int()
        self.handle=self.lib.speex_resampler_init(1,48000,16000,4,C.byref(error))
        if not self.handle:raise RuntimeError('Conversione audio non disponibile')
    def convert(self,data):
        n=C.c_uint32(len(data)//2);size=C.c_uint32(n.value//3+8)
        out=C.create_string_buffer(2*size.value)
        if self.lib.speex_resampler_process_int(self.handle,0,data,C.byref(n),out,C.byref(size)):return b''
        return out.raw[:2*size.value]
    def close(self):
        self.lib.speex_resampler_destroy(self.handle)

class Model:
    def __init__(self,code):
        self.lib=C.CDLL(str(RUNTIME/'libvosk.so'))
        pointer=C.c_void_p
        char=C.c_char_p
        for name,result,args in [
            ('vosk_set_log_level',None,[C.c_int]),('vosk_model_new',pointer,[char]),
            ('vosk_model_find_word',C.c_int,[pointer,char]),('vosk_recognizer_new_grm',pointer,[pointer,C.c_float,char]),
            ('vosk_recognizer_set_words',None,[pointer,C.c_int]),('vosk_recognizer_free',None,[pointer]),
            ('vosk_recognizer_accept_waveform',C.c_int,[pointer,char,C.c_int]),
            ('vosk_recognizer_result',char,[pointer])]:
            fn=getattr(self.lib,name);fn.argtypes=args;fn.restype=result
        self.lib.vosk_set_log_level(-1)
        self.model=self.lib.vosk_model_new(os.fsencode(RUNTIME/MODELS[code]))
        if not self.model:raise RuntimeError('Modello vocale non disponibile')
    def knows(self,phrase):
        return all(self.lib.vosk_model_find_word(self.model,w.encode())>=0 for w in phrase.split())

class RecognitionLog:
    """One writer, two bounded JSON-lines files on persistent storage."""
    limit = 1024 * 1024

    def __init__(self, path):
        self.path = path
        self.boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()

    def write(self, event, outcome, durable=False):
        row = dict(event, esito=outcome, avvio=self.boot)
        line = json.dumps(row, ensure_ascii=False, separators=(',', ':'))+'\n'
        try:
            if self.path.exists() and self.path.stat().st_size >= self.limit:
                self.path.replace(self.path.with_suffix('.log.1'))
            fd = os.open(self.path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
            with os.fdopen(fd, 'a', encoding='utf-8') as stream:
                stream.write(line)
                if durable:
                    stream.flush()
                    os.fsync(stream.fileno())
            if durable:
                directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:os.fsync(directory)
                finally:os.close(directory)
        except OSError as error:
            print('Registro voce:', error, line.rstrip(), flush=True)


class Decoder:
    def __init__(self,model,phrases):
        self.lib=model.lib
        # Both shipped dictionaries lack the proper name. Use their phonetic
        # spelling only inside the decoder; commands and logs use "pepis".
        self.prefix=WAKE_WORD if model.knows(WAKE_WORD) else 'pep is'
        if not model.knows(self.prefix):raise RuntimeError('Pronuncia di Pepis non disponibile')
        commands=[p.removeprefix(WAKE_WORD+' ') for p in phrases]
        # Bare commands compete acoustically but never authorize an action.
        utterances=[self.prefix+' '+p for p in commands]+commands

        grammar=json.dumps([*utterances,'[unk]'],ensure_ascii=False).encode()
        self.rec=self.lib.vosk_recognizer_new_grm(model.model,16000,grammar)
        if not self.rec:raise RuntimeError('Grammatica vocale non disponibile')
        self.lib.vosk_recognizer_set_words(self.rec,1)
    def feed(self,pcm):
        if self.lib.vosk_recognizer_accept_waveform(self.rec,pcm,len(pcm))==1:
            result=json.loads(self.lib.vosk_recognizer_result(self.rec))
            words=result.get('result',[])
            if words and result.get('text'):
                text=result['text']
                if text.startswith(self.prefix+' '):
                    text=WAKE_WORD+' '+text[len(self.prefix)+1:]
                return text, min(w['conf'] for w in words)
        return None
    def close(self):
        if self.rec:self.lib.vosk_recognizer_free(self.rec);self.rec=None

def command_options(config):
    options={key:bool(config.get(key,True)) for key in COMMANDS}
    # A previous opt-out takes precedence when two independent switches become one.
    for key,old in (('retro','games'),('exit','stop')):
        if old in config:options[key]=options[key] and bool(config[old])
    return options

class Voice:
    def __init__(self,store,dispatch,publish):
        self.store=store;self.dispatch=dispatch;self.publish=publish
        self.path=Path('/var/lib/pepisos/voice.json')
        self.log=RecognitionLog(self.path.with_name('voice-events.log'))
        try:config=json.loads(self.path.read_text())
        except (ValueError,OSError):config={}
        self.options=command_options(config)
        self.enabled=bool(config.get('enabled',True))
        store.prune_voice_aliases()
        self.aliases={}
        self.lock=threading.RLock();self.model_lock=threading.Lock();self.models={}
        self.pcm=queue.Queue(maxsize=24);self.version=0;self.status='Avvio';self.last='';self.last_pcm=0
    def load(self):
        with self.model_lock:
            code=language.selected()
            if code not in self.models:self.models[code]=Model(code)
            return self.models[code]
    def sync_aliases(self):
        rows=self.store.alias_rows()
        aliases={alias_phrase(r['phrase']):r['id'] for r in rows if r['enabled'] and alias_phrase(r['phrase']) not in RESERVED}
        if aliases!=self.aliases:
            self.aliases=aliases;self.version+=1
        return rows
    def snapshot(self):
        with self.lock:
            channels={}
            for row in self.sync_aliases():
                entry=channels.setdefault(row['id'],{k:row[k] for k in ('id','name','bouquet','enabled')})
                entry.setdefault('phrases',[]).append(row['phrase'])
            return dict(enabled=self.enabled,options=dict(self.options),labels={k:('Sleep' if k=='suspend' and language.selected()=='en' else v[0]) for k,v in COMMANDS.items()},
                        descriptions=DESCRIPTIONS,aliases=sorted(self.aliases),channels=list(channels.values()),status=self.status,last=self.last)
    def configure(self,data):
        action=data.get('action')
        with self.lock:
            if action in ('set','toggle'):
                key=data.get('key')
                if key!='enabled' and key not in COMMANDS:raise ValueError('Comando sconosciuto')
                val=data.get('value') if action=='set' else not (self.enabled if key=='enabled' else self.options[key])
                if type(val) is not bool:raise ValueError('Valore non valido')
                cfg={**self.options,'enabled':self.enabled,key:val}
                from ota_common import atomic
                atomic(self.path,cfg)
                self.enabled=cfg.pop('enabled');self.options=cfg
            elif action=='bind':
                cid=data.get('channel')
                if not isinstance(cid,str) or not re.fullmatch('[0-9a-f]{32}',cid):
                    raise ValueError('Seleziona un canale dai risultati')
                raw=data.get('phrase')
                if not isinstance(raw,str):raise ValueError('Inserisci almeno una parola o frase')
                phrases=list(dict.fromkeys(alias_phrase(item) for item in raw.split(',')))
                for phrase in phrases:
                    if not re.fullmatch(r"[a-zàèéìòù]+(?:[ '][a-zàèéìòù]+){0,4}",phrase) or len(phrase)>55 or phrase in RESERVED or WAKE_WORD in phrase.split():
                        raise ValueError('Ogni frase deve contenere da una a cinque parole ed essere diversa dai comandi')
                    if not self.load().knows(phrase):raise ValueError(f'«{phrase}» contiene una parola assente dal dizionario della lingua selezionata')
                self.store.add_aliases(cid,phrases)
            elif action=='remove':
                self.store.remove_alias(normalize(str(data.get('phrase',''))))
            else:raise ValueError('Operazione vocale sconosciuta')
            self.version+=1;self.publish(voice_enabled=self.enabled)
            return self.snapshot()
    def grammar(self,app):
        with self.lock:
            contexts={'home','drift'} if app=='drift' else {app}
            result={phrase:key for key,(_,phrases,apps) in COMMANDS.items() if self.options[key] and (apps is None or contexts & apps) for phrase in (ENGLISH[key] if language.selected()=='en' else phrases)}
            if contexts & COMMANDS['aliases'][2] and self.options['aliases']:
                result.update({k:'tune:'+cid for k,cid in self.aliases.items()})
            return {WAKE_WORD+' '+phrase:action for phrase,action in result.items()}
    def offer(self,pcm):
        if self.enabled:
            self.last_pcm=time.monotonic()
            try:self.pcm.put_nowait((time.monotonic(),self.version,pcm))
            except queue.Full:pass
    def run(self):
        self.publish(voice_enabled=self.enabled)
        while True:
            try:self.listen()
            except Exception as exc:
                self.status='Riconoscimento in attesa';print('Voce:',type(exc).__name__,flush=True);time.sleep(2)
    def listen(self):
        check_aliases=0;mic=reference=monitor=None;key=None;pending=[];heard={};last_action={};retry=0
        try:
            while True:
                now=time.monotonic()
                if now>=check_aliases:
                    with self.lock:self.sync_aliases()
                    check_aliases=now+3
                app=speech_context();new=(app,self.version,self.enabled,language.selected())
                if new!=key:
                    for decoder in (mic,reference):
                        if decoder:decoder.close()
                    mic=reference=None
                    if monitor:
                        monitor.terminate();monitor.wait();monitor.stdout.close();monitor=None
                    for _,event in pending:self.log.write(event,'scartato: contesto cambiato')
                    pending.clear();heard.clear();retry=0
                    phrases=self.grammar(app) if self.enabled else {}
                    if phrases:mic=Decoder(self.load(),phrases)
                    key=new
                self.status='Disattivato' if not self.enabled else ('In ascolto' if now-self.last_pcm<3 else 'In attesa del microfono') if mic else 'Nessun comando attivo'
                if mic and app in ('retro','iptv','browser','cast','remote') and not monitor and now>=retry:
                    # Decode the output monitor separately to reject commands actually spoken by the TV.
                    monitor=subprocess.Popen(['parec','--server=unix:/run/pepisos-audio/native','--device=@DEFAULT_MONITOR@','--raw','--format=s16le','--rate=16000','--channels=1','--latency-msec=60'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
                    os.set_blocking(monitor.stdout.fileno(),False)
                    if reference:reference.close()
                    reference=Decoder(self.load(),phrases)
                if monitor:
                    while True:
                        try:b=os.read(monitor.stdout.fileno(),8192)
                        except BlockingIOError:break
                        if not b:
                            monitor.wait();monitor.stdout.close();monitor=None;retry=now+3;break
                        result=reference.feed(b)
                        if result and result[1]>=PLAYBACK_VETO_CONFIDENCE and result[0] in phrases:
                            heard[phrases[result[0]]]=now
                try:stamp,version,pcm=self.pcm.get(timeout=.05)
                except queue.Empty:pcm=None
                if mic and pcm and version==key[1] and now-stamp<.65:
                    result=mic.feed(pcm)
                    if result:
                        word,confidence=result
                        action=phrases.get(word)
                        event=dict(id=uuid.uuid4().hex, ora=datetime.now().astimezone().isoformat(timespec='milliseconds'),
                                   frase=word, confidenza=round(confidence,3), app=app, comando=action)
                        if confidence<COMMAND_CONFIDENCE:self.log.write(event,'scartato: bassa confidenza')
                        elif action is None:self.log.write(event,'scartato: nessun comando')
                        else:pending.append((now,event))
                while pending and now-pending[0][0]>=(.55 if monitor else 0):
                    stamp,event=pending.pop(0)
                    action=event['comando']
                    if abs(stamp-heard.get(action,-100))<1.6:
                        self.log.write(event,'scartato: audio in riproduzione')
                    elif now-last_action.get(action,-100)<.7:
                        self.log.write(event,'scartato: ripetizione')
                    elif not self.enabled or self.version!=key[1] or speech_context()!=app or now-self.last_pcm>2:
                        self.log.write(event,'scartato: contesto cambiato o audio scaduto')
                    else:
                        power=action in ('poweroff','reboot','suspend')
                        if power:self.log.write(event,'richiesta vocale confermata',durable=True)
                        try:accepted=self.dispatch(action,app)
                        except Exception:
                            self.log.write(event,'errore di invio',durable=power)
                            raise
                        self.log.write(event,'comando inoltrato' if accepted else 'comando rifiutato',durable=power)
                        if accepted:
                            self.last=event['frase'];last_action[action]=now
        finally:
            for decoder in (mic,reference):
                if decoder:decoder.close()
            if monitor:
                monitor.terminate();monitor.wait();monitor.stdout.close()

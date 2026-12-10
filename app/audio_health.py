"""Recover a stalled internal ALSA clock only when an audio stream is waiting."""
import os,pathlib,re,signal,time
class Monitor:
 def __init__(self):self.pointer=None;self.changed=0;self.recovered=0
 def check(self,sinks,streams,pulse):
  now=time.monotonic();sink=next((s for s in sinks if s['name']=='pepisos_internal'),None)
  waiting=sink and sink.get('state')=='RUNNING' and any(s.get('sink')==sink['index'] and not s.get('corked') and s.get('buffer_latency_usec',0)>0 for s in streams)
  if not waiting:self.pointer=None;self.changed=now;return
  try:
   status=pathlib.Path('/proc/asound/card0/pcm0p/sub0/status').read_text();m=re.search(r'hw_ptr\s*:\s*(\d+)',status)
   if not m or 'state: RUNNING' not in status:self.pointer=None;return
   pointer=int(m[1])
  except OSError:return
  if pointer!=self.pointer:self.pointer=pointer;self.changed=now;return
  if now-self.changed<8 or now-self.recovered<30:return
  self.recovered=now;self.changed=now
  # Only stop our own local meter; never another application's capture.
  for p in pathlib.Path('/proc').glob('[0-9]*'):
   try:
    if (p/'comm').read_text().strip()=='arecord' and int((p/'stat').read_text().split()[3])==os.getpid():os.kill(int(p.name),signal.SIGTERM)
   except (OSError,ValueError):pass
  first=pulse('suspend-sink','pepisos_internal','1')[0]
  second=pulse('suspend-sink','pepisos_internal','0')[0]
  print('Audio: ripristino clock interno bloccato',first,second,flush=True)

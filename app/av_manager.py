"""Appliance Bluetooth agent and shared audio routing, without a desktop session."""
import copy,json,os,pathlib,re,subprocess,threading,time
from audio_health import Monitor
SERVER='unix:/run/pepisos-audio/native'
def pulse(*args):
 try:
  p=subprocess.run(['pactl',*map(str,args)],capture_output=True,text=True,timeout=4,env={**os.environ,'PULSE_SERVER':SERVER,'LC_ALL':'C'})
  return p.returncode,p.stdout.strip()
 except (OSError,subprocess.TimeoutExpired):return 1,''
def watch_lines(command,callback,reconnect,env=None):
 # Reconnect after a daemon restart; stdbuf also flushes output when piped.
 while True:
  try:
   with subprocess.Popen(['stdbuf','-oL',*command],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                         text=True,errors='replace',env={**os.environ,'LC_ALL':'C',**(env or {})}) as process:
    reconnect()
    for line in process.stdout:callback(line.rstrip())
  except OSError:pass
  time.sleep(3)

def pulse_json(kind):
 code,text=pulse('-f','json','list',kind)
 try:return json.loads(text) if code==0 else []
 except ValueError:return []
# Serialize physical volume changes with the very short sleep-warning pulses.
# No change to saved settings, default sink, or application stream volumes.
from contextlib import contextmanager
from ota_common import locked
AUDIO_GATE=pathlib.Path('/run/pepisos-warning-audio.lock')

@contextmanager
def warning_output():
 with locked(AUDIO_GATE):
  target=pulse('get-default-sink')[1]
  sink=next((s for s in pulse_json('sinks') if s.get('name')==target),None)
  if not sink:
   yield None
   return
  levels=[str(ch['value']) for ch in sink.get('volume',{}).values()]
  silent=levels and all(int(v)==0 for v in levels)
  if not sink.get('mute') and not silent:
   yield target
   return
  muted=[]
  raised=unmuted=False
  try:
   # Isolate existing playback before opening the hardware mute switch.
   status,raw=pulse('-f','json','list','sink-inputs')
   if status:
    yield None
    return
   for stream in json.loads(raw):
    if stream['sink']!=sink['index'] or stream['mute']:continue
    index=stream['index']
    if pulse('set-sink-input-mute',index,1)[0]:
     yield None
     return
    muted.append(index)
   if silent:
    raised=pulse('set-sink-volume',target,'50%')[0]==0
    if not raised:
     yield None
     return
   if sink.get('mute'):
    unmuted=pulse('set-sink-mute',target,0)[0]==0
    if not unmuted:
     yield None
     return
   yield target
  finally:
   if unmuted:pulse('set-sink-mute',target,1)
   if raised:pulse('set-sink-volume',target,*levels)
   for index in muted:pulse('set-sink-input-mute',index,0)


def set_volume(volume,muted):
 with locked(AUDIO_GATE):return apply_volume(volume,muted)


def apply_volume(volume,muted):
 if pulse('get-default-sink')[0]:return False
 return pulse('set-sink-volume','@DEFAULT_SINK@',str(int(volume))+'%')[0]==0 and pulse('set-sink-mute','@DEFAULT_SINK@','1' if muted else '0')[0]==0
def display_inventory():
 result=[]
 for p in sorted(pathlib.Path('/sys/class/drm').glob('card*-*')):
  try:
   if (p/'status').read_text().strip()=='connected':
    result.append({'connector':p.name.split('-',1)[1],'modes':(p/'modes').read_text().splitlines()})
  except OSError:pass
 return result
def choose_sink(sinks,hdmi=False):
 """Connected A2DP > validated HDMI > internal; only real sinks are candidates."""
 bluetooth=[s for s in sinks if s['name'].startswith('bluez_sink.') and 'a2dp' in s['name']]
 if bluetooth:return bluetooth[-1]['name'],'bluetooth'
 if hdmi:
  for s in sinks:
   if s['name'].startswith('pepisos_hdmi_') or (s['name'].startswith('alsa_output.') and 'hdmi' in (s['name']+' '+str(s.get('active_port',''))).lower()):return s['name'],'hdmi'
 if any(s['name']=='pepisos_internal' for s in sinks):return 'pepisos_internal','internal'
 generic=[s for s in sinks if s['name'].startswith('alsa_output.')]
 for sink in generic:
  if 'hdmi' not in (sink['name']+' '+str(sink.get('active_port',''))).lower():return sink['name'],'internal'
 return None,'unavailable'
class Manager:
 def __init__(self,settings):
  self.settings=settings;self.lock=threading.RLock();self.state={'available':False,'powered':False,'busy':False,'scanning':False,'devices':[],'message':'Avvio Bluetooth…','prompt':None,'audio':{'kind':'internal','label':'Altoparlanti PepisOs'},'displays':[]}
  self.audio_health=Monitor()
  self.audio_changed=threading.Event();self.audio_changed.set();self.route_due=0.;self.streaming=False;self.route_key=None
  self.event_lock=threading.Lock();self.refresh_scheduled=False
  self.card_attempts={}
  self.fallback_modules={}
  self.audio_grace=time.monotonic()+10
  self.bus=None;self.pending=None;self.callbacks=None;self.last_route=None;self.last_volume=None;self.scan_generation=0;self.display_route=None;self.display_lock=threading.RLock();self.display_override=None
 def snapshot(self):
  with self.lock:return copy.deepcopy(self.state)
 def update(self,**values):
  with self.lock:self.state.update(values)
 def start(self):
  def pulse_event(line):
   if re.search(r' on (?:sink|sink-input|card|server)(?: #|$)',line):self.wake_audio()
  threading.Thread(target=watch_lines,args=(['pactl','subscribe'],pulse_event,self.audio_changed.set,{'PULSE_SERVER':SERVER}),daemon=True).start()
  threading.Thread(target=self.run,name='pepisos-av',daemon=True).start()
  threading.Thread(target=self.monitor_display,name='pepisos-display-route',daemon=True).start()
 def monitor_display(self):
  while True:
   try:self.route_display()
   except (RuntimeError,OSError,ValueError,subprocess.TimeoutExpired) as e:print('Display routing:',e,flush=True)
   time.sleep(2)
 def wake_audio(self):
  self.audio_changed.set()
  with self.event_lock:
   if not self.bus or not hasattr(self,'GLib') or self.refresh_scheduled:return
   self.refresh_scheduled=True
  self.GLib.timeout_add(100,self.refresh_event)
 def refresh_event(self):
  with self.event_lock:self.refresh_scheduled=False
  if self.audio_changed.is_set():self.refresh()
  return False
 def request(self,data):
  action=data.get('action');address=data.get('address','').upper()
  if action not in {'scan','pair','connect','disconnect','forget','confirm','pin','cancel'}:raise ValueError('Comando Bluetooth sconosciuto')
  if action in {'pair','connect','disconnect','forget'}:
   if not re.fullmatch(r'(?:[0-9A-F]{2}:){5}[0-9A-F]{2}',address):raise ValueError('Indirizzo Bluetooth non valido')
   if address not in {d['address'] for d in self.snapshot()['devices']}:raise ValueError('Dispositivo non rilevato: ripeti la scansione')
  if action=='pin' and not re.fullmatch(r'[0-9A-Za-z]{1,16}',str(data.get('pin',''))):raise ValueError('Codice non valido')
  if self.snapshot()['busy'] and action in {'scan','pair','connect','forget'}:raise ValueError('Attendi il completamento dell’operazione Bluetooth')
  if not self.bus:raise ValueError('Bluetooth non disponibile')
  if action in {'pin','confirm'}:
   prompt=self.snapshot().get('prompt') or {}
   if action=='pin' and prompt.get('kind')=='passkey' and (not str(data.get('pin','')).isdigit() or len(str(data['pin']))>6):raise ValueError('Inserisci un codice numerico di massimo sei cifre')
   if action=='confirm' and prompt.get('kind')!='confirm':raise ValueError('Nessuna conferma richiesta')
  if action in {'pair','connect','disconnect','forget'}:self.update(busy=True)
  self.GLib.idle_add(self.perform,action,address,data);return {'ok':True,'message':'Operazione Bluetooth richiesta.'}
 def run(self):
  import dbus,dbus.service
  from dbus.mainloop.glib import DBusGMainLoop
  from gi.repository import GLib
  self.dbus=dbus;self.GLib=GLib;DBusGMainLoop(set_as_default=True)
  manager=self
  class Rejected(dbus.DBusException):_dbus_error_name='org.bluez.Error.Rejected'
  class Agent(dbus.service.Object):
   def allowed(self,device):
    if str(device)!=manager.pending:raise Rejected('Abbinamento non richiesto dal pannello')
   @dbus.service.method('org.bluez.Agent1',in_signature='',out_signature='')
   def Release(self):pass
   @dbus.service.method('org.bluez.Agent1',in_signature='',out_signature='')
   def Cancel(self):manager.prompt_cancel()
   @dbus.service.method('org.bluez.Agent1',in_signature='o',out_signature='s',async_callbacks=('reply','error'))
   def RequestPinCode(self,device,reply,error):
    try:self.allowed(device);manager.prompt('pin',None,reply,error)
    except Rejected as e:error(e)
   @dbus.service.method('org.bluez.Agent1',in_signature='o',out_signature='u',async_callbacks=('reply','error'))
   def RequestPasskey(self,device,reply,error):
    try:self.allowed(device);manager.prompt('passkey',None,reply,error)
    except Rejected as e:error(e)
   @dbus.service.method('org.bluez.Agent1',in_signature='ou',out_signature='',async_callbacks=('reply','error'))
   def RequestConfirmation(self,device,passkey,reply,error):
    try:self.allowed(device);manager.prompt('confirm',f'{int(passkey):06}',reply,error)
    except Rejected as e:error(e)
   @dbus.service.method('org.bluez.Agent1',in_signature='o',out_signature='')
   def RequestAuthorization(self,device):self.allowed(device)
   @dbus.service.method('org.bluez.Agent1',in_signature='os',out_signature='')
   def AuthorizeService(self,device,uuid):
    props=dbus.Interface(manager.bus.get_object('org.bluez',device),'org.freedesktop.DBus.Properties')
    if not props.Get('org.bluez.Device1','Trusted'):self.allowed(device)
   @dbus.service.method('org.bluez.Agent1',in_signature='os',out_signature='')
   def DisplayPinCode(self,device,pincode):self.allowed(device);manager.update(prompt={'kind':'display','code':str(pincode)})
   @dbus.service.method('org.bluez.Agent1',in_signature='ouq',out_signature='')
   def DisplayPasskey(self,device,passkey,entered):self.allowed(device);manager.update(prompt={'kind':'display','code':f'{int(passkey):06}'})
  while True:
   try:
    self.bus=dbus.SystemBus(private=True);self.agent=Agent(self.bus,'/pepisos/agent')
    agent=dbus.Interface(self.bus.get_object('org.bluez','/org/bluez'),'org.bluez.AgentManager1');agent.RegisterAgent('/pepisos/agent','KeyboardDisplay');agent.RequestDefaultAgent('/pepisos/agent');break
   except Exception as e:
    if self.bus:
     try:self.bus.close()
     except Exception:pass
    self.bus=None;self.update(message='Bluetooth in attesa del servizio');time.sleep(3)
  self.update(message='Bluetooth pronto. Avvia la ricerca dei dispositivi.')
  self.GLib.timeout_add_seconds(2,self.refresh);self.refresh();GLib.MainLoop().run()
 def objects(self):return self.dbus.Interface(self.bus.get_object('org.bluez','/'),'org.freedesktop.DBus.ObjectManager').GetManagedObjects(timeout=3)
 def props(self,path):return self.dbus.Interface(self.bus.get_object('org.bluez',path),'org.freedesktop.DBus.Properties')
 def device_path(self,address):
  for path,interfaces in self.objects().items():
   if str(interfaces.get('org.bluez.Device1',{}).get('Address','')).upper()==address:return str(path)
  raise ValueError('Dispositivo non disponibile')
 def adapter(self):
  for path,interfaces in self.objects().items():
   if 'org.bluez.Adapter1' in interfaces:return str(path)
  raise ValueError('Adattatore Bluetooth non disponibile')
 def prompt(self,kind,code,reply,error):self.callbacks=(reply,error);self.update(prompt={'kind':kind,'code':code})
 def prompt_cancel(self):
  if self.callbacks:
   self.callbacks[1](self.dbus.exceptions.DBusException('Annullato',name='org.bluez.Error.Canceled'));self.callbacks=None
  self.update(prompt=None)
 def finish(self,message):
  self.callbacks=None;self.pending=None;self.update(busy=False,prompt=None,message=message);self.refresh()
 def failure(self,error):
  code=error.get_dbus_name() if hasattr(error,'get_dbus_name') else type(error).__name__
  labels={'org.bluez.Error.AuthenticationFailed':'Abbinamento non riuscito. Rimetti il dispositivo in modalità abbinamento.','org.bluez.Error.AuthenticationCanceled':'Abbinamento annullato.','org.bluez.Error.AuthenticationRejected':'Abbinamento rifiutato.','org.bluez.Error.ConnectionAttemptFailed':'Connessione non riuscita. Avvicina il dispositivo e riprova.','org.bluez.Error.NotReady':'Bluetooth non pronto. Riprova fra poco.'}
  self.finish(labels.get(code,'Operazione Bluetooth non riuscita. Verifica che il dispositivo sia acceso e disponibile.'))
 def perform(self,action,address,data):
  try:
   if action in {'confirm','pin'}:
    if not self.callbacks:raise ValueError('Nessuna conferma richiesta')
    reply,error=self.callbacks;prompt=self.snapshot()['prompt'];self.callbacks=None;self.update(prompt=None)
    if action=='confirm':
     if data.get('accept') is True:reply()
     else:error(self.dbus.exceptions.DBusException('Rifiutato',name='org.bluez.Error.Rejected'))
    elif prompt['kind']=='passkey':
     pin=str(data['pin'])
     if not pin.isdigit() or len(pin)>6:raise ValueError('Passkey richiesta: massimo sei cifre')
     reply(self.dbus.UInt32(int(pin)))
    else:reply(str(data['pin']))
    return False
   adapter=self.adapter();ad=self.dbus.Interface(self.bus.get_object('org.bluez',adapter),'org.bluez.Adapter1')
   self.props(adapter).Set('org.bluez.Adapter1','Powered',self.dbus.Boolean(True))
   if action=='scan':
    if self.snapshot()['scanning']:return False
    self.scan_generation+=1;generation=self.scan_generation
    ad.SetDiscoveryFilter(self.dbus.Dictionary({'Transport':self.dbus.String('auto'),'DuplicateData':self.dbus.Boolean(False)},signature='sv'));ad.StartDiscovery();self.update(scanning=True,message='Ricerca in corso: attiva la modalità abbinamento sulle cuffie.')
    def stop():
     if generation==self.scan_generation:
      try:ad.StopDiscovery()
      except Exception:pass
      self.update(scanning=False);self.refresh()
     return False
    self.GLib.timeout_add_seconds(25,stop);return False
   if action=='cancel':
    if self.pending:
     self.dbus.Interface(self.bus.get_object('org.bluez',self.pending),'org.bluez.Device1').CancelPairing(reply_handler=lambda:None,error_handler=lambda e:None)
    self.prompt_cancel();self.finish('Operazione annullata.');return False
   path=self.device_path(address);dev=self.dbus.Interface(self.bus.get_object('org.bluez',path),'org.bluez.Device1');self.pending=path;self.update(busy=True,message='Collegamento al dispositivo…')
   if action=='forget':ad.RemoveDevice(path,reply_handler=lambda:self.finish('Dispositivo dimenticato.'),error_handler=self.failure)
   elif action=='disconnect':dev.Disconnect(reply_handler=lambda:self.finish('Dispositivo scollegato. Audio sulle uscite disponibili.'),error_handler=self.failure)
   else:
    def connect():
     self.props(path).Set('org.bluez.Device1','Trusted',self.dbus.Boolean(True))
     dev.Connect(reply_handler=lambda:self.finish('Dispositivo collegato.'),error_handler=self.failure,timeout=30)
    if self.props(path).Get('org.bluez.Device1','Paired'):connect()
    else:
     self.update(message='Abbinamento in corso…');dev.Pair(reply_handler=connect,error_handler=self.failure,timeout=60)
  except Exception as e:self.failure(e)
  return False
 def refresh(self):
  try:
   devices=[];powered=False;available=False;scanning=False
   for path,interfaces in self.objects().items():
    if 'org.bluez.Adapter1' in interfaces:
     adapter=interfaces['org.bluez.Adapter1'];available=True;powered=bool(adapter.get('Powered'));scanning=bool(adapter.get('Discovering'))
     if not powered:self.props(path).Set('org.bluez.Adapter1','Powered',self.dbus.Boolean(True))
    if 'org.bluez.Device1' not in interfaces:continue
    d=interfaces['org.bluez.Device1'];uuids=[str(x).lower() for x in d.get('UUIDs',[])];audio=any(x.startswith(('0000110b','0000110a','00001108','0000111e')) for x in uuids)
    devices.append({'address':str(d['Address']),'name':str(d.get('Alias',d.get('Name',d['Address'])))[:100],'paired':bool(d.get('Paired')),'connected':bool(d.get('Connected')),'trusted':bool(d.get('Trusted')),'audio':audio,'battery':int(interfaces['org.bluez.Battery1']['Percentage']) if 'org.bluez.Battery1' in interfaces else None})
   devices.sort(key=lambda d:(not d['connected'],not d['paired'],not d['audio'],d['name'].lower()))
   self.update(available=available,powered=powered,scanning=scanning,devices=devices)
  except Exception as e:self.update(message='Bluetooth in aggiornamento.');devices=self.snapshot()['devices']
  try:
   displays=display_inventory()
   key=(tuple(d['address'] for d in devices if d['connected']),displays)
   now=time.monotonic()
   if self.audio_changed.is_set() or key!=self.route_key or now>=self.route_due or self.streaming:
    self.audio_changed.clear();self.route_audio(devices,displays)
    self.route_key=key;self.route_due=now+(30 if self.state['audio'].get('available') else 2)
  except Exception as e:print('Audio routing:',type(e).__name__,flush=True)
  return True
 def recover_playback_cards(self,cards,sinks):
  # Give Pulse/udev time to initialize before trying a missing ALSA card.
  if time.monotonic()<self.audio_grace:return
  def card_id(item):return str((item.get('properties') or {}).get('alsa.card',''))
  for idx,module in list(self.fallback_modules.items()):
   native=[s for s in sinks if card_id(s)==idx and str(s.get('owner_module'))!=module]
   fallback=[s for s in sinks if str(s.get('owner_module'))==module]
   if native and fallback:
    # Let the native profile take over if udev caught up. Keep live streams
    # attached and defer removal while a fallback capture source is in use.
    captures={s['index'] for s in pulse_json('sources') if str(s.get('owner_module'))==module}
    if any(s.get('source') in captures for s in pulse_json('source-outputs')):continue
    for stream in pulse_json('sink-inputs'):
     if any(s['index']==stream['sink'] for s in fallback):
      pulse('move-sink-input',stream['index'],native[0]['name'])
    if any(any(s['index']==t['sink'] for s in fallback) for t in pulse_json('sink-inputs')):continue
    if pulse('unload-module',module)[0]==0:self.fallback_modules.pop(idx)
   elif not any(str(c.get('owner_module'))==module for c in cards):
    self.fallback_modules.pop(idx)
  if any(s['name'].startswith(('alsa_output.','pepisos_internal')) for s in sinks):return
  managed={card_id(c) for c in cards+sinks}
  playback={p.parent.name[4:] for p in pathlib.Path('/proc/asound').glob('card[0-9]*/pcm*p')}
  for idx in set(self.card_attempts)-playback:self.card_attempts.pop(idx)
  for idx in playback-managed:
   attempts,due=self.card_attempts.get(idx,(0,0))
   if attempts<3 and time.monotonic()>=due:
    self.card_attempts[idx]=(attempts+1,time.monotonic()+15)
    status,module=pulse('load-module','module-alsa-card','device_id='+idx)
    if status==0 and module.isdigit():self.fallback_modules[idx]=module

 def route_audio(self,devices,displays):
  try:
   with locked(AUDIO_GATE,wait=False):self._route_audio(devices,displays)
  except BlockingIOError:self.audio_changed.set()

 def _route_audio(self,devices,displays):
  hdmi=any(d['connector'].startswith(('HDMI','DP-')) for d in displays)
  connected={d['address'].replace(':','_').lower() for d in devices if d['connected']}
  cards=pulse_json('cards')
  for card in cards:
   if not card['name'].startswith('bluez_card.') or not any(a in card['name'].lower() for a in connected):continue
   profiles=card.get('profiles',{});names=[n for n,p in profiles.items() if n.startswith('a2dp_sink') and p.get('available')!='no']
   if names and not str(card.get('active_profile','')).startswith('a2dp_sink'):
    pulse('set-card-profile',card['name'],'a2dp_sink' if 'a2dp_sink' in names else names[0])
  sinks=pulse_json('sinks')
  self.recover_playback_cards(cards,sinks)
  if hdmi and any(s['name']=='pepisos_internal' for s in sinks) and not any(s['name'].startswith('pepisos_hdmi_') for s in sinks):
   for dev in (5,6,7):
    p=subprocess.run(['amixer','-c','sofessx8336','cget',f'iface=PCM,name=ELD,device={dev}'],capture_output=True,text=True,timeout=2)
    values=re.search(r': values=([^\n]+)',p.stdout)
    valid=False
    if values:
     try:valid=any(int(v.strip(),16) if v.strip().lower().startswith('0x') else int(v.strip()) for v in values[1].split(','))
     except ValueError:pass
    if valid:
     pulse('load-module','module-alsa-sink',f'device=plughw:CARD=sofessx8336,DEV={dev}',f'sink_name=pepisos_hdmi_{dev}','rate=48000','channels=2');break
   sinks=pulse_json('sinks')
  # Do not route into a stale Bluetooth sink after BlueZ has disconnected.
  addresses={d['address'].replace(':','_') for d in devices if d['connected']}
  sinks=[s for s in sinks if not s['name'].startswith('bluez_sink.') or any(a.lower() in s['name'].lower() for a in addresses)]
  target,kind=choose_sink(sinks,hdmi)
  if target:
   actual=pulse('get-default-sink')[1]
   if target!=actual:pulse('set-default-sink',target)
   inputs=pulse_json('sink-inputs');self.streaming=any(not stream.get('corked') for stream in inputs);self.audio_health.check(sinks,inputs,pulse);target_index=next(s['index'] for s in sinks if s['name']==target)
   for stream in inputs:
    if stream['sink']!=target_index:pulse('move-sink-input',stream['index'],target)
   volume=(target,int(self.settings['volume']),bool(self.settings['muted']))
   applied=False
   if volume!=self.last_volume:
    if target=='pepisos_internal':subprocess.run(['amixer','-q','-M','-c','sofessx8336','sset','DAC','100%'],timeout=2)
    if apply_volume(volume[1],volume[2]):self.last_volume=volume;applied=True
   label=next((s.get('description',s['name']) for s in sinks if s['name']==target),target)
   if kind=='bluetooth':label=next((d['name'] for d in devices if d['connected'] and d['address'].replace(':','_').lower() in target.lower()),'Cuffie Bluetooth')
   elif kind=='hdmi':label='TV / monitor HDMI'
   else:label='Altoparlanti PepisOs'
   if target!=self.last_route:print('Audio output:',kind,flush=True);self.last_route=target
   selected=next(s for s in sinks if s['name']==target)
   levels=[ch.get('value') for ch in selected.get('volume',{}).values() if isinstance(ch.get('value'),int)]
   self.update(audio={'kind':kind,'label':label,'sink':target,'available':True,
                      'volume':volume[1] if applied else round(max(levels)*100/65536) if levels else None,
                      'muted':volume[2] if applied else selected.get('mute')})
  else:self.update(audio={'kind':'unavailable','label':'Audio in avvio','available':False})
  if not hdmi:
   for s in sinks:
    if s['name'].startswith('pepisos_hdmi_'):pulse('unload-module',s['owner_module'])
  self.update(displays=displays)
 def configure_display(self,connector,mode):
  with self.display_lock:
   self.display_override=(connector,mode) if connector else None
   return self._route_display()

 def route_display(self):
  with self.display_lock:return self._route_display()

 def _route_display(self):
  from display_session import SESSION
  try:session=json.loads(SESSION.read_text())
  except (OSError,ValueError):return
  def sway(*args):
   p=subprocess.run(['swaymsg','-s',session['SWAYSOCK'],'-r',*args],capture_output=True,text=True,timeout=3)
   if p.returncode:raise RuntimeError('Compositore non disponibile')
   return json.loads(p.stdout)
  outputs=sway('-t','get_outputs')
  # Disabled outputs may have an empty modes array until enabled. DRM still
  # reports which connectors have a monitor and the preferred EDID dimensions.
  connected={d['connector']:d['modes'] for d in display_inventory()}
  choices=[o for o in outputs if re.fullmatch(r'[A-Za-z0-9_-]+',o['name'])
           and (o['name'] in connected or o.get('modes') and not connected)]
  if not choices:self.update(display={});self.display_route=None;return
  choices.sort(key=lambda o:(0 if o['name'].startswith('HDMI') else 1 if o['name'].startswith('DP-') else 2,o['name']))
  target=choices[0];name=target['name']
  modes=target.get('modes') or []
  preferred=(connected.get(name) or [None])[0]
  dimensions=list(dict.fromkeys(f"{m['width']}x{m['height']}" for m in modes))
  configured=self.settings.get('graphics',{}).get('outputs',{}).get(name,'auto')
  if self.display_override and self.display_override[0]==name:configured=self.display_override[1]
  selected=configured if configured in dimensions else preferred
  matching=[m for m in modes if f"{m['width']}x{m['height']}"==selected]
  mode=next(iter(matching or modes),None)
  key=(name,tuple(o['name'] for o in choices),preferred,mode)
  current=target.get('current_mode') or {}
  if key!=self.display_route or not target.get('active') or (mode and any(current.get(k)!=mode[k] for k in ('width','height','refresh'))):
   mode_arg=f' mode {mode["width"]}x{mode["height"]}@{mode["refresh"]/1000:g}Hz' if mode else ''
   result=sway(f'output {name} enable{mode_arg} scale 1')
   if not all(r.get('success') for r in result):raise RuntimeError('Cambio modalità video non riuscito')
   if self.display_route is None or self.display_route[:2]!=key[:2]:
    result=sway(f'workspace number 1; move workspace to output {name}')
    if not all(r.get('success') for r in result):raise RuntimeError('Uscita video non disponibile')
    for output in choices:
     if output['name']!=name:sway(f'output {output["name"]} disable')
   self.display_route=key
   target=next((o for o in sway('-t','get_outputs') if o['name']==name and o.get('active')), {})
   current=target.get('current_mode') or {}
  actual=f"{current.get('width')}x{current.get('height')}"
  self.update(display={'connector':name,'external':name.startswith(('HDMI','DP-')),
                       'width':current.get('width'),'height':current.get('height'),'modes':dimensions,'preferred':preferred or (dimensions[0] if dimensions else None),
                       'refresh_hz':round(current.get('refresh',0)/1000,2),
                       'label':'TV / monitor esterno' if name.startswith(('HDMI','DP-')) else 'Schermo PepisOs'})
  return name,actual

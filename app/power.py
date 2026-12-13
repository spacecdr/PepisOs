"""Power controls and inactivity policy shared with the home screen."""
from ota_common import launch_marker
from ota_common import local_open
import json, subprocess, threading
from pathlib import Path
COMMANDS={'reboot':['systemctl','reboot'],'suspend':['systemctl','start','suspend.target'],'poweroff':['systemctl','start','poweroff.target','--job-mode=replace-irreversibly']}
RUNTIME=Path('/run')

def playback_protected():
 # Casting can carry audio without a window or any updating video frames.
 if (RUNTIME/'pepisos-remote').is_dir() or (RUNTIME/'pepisos-cast.json').exists() or any(launch_marker(app,RUNTIME).exists() for app in ('cast','iptv')):
  return True
 if not (RUNTIME/'pepisos-iptv.sock').exists():return False
 if (RUNTIME/'pepisos-iptv-playing').exists():return True
 try:return json.loads((RUNTIME/'pepisos-iptv.json').read_text())['playing'] is not False
 except (OSError,ValueError,TypeError,KeyError):return True

def request(action,source='Console'):
 if action not in COMMANDS:raise ValueError('Comando alimentazione sconosciuto')
 from instruments import record_event
 record_event('Alimentazione',source+' · '+{'reboot':'Riavvio richiesto','suspend':'Sospensione richiesta','poweroff':'Spegnimento richiesto'}[action])
 # Let the HTTP response reach the caller before networking is suspended.
 def execute():
  if source=='Inattività' and playback_protected():return
  subprocess.run(COMMANDS[action],timeout=120,check=False)
 timer=threading.Timer(1,execute);timer.daemon=True;timer.start()


def idle_options(value,saver):
 if not isinstance(value,dict) or value.get('action') not in ('ask','off','suspend','poweroff'):
  raise ValueError('Scegli una modalità di inattività')
 minutes=value.get('minutes')
 if type(minutes) is not int or not 1<=minutes<=1440:
  raise ValueError('Scegli un intervallo da 1 a 1440 minuti')
 if value['action']!='off' and saver['enabled'] and minutes<=saver['minutes']:
  raise ValueError('Il tempo di inattività deve superare quello di Deriva')
 return dict(action=value['action'],minutes=minutes)


class IdleMonitor:
 def __init__(self):
  import time
  self.last=time.monotonic()
  self.prompt=False
  self.lock=threading.Lock()

 def reset(self):
  import time
  with self.lock:
   self.last=time.monotonic()
   self.prompt=False

 def run(self,options):
  import os,select,time
  from pathlib import Path
  from evdev import InputDevice,list_devices,ecodes as E
  from voice import context
  import json
  from display_session import SESSION
  devices={};axes={};scan=0;dialog=None;previous=None;last_check=0;was_blocked=False
  while True:
   now=time.monotonic()
   if now>=scan:
    scan=now+4
    for path in set(list_devices())-devices.keys():
     try:devices[path]=InputDevice(path)
     except OSError:pass
   ready=select.select(list(devices.values()),[],[],.35)[0] if devices else []
   if not devices:time.sleep(.35)
   activity=False
   for device in ready:
    try:
     for event in device.read():
      if event.type==E.EV_ABS and event.code<=E.ABS_HAT3Y:
       key=(device.path,event.code)
       old=axes.setdefault(key,event.value)
       if abs(event.value-old)>=max(1,device.absinfo(event.code).flat or 1):
        activity=True;axes[key]=event.value
      if event.type==E.EV_KEY or (event.type==E.EV_REL and event.value) or (event.type==E.EV_ABS and event.code in (E.ABS_MT_TRACKING_ID,E.ABS_MT_POSITION_X,E.ABS_MT_POSITION_Y)):
       activity=True
    except OSError:
     devices.pop(device.path,None);device.close()
   if activity:
    with self.lock:self.last=time.monotonic()
   if now-last_check<.5:continue
   last_check=now
   ctx=context()
   # Protect active playback, casting and disk maintenance.
   blocked=playback_protected() or ctx=='other'
   try:blocked=blocked or Path('/sys/class/tty/tty0/active').read_text().strip()!='tty1'
   except OSError:pass
   from ota_common import GATE,locked
   try:
    with locked(GATE,exclusive=False,wait=False):pass
   except BlockingIOError:blocked=True
   cfg=options()
   if cfg!=previous or blocked or was_blocked or cfg['action']=='off':
    self.reset();previous=cfg
   was_blocked=blocked
   if dialog and (dialog.poll() is not None or not self.prompt or ctx=='home'):
    if dialog.poll() is None:dialog.terminate()
    dialog.wait();dialog=None;self.reset()
   with self.lock:
    if blocked or cfg['action']=='off' or self.prompt or now-self.last<cfg['minutes']*60:continue
    self.last=now
    if subprocess.run(['systemctl','is-active','--quiet','pepisos-clone.service','pepisos-installer.service']).returncode==0:continue
    if cfg['action']=='ask':self.prompt=True
   if cfg['action']!='ask':
    request(cfg['action'],'Inattività')
   elif ctx!='home':
    try:
     env={**os.environ,**json.loads(SESSION.read_text()),'GDK_BACKEND':'wayland'}
     dialog=subprocess.Popen(['/usr/bin/python3',__file__,'--idle-choice'],env=env)
    except (OSError,ValueError):self.reset()


def idle_dialog():
 import gi,json,urllib.request
 gi.require_version('Gtk','3.0')
 from gi.repository import Gtk
 import language
 dialog=Gtk.MessageDialog(text=language.tr('Inattività'),secondary_text=language.tr('Come vuoi proseguire?'))
 dialog.set_title('PepisOs');dialog.set_keep_above(True)
 for i,label in enumerate(('Continua','Sospendi','Spegni')):
  dialog.add_button(language.tr(label),i)
 dialog.set_default_response(0)
 result=dialog.run();dialog.destroy()
 if result in (1,2):
  data=json.dumps({'action':('suspend','poweroff')[result-1]}).encode()
  local_open(urllib.request.Request('http://127.0.0.1/api/power',data,{'Content-Type':'application/json'}),timeout=3).close()


if __name__=='__main__':
 idle_dialog()

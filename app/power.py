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

def request(action,source='Console',*,still_idle=None):
 if action not in COMMANDS:raise ValueError('Comando alimentazione sconosciuto')
 from instruments import record_event
 def execute():
  if source=='Inattività' and (playback_protected() or (still_idle and not still_idle())):return
  record_event('Alimentazione',source+' · '+{'reboot':'Riavvio richiesto','suspend':'Sospensione richiesta','poweroff':'Spegnimento richiesto'}[action])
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


def warning_deadline(cfg,last,now,blocked):
 deadline=last+cfg['minutes']*60
 if cfg['action']=='suspend' and not blocked and 0<deadline-now<=60:return deadline
 return None


class SleepWarning:
 def __init__(self):
  self.child=None
  self.deadline=None

 def show(self,deadline):
  if self.deadline==deadline:return
  self.deadline=deadline
  if self.child:
   self.child.stdin.close()
   try:self.child.wait(timeout=2)
   except subprocess.TimeoutExpired:
    self.child.kill();self.child.wait()
   self.child=None
  if deadline is None:return
  import os
  from display_session import SESSION
  try:
   env={**os.environ,**json.loads(SESSION.read_text()),'GDK_BACKEND':'wayland'}
   self.child=subprocess.Popen(['/usr/bin/python3',__file__,'--sleep-warning',str(deadline)],
                               env=env,stdin=subprocess.PIPE)
  except (OSError,ValueError) as error:print('Avviso sospensione:',error,flush=True)


class SleepChime:
 # 75 ms at -34 dBFS peak. A raised-cosine envelope avoids clicks.
 def __init__(self):
  import math,struct
  self.last=None
  self.cancel=threading.Event()
  self.thread=None
  self.samples=b''.join(struct.pack('<h',round(650*math.sin(math.pi*i/3599)**2*
                                     math.sin(2*math.pi*660*i/48000))) for i in range(3600))

 def tick(self,second):
  if second==self.last or not 1<=second<=10:return
  self.last=second
  if self.thread and self.thread.is_alive():return
  self.thread=threading.Thread(target=self.play,daemon=True)
  self.thread.start()

 def stop(self):
  self.cancel.set()
  if self.thread:self.thread.join(timeout=1.5)

 def play(self):
  from av_manager import SERVER,warning_output
  try:
   with warning_output() as target:
    if not target or self.cancel.is_set():return
    with subprocess.Popen(['pacat','--playback','--raw','--format=s16le','--rate=48000',
                           '--channels=1','--latency-msec=35','--server='+SERVER,'--device='+target,
                           '--client-name=PepisOs','--stream-name=Sospensione'],
                           stdin=subprocess.PIPE,stderr=subprocess.DEVNULL) as child:
     try:
      child.stdin.write(self.samples)
      child.stdin.close()
      for _ in range(25):
       if child.poll() is not None or self.cancel.wait(.02):break
     finally:
      if child.poll() is None:child.kill()
  except (OSError,ValueError,KeyError):pass


def sleep_warning(deadline):
 import gi,math,time,urllib.request
 gi.require_version('Gtk','3.0')
 gi.require_version('GtkLayerShell','0.1')
 from gi.repository import Gtk,GLib,Gdk,GtkLayerShell as Layer
 from language import tr
 window=Gtk.Window()
 window.set_visual(window.get_screen().get_rgba_visual())
 window.set_decorated(False)
 Layer.init_for_window(window)
 Layer.set_namespace(window,'pepisos-sleep-warning')
 Layer.set_layer(window,Layer.Layer.OVERLAY)
 Layer.set_keyboard_mode(window,Layer.KeyboardMode.NONE)
 Layer.set_anchor(window,Layer.Edge.TOP,True)
 Layer.set_margin(window,Layer.Edge.TOP,26)
 style=Gtk.CssProvider()
 style.load_from_data(b'''
 window { background: transparent }
 button { background: rgba(16,23,25,.97); border: 2px solid #ba9456;
          border-radius: 17px; padding: 14px 26px; color: #f3e7ce }
 button:hover { border-color: #ffe4a0 }
 #seconds { color: #e8c788; font: bold 22px Sans }
 #hint { color: #ebdcc3; font: 15px Sans }
 progressbar trough { background: #503527; border: 0 }
 progressbar progress { background: #d7ac62; border: 0 }
 ''')
 Gtk.StyleContext.add_provider_for_screen(window.get_screen(),style,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
 button=Gtk.Button()
 box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8)
 seconds=Gtk.Label();seconds.set_name('seconds')
 bar=Gtk.ProgressBar()
 hint=Gtk.Label(label=tr('Muovi il mouse o premi un tasto per annullare'))
 hint.set_name('hint')
 for item in (seconds,bar,hint):box.pack_start(item,False,False,0)
 button.add(box);window.add(button)
 def dismiss(*args):
  try:
   req=urllib.request.Request('http://127.0.0.1/api/idle/dismiss',b'{}',{'Content-Type':'application/json'})
   local_open(req,timeout=2).close()
  except OSError:pass
  Gtk.main_quit()
 chime=SleepChime()
 def tick():
  remaining=max(0,deadline-time.monotonic())
  chime.tick(math.ceil(remaining))
  seconds.set_text(tr('Sospensione automatica tra')+' '+str(math.ceil(remaining))+' s')
  bar.set_fraction(min(1,remaining/60))
  return True
 button.connect('clicked',dismiss)
 # Closing the controller side of the pipe also removes the overlay on restart.
 GLib.io_add_watch(0,GLib.IO_HUP|GLib.IO_ERR,lambda *_:Gtk.main_quit())
 tick();window.show_all();GLib.timeout_add(100,tick)
 try:Gtk.main()
 finally:chime.stop()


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
  warning=SleepWarning()
  next_job_check=0
  devices={};axes={};scan=0;dialog=None;previous=None;last_check=0;was_blocked=False
  while True:
   now=time.monotonic()
   if now>=scan:
    scan=now+4
    for path in set(list_devices())-devices.keys():
     try:devices[path]=InputDevice(path)
     except OSError:pass
   ready=select.select(list(devices.values()),[],[],.1 if warning.deadline else .35)[0] if devices else []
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
   if activity:warning.show(None)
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
   if cfg['action']=='suspend' and now-self.last>=cfg['minutes']*60-60 and not blocked and now>=next_job_check:
    next_job_check=now+4
    if subprocess.run(['systemctl','is-active','--quiet','pepisos-clone.service','pepisos-installer.service']).returncode==0:
     blocked=True;self.reset()
   warning.show(warning_deadline(cfg,self.last,now,blocked))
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
    request(cfg['action'],'Inattività',still_idle=lambda stamp=now: self.last==stamp)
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
 import sys
 if sys.argv[1:2]==['--sleep-warning']:sleep_warning(float(sys.argv[2]))
 else:idle_dialog()

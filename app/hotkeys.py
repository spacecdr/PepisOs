#!/usr/bin/python3
"""Appliance media keys, including the internal PepisOs F7/F8 fallback."""
from ota_common import local_open
import select,time,json,urllib.request,queue,threading,subprocess
from evdev import InputDevice,list_devices,ecodes as E, _input
KEYS={E.KEY_VOLUMEUP:'volume_up',E.KEY_VOLUMEDOWN:'volume_down',E.KEY_MUTE:'mute',E.KEY_BRIGHTNESSUP:'brightness_up',E.KEY_BRIGHTNESSDOWN:'brightness_down',E.KEY_MICMUTE:'mic_mute'}
# The embedded keyboard has no KEY_FN capability. Firmware may deliver the
# brightness-labelled keys as ordinary F7/F8; keep this fallback internal only.
INTERNAL={E.KEY_F7:'brightness_down',E.KEY_F8:'brightness_up'}
class LidSwitch:
    def __init__(self,device):
        self.device=device
        self.closed=self.read_closed()
        self.resync=False

    def read_closed(self):
        # python-evdev wraps EVIOCGSW through the same ioctl used by active_keys().
        return E.SW_LID in _input.ioctl_EVIOCG_bits(self.device.fd,E.EV_SW)

    def closing(self,event):
        if event.type==E.EV_SYN and event.code==E.SYN_DROPPED:
            self.resync=True
            return False
        if self.resync:
            if event.type!=E.EV_SYN or event.code!=E.SYN_REPORT:return False
            self.resync=False
        elif event.type!=E.EV_SW or event.code!=E.SW_LID:
            return False
        # The current switch state also discards a stale close queued before wake.
        was_closed=self.closed
        self.closed=self.read_closed()
        return self.closed and not was_closed

work=queue.Queue(maxsize=64)
def send():
 while True:
  action,source,code=work.get()
  try:
   body=json.dumps({'action':action}).encode()
   with local_open(urllib.request.Request('http://127.0.0.1/api/controls',body,{'Content-Type':'application/json'}),timeout=2) as response:
    response.read()
   if action.startswith('brightness'):print('Luminosità:',source,E.KEY.get(code,code),action,'OK',flush=True)
  except Exception as error:print('Hotkey non applicato:',action,type(error).__name__,flush=True)
  finally:work.task_done()
threading.Thread(target=send,daemon=True).start()
devices={};maps={};clocks={};lids={};last_scan=0;last={}
while True:
 now=time.monotonic()
 if now-last_scan>2:
  for path in list_devices():
   if path in devices:continue
   try:
    d=InputDevice(path);mapping=dict(KEYS)
    if d.name=='AT Translated Set 2 keyboard' and d.phys.startswith('isa0060/serio0'):mapping.update(INTERNAL)
    caps=d.capabilities()
    if E.SW_LID in caps.get(E.EV_SW,[]):
     lids[path]=LidSwitch(d)
     print('Sensore coperchio:',d.name,path,flush=True)
    elif not set(caps.get(E.EV_KEY,[]))&set(mapping):d.close();continue
    try:d.set_clockid(time.CLOCK_MONOTONIC);clocks[path]=True
    except (AttributeError,OSError):clocks[path]=False
    devices[path]=d;maps[path]=mapping
    print('Hotkey input:',d.name,path,'F7/F8 interni' if E.KEY_F7 in mapping else 'multimediali',flush=True)
   except OSError:pass
  last_scan=now
 ready=select.select(list(devices.values()),[],[],.15)[0] if devices else []
 if not devices:time.sleep(.5)
 for d in ready:
  try:
   for event in d.read():
    if d.path in lids and lids[d.path].closing(event):
     from instruments import record_event
     record_event('Alimentazione','Coperchio chiuso · Sospensione richiesta')
     print('Coperchio chiuso: sospensione',flush=True)
     subprocess.run(['systemctl','--no-block','start','suspend.target'],check=False)
    action=maps[d.path].get(event.code)
    if event.type!=E.EV_KEY or not action or event.value not in (1,2):continue
    if event.value==2 and action in ('mute','mic_mute'):continue
    stamp=event.timestamp() if clocks[d.path] else event.timestamp()+(time.monotonic()-time.time())
    if stamp-last.get(action,0)<.09:continue
    last[action]=stamp
    try:work.put_nowait((action,d.name,event.code))
    except queue.Full:print('Coda hotkey piena:',action,flush=True)
  except OSError:
   devices.pop(d.path,None);maps.pop(d.path,None);lids.pop(d.path,None);clocks.pop(d.path,None);d.close()

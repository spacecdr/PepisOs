#!/usr/bin/python3
from display_session import terminal_open
"""Exclusive receiver mode; unprivileged clients, shared default audio and GPU."""
import json,os,pathlib,pwd,select,signal,subprocess,time,threading,re,collections
from display_session import apply
import socket
import cast_control as cast

def main():
 if not apply():raise SystemExit('Wayland non disponibile')
 user=pwd.getpwnam('pepisos-cast');runtime=pathlib.Path('/run/pepisos-cast');runtime.mkdir(mode=0o700,exist_ok=True);os.chown(runtime,user.pw_uid,user.pw_gid)
 wayland=str(pathlib.Path(os.environ['XDG_RUNTIME_DIR'])/os.environ['WAYLAND_DISPLAY'])
 env=dict(cast.env(),XDG_RUNTIME_DIR=str(runtime),WAYLAND_DISPLAY=wayland,GDK_BACKEND='wayland',SDL_VIDEODRIVER='wayland',PULSE_SERVER='unix:/run/pepisos-audio/native',GST_PLUGIN_FEATURE_RANK='vah264dec:300,vah265dec:300')
 children=[];overlay=None;devices={};last_scan=0;stopping=False;mode='';message='';attempts=0;retry=0;address=None;fifo=runtime/'android.mkv'
 def stop(*_):
  nonlocal stopping
  stopping=True
 signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
 diagnostics=pathlib.Path('/run/pepisos-airplay.log')
 def launch(args,pass_fds=()):
  traced=args[0].endswith('uxplay')
  p=subprocess.Popen(['stdbuf','-oL','-eL',*args] if traced else args,env={**env,'GST_GL_WINDOW':'wayland','GST_GL_PLATFORM':'egl'} if traced else env,user=user.pw_uid,group=user.pw_gid,extra_groups=os.getgrouplist(user.pw_name,user.pw_gid),start_new_session=True,pass_fds=pass_fds,stdout=subprocess.PIPE if traced else subprocess.DEVNULL,stderr=subprocess.STDOUT if traced else subprocess.DEVNULL)
  if traced:
   def record():
    lines=collections.deque(maxlen=60)
    for raw in p.stdout:
     line=raw.decode('utf-8','replace').strip()
     if not any(k in line.lower() for k in ('error','failed','critical','warning','initialized','gstreamer','decoder','videosink','audiosink','uxplay')):continue
     line=re.sub(r'https?://\S+','[URL]',line)
     line=re.sub(r'(?i)(password|username|token|authorization)[=: ]+\S+',r'\1=[omesso]',line)
     lines.append(line[:600])
     with os.fdopen(os.open(diagnostics,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600),'w') as log:log.write('\n'.join(lines))
    p.stdout.close()
   threading.Thread(target=record,daemon=True).start()
  return p
 def close(p):
  if p and p.poll() is None:
   try:os.killpg(p.pid,signal.SIGTERM);p.wait(timeout=3)
   except subprocess.TimeoutExpired:
    try:os.killpg(p.pid,signal.SIGKILL);p.wait(timeout=2)
    except ProcessLookupError:pass
   except ProcessLookupError:pass
 def clear():
  for p in children:close(p)
  children.clear();fifo.unlink(missing_ok=True)
 def status():cast.write(cast.STATE,{'pid':os.getpid(),'mode':mode,'message':message})
 def receiver():
  nonlocal message
  if mode=='airplay':
   # A fresh loopback connection follows each mirror pipeline's lifetime.
   # The compressed stream goes directly to mpv; HLS and audio stay in UxPlay.
   with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as listener:
    listener.bind(('127.0.0.1',0))
    listener.listen(2)
    port=listener.getsockname()[1]
    fd=listener.fileno()
    children.append(launch(['/usr/bin/python3','/opt/pepisos/airplay_display.py',str(fd)],(fd,)))
   mirror=(f'config-interval=-1 ! rtph264depay ! h264parse config-interval=-1 ! '
           f'video/x-h264,stream-format=byte-stream,alignment=au ! '
           f'tcpclientsink host=127.0.0.1 port={port} sync=false async=false')
   children.append(launch([
    '/usr/bin/uxplay','-n','PepisOs · Telegrafo','-nh','-hls',
    '-s','1920x1080@30','-fps','30','-vsync','no','-vrtp',mirror,
    '-vs','glimagesink','-as','pulsesink','-p','7100','-reset','5','-nofreeze']))
  elif mode=='dlna':
   children.append(launch(['gmediarender','--friendly-name=PepisOs · Telegrafo','--uuid=30c654dc-4100-4fb9-8cec-cced96f35175','--port=49494','--gstout-audiosink=pulsesink','--gstout-videosink=waylandsink','--gstout-initial-volume-db=0','--gstout-buffer-duration=1']))
  elif mode=='android':
   if not address:message='Dal pannello web inserisci IP e porta di connessione del telefono';return
   # Pairing keys persist; codes and phone addresses are not stored in settings.
   result=cast.adb('connect',address,timeout=6)
   if result.returncode or not ('connected to' in result.stdout):message='Telefono non collegato: verifica porta di connessione e abbinamento';return
   # Matroska FIFO lives only in RAM: no screen/audio recording on disk.
   os.mkfifo(fifo,0o600);os.chown(fifo,user.pw_uid,user.pw_gid)
   children.append(launch(['mpv','--no-config','--fullscreen', '--cursor-autohide=10000','--title=PepisOs Android','--vo=gpu','--gpu-api=opengl','--gpu-context=wayland','--hwdec=vaapi','--ao=pulse','--audio-device=auto','--profile=low-latency','--cache=no','--demuxer-lavf-format=matroska','--input-default-bindings=no','--input-terminal=no','--terminal=no',str(fifo)]))
   children.append(launch(['scrcpy','--serial='+address,'--no-playback','--no-control','--video-codec=h264','--audio-codec=aac','--max-size=1920','--max-fps=60','--record-format=mkv','--record='+str(fifo)]))
 cast.EXIT.unlink(missing_ok=True)
 try:
  overlay=launch(['/usr/bin/python3','/opt/pepisos/cast_overlay.py']);status()
  from evdev import InputDevice,list_devices,ecodes as E
  while not stopping and not cast.EXIT.exists():
   now=time.monotonic()
   if cast.REQUEST.exists():
    try:
     req=json.loads(cast.REQUEST.read_text());cast.REQUEST.unlink(missing_ok=True);cast.LAUNCH.unlink(missing_ok=True)
     selected=req.get('mode')
     if selected in cast.MODES:
      clear();mode=selected;address=req.get('address');message='';attempts=0;retry=0;receiver();status()
    except Exception:message='Ricezione non avviata. Riapri la modalità dal pannello.';status()
   elif not mode:
    mode='airplay';receiver();status()
   if children and any(p.poll() is not None for p in children):
    clear();attempts+=1;message='Ricevitore disconnesso o non disponibile';retry=now+3 if mode!='android' and attempts<=3 else 0;status()
   if retry and now>=retry:retry=0;receiver();status()
   if overlay.poll() is not None:
    close(overlay);overlay=launch(['/usr/bin/python3','/opt/pepisos/cast_overlay.py'])
   if now-last_scan>2:
    last_scan=now
    for path in list_devices():
     if path in devices:continue
     try:
      dev=InputDevice(path)
      if E.KEY_ESC in dev.capabilities().get(E.EV_KEY,[]):devices[path]=dev
      else:dev.close()
     except OSError:pass
   for dev in select.select(list(devices.values()),[],[],.1)[0] if devices else []:
    try:
     for e in dev.read():
      if not terminal_open() and e.type==E.EV_KEY and e.code==E.KEY_ESC and e.value==1:stopping=True
    except OSError:devices.pop(dev.path,None);dev.close()
   if not devices:time.sleep(.1)
 finally:
  clear();close(overlay)
  for dev in devices.values():dev.close()
  if address:
   try:cast.adb('disconnect',address,timeout=3)
   except Exception:pass
  for path in (cast.STATE,cast.REQUEST,cast.LAUNCH,cast.EXIT):path.unlink(missing_ok=True)
if __name__=='__main__':main()

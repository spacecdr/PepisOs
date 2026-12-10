"""Environment for the minimal Wayland compositor; direct KMS remains a fallback."""
import json,os,pathlib,time
def tty_mode(fd,mode):
 import fcntl
 if os.environ.get('SDL_VIDEODRIVER')!='wayland':fcntl.ioctl(fd,0x4b3a,mode)
SESSION=pathlib.Path('/run/pepisos-wayland/session.json')
def apply():
 try:
  values=json.loads(SESSION.read_text())
  if not pathlib.Path(values['SWAYSOCK']).is_socket():return False
  os.environ.update({k:values[k] for k in ('XDG_RUNTIME_DIR','WAYLAND_DISPLAY','SWAYSOCK')})
  os.environ['SDL_VIDEODRIVER']='wayland';os.environ['PULSE_SERVER']='unix:/run/pepisos-audio/native'
  return True
 except (OSError,ValueError,KeyError):return False
if __name__=='__main__':
 import sys
 if '--publish' in sys.argv:
  SESSION.write_text(json.dumps({k:os.environ[k] for k in ('XDG_RUNTIME_DIR','WAYLAND_DISPLAY','SWAYSOCK')}));SESSION.chmod(0o644)
  (pathlib.Path(os.environ['XDG_RUNTIME_DIR'])/os.environ['WAYLAND_DISPLAY']).chmod(0o660)
 else:
  for _ in range(100):
   if apply():break
   time.sleep(.2)


def terminal_open():
 return os.path.isdir('/run/pepisos-terminal')

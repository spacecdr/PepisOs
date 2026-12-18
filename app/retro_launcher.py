#!/usr/bin/python3
from display_session import tty_mode
"""Launch EmulationStation on the same VT; return cleanly to the PepisOs home."""
import fcntl,json,os,pathlib,signal,subprocess,time
ROOT=pathlib.Path('/var/lib/pepisos/retro');BASE=pathlib.Path('/opt/pepisos')
def main():
 tty=os.open('/dev/tty1',os.O_RDWR|os.O_NOCTTY);tty_mode(tty,1)
 env=dict(os.environ,SDL_VIDEODRIVER='kmsdrm',SDL_KMSDRM_REQUIRE_DRM_MASTER='1',SDL_AUDIODRIVER='pulseaudio',PULSE_SERVER='unix:/run/pepisos-audio/native')
 from display_session import apply
 if apply():env.update({k:os.environ[k] for k in ('SDL_VIDEODRIVER','XDG_RUNTIME_DIR','WAYLAND_DISPLAY','SWAYSOCK')})
 from retro_gamepad import configure
 try:configure()
 except (OSError,ValueError) as err:print('Profilo joypad:',err,flush=True)
 command=[str(BASE/'bin/emulationstation'),'--home',str(ROOT),'--no-splash','--vsync','on']
 child=None
 def stop(*args):
  if child and child.poll() is None:child.terminate()
 signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
 try:
  exit_file=pathlib.Path('/run/pepisos-retro-exit')
  exit_file.unlink(missing_ok=True)
  child=subprocess.Popen(command,env=env,cwd=ROOT,start_new_session=True)
  pathlib.Path('/run/pepisos-retro.json').write_text(json.dumps({'active':True,'pid':child.pid,'started':int(time.time())}))
  while child.poll() is None:
   if exit_file.exists():
    exit_file.unlink(missing_ok=True)
    # First let RetroArch write SRAM/config, then close the frontend and its helpers.
    game=pathlib.Path('/run/pepisos-game.json')
    try:
     pid=int(json.loads(game.read_text())['pid'])
     if os.getpgid(pid)==child.pid and os.readlink(f'/proc/{pid}/exe')=='/usr/bin/retroarch':
      os.kill(pid,signal.SIGTERM)
      deadline=time.monotonic()+3
      while game.exists() and time.monotonic()<deadline:time.sleep(.05)
    except (OSError,ValueError,KeyError):pass
    if child.poll() is None:
     os.killpg(child.pid,signal.SIGTERM)
     try:child.wait(timeout=3)
     except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL)
   else:time.sleep(.15)
  return child.wait()
 finally:
  pathlib.Path('/run/pepisos-retro.json').unlink(missing_ok=True);tty_mode(tty,0);os.close(tty)
if __name__=='__main__':raise SystemExit(main())

#!/usr/bin/python3
"""Unprivileged persistent native Chrome; last window close returns to console."""
import json,os,pathlib,pwd,signal,subprocess,time
from display_session import apply
import browser_control
from language import selected
def main():
 if not apply():raise SystemExit('Sessione grafica non disponibile')
 user=pwd.getpwnam('pepisos-browser');runtime=pathlib.Path('/run/pepisos-browser');runtime.mkdir(mode=0o700,exist_ok=True);os.chown(runtime,user.pw_uid,user.pw_gid)
 original=os.environ['XDG_RUNTIME_DIR'];env=dict(os.environ,HOME=user.pw_dir,USER=user.pw_name,LOGNAME=user.pw_name,XDG_RUNTIME_DIR=str(runtime),WAYLAND_DISPLAY=str(pathlib.Path(original)/os.environ['WAYLAND_DISPLAY']),PULSE_SERVER='unix:/run/pepisos-audio/native',GDK_BACKEND='wayland',GTK_THEME='Adwaita:dark')
 session=json.loads(pathlib.Path('/run/pepisos-wayland/session.json').read_text())
 def cursor(hidden):subprocess.run(['swaymsg','-s',session['SWAYSOCK'],f'seat * hide_cursor {1 if hidden else 0}'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3)
 child=None;stopping=False
 def stop(*args):
  nonlocal stopping
  stopping=True
 signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
 def launch(command,scoped=False):
  if scoped:
   command=['systemd-run','--quiet','--scope','--collect','--unit=pepisos-browser-app','-p','MemoryHigh=1400M','-p','MemoryMax=1800M','--','runuser','-u',user.pw_name,'--',*command]
   return subprocess.Popen(command,env=env,start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
  return subprocess.Popen(command,env=env,user=user.pw_uid,group=user.pw_gid,extra_groups=os.getgrouplist(user.pw_name,user.pw_gid),start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 def close(process):
  if not process or process.poll() is not None:return
  if process is child:
   try:subprocess.run(['systemctl','kill','-s','SIGTERM','pepisos-browser-app.scope'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3)
   except subprocess.TimeoutExpired:pass
  if process.poll() is None:
   try:os.killpg(process.pid,signal.SIGTERM)
   except ProcessLookupError:pass
  try:process.wait(timeout=8)
  except subprocess.TimeoutExpired:
   if process is child:subprocess.run(['systemctl','kill','-s','SIGKILL','pepisos-browser-app.scope'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3)
   try:os.killpg(process.pid,signal.SIGKILL)
   except ProcessLookupError:pass
   process.wait(timeout=3)
 command=['dbus-run-session','--','/usr/bin/google-chrome-stable','--ozone-platform=wayland','--class=pepisos-browser','--start-maximized','--force-dark-mode','--no-first-run','--no-default-browser-check','--disable-session-crashed-bubble','--password-store=basic','--autoplay-policy=no-user-gesture-required','--enable-features=AcceleratedVideoDecodeLinuxGL,AcceleratedVideoDecodeLinuxZeroCopyGL','--remote-debugging-address=127.0.0.1','--remote-debugging-port=0','--user-data-dir='+str(browser_control.PROFILE),'--disable-logging','--log-level=3']
 command[2]=command[2] if pathlib.Path(command[2]).exists() else '/usr/bin/chromium'
 command+=['--lang='+selected(),'http://127.0.0.1/browser']
 pathlib.Path('/run/pepisos-browser-layout.json').unlink(missing_ok=True);cursor(False)
 try:
  crashes=0
  while not stopping:
   (browser_control.PROFILE/'DevToolsActivePort').unlink(missing_ok=True)
   child=launch(command,True);browser_control.STATE.write_text(json.dumps({'pid':child.pid,'started':time.time()}));browser_control.STATE.chmod(0o644)
   failed=0;last_check=time.monotonic();hung=False;exit_requested=False
   while child.poll() is None and not stopping:
    if browser_control.EXIT.exists():
     # If the request arrives at startup, wait for the browser to expose its endpoint.
     if not (browser_control.PROFILE/'DevToolsActivePort').exists() and time.monotonic()-last_check<10:
      time.sleep(.2)
      continue
     browser_control.EXIT.unlink(missing_ok=True)
     exit_requested=True
     try:browser_control.cdp('Browser.close')
     except Exception:
      # Wayland's close request is the same one sent by the window close button.
      if child.poll() is None:
       try:subprocess.run(['swaymsg','-s',session['SWAYSOCK'],'[app_id="(?i)(google-chrome|pepisos-browser|chromium|chrome).*"] kill'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3)
       except (OSError,subprocess.TimeoutExpired):pass
    if exit_requested:
     # A page may need user confirmation. Never escalate an ordinary exit to signals.
     time.sleep(.25)
     continue
    if time.monotonic()-last_check>10:
     last_check=time.monotonic()
     try:browser_control.cdp('Runtime.evaluate',{'expression':'1','returnByValue':True},timeout=3);failed=0
     except Exception:failed+=1
     if failed>=9:hung=True;break
    time.sleep(.3)
   code=child.poll();close(child)
   if stopping or exit_requested or (not hung and code==0):break
   crashes+=1
   if crashes>=4:break
   print('Browser recovery restart',crashes,flush=True)
   for _ in range(15):
    if stopping or browser_control.EXIT.exists():stopping=True;break
    time.sleep(.2)
 finally:
  close(child);browser_control.STATE.unlink(missing_ok=True);browser_control.EXIT.unlink(missing_ok=True);cursor(True)
if __name__=='__main__':
 try:
  with browser_control.browser_session():main()
 except BlockingIOError:
  raise SystemExit('Profilo Chrome occupato')

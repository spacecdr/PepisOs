"""Local browser control through its private, loopback-only DevTools endpoint."""
import fcntl,json,pathlib,urllib.request,urllib.parse,os
import shutil,subprocess,sys,time
from contextlib import contextmanager, ExitStack
PROFILE=pathlib.Path('/var/lib/pepisos-browser/profile');STATE=pathlib.Path('/run/pepisos-browser.json');EXIT=pathlib.Path('/run/pepisos-browser-exit')
PROFILE_GATE = pathlib.Path('/run/pepisos-chrome-start.lock')
PROFILE_SESSION = pathlib.Path('/run/pepisos-chrome-session.lock')

@contextmanager
def locked(path):
 with path.open('a') as lock:
  fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
  yield

@contextmanager
def browser_session():
 # Hold the session lock across browser crashes and watchdog restarts.
 with ExitStack() as session:
  with locked(PROFILE_GATE):
   session.enter_context(locked(PROFILE_SESSION))
   EXIT.unlink(missing_ok=True)
  yield

def discard_profile(profile):
 # Called as the dedicated browser user. A crash during cleanup leaves the
 # active profile either intact or absent, never partially erased.
 pending=profile.with_name('.profile-reset-pending')
 def discard_pending():
  if pending.is_symlink() or pending.is_file():pending.unlink()
  elif pending.exists():shutil.rmtree(pending)
 discard_pending()
 if profile.is_symlink() or profile.exists():
  profile.rename(pending)
  discard_pending()

def reset_profile():
 try:
  with locked(PROFILE_GATE), ExitStack() as session:
   deadline=time.monotonic()+20
   while True:
    try:
     session.enter_context(locked(PROFILE_SESSION))
     break
    except BlockingIOError:
     EXIT.touch()
     if time.monotonic()>=deadline:
      raise ValueError('Chrome sta ancora chiudendo. Riprova tra poco.')
     time.sleep(.2)
   # A scope can outlive a terminated launcher.
   state=subprocess.check_output(['systemctl','show','-p','ActiveState','--value',
                                  'pepisos-browser-app.scope'],text=True,timeout=4).strip()
   if state not in ('inactive','failed'):
    raise ValueError('Chrome è ancora in uso. Chiudilo e riprova.')
   subprocess.run(['runuser','-u','pepisos-browser','--',sys.executable,
                   str(pathlib.Path(__file__).resolve()),'--clear-local-profile'],check=True)
 except BlockingIOError:
  raise ValueError('È già in corso un’operazione sul profilo Chrome.')

def cdp(method,params=None,timeout=3):
 import websocket
 endpoint=(PROFILE/'DevToolsActivePort').read_text().splitlines()
 port=int(endpoint[0])
 if not 1024<=port<=65535:raise ValueError('Porta browser non valida')
 if method=='Browser.close':
  # The browser endpoint remains available even if a tab is frozen or already closing.
  if len(endpoint)<2 or not endpoint[1].startswith('/devtools/browser/'):raise ValueError('Endpoint browser non valido')
  url=f'ws://127.0.0.1:{port}'+endpoint[1]
 else:
  opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
  with opener.open(f'http://127.0.0.1:{port}/json/list',timeout=timeout) as r:targets=json.load(r)
  page=next(t for t in targets if t.get('type')=='page')
  url=page['webSocketDebuggerUrl']
 parsed=urllib.parse.urlsplit(url)
 if parsed.scheme!='ws' or parsed.hostname not in ('127.0.0.1','localhost') or parsed.port!=port:raise ValueError('Endpoint browser non valido')
 ws=websocket.create_connection(url,timeout=timeout,suppress_origin=True)
 try:
  ws.send(json.dumps({'id':1,'method':method,'params':params or {}}))
  while True:
   response=json.loads(ws.recv())
   if response.get('id')==1:
    if 'error' in response:raise ValueError('Comando browser non riuscito')
    return response.get('result',{})
 finally:ws.close()
def command(action,value=None):
 if not STATE.exists():raise ValueError('Apri prima Chrome dalla console')
 if action=='exit':EXIT.touch();return
 if action in ('home','navigate'):
  if action=='home':value='http://127.0.0.1/browser'
  value=str(value or '').strip()[:4096]
  if not value:raise ValueError('Inserisci un indirizzo o una ricerca')
  if value in ('chrome://gpu','chrome://settings','chrome://downloads'):pass
  elif not value.startswith(('http://','https://')):
   value='https://'+value if '.' in value and ' ' not in value and ':' not in value else 'https://www.google.com/search?q='+urllib.parse.quote(value)
  cdp('Page.navigate',{'url':value})
 elif action=='reload':cdp('Page.reload')
 elif action in ('back','forward'):
  history=cdp('Page.getNavigationHistory');index=history['currentIndex']+(-1 if action=='back' else 1)
  if 0<=index<len(history['entries']):cdp('Page.navigateToHistoryEntry',{'entryId':history['entries'][index]['id']})
 else:raise ValueError('Comando browser non valido')
 # Return focus from the address field in the overlay to the website.
 try:
  import subprocess
  session=json.loads(pathlib.Path('/run/pepisos-wayland/session.json').read_text());subprocess.run(['swaymsg','-s',session['SWAYSOCK'],'[app_id="(?i)(google-chrome|pepisos-browser|chrome).*"] focus'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=2)
 except Exception:pass
if __name__=='__main__':
 if sys.argv[1:]==['--clear-local-profile']:
  import pwd
  if os.geteuid()!=pwd.getpwnam('pepisos-browser').pw_uid:raise SystemExit(1)
  discard_profile(PROFILE)
  raise SystemExit(0)
 try:command(sys.argv[1])
 except Exception:pass

import pathlib,subprocess
import browser_control
def get(handler,path):
 if path!='/browser':return False
 handler.send(200,(pathlib.Path('/opt/pepisos')/'browser_home.html').read_bytes(),'text/html; charset=utf-8');return True
def post(handler,path,data):
 if path=='/api/browser/reset-profile':
  if not isinstance(data,dict) or data.get('confirm') is not True:
   handler.send(400,{'error':'Conferma richiesta per azzerare il profilo Chrome.'})
   return True
  try:
   browser_control.reset_profile()
  except ValueError as error:handler.send(409,{'error':str(error)})
  except (OSError,subprocess.SubprocessError):handler.send(500,{'error':'Azzeramento non completato. Riprova.'})
  else:handler.send(200,{'ok':True})
  return True
 if path!='/api/browser':return False
 try:browser_control.command(data.get('action'),data.get('value'));handler.send(200,{'ok':True})
 except Exception:handler.send(409,{'error':'Browser non disponibile o comando non riuscito'})
 return True


# Store only the password verifier on disk. Browser sessions expire at restart.
import hashlib
import hmac
import json
import secrets
import threading
import time
from http.cookies import SimpleCookie,CookieError
from ota_common import atomic


class WebAccess:
 def __init__(self,path):
  self.path=path
  try:self.verifier=json.loads(path.read_text())
  except FileNotFoundError:self.verifier=None
  self.sessions={};self.failures={}
  self.lock=threading.RLock()

 @staticmethod
 def digest(password,salt):
  return hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=32768,r=8,p=1,maxmem=64*1024**2).hex()

 def token(self,handler):
  cookie=SimpleCookie()
  try:cookie.load(handler.headers.get('Cookie',''))
  except CookieError:return ''
  item=cookie.get('pepisos_session')
  return item.value if item else ''

 def authorized(self,handler):
  with self.lock:
   return self.verifier is None or self.sessions.get(self.token(handler),0)>time.monotonic()

 def session(self,handler):
  now=time.monotonic()
  self.sessions={k:v for k,v in self.sessions.items() if v>now}
  if len(self.sessions)>=128:self.sessions.pop(next(iter(self.sessions)))
  token=secrets.token_urlsafe(32);self.sessions[token]=now+43200
  handler.access_cookie='pepisos_session='+token+'; Path=/; HttpOnly; SameSite=Strict; Max-Age=43200'

 def logout(self,handler):
  self.sessions.pop(self.token(handler),None)
  handler.access_cookie='pepisos_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0'

 def endpoint(self,handler,path,data):
  with self.lock:
   if path=='/api/login':
    address=handler.client_address[0];now=time.monotonic()
    self.failures={k:v for k,v in self.failures.items() if now-v[1]<60}
    attempts=self.failures.get(address,(0,now))[0]
    if attempts>=6:return handler.send(429,{'error':'Troppi tentativi. Riprova tra un minuto.'})
    password=data.get('password')
    if self.verifier is not None and (not isinstance(password,str) or len(password)>256 or not hmac.compare_digest(self.digest(password,self.verifier['salt']),self.verifier['hash'])):
     self.failures[address]=(attempts+1,now)
     return handler.send(401,{'error':'Password errata'})
    self.failures.pop(address,None);self.session(handler)
   elif path=='/api/logout':self.logout(handler)
   else:
    # Recheck under the write lock: concurrent requests can enable protection.
    if not self.authorized(handler):return handler.send(401,{'error':'Accesso richiesto'})
    enabled=data.get('enabled')
    if type(enabled) is not bool:return handler.send(400,{'error':'Impostazione non valida'})
    if enabled:
     password=data.get('password')
     if not isinstance(password,str) or not 8<=len(password)<=256:return handler.send(400,{'error':'Usa da 8 a 256 caratteri'})
     salt=secrets.token_hex(16);new={'salt':salt,'hash':self.digest(password,salt)}
     atomic(self.path,new)
     self.verifier=new
    else:
     self.path.unlink(missing_ok=True);self.verifier=None
    self.sessions.clear();self.failures.clear()
    if enabled:self.session(handler)
    else:self.logout(handler)
   return handler.send(200,{'enabled':self.verifier is not None})

 def challenge(self,handler,path):
  if path.startswith('/api/') or handler.command!='GET':
   return handler.send(401,{'error':'Accesso richiesto'})
  import language
  en=language.selected()=='en'
  title='Web access' if en else 'Accesso web'
  button='Sign in' if en else 'Accedi'
  html="""<!doctype html><html lang="LANG"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PepisOs · TITLE</title><style>:root{color-scheme:dark}body{margin:0;background:#101719;color:#e8c788;font:16px system-ui;min-height:100dvh;display:grid;place-items:center}
main{width:min(24rem,85vw)}form{padding:24px;border:1px solid #ba9456;border-radius:12px;background:#192326}label,input,button{display:block}input,button{box-sizing:border-box;width:100%;margin-top:8px;padding:12px;font:inherit;border:1px solid #ba9456;border-radius:6px}button{background:#e8c788;color:#172021;cursor:pointer;margin-top:16px}</style>
<main><h1>PepisOs</h1><form><h2>TITLE</h2><label>Password<input type="password" autocomplete="current-password" maxlength="256" autofocus required></label><button>BUTTON</button><p role="status"></p></form></main>
<script>document.querySelector('form').onsubmit=async e=>{e.preventDefault();const p=document.querySelector('p');try{const r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password:document.querySelector('input').value})});if(r.ok)location.reload();else p.textContent=r.status===429?'LIMIT':'INVALID'}catch{p.textContent='OFFLINE'}};</script></html>"""
  html=html.replace('LANG','en' if en else 'it').replace('TITLE',title).replace('BUTTON',button).replace('LIMIT','Try again in one minute.' if en else 'Riprova tra un minuto.').replace('INVALID','Incorrect password' if en else 'Password errata').replace('OFFLINE','Connection unavailable' if en else 'Connessione non disponibile')
  handler.send(401,html,'text/html; charset=utf-8')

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

# The catalogue comes from the Craft Launcher's signed snapshot. Only verified
# static web archives enter this directory; the panel and apps use separate origins.
import base64
import functools
import http.server
import mimetypes
import os
import re
import shutil
import stat
import tempfile
import tomllib
import urllib.parse
import urllib.request
import zipfile
import ota_common

CATALOG_URL='https://getartcraft.com/launcher-catalog.toml'
CATALOG_KEY=b"""-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEArvYP9xTYyIXT+nJ3kRzhHtkTqbC1UnDCHPvO8iP/qRs=
-----END PUBLIC KEY-----
"""
CRAFT_PORT=8723
MIB=1024**2


def craft_request(url,timeout):
 return urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'PepisOs-ArtCraft/1.0'}),timeout=timeout)


def craft_catalog():
 def fetch(url,limit):
  with craft_request(url,25) as response:data=response.read(limit+1)
  if len(data)>limit:raise ValueError('Catalogo troppo grande')
  return data
 raw=fetch(CATALOG_URL,8*MIB)
 sig=base64.b64decode(fetch(CATALOG_URL+'.sig',1024).strip(),validate=True)
 with tempfile.TemporaryDirectory() as temp:
  d=pathlib.Path(temp)
  (d/'key').write_bytes(CATALOG_KEY);(d/'sig').write_bytes(sig);(d/'data').write_bytes(raw)
  result=subprocess.run(['openssl','pkeyutl','-verify','-pubin','-inkey',d/'key','-rawin',
                         '-in',d/'data','-sigfile',d/'sig'],capture_output=True,timeout=10)
  if result.returncode:raise ValueError('Firma del catalogo ArtCraft non valida')
 catalog={}
 for app in tomllib.loads(raw.decode())['apps']:
  key=app['id'];repo=app['repo'];release=app.get('releases',{}).get('stable') or {}
  if not re.fullmatch('[a-z0-9][a-z0-9-]{0,50}',key) or not re.fullmatch(r'[\w.-]+/[\w.-]+',repo):continue
  version=release.get('version','');tag=release.get('tag','')
  if not re.fullmatch(r'\d+(?:\.\d+){1,3}',version) or not re.fullmatch(r'[\w.-]+',tag):continue
  for asset in release.get('assets',[]):
   name=asset['name']
   if name not in {f'{stem}-web-{version}.zip' for stem in [key,*app.get('former_ids',[])]}:continue
   url=f'https://github.com/{repo}/releases/download/{tag}/{name}'
   if asset.get('download_url')!=url or not re.fullmatch('[0-9a-f]{64}',asset.get('sha256','')):continue
   catalog[key]=dict(name=app['name'],version=version,url=url,sha=asset['sha256'])
   break
 if not catalog:raise ValueError('Nessuna versione web nel catalogo firmato')
 return catalog


def archive_size(url):
 # HEAD redirects must remain HEAD. curl follows GitHub's signed asset redirect.
 response=subprocess.run(['curl','--head','--location','--fail','--silent','--max-time','10',
                          '--proto','=https','--proto-redir','=https','--output',os.devnull,
                          '--write-out','%header{content-length}',url],capture_output=True,text=True,timeout=12)
 value=response.stdout.strip()
 return int(value) if response.returncode==0 and value.isdigit() and int(value)>0 else None


def extract_web(archive,folder,progress):
 with zipfile.ZipFile(archive) as z:
  files=[f for f in z.infolist() if not f.is_dir()]
  if len(files)>24000 or sum(f.file_size for f in files)>min(1536*MIB,shutil.disk_usage(folder).free-128*MIB):
   raise ValueError('Spazio insufficiente per estrarre l’app')
  entries=sorted((f.filename for f in files if pathlib.PurePosixPath(f.filename).name=='index.html'),
                 key=lambda n:n.count('/'))
  if not entries or (len(entries)>1 and entries[0].count('/')==entries[1].count('/')):
   raise ValueError('Pagina iniziale del pacchetto assente o ambigua')
  prefix=entries[0][:-len('index.html')]
  total=sum(f.file_size for f in files if f.filename.startswith(prefix));written=0
  progress(0,total)
  seen=set()
  for f in files:
   parts=f.filename.split('/')
   if any(p in ('','.','..') for p in parts) or '\\' in f.filename or stat.S_ISLNK(f.external_attr>>16):
    raise ValueError('Percorso non valido nello ZIP')
   if not f.filename.startswith(prefix):continue
   name=f.filename[len(prefix):]
   if name in seen:raise ValueError('File duplicato nello ZIP')
   seen.add(name);path=folder/name;path.parent.mkdir(parents=True,exist_ok=True)
   with z.open(f) as src,path.open('xb') as out:
    for block in iter(lambda:src.read(256*1024),b''):
     out.write(block);written+=len(block);progress(written,total)
  return written


def update_available(app,installed):
 if not installed:return False
 version=lambda v:tuple(map(int,v.split('.')))
 return (version(app['version'])>version(installed['version']) or
         (app['version']==installed['version'] and app['sha']!=installed['sha']))


class ArtCraft:
 def __init__(self,root,port=CRAFT_PORT):
  self.root=root;self.port=port;self.lock=threading.RLock()
  self.state=ota_common.read(root/'state.json',{'enabled':False,'auto':False,'catalog':{},'installed':{},'checked':0})
  self.busy=False;self.status='';self.errors=[];self.last_try=0;self.server=None
  self.progress=None;self.sizing=False;self.size_retries={}

 def save(self,**changes):
  new={**self.state,**changes};atomic(self.root/'state.json',new);self.state=new

 def snapshot(self):
  with self.lock:
   s=self.state
   rows=[]
   for key,item in {**s['installed'],**s['catalog']}.items():
    installed=s['installed'].get(key);latest=s['catalog'].get(key)
    rows.append(dict(id=key,name=item['name'],version=latest['version'] if latest else '',
                     archive_bytes=latest.get('archive_bytes') if latest else None,
                     installed_bytes=installed.get('installed_bytes') if installed else None,
                     installed=installed['version'] if installed else '',update=bool(latest and update_available(latest,installed))))
   return dict(enabled=s['enabled'],auto=s['auto'],apps=sorted(rows,key=lambda a:a['name'].lower()),
               checked=s['checked'],busy=self.busy,progress=self.progress,status=self.status,errors=list(self.errors))

 def links(self):
  with self.lock:
   return [dict(name=v['name'],url=f'http://{k}.localhost:{self.port}/')
           for k,v in sorted(self.state['installed'].items())] if self.state['enabled'] else []

 def take_notice(self):
  with self.lock:
   pending=self.state.get('notices',{})
   if not pending or not self.state['enabled']:return None
   kind=next(iter(pending.values()))['kind']
   group={k:v for k,v in pending.items() if v['kind']==kind}
   self.save(notices={k:v for k,v in pending.items() if k not in group})
   return dict(kind=kind,apps=[v['name']+' '+v['version'] for v in group.values()])

 def configure(self,data):
  with self.lock:
   if not isinstance(data,dict):raise ValueError('Operazione non valida')
   action=data.get('action')
   if action in ('enabled','auto'):
    value=data.get('value')
    if type(value) is not bool:raise ValueError('Valore non valido')
    if action=='enabled' and value:self.serve()
    self.save(**{action:value})
    if value and self.state['enabled'] and not self.busy:self.queue('refresh',[])
   else:
    if action not in ('refresh','install') or not self.state['enabled']:raise ValueError('Operazione non disponibile')
    ids=data.get('ids',[])
    if not isinstance(ids,list) or any(not isinstance(i,str) or i not in self.state['catalog'] for i in ids):
     raise ValueError('Selezione non valida')
    if action=='install' and not ids:raise ValueError('Seleziona almeno una app')
    self.queue(action,list(dict.fromkeys(ids)))
   return self.snapshot()

 def queue(self,action,ids):
  if self.busy:raise ValueError('Operazione ArtCraft già in corso')
  self.busy=True;self.errors=[];self.status='Verifica catalogo' if action=='refresh' else 'Installazione'
  threading.Thread(target=self.work,args=(action,ids),daemon=True).start()

 def work(self,action,ids):
  try:
   with ota_common.locked(ota_common.GATE,exclusive=False,wait=False):
    if action=='refresh':
     self.last_try=time.time()
     catalog=craft_catalog()
     with self.lock:
      for k,entry in catalog.items():
       old=self.state['catalog'].get(k,{})
       if old.get('sha')==entry['sha'] and old.get('archive_bytes'):entry['archive_bytes']=old['archive_bytes']
      ids=[k for k in catalog if update_available(catalog[k],self.state['installed'].get(k))]
      pending={k:v for k,v in self.state.get('notices',{}).items() if v['kind']=='automatic'}
      reported={}
      for k in ids:
       entry=catalog[k]
       if self.state.get('reported',{}).get(k)==entry['sha']:
        reported[k]=entry['sha']
       previous=self.state.get('notices',{}).get(k,{})
       if (not self.state['auto'] and k not in reported) or (k in reported and previous.get('kind')=='available'):
        pending[k]=dict(kind='available',name=entry['name'],version=entry['version'])
        reported[k]=entry['sha']
      self.save(catalog=catalog,checked=int(time.time()),notices=pending,reported=reported)
    for index,key in enumerate(ids,1):
     with self.lock:
      if not self.state['enabled'] or (action=='refresh' and not self.state['auto']):break
      item=self.state['catalog'][key]
      self.status=item['name']
      self.progress=dict(name=item['name'],index=index,count=len(ids),phase='download',done=0,total=item.get('archive_bytes'))
     try:self.install(key,item,action=='refresh')
     except Exception as e:
      with self.lock:
       self.errors.append(f"{item['name']} · {e}")
       if action=='refresh' and self.state.get('reported',{}).get(key)!=item['sha']:
        event=dict(kind='available',name=item['name'],version=item['version'])
        self.save(notices={**self.state.get('notices',{}),key:event},
                  reported={**self.state.get('reported',{}),key:item['sha']})
  except Exception as e:
   with self.lock:self.errors.append(str(e) or type(e).__name__)
  finally:
   with self.lock:self.busy=False;self.status='';self.progress=None

 def report(self,phase,done,total):
  with self.lock:
   if self.progress:self.progress={**self.progress,'phase':phase,'done':done,'total':total}

 def install(self,key,item,automatic):
  parent=self.root/'apps'/key;parent.mkdir(parents=True,exist_ok=True)
  dest=parent/item['sha'];length=item.get('archive_bytes');installed_bytes=None
  for stale in parent.glob('.stage-*'):
   if stale.is_dir():shutil.rmtree(stale)
  if not dest.is_dir():
   with tempfile.TemporaryDirectory(dir=parent,prefix='.stage-') as name:
    tmp=pathlib.Path(name);site=tmp/'site';site.mkdir();digest=hashlib.sha256()
    with craft_request(item['url'],40) as src,(tmp/'download').open('wb') as out:
     limit=min(512*MIB,shutil.disk_usage(tmp).free-128*MIB);length=0
     header=getattr(src,'headers',{}).get('Content-Length','')
     total=int(header) if header.isdigit() else item.get('archive_bytes')
     self.report('download',0,total)
     for block in iter(lambda:src.read(256*1024),b''):
      length+=len(block)
      if length>limit:raise ValueError('Spazio insufficiente o archivio troppo grande')
      digest.update(block);out.write(block);self.report('download',length,total)
    if digest.hexdigest()!=item['sha']:raise ValueError('Checksum dello ZIP non valido')
    installed_bytes=extract_web(tmp/'download',site,lambda done,total:self.report('install',done,total));site.rename(dest)
  if installed_bytes is None:installed_bytes=sum(f.stat().st_size for f in dest.rglob('*') if f.is_file())
  with self.lock:
   if not self.state['enabled'] or (automatic and not self.state['auto']):return
   previous=self.state['installed'].get(key,{})
   old_sha=previous.get('sha') if previous.get('sha')!=item['sha'] else previous.get('previous_sha')
   catalog=dict(self.state['catalog'])
   if length and catalog.get(key,{}).get('sha')==item['sha']:catalog[key]={**catalog[key],'archive_bytes':length}
   pending=dict(self.state.get('notices',{}))
   pending.pop(key,None)
   if automatic:
    pending[key]=dict(kind='automatic',name=item['name'],version=item['version'])
   self.save(catalog=catalog,notices=pending,installed={**self.state['installed'],key:dict(name=item['name'],version=item['version'],sha=item['sha'],previous_sha=old_sha,installed_bytes=installed_bytes)})
  keep={old_sha,item['sha']}
  for path in parent.iterdir():
   if path.is_dir() and path.name not in keep:shutil.rmtree(path)

 def missing_sizes(self):
  return [(group,key,item) for group,field in (('installed','installed_bytes'),('catalog','archive_bytes'))
          for key,item in self.state[group].items() if item.get(field) is None
          and time.monotonic()>=self.size_retries.get((group,item['sha']),0)]

 def fill_sizes(self,entries):
  try:
   for group,key,item in entries:
    with self.lock:
     if not self.state['enabled']:break
    field='installed_bytes' if group=='installed' else 'archive_bytes'
    try:
     if group=='installed':
      folder=self.root/'apps'/key/item['sha']
      size=sum(p.stat().st_size for p in folder.rglob('*') if p.is_file()) if folder.is_dir() else None
     else:size=archive_size(item['url'])
    except (OSError,subprocess.SubprocessError):size=None
    with self.lock:
     current=self.state[group].get(key,{})
     if current.get('sha')!=item['sha'] or current.get(field) is not None:continue
     if size is None:self.size_retries[group,item['sha']]=time.monotonic()+1800
     else:self.save(**{group:{**self.state[group],key:{**current,field:size}}})
  finally:
   with self.lock:self.sizing=False

 def schedule(self):
  while True:
   with self.lock:
    if self.state['enabled'] and not self.busy:
     if not self.sizing and (entries:=self.missing_sizes()):
      self.sizing=True
      threading.Thread(target=self.fill_sizes,args=(entries,),daemon=True).start()
     try:self.serve()
     except OSError as e:self.errors=[str(e)]
     if time.time()>=max(self.last_try+1800,self.state['checked']+86400):self.queue('refresh',[])
   time.sleep(20)

 def serve(self):
  if self.server:return
  server=http.server.ThreadingHTTPServer(('127.0.0.1',self.port),functools.partial(CraftFiles,library=self))
  self.server=server
  threading.Thread(target=server.serve_forever,daemon=True).start()


class CraftFiles(http.server.BaseHTTPRequestHandler):
 def __init__(self,*args,library,**kwargs):
  self.library=library
  super().__init__(*args,**kwargs)
 def log_message(self,*args):pass
 def do_HEAD(self):self.file(False)
 def do_GET(self):self.file(True)
 def file(self,body):
  lib=self.library
  host=re.fullmatch(r'([a-z0-9-]+)\.localhost:'+str(lib.port),self.headers.get('Host','').lower())
  path=urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
  with lib.lock:
   item=lib.state['installed'].get(host[1]) if host and lib.state['enabled'] else None
  if not item or not path.startswith('/') or any(p in ('.','..') for p in path.split('/')) or '\x00' in path:
   return self.send_error(404)
  if path=='/':
   self.send_response(302)
   self.send_header('Location','/_v/'+item['sha']+'/')
   self.send_header('Cache-Control','no-store')
   self.end_headers();return
  digest=item['sha']
  if path.startswith('/_v/'):
   match=re.fullmatch(r'/_v/([a-f0-9]{64})(/.*)',path)
   if not match or match[1] not in (digest,item.get('previous_sha')):return self.send_error(404)
   digest,path=match.groups()
  root=lib.root/'apps'/host[1]/digest
  file=root/(path.lstrip('/')+('index.html' if path.endswith('/') else ''))
  # PhotoCraft 0.24.6 imports ./snippets from app/ but ships snippets/ at the site root.
  if host[1]=='photocraft' and path.startswith('/app/snippets/') and not file.exists():
   file=root/path.removeprefix('/app/')
  if not file.resolve().is_relative_to(root) or not file.is_file():return self.send_error(404)
  try:
   with file.open('rb') as stream:
    self.send_response(200)
    self.send_header('Content-Type',mimetypes.guess_type(file.name.removesuffix('.gz'))[0] or 'application/octet-stream')
    if file.suffix=='.gz':self.send_header('Content-Encoding','gzip')
    self.send_header('Content-Length',str(os.fstat(stream.fileno()).st_size))
    self.send_header('Cross-Origin-Opener-Policy','same-origin')
    self.send_header('Cross-Origin-Embedder-Policy','require-corp')
    self.send_header('Cross-Origin-Resource-Policy','same-origin')
    self.send_header('Cache-Control','no-cache')
    self.end_headers()
    if body:shutil.copyfileobj(stream,self.wfile,256*1024)
  except (FileNotFoundError,BrokenPipeError,ConnectionResetError):pass


craft=ArtCraft(pathlib.Path('/var/lib/pepisos/artcraft'))

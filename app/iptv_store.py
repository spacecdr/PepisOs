"""Streaming M3U imports and indexed local catalogue. No scheduled updates."""
import gzip, hashlib, html, io, json, socket, ssl, os, pathlib, re, shutil, sqlite3, threading, time, urllib.request, urllib.parse, urllib.error, uuid
ROOT=pathlib.Path(os.environ.get('PEPISOS_IPTV_DATA','/var/lib/pepisos/iptv'))
MAX_BYTES=4*1024**3
def video_options(settings):
 saved=settings.get('video') if settings.get('iptv_video_opt_in') is True else {}
 if not isinstance(saved,dict):saved={}
 return {key:saved.get(key) is True for key in ('deinterlace','buffer')}

def migrate_video_options(settings):
 if settings.get('iptv_video_opt_in') is True:return False
 settings['video']=video_options(settings)
 settings['iptv_video_opt_in']=True
 return True

def normalize_url(url):
 if not isinstance(url,str):raise ValueError('Indirizzo playlist non valido')
 url=re.sub(r'[\t\r\n ]+','',html.unescape(url.strip()))
 parts=urllib.parse.urlsplit(url)
 if parts.scheme not in ('http','https') or not parts.hostname:raise ValueError('Usa un indirizzo HTTP o HTTPS completo')
 return url

def import_error(error):
 if isinstance(error,urllib.error.HTTPError):
  return f'Il server della playlist ha risposto HTTP {error.code}. Nessuna playlist ricevuta. Riprova dal web o verifica il servizio della playlist.',f'http_{error.code}'
 if isinstance(error,(TimeoutError,socket.timeout)):return 'Il server non ha risposto entro il timeout. Riprova dal web.','timeout'
 if isinstance(error,urllib.error.URLError):
  if isinstance(error.reason,ssl.SSLError):return 'Connessione HTTPS non riuscita: certificato o protocollo TLS del server.','tls'
  return 'Impossibile raggiungere il server della playlist. Verifica rete e indirizzo.','network'
 if isinstance(error,ValueError):return str(error),'format'
 if isinstance(error,OSError) and error.errno==28:return 'Spazio su disco insufficiente per la playlist.','disk_full'
 return 'Trasferimento o indicizzazione interrotti. Riprova dal web.','import_failed'

class Store:
 def __init__(self,root=ROOT):
  self.root=pathlib.Path(root);self.root.mkdir(parents=True,exist_ok=True,mode=0o700);self.lock=threading.Lock();self.catalog_lock=threading.RLock();self.progress={'busy':False,'message':'Nessuna importazione in corso'}
  with self.prefs() as db:db.executescript('CREATE TABLE IF NOT EXISTS groups(id TEXT PRIMARY KEY,enabled INTEGER DEFAULT 0,favorite INTEGER DEFAULT 0); CREATE TABLE IF NOT EXISTS favorites(id TEXT PRIMARY KEY); CREATE TABLE IF NOT EXISTS voice_aliases(phrase TEXT PRIMARY KEY,cid TEXT NOT NULL);')
 def prefs(self):return sqlite3.connect(self.root/'preferences.sqlite',timeout=15)
 def current(self):
  try:return (self.root/'current').read_text().strip()
  except FileNotFoundError:return None
 def db(self):
  gen=self.current()
  if not gen:return None
  db=sqlite3.connect(f'file:{self.root/gen}/catalogue.sqlite?mode=ro',uri=True);db.row_factory=sqlite3.Row;return db
 def playlist_source(self,kind):
  files={'active':'source.json','pending':'pending-source.json'}
  if kind not in files:raise ValueError('Origine playlist non valida')
  try:return normalize_url(json.loads((self.root/files[kind]).read_text())['url'])
  except (FileNotFoundError,KeyError,ValueError,TypeError):return None
 def source_preview(self,kind):
  url=self.playlist_source(kind)
  if not url:return None
  parts=urllib.parse.urlsplit(url)
  # Paths and credentials can both contain provider tokens.
  return parts.scheme+'://'+parts.netloc.rsplit('@',1)[-1]+'/…'
 def status(self):
  result=dict(self.progress);db=self.db()
  if db:
   with db:result.update(dict(db.execute('SELECT key,value FROM metadata').fetchall()))
   db.close()
  result['configured']=bool(self.current());result['sources']={k:self.source_preview(k) for k in ('active','pending')}
  result['url_saved']=any(result['sources'].values());return result
 def reserve(self):
  if not self.lock.acquire(False):raise ValueError('Importazione già in corso')
  self.progress={'busy':True,'message':'Ricezione playlist','bytes':0,'channels':0}
  stage=self.root/('stage-'+uuid.uuid4().hex);stage.mkdir(mode=0o700);return stage
 def fail(self,stage,error=None):
  message,code=import_error(error)
  shutil.rmtree(stage,ignore_errors=True);self.progress={'busy':False,'message':'Importazione non riuscita','error':message+' Il catalogo precedente non è stato sostituito.','error_code':code};self.lock.release()
 def receive(self,stream,length,stage):
  if not 0<length<=MAX_BYTES or shutil.disk_usage(self.root).free<length*3+100*1024**2:raise ValueError('Dimensione o spazio disponibile insufficiente')
  remaining=length
  with open(stage/'playlist.m3u','wb') as f:
   while remaining:
    data=stream.read(min(262144,remaining))
    if not data:raise ValueError('Trasferimento interrotto')
    f.write(data);remaining-=len(data);self.progress['bytes']=length-remaining
 def start_url(self,url=None):
  if not url:
   source=self.root/'pending-source.json'
   if not source.exists():source=self.root/'source.json'
   try:url=json.loads(source.read_text())['url']
   except Exception:raise ValueError('Nessun indirizzo salvato')
  url=normalize_url(url);stage=self.reserve()
  try:
   pending=self.root/'pending-source.new';pending.write_text(json.dumps({'url':url}));pending.chmod(0o600);os.replace(pending,self.root/'pending-source.json')
  except Exception as error:self.fail(stage,error);raise ValueError('Impossibile conservare l’indirizzo sul dispositivo') from None
  def task():
   try:
    for attempt in range(1,4):
     self.progress.update(message=f'Contatto il server della playlist · tentativo {attempt}/3',attempt=attempt,bytes=0,started_at=time.time())
     try:
      request=urllib.request.Request(url,headers={'User-Agent':'VLC/3.0.21 LibVLC/3.0.21','Accept':'*/*','Accept-Encoding':'gzip, identity'})
      with urllib.request.urlopen(request,timeout=120) as response,open(stage/'playlist.m3u','wb') as out:
       encoding=response.headers.get('Content-Encoding','').lower()
       source=gzip.GzipFile(fileobj=response) if encoding=='gzip' else response
       self.progress.update(message='Scaricamento playlist in corso',http_status=response.status,last_activity=time.time())
       total=0
       while True:
        chunk=source.read1(262144)
        if not chunk:break
        total+=len(chunk)
        if total>MAX_BYTES or shutil.disk_usage(self.root).free<100*1024**2:raise ValueError('Playlist oltre 4 GiB o spazio su disco insufficiente')
        out.write(chunk);self.progress.update(bytes=total,last_activity=time.time())
      break
     except (urllib.error.URLError,TimeoutError,socket.timeout) as error:
      retryable=not isinstance(error,urllib.error.HTTPError) or error.code in (408,429) or 500<=error.code<=599
      if not retryable or attempt==3:raise
      detail=f'HTTP {error.code}' if isinstance(error,urllib.error.HTTPError) else 'connessione interrotta'
      self.progress.update(message=f'Server: {detail}. Nuovo tentativo tra {attempt*3} secondi.',last_activity=time.time())
      time.sleep(attempt*3)
    self.parse(stage,url)
   except Exception as error:self.fail(stage,error)
  threading.Thread(target=task,daemon=True).start()
 def parse_async(self,stage):
  def task():
   try:self.parse(stage)
   except Exception as error:self.fail(stage,error)
  threading.Thread(target=task,daemon=True).start()
 def parse(self,stage,url=None):
  self.progress['message']='Indicizzazione locale';db=sqlite3.connect(stage/'catalogue.sqlite')
  try:
   db.executescript('PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; CREATE TABLE channels(id TEXT PRIMARY KEY,gid TEXT,name TEXT,url TEXT,logo TEXT,position INTEGER); CREATE TABLE bouquets(id TEXT PRIMARY KEY,name TEXT,count INTEGER DEFAULT 0,position INTEGER); CREATE TABLE metadata(key TEXT PRIMARY KEY,value);')
   attrs=re.compile(r'([\w-]+)\s*=\s*"([^"]*)"');pending=None;group='';count=0
   with open(stage/'playlist.m3u','r',encoding='utf-8-sig',errors='replace') as source:
    for line in iter(lambda:source.readline(1024*1024+1),''):
     if len(line)>1024*1024:raise ValueError('Riga troppo lunga')
     line=line.strip()
     if line.startswith('#EXTINF:'):
      # The display name starts after the first comma outside quotes.
      quoted=False;sep=-1
      for pos,char in enumerate(line):
       if char=='"':quoted=not quoted
       elif char==',' and not quoted:sep=pos;break
      a=dict(attrs.findall(line[:sep] if sep>=0 else line));pending=(a,line[sep+1:].strip() if sep>=0 else a.get('tvg-name','Canale'));group=a.get('group-title','')
     elif line.startswith('#EXTGRP:'):group=line[8:].strip()
     elif line and not line.startswith('#') and pending:
      a,name=pending;pending=None
      if urllib.parse.urlsplit(line).scheme not in ('http','https','rtsp','rtmp','udp','rtp'):continue
      group=group or 'Senza bouquet';gid=hashlib.sha256(group.encode()).hexdigest()[:24]
      # Names/tvg-id remain stable when providers rotate stream credentials.
      cid=hashlib.sha256((gid+'\0'+a.get('tvg-id','')+'\0'+name).encode()).hexdigest()[:32]
      db.execute('INSERT OR IGNORE INTO bouquets VALUES(?,?,0,?)',(gid,group,count))
      inserted=db.execute('INSERT OR IGNORE INTO channels VALUES(?,?,?,?,?,?)',(cid,gid,name,line,a.get('tvg-logo',''),count)).rowcount
      if inserted:db.execute('UPDATE bouquets SET count=count+1 WHERE id=?',(gid,));count+=1
      if count%5000==0:db.commit();self.progress['channels']=count
   if not count:raise ValueError('Nessun canale valido')
   db.executescript('CREATE INDEX channel_group ON channels(gid,position); CREATE INDEX channel_order ON channels(position);')
   db.executemany('INSERT INTO metadata VALUES(?,?)',[('channels',count),('bouquets',db.execute('SELECT count(*) FROM bouquets').fetchone()[0]),('updated',int(time.time()))]);db.commit()
  finally:db.close()
  gen='catalogue-'+uuid.uuid4().hex;stage.rename(self.root/gen)
  with self.catalog_lock:
   pointer=self.root/'current.new';pointer.write_text(gen);os.replace(pointer,self.root/'current')
   self.prune_voice_aliases()
  if url:
   temp=self.root/'source.new';temp.write_text(json.dumps({'url':url}));temp.chmod(0o600);os.replace(temp,self.root/'source.json')
  else:(self.root/'source.json').unlink(missing_ok=True)
  (self.root/'pending-source.json').unlink(missing_ok=True)
  self.progress={'busy':False,'message':'Playlist pronta','channels':count}
  self.lock.release()
  # Keep the previous generation for readers during a live update; prune older ones.
  generations=sorted(self.root.glob('catalogue-*'),key=lambda p:p.stat().st_mtime,reverse=True)
  for old in generations[2:]:shutil.rmtree(old,ignore_errors=True)
 def groups(self,query='',offset=0,limit=100,screen=False):
  db=self.db()
  if not db:return []
  with self.prefs() as prefs:settings={r[0]:r[1:] for r in prefs.execute('SELECT id,enabled,favorite FROM groups')}
  rows=[]
  for row in db.execute('SELECT * FROM bouquets WHERE instr(lower(name),lower(?))>0 ORDER BY position',(query,)):
   item=dict(row);item['enabled'],item['favorite']=settings.get(item['id'],(0,0))
   if not screen or item['enabled']:rows.append(item)
   if not screen and len(rows)>=offset+limit:break
  db.close();return rows if screen else rows[offset:offset+limit]
 def set_group(self,gid,enabled=None,favorite=None):
  with self.prefs() as db:
   db.execute('INSERT OR IGNORE INTO groups(id) VALUES(?)',(gid,))
   for key,value in [('enabled',enabled),('favorite',favorite)]:
    if value is not None:db.execute(f'UPDATE groups SET {key}=? WHERE id=?',(int(bool(value)),gid))
 def favorite(self,cid):
  with self.prefs() as db:
   if db.execute('SELECT 1 FROM favorites WHERE id=?',(cid,)).fetchone():db.execute('DELETE FROM favorites WHERE id=?',(cid,))
   else:db.execute('INSERT INTO favorites VALUES(?)',(cid,))
 def channels(self,gid,offset=0,limit=10):
  db=self.db()
  if not db:return [],0
  db.execute('ATTACH DATABASE ? AS prefs',(str(self.root/'preferences.sqlite'),))
  cond='c.gid=? AND EXISTS(SELECT 1 FROM prefs.groups g WHERE g.id=c.gid AND g.enabled=1)';args=(gid,)
  if gid=='favorites':cond='c.id IN (SELECT id FROM prefs.favorites) AND c.gid IN (SELECT id FROM prefs.groups WHERE enabled=1)';args=()
  total=db.execute('SELECT count(*) FROM channels c WHERE '+cond,args).fetchone()[0]
  rows=[dict(r) for r in db.execute('SELECT c.*,EXISTS(SELECT 1 FROM prefs.favorites f WHERE f.id=c.id) AS favorite FROM channels c WHERE '+cond+' ORDER BY position LIMIT ? OFFSET ?',args+(limit,offset))];db.close();return rows,total
 def prune_voice_aliases(self):
  with self.catalog_lock:
   gen=self.current()
   if not gen:return
   with self.prefs() as db:
    db.execute('ATTACH DATABASE ? AS catalogue',(str(self.root/gen/'catalogue.sqlite'),))
    db.execute('DELETE FROM voice_aliases WHERE NOT EXISTS (SELECT 1 FROM catalogue.channels c WHERE c.id=voice_aliases.cid)')
 def alias_rows(self):
  db=self.db()
  if not db:return []
  try:
   db.execute('ATTACH DATABASE ? AS prefs',(str(self.root/'preferences.sqlite'),))
   return [dict(row) for row in db.execute(
     'SELECT a.phrase,c.id,c.name,b.name AS bouquet,coalesce(g.enabled,0) AS enabled '
     'FROM prefs.voice_aliases a JOIN channels c ON c.id=a.cid JOIN bouquets b ON b.id=c.gid '
     'LEFT JOIN prefs.groups g ON g.id=c.gid ORDER BY c.name COLLATE NOCASE,b.name,c.id,a.phrase')]
  finally:db.close()
 def search_channels(self,query):
  term=query.strip().casefold()
  if not term:return []
  db=self.db()
  if not db:return []
  try:
   db.create_function('fold',1,str.casefold,deterministic=True)
   db.execute('ATTACH DATABASE ? AS prefs',(str(self.root/'preferences.sqlite'),))
   return [dict(row) for row in db.execute(
     'SELECT c.id,c.name,b.name AS bouquet FROM channels c JOIN bouquets b ON b.id=c.gid '
     'WHERE c.gid IN (SELECT id FROM prefs.groups WHERE enabled=1) AND instr(fold(c.name),?) '
     'ORDER BY (fold(c.name)=?) DESC,(instr(fold(c.name),?)=1) DESC,c.position LIMIT 20',(term,term,term))]
  finally:db.close()
 def add_aliases(self,cid,phrases):
  with self.catalog_lock:
   if not self.voice_channel(cid):raise ValueError('Canale non disponibile nei bouquet abilitati')
   with self.prefs() as db:
    db.execute('BEGIN IMMEDIATE')
    existing=dict(db.execute('SELECT phrase,cid FROM voice_aliases'))
    for phrase in phrases:
     if phrase in existing and existing[phrase]!=cid:raise ValueError(f'«{phrase}» è già associata a un altro canale')
    if len(set(existing).union(phrases))>128:raise ValueError('Massimo 128 parole o frasi associate')
    db.executemany('INSERT OR IGNORE INTO voice_aliases VALUES(?,?)',[(p,cid) for p in phrases])
 def remove_alias(self,phrase):
  with self.prefs() as db:db.execute('DELETE FROM voice_aliases WHERE phrase=?',(phrase,))
 def voice_channel(self,cid):
  db=self.db()
  if not db:return None
  try:
   db.execute('ATTACH DATABASE ? AS prefs',(str(self.root/'preferences.sqlite'),))
   row=db.execute('SELECT c.gid,(SELECT COUNT(*) FROM channels p WHERE p.gid=c.gid AND p.position<c.position) AS idx FROM channels c JOIN prefs.groups g ON g.id=c.gid WHERE c.id=? AND g.enabled=1',(cid,)).fetchone()
   return tuple(row) if row else None
  finally:db.close()

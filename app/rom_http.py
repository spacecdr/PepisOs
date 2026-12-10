"""Streaming ROM management scoped to configured emulator folders."""
import json,os,pathlib,shutil,threading,time,urllib.parse,uuid,xml.etree.ElementTree as X
ROOT=pathlib.Path('/var/lib/pepisos/retro');ROMS=ROOT/'roms';LOCK=threading.RLock();INDEX_EVENT=threading.Event()
index_state={'busy':False,'message':''}
def systems():return json.loads((ROOT/'systems.json').read_text())
def resolve(system,relative='',allow_root=False):
 if system not in systems():raise ValueError('Console non valida')
 if not isinstance(relative,str) or len(relative)>1000 or any(ord(c)<32 for c in relative) or '\\' in relative:raise ValueError('Nome non valido')
 parts=pathlib.PurePosixPath(relative)
 if parts.is_absolute() or any(p in ('..','.') or p.startswith('.') for p in parts.parts):raise ValueError('Percorso non valido')
 base=(ROMS/system).resolve();target=(base/relative).resolve()
 if not target.is_relative_to(base) or (target==base and not allow_root):raise ValueError('Percorso non valido')
 # Do not permit mutations through links, even if their target is in the same tree.
 cursor=base
 for part in parts.parts:
  cursor=cursor/part
  if cursor.is_symlink():raise ValueError('Collegamento non modificabile dal pannello')
 return target
def active(path):
 try:
  state=json.loads(pathlib.Path('/run/pepisos-game.json').read_text());os.kill(int(state['pid']),0);game=pathlib.Path(state['rom'])
  return game==path or game.is_relative_to(path)
 except (OSError,ValueError,KeyError):return False
def gamelist(system):return ROOT/'.emulationstation/gamelists'/system/'gamelist.xml'
def metadata(system):
 try:return X.parse(gamelist(system)).getroot()
 except (OSError,X.ParseError):return X.Element('gameList')
def write_xml(path,root):
 path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_name(path.name+'.tmp');X.indent(root);X.ElementTree(root).write(tmp,encoding='utf-8',xml_declaration=True);os.replace(tmp,path)
def settings():
 try:return json.loads((ROOT/'rom-settings.json').read_text())
 except (OSError,ValueError):return {}
def setting(system,relative,visible=None,rename=None):
 values=settings();key=system+'/'+relative
 if rename is not None:
  if key in values:values[system+'/'+rename]=values.pop(key)
 elif visible is None:values.pop(key,None)
 else:values[key]={'visible':bool(visible)}
 tmp=ROOT/'rom-settings.json.tmp';tmp.write_text(json.dumps(values));os.replace(tmp,ROOT/'rom-settings.json')
def changed(system,old=None,new=None,visible=None):
 root=metadata(system)
 if old is not None:
  rel='./'+old;node=next((n for n in root.findall('game') if n.findtext('path')==rel),None)
  if new is not None:
   if node is not None:node.find('path').text='./'+new
   setting(system,old,rename=new)
  elif visible is not None:
   if node is None:node=X.SubElement(root,'game');X.SubElement(node,'path').text=rel;X.SubElement(node,'name').text=pathlib.Path(old).stem
   hidden=node.find('hidden')
   if hidden is None:hidden=X.SubElement(node,'hidden')
   hidden.text='false' if visible else 'true';setting(system,old,visible)
  else:
   if node is not None:root.remove(node)
   setting(system,old)
  write_xml(gamelist(system),root)
 if system=='mame-mame4all':INDEX_EVENT.set()
def start():
 def worker():
  import subprocess
  while True:
   INDEX_EVENT.wait();INDEX_EVENT.clear();time.sleep(1)
   with LOCK:
    index_state.update(busy=True,message='Aggiornamento catalogo arcade…')
    try:
     p=subprocess.run(['/usr/bin/python3','/opt/pepisos/audit_arcade.py'],capture_output=True,text=True,timeout=180)
     index_state.update(message='Catalogo aggiornato. Riapri Retrogaming per vedere le modifiche.' if p.returncode==0 else 'File salvato; indicizzazione non riuscita. Riprova Aggiorna catalogo.')
    except Exception:index_state.update(message='File salvato; aggiornamento catalogo da riprovare.')
    finally:index_state['busy']=False
 threading.Thread(target=worker,name='rom-index',daemon=True).start()
def get(handler,path):
 if not path.startswith('/api/roms'):return False
 q=urllib.parse.parse_qs(urllib.parse.urlsplit(handler.path).query)
 try:
  if path=='/api/roms/systems':
   result=[]
   for key,spec in systems().items():result.append({'id':key,'name':spec['name'],'extensions':spec['extensions']})
   handler.send(200,{'systems':result,'index':dict(index_state),'frontend_open':pathlib.Path('/run/pepisos-retro.json').exists()});return True
  system=q.get('system',[''])[0];relative=q.get('path',[''])[0];target=resolve(system,relative,True)
  if path=='/api/roms/list':
   search=q.get('q',[''])[0].lower()[:100];offset=max(0,int(q.get('offset',['0'])[0]));root=metadata(system);names={n.findtext('path','').removeprefix('./'):n for n in root.findall('game')};rows=[]
   if not target.is_dir():raise ValueError('Cartella non disponibile')
   for p in target.iterdir():
    if p.name.startswith('.') or p.is_symlink():continue
    rel=str(p.relative_to(ROMS/system));m=names.get(rel);title=m.findtext('name',p.stem) if m is not None else p.stem
    if search and search not in p.name.lower() and search not in title.lower():continue
    rows.append({'name':p.name,'title':title,'path':rel,'folder':p.is_dir(),'bytes':p.stat().st_size if p.is_file() else None,'visible':m.findtext('hidden')!='true' if m is not None else True,'playing':active(p)})
   rows.sort(key=lambda r:(not r['folder'],r['title'].lower()));handler.send(200,{'items':rows[offset:offset+100],'total':len(rows),'offset':offset,'path':relative,'free_bytes':shutil.disk_usage(ROOT).free,'index':dict(index_state)});return True
  if path=='/api/roms/download':
   if not target.is_file():raise ValueError('File non disponibile')
   with target.open('rb') as src:
    handler.send_response(200);handler.send_header('Content-Type','application/octet-stream');handler.send_header('Content-Length',str(target.stat().st_size));handler.send_header('Content-Disposition',"attachment; filename*=UTF-8''"+urllib.parse.quote(target.name));handler.end_headers();shutil.copyfileobj(src,handler.wfile,128*1024)
   return True
  handler.send(404,{'error':'Operazione ROM sconosciuta'})
 except (ValueError,KeyError,FileNotFoundError):handler.send(400,{'error':'Console, cartella o file non valido'})
 except OSError:handler.send(409,{'error':'File non disponibile o occupato'})
 return True
def post(handler,path,data):
 if not path.startswith('/api/roms/'):return False
 try:
  with LOCK:
   system=data.get('system','');relative=data.get('path','');target=resolve(system,relative,path=='/api/roms/refresh')
   if active(target):raise ValueError('Chiudi prima il gioco che usa questo file')
   if path=='/api/roms/refresh':
    INDEX_EVENT.set();handler.send(202,{'ok':True,'message':'Aggiornamento richiesto; riapri Retrogaming dopo il completamento.'});return True
   if path=='/api/roms/mkdir':target.mkdir(parents=False,exist_ok=False)
   elif path=='/api/roms/delete':
    if data.get('confirm') is not True:raise ValueError('Conferma la rimozione')
    if target.is_dir():target.rmdir() # Only empty directories, never recursive deletion.
    else:target.unlink()
    changed(system,relative)
   elif path=='/api/roms/rename':
    if system in ('mame-mame4all','arcade'):raise ValueError('Per gli arcade modifica il titolo: il nome ZIP identifica il gioco')
    new=data.get('destination','');dest=resolve(system,new)
    if target.is_dir():raise ValueError('Rinomina i singoli file; le cartelle possono contenere riferimenti')
    if dest.exists():raise ValueError('Esiste già un file con questo nome')
    if dest.suffix.lower()!=target.suffix.lower():raise ValueError('Mantieni l’estensione del file')
    target.rename(dest);changed(system,relative,new)
   elif path=='/api/roms/title':
    title=str(data.get('title','')).strip()
    if not target.is_file() or not title or len(title)>120 or any(ord(c)<32 for c in title):raise ValueError('Titolo non valido (massimo 120 caratteri)')
    root=metadata(system);node=next((n for n in root.findall('game') if n.findtext('path')=='./'+relative),None)
    if node is None:node=X.SubElement(root,'game');X.SubElement(node,'path').text='./'+relative
    name=node.find('name')
    if name is None:name=X.SubElement(node,'name')
    name.text=title;write_xml(gamelist(system),root)
   elif path=='/api/roms/visible':
    if not target.is_file():raise ValueError('Seleziona un gioco')
    changed(system,relative,visible=bool(data.get('visible')))
   else:raise ValueError('Operazione ROM sconosciuta')
  handler.send(200,{'ok':True,'message':'Modifica salvata. Riapri Retrogaming per aggiornare la lista sullo schermo.'})
 except (ValueError,FileNotFoundError,FileExistsError,OSError) as error:
  handler.send(409,{'error':str(error) if isinstance(error,ValueError) else 'Operazione non riuscita: verifica file, cartella vuota e spazio disponibile.'})
 return True
def upload(handler):
 stage=None
 try:
  if handler.headers.get('Content-Type','').split(';')[0]!='application/octet-stream':raise ValueError('File binario richiesto')
  if handler.headers.get('Transfer-Encoding'):raise ValueError('Caricamento senza dimensione non supportato')
  q=urllib.parse.parse_qs(urllib.parse.urlsplit(handler.path).query);system=q.get('system',[''])[0];relative=q.get('path',[''])[0];target=resolve(system,relative)
  if target.suffix.lower() not in set(systems()[system]['extensions'])|{'.bin','.img','.iso','.wav','.sbi','.sub','.ccd','.txt'}:raise ValueError('Estensione non supportata per questa console')
  length=int(handler.headers.get('Content-Length','0'))
  if not 0<length<=8*1024**3:raise ValueError('Dimensione non valida; massimo 8 GiB per file')
  if shutil.disk_usage(ROOT).free<length+128*1024**2:raise ValueError('Spazio insufficiente')
  if target.exists():raise ValueError('File già presente: rinominalo o rimuovilo prima di caricare la nuova copia')
  if not target.parent.is_dir():raise ValueError('Crea prima la cartella di destinazione')
  incoming=ROOT/'incoming';incoming.mkdir(exist_ok=True,mode=0o700);stage=incoming/(uuid.uuid4().hex+'.part');handler.connection.settimeout(120)
  with stage.open('xb') as out:
   remaining=length
   while remaining:
    block=handler.rfile.read(min(256*1024,remaining))
    if not block:raise ValueError('Caricamento interrotto')
    out.write(block);remaining-=len(block)
   out.flush();os.fsync(out.fileno())
  with LOCK:
   # Link is atomic and fails on an existing target, including parallel uploads.
   os.link(stage,target);target.chmod(0o644);changed(system)
  handler.send(201,{'ok':True,'message':'ROM caricata. Riapri Retrogaming per visualizzarla.'})
 except (ValueError,OSError,KeyError):
  handler.close_connection=True;handler.send(409,{'error':'Caricamento non riuscito: controlla formato, nome già presente, spazio e connessione.'})
 finally:
  if stage:stage.unlink(missing_ok=True)

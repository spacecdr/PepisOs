"""Bouquets, local playback controls and channel names for voice shortcuts."""
from ota_common import launch_marker
from display_session import CONSOLE_NAVIGATION, CONSOLE_REMOTE
import json, pathlib, re, socket, threading, time, urllib.parse
from iptv_store import Store
store=Store()
play_lock=threading.Lock()
ACTIONS={'up','down','left','right','ok','back','menu','exit','favorite','favorite_group','next','previous','play_pause','volume_up','volume_down','mute','launch'}
def get(handler,path):
 # Keep explicit page URLs available on either hostname and on the AP address.
 host=handler.headers.get('Host','').partition(':')[0].lower().rstrip('.')
 if path=='/' and host.partition('.')[0]=='telecomando':
  path='/telecomando'
 if path in ('/iptv','/iptv/'):
  handler.send_response(302);handler.send_header('Location','/telegrafo#iptv');handler.send_header('Content-Length','0');handler.send_header('Cache-Control','no-store');handler.end_headers();return True
 if path in ('/remote','/telecomando','/telecomando/'):
  handler.send(200,(pathlib.Path(__file__).parent/'iptv_remote.html').read_bytes(),'text/html; charset=utf-8');return True
 if path=='/api/iptv/status':handler.send(200,store.status());return True
 if path=='/api/iptv/channel-search':
  term=urllib.parse.parse_qs(urllib.parse.urlsplit(handler.path).query).get('q',[''])[0][:128]
  handler.send(200,{'channels':store.search_channels(term)});return True
 if path=='/api/iptv/bouquets':
  q=urllib.parse.parse_qs(urllib.parse.urlsplit(handler.path).query)
  try:offset=max(0,int(q.get('offset',['0'])[0]));rows=store.groups(q.get('q',[''])[0][:200],offset,100)
  except ValueError:handler.send(400,{'error':'Pagina non valida'});return True
  handler.send(200,{'bouquets':rows,'offset':offset,'more':len(rows)==100});return True
 return False
def remote(action):
 if action not in ACTIONS:raise ValueError('Comando sconosciuto')
 if action=='launch':
  if pathlib.Path('/run/pepisos-iptv.sock').exists():return
  launch_marker('iptv').touch();return
 try:send_local(action)
 except (FileNotFoundError,ConnectionRefusedError):
  if action not in (*CONSOLE_NAVIGATION,'volume_up','volume_down','mute'):raise
  # The console acknowledges only current input on its own foreground screen.
  with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as client:
   client.settimeout(1)
   client.bind('')  # Linux assigns a private abstract reply address.
   client.connect(CONSOLE_REMOTE)
   client.send(f'{time.monotonic()} {action}'.encode('ascii'))
   if client.recv(16)!=b'OK':raise ConnectionRefusedError
def send_local(action):
 with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
  client.settimeout(.5);client.connect('/run/pepisos-iptv.sock');client.sendall((action+'\n').encode())
def play_shortcut(cid,online,app_busy):
 if not isinstance(cid,str) or not re.fullmatch('[0-9a-f]{32}',cid):raise ValueError('Canale non valido')
 with play_lock:
  rows=store.alias_rows()
  if not any(r['id']==cid and r['enabled'] for r in rows):raise ValueError('Associazione assente o bouquet disabilitato')
  if not online:raise ValueError('Per avviare IPTV serve una connessione Internet')
  player=pathlib.Path('/run/pepisos-iptv.sock')
  launch=launch_marker('iptv')
  if not player.exists():
   if app_busy:raise ValueError('Torna alla console per avviare IPTV')
   launch.touch()
   deadline=time.monotonic()+12
   try:
    while not player.exists():
     if time.monotonic()>=deadline:raise ValueError('IPTV non si è aperta in tempo. Riprova dalla console')
     time.sleep(.1)
   finally:launch.unlink(missing_ok=True)
  with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
   client.settimeout(4);client.connect(str(player));client.sendall(('play:'+cid+'\n').encode())
   if client.makefile('rb').readline(8)!=b'OK\n':raise ValueError('Il lettore non ha potuto selezionare il canale')
def post(handler,path,data):
 if path=='/api/iptv/source':
  kind=data.get('kind')
  if kind not in ('active','pending'):handler.send(400,{'error':'Origine playlist non valida'});return True
  url=store.playlist_source(kind)
  if url:handler.send(200,{'url':url})
  else:handler.send(404,{'error':'Nessun URL salvato per questa playlist'})
  return True
 if path=='/api/iptv/import':
  try:store.start_url(data.get('url'))
  except ValueError as error:handler.send(400,{'error':str(error)});return True
  handler.send(202,{'ok':True});return True
 if path=='/api/iptv/bouquet':
  gid=data.get('id','')
  if len(gid)!=24 or any(c not in '0123456789abcdef' for c in gid):raise ValueError('Bouquet non valido')
  store.set_group(gid,data.get('enabled'));handler.send(200,{'ok':True});return True
 if path=='/api/iptv/remote':
  try:remote(data.get('action'))
  except OSError:
   message='Torna alla console per usare questo comando.' if data.get('action') in (*CONSOLE_NAVIGATION,'volume_up','volume_down','mute') else 'Apri prima IPTV sul PepisOs, oppure premi Avvia IPTV.'
   handler.send(409,{'error':message});return True
  handler.send(200,{'ok':True});return True
 return False
def upload(handler):
 stage=None
 if handler.headers.get('Content-Type','').split(';')[0]!='application/octet-stream':handler.send(415,{'error':'Inviare un file binario M3U'});return
 try:
  length=int(handler.headers.get('Content-Length','0'));stage=store.reserve()
  handler.connection.settimeout(60);store.receive(handler.rfile,length,stage);store.parse_async(stage);handler.send(202,{'ok':True})
 except Exception:
  if stage:store.fail(stage)
  handler.close_connection=True;handler.send(400,{'error':'Caricamento non riuscito o importazione già in corso. Limite 4 GiB; serve spazio libero per indicizzare.'})

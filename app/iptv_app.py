#!/usr/bin/python3
from display_session import terminal_open
from display_session import tty_mode
"""Native IPTV browser, transparent overlay and resilient playback."""
import re, copy, collections, fcntl, hashlib, io, json, os, pathlib, queue, select, signal, socket, threading, time, urllib.request
from PIL import Image, ImageDraw
from dashboard import Dashboard, E, W, H, C, txt, panel, gear
from iptv_store import Store
from iptv_video import Video
from instruments import record_event
PLAYBACK=pathlib.Path('/run/pepisos-iptv-playing')

class Recovery:
 def __init__(self):self.reset()
 def reset(self):self.attempt=0;self.due=None;self.started=0;self.last_progress=0;self.last_position=None;self.stable_since=None;self.message=''
 def failed(self,now,reason='Flusso interrotto'):
  if self.due is not None:return
  if self.attempt>=3:self.due=now+30;self.message='Segnale interrotto · nuovo ciclo tra 30 secondi'
  else:self.due=now+1;self.message=f'Riconnessione {self.attempt+1} / 3'
  record_event('IPTV',reason+' · '+self.message,warning=True)
 def tick(self,now):
  if self.due is None or now<self.due:return False
  if self.attempt>=3:
   self.attempt=0;self.message='Connessione al segnale…'
  else:
   self.attempt+=1;self.message=f'Riconnessione {self.attempt} / 3'
  self.due=None;self.started=now;self.last_progress=now;self.stable_since=None;self.last_position=None;return True
 def progress(self,pos,now,paused=False):
  if paused:
   self.last_progress=now;self.stable_since=None
   return
  if pos is not None and (self.last_position is None or pos!=self.last_position):
   self.last_position=pos;self.last_progress=now
   if self.stable_since is None:self.stable_since=now
   if now-self.stable_since>=30:self.attempt=0
   self.message=''
  elif now-self.last_progress>=(12 if self.last_position is None else 8):
   self.stable_since=None;self.failed(now,'Riproduzione bloccata')
class Logos:
 def __init__(self,root):
  self.root=root/'logos';self.root.mkdir(exist_ok=True);self.cache=collections.OrderedDict();self.pending=set();self.queue=queue.Queue(maxsize=80);threading.Thread(target=self.worker,daemon=True).start()
 def get(self,url):
  if not url or not url.startswith(('http://','https://')):return None
  key=hashlib.sha256(url.encode()).hexdigest()
  if key in self.cache:self.cache.move_to_end(key);return self.cache[key]
  if key not in self.pending:
   try:self.queue.put_nowait((key,url));self.pending.add(key)
   except queue.Full:pass
  return None
 def worker(self):
  Image.MAX_IMAGE_PIXELS=12_000_000
  while True:
   key,url=self.queue.get();image=None;path=self.root/(key+'.png')
   try:
    if path.exists():image=Image.open(path).convert('RGBA')
    else:
     with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'PepisOs-IPTV/1.0'}),timeout=6) as r:raw=r.read(2*1024**2+1)
     if len(raw)>2*1024**2:raise ValueError('Logo troppo grande')
     image=Image.open(io.BytesIO(raw));image.thumbnail((96,64));image=image.convert('RGBA');image.save(path)
    image.thumbnail((80,48))
   except Exception:pass
   self.cache[key]=image
   while len(self.cache)>200:self.cache.popitem(last=False)
   self.pending.discard(key);self.queue.task_done()
   # Bound persistent logo cache to 64 MiB, lazily.
   if len(self.cache)%50==0:
    files=sorted(self.root.glob('*.png'),key=lambda p:p.stat().st_mtime);total=sum(p.stat().st_size for p in files)
    for old in files:
     if total<=64*1024**2:break
     try:total-=old.stat().st_size;old.unlink()
     except OSError:pass
class IPTV(Dashboard):
 def __init__(self):
  super().__init__(False);self.scene_paused=True;self.store=Store();self.logos=Logos(self.store.root);self.video=Video();self.cursor_moved=time.monotonic();self.menu=True;self.playing=None;self.pane=0;self.left_index=0;self.channel_index=0;self.group_offset=0;self.channel_offset=0;self.rows=[];self.left=[];self.total=0;self.current_group=None;self.recovery=Recovery();self.revision=None;self.last_refresh=0;self.dirty=True;self.message='';self.remote=queue.Queue(maxsize=40);self.pending_image=None;self.view_lock=threading.RLock();self.image_event=threading.Event();self.image_thread=threading.Thread(target=self.draw_worker,daemon=True);self.image_thread.start();self.refresh();self.open_remote();self.tty=os.open('/dev/tty1',os.O_RDWR|os.O_NOCTTY);tty_mode(self.tty,1)
 def open_remote(self):
  PLAYBACK.unlink(missing_ok=True)
  path='/run/pepisos-iptv.sock';pathlib.Path(path).unlink(missing_ok=True);self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.sock.bind(path);os.chmod(path,0o600);self.sock.listen(5);self.sock.settimeout(.5)
  def worker():
   while self.running:
    try:
     client,_=self.sock.accept()
     with client:
      client.settimeout(.3);action=client.recv(64).decode().strip()
      if re.fullmatch(r'play:[0-9a-f]{32}',action):
       done=threading.Event();reply=[]
       try:self.remote.put_nowait((time.monotonic(),('tune:'+action[5:],done,reply)))
       except queue.Full:pass
       else:done.wait(2.5)
       client.sendall(b'OK\n' if reply and reply[0] else b'NO\n')
       continue
      if action=='current':
       playing=self.playing;client.sendall(((playing['id'] if playing else '')+'\n').encode());continue
      if re.fullmatch(r'tune:[0-9a-f]{32}',action) or action in {'up','down','left','right','ok','back','menu','exit','favorite','favorite_group','next','previous','play_pause','volume_up','volume_down','mute'}:
       try:self.remote.put_nowait((time.monotonic(),action))
       except queue.Full:pass
    except (OSError,UnicodeError):pass
  threading.Thread(target=worker,daemon=True).start()
 def refresh(self):
  groups=self.store.groups(screen=True);old=self.current_group;old_kind=self.left[self.left_index].get('kind') if self.left else None
  self.left=[{'id':'favorites','name':'★ Canali preferiti','kind':'special'}]
  self.left += [dict(g,name='★ '+g['name'],kind='favorite') for g in groups if g['favorite']]
  self.left += [dict(g,kind='group') for g in groups]
  self.left_index=next((i for i,g in enumerate(self.left) if g['id']==old and g.get('kind')==old_kind),next((i for i,g in enumerate(self.left) if g['id']==old),min(self.left_index,len(self.left)-1)))
  if old is None and groups:self.left_index=1+sum(bool(g['favorite']) for g in groups)
  self.current_group=self.left[self.left_index]['id'];self.load_channels();self.revision=self.store.current();self.dirty=True
  # Stop streams removed by a newly applied web filter.
  if self.playing and self.playing['gid'] not in {g['id'] for g in groups}:self.video.command('stop');self.playing=None;PLAYBACK.unlink(missing_ok=True);self.menu=True;self.recovery.reset()
 def load_channels(self):
  self.rows,self.total=self.store.channels(self.current_group,self.channel_offset,8)
  if not self.rows and self.channel_offset:self.channel_offset=0;self.rows,self.total=self.store.channels(self.current_group,0,8)
  self.channel_index=min(self.channel_index,max(0,len(self.rows)-1));self.dirty=True
 def selected(self):return self.rows[self.channel_index] if self.rows else None
 def play(self,row):
  if not row:return
  PLAYBACK.touch()
  self.playing=dict(row);self.menu=False;self.recovery.reset();now=time.monotonic();self.recovery.started=now;self.recovery.last_progress=now;self.recovery.message='Connessione al segnale…';self.video.command('loadfile',row['url'],'replace');self.message='';self.dirty=True
 def move_channel(self,delta):
  if not self.total:return
  absolute=max(0,min(self.total-1,self.channel_offset+self.channel_index+delta));self.channel_offset=absolute//8*8;self.channel_index=absolute%8;self.load_channels()
 def action(self,action):
  if action.startswith('tune:'):
   location=self.store.voice_channel(action[5:])
   if location:
    gid,idx=location;self.refresh()
    group=next((i for i,g in enumerate(self.left) if g['id']==gid),None)
    if group is not None:
     self.current_group=gid;self.left_index=group;self.channel_offset=idx//8*8;self.channel_index=idx%8;self.load_channels()
     row=self.selected()
     if row and row['id']==action[5:]:self.modal=None;self.pane=1;self.play(row);return True
   return
  if action=='exit':self.running=False;return
  if action=='power':self.modal='power';self.modal_focus=0;self.dirty=True;return
  if self.modal=='power':
   if action in ('back','menu'):self.modal=None
   elif action in ('up','down','left','right'):self.modal_focus=(self.modal_focus+(-1 if action in ('up','left') else 1))%4
   elif action=='ok':
    if self.modal_focus:self.activate(('cancel','suspend','reboot','poweroff')[self.modal_focus])
    else:self.modal=None
   self.dirty=True;return
  if action in ('volume_up','volume_down','mute','brightness_up','brightness_down'):super().activate(action);self.dirty=True;return
  if action=='back':
   if self.playing:self.menu=False
   else:self.running=False
  elif action=='menu':self.menu=not self.menu if self.playing else True
  elif action=='play_pause':self.video.command('cycle','pause')
  elif action in ('next','previous'):self.move_channel(1 if action=='next' else -1);self.play(self.selected())
  elif action=='favorite_group':
   if self.current_group!='favorites':
    g=self.left[self.left_index];self.store.set_group(g['id'],favorite=not g.get('favorite',False));self.refresh()
  elif action=='favorite':
   row=self.selected() if self.menu else self.playing
   if row:self.store.favorite(row['id']);self.load_channels()
  elif not self.menu:
   if action in ('ok','up','down','left','right'):self.menu=True
  elif action=='ok':
   if self.pane==0:self.pane=1
   else:self.play(self.selected())
  elif action=='left':self.pane=0
  elif action=='right':self.pane=1
  elif action in ('up','down'):
   delta=1 if action=='down' else -1
   if self.pane==0:
    self.left_index=max(0,min(len(self.left)-1,self.left_index+delta));self.current_group=self.left[self.left_index]['id'];self.channel_index=0;self.channel_offset=0;self.load_channels()
   else:self.move_channel(delta)
  self.dirty=True
 def click(self):
  if self.modal=='power':super().click();self.dirty=True;return
  if not self.menu:self.action('menu');return
  x,y=self.cursor
  if y<95:
   if x>1090:self.action('exit')
   elif x>900:self.action('back')
   elif x>695:self.action('power')
   return
  if 124<=y<636:
   if x<412:
    idx=self.group_offset+int((y-124)//64)
    if idx<len(self.left):
     self.left_index=idx;self.current_group=self.left[idx]['id'];self.pane=0;self.channel_index=0;self.channel_offset=0;self.load_channels()
     if x>365:self.action('favorite_group')
   elif x>430:
    idx=int((y-124)//64)
    if idx<len(self.rows):
     self.channel_index=idx;self.pane=1
     if x>1175:self.action('favorite')
     else:self.play(self.selected())
  elif y>=638:
   if x<200:self.pane=0;self.action('up')
   elif x<410:self.pane=0;self.action('down')
   elif x<800:self.pane=1;self.move_channel(-8)
   else:self.pane=1;self.move_channel(8)
  self.dirty=True
 def scroll(self,value):
  self.action('up' if value>0 else 'down')
 def event(self,dev,e):
  if e.type==E.EV_KEY and e.code in (E.KEY_ESC,E.KEY_F4):
   if e.value==1:
    if e.code==E.KEY_F4:self.action('exit')
    elif self.modal or not self.playing:self.action('back')
    else:self.action('menu')
   return
  if e.type==E.EV_KEY and e.code in (E.KEY_VOLUMEUP,E.KEY_VOLUMEDOWN,E.KEY_MUTE,E.KEY_BRIGHTNESSUP,E.KEY_BRIGHTNESSDOWN,E.KEY_MICMUTE):return
  if e.type in (E.EV_REL,E.EV_ABS):self.cursor_moved=time.monotonic()
  if self.modal=='power':
   if e.type==E.EV_KEY and e.value in (1,2):
    mapping={E.KEY_LEFT:'left',E.KEY_RIGHT:'right',E.KEY_UP:'up',E.KEY_DOWN:'down',E.KEY_TAB:'right',E.KEY_ENTER:'ok',E.KEY_KPENTER:'ok',E.KEY_ESC:'back'}
    if e.code in mapping:self.action(mapping[e.code]);return
   super().event(dev,e);self.dirty=True;return
  if e.type==E.EV_REL and e.code==E.REL_WHEEL:
   self.scroll(e.value);return
  if e.type==E.EV_KEY and e.code==E.BTN_TOOL_DOUBLETAP:
   super().event(dev,e);return
  if e.type==E.EV_KEY and e.code not in (E.BTN_TOUCH,E.BTN_LEFT):
   if e.value not in (1,2):return
   mapping={E.KEY_UP:'up',E.KEY_DOWN:'down',E.KEY_LEFT:'left',E.KEY_RIGHT:'right',E.KEY_ENTER:'ok',E.KEY_KPENTER:'ok',E.KEY_SPACE:'ok',E.KEY_ESC:'back',E.KEY_BACKSPACE:'back',E.KEY_F:'favorite',E.KEY_B:'favorite_group',E.KEY_HOME:'exit',E.KEY_PAGEUP:'previous',E.KEY_PAGEDOWN:'next',E.KEY_PLAYPAUSE:'play_pause',E.KEY_NEXTSONG:'next',E.KEY_PREVIOUSSONG:'previous',E.KEY_VOLUMEUP:'volume_up',E.KEY_VOLUMEDOWN:'volume_down',E.KEY_MUTE:'mute',E.KEY_BRIGHTNESSUP:'brightness_up',E.KEY_BRIGHTNESSDOWN:'brightness_down'}
   if e.code==E.KEY_TAB:self.pane=1-self.pane;self.dirty=True
   elif e.code in mapping:self.action(mapping[e.code])
   return
  super().event(dev,e)
 def draw(self):
  im=Image.new('RGBA',(W,H),(0,0,0,0) if self.playing else (16,23,25,255));d=ImageDraw.Draw(im)
  if self.menu:
   d.rounded_rectangle((16,14,1264,706),18,fill=(12,20,22,125) if self.playing else (16,23,25,255),outline=C['copper'],width=3);gear(d,850,53,35)
   txt(d,(38,28),'PepisOs / TELEVISIONE',28,'gold','serif');txt(d,(40,76),'BOUQUET E PREFERITI',12,'brass','bold')
   for box,label in [((695,30,895,85),'ALIMENTAZIONE'),((912,30,1082,85),'TORNA AL VIDEO' if self.playing else 'CONSOLE'),((1100,30,1240,85),'ESCI IPTV')]:
    d.rounded_rectangle(box,8,fill=C['dark'],outline=C['copper'],width=2);txt(d,(box[0]+12,box[1]+18),label,13,'gold','bold')
   d.line((40,105,1240,105),fill=C['brass'],width=2)
   for n,g in enumerate(self.left[self.group_offset:self.group_offset+8]):
    idx=n+self.group_offset;y=124+n*64;selected=idx==self.left_index
    d.rounded_rectangle((36,y,410,y+56),7,fill=(41,54,54,205) if selected else (18,28,30,170),outline=C['gold'] if selected and self.pane==0 else C['copper'],width=3 if selected and self.pane==0 else 1)
    txt(d,(50,y+9),g['name'],17,'gold' if selected else 'ink','bold' if selected else 'sans',310,translate=g['id']=='favorites')
    txt(d,(50,y+36),'PREFERITI' if g['id']=='favorites' else str(g['count'])+' canali',10,'dim')
    if g['id']!='favorites':txt(d,(377,y+17),'★' if g.get('favorite') else '☆',20,'gold')
   for n,row in enumerate(self.rows):
    y=124+n*64;selected=n==self.channel_index;active=self.playing and self.playing['id']==row['id'];d.rounded_rectangle((432,y,1240,y+56),7,fill=(41,54,54,205) if selected else (18,28,30,170),outline=C['gold'] if selected and self.pane==1 else C['copper'],width=3 if selected and self.pane==1 else 1)
    logo=self.logos.get(row['logo'])
    if logo:im.alpha_composite(logo,(444+(80-logo.width)//2,y+(56-logo.height)//2))
    else:d.rounded_rectangle((450,y+9,510,y+45),5,outline=C['brass']);txt(d,(468,y+14),'TV',14,'brass','bold')
    txt(d,(534,y+15),('▶ ' if active else '')+row['name'],21,'gold' if active else 'ink',maxw=630,translate=False);txt(d,(1196,y+15),'★' if row['favorite'] else '☆',23,'gold')
   if not self.rows:
    lines=(['Nessun canale preferito.','Scegli un bouquet a sinistra, poi usa ★ oppure F.','I preferiti restano salvati sul PepisOs.'] if self.current_group=='favorites' and len(self.left)>1 else ['Nessun canale in questa selezione.','Apri http://'+(self.s.get('ip') or '10.42.0.1')+'/iptv','Carica la lista e abilita almeno un bouquet.'])
    for n,line in enumerate(lines):txt(d,(465,245+n*40),line,19,'dim',maxw=730)
   for x,label in [(48,'▲ Bouquet'),(230,'▼ Bouquet'),(470,'◀ Pagina'),(990,'Pagina ▶')]:txt(d,(x,645),label,16,'gold')
   txt(d,(708,646),f'{self.channel_offset+1 if self.total else 0}–{min(self.channel_offset+8,self.total)} / {self.total}',14,'dim')
   txt(d,(40,685),'← → pannelli  ·  ↑ ↓ naviga  ·  INVIO apri  ·  ESC lista/video  ·  F4 esci  ·  F ★ canale  ·  B ★ bouquet',12,'dim')
  message=self.recovery.message if self.playing else self.message
  if self.playing and self.recovery.due:
   message+=f' · {max(0,int(self.recovery.due-time.monotonic()))} s'
  if message:
   d.rounded_rectangle((320,580,1200,630),8,fill=(12,20,22,235),outline=C['copper']);txt(d,(340,595),message,18,'gold',maxw=840)
  osd=self.osd if self.osd and time.time()-self.osd['time']<2 else self.s.get('osd')
  if osd and time.time()-osd['time']<2:
   d.rounded_rectangle((440,30,850,100),10,fill=(12,20,22,240),outline=C['gold']);txt(d,(460,44),osd['label']+' · '+osd['text'],19,'gold',maxw=370)
  if self.modal=='power':self.draw_modal(d,im)
  return im
 def draw_worker(self):
  last_key=None
  while self.running:
   self.image_event.wait(.1);self.image_event.clear()
   try:
    with self.view_lock:
     key=(self.modal,self.modal_focus,self.menu,self.pane,self.left_index,self.channel_index,self.channel_offset,self.current_group,self.playing['id'] if self.playing else None,tuple((g['id'],g.get('favorite')) for g in self.left),tuple((r['id'],r['favorite']) for r in self.rows),len(self.logos.cache),self.recovery.message,int(self.recovery.due-time.monotonic()) if self.recovery.due else None,json.dumps(self.s.get('osd')) if self.s.get('osd') and time.time()-self.s['osd']['time']<2 else None,json.dumps(self.osd) if self.osd and time.time()-self.osd['time']<2 else None)
     if key==last_key:continue
     view=copy.copy(self);view.left=list(self.left);view.rows=list(self.rows);view.cursor=list(self.cursor)
    began=time.monotonic();im=view.draw();self.draw_ms=round((time.monotonic()-began)*1000,1);last_key=key
    self.pending_image=im.tobytes()
   except Exception as e:print('IPTV draw:',repr(e),flush=True)
 def update_playback(self,now):
  while True:
   try:generation,event,value=self.video.events.get_nowait()
   except queue.Empty:break
   if self.playing and generation==self.video.generation:
    if event=='end':self.recovery.failed(now)
    elif event=='loaded' and self.recovery.due is None:self.recovery.last_progress=now
  if self.playing:
   snap=self.video.snapshot
   try:pos=float(snap.get('time-pos'))
   except (TypeError,ValueError):pos=None
   current=snap.get('generation')==self.video.generation
   if current and snap.get('moving_video'):pos=self.video.frames_rendered
   if self.recovery.due is None:
    self.recovery.progress(pos if current else None,now,current and snap.get('pause')=='yes' and snap.get('paused-for-cache')!='yes')
   if self.recovery.tick(now):self.video.command('loadfile',self.playing['url'],'replace')
 def loop(self):
  last_report=0;last_pixels=None;frame_times=collections.deque(maxlen=300);last_frame=None;started=time.monotonic();frames=0
  try:
   while self.running:
    now=time.monotonic()
    with self.view_lock:
     if now-self.last_device>2:self.input_devices();self.last_device=now
     for dev in select.select(list(self.devices.values()),[],[],0)[0] if self.devices else []:
      try:
       for event in dev.read():
        if not terminal_open():self.event(dev,event)
      except OSError:
       self.devices.pop(dev.path,None)
       try:dev.close()
       except OSError:pass
     while True:
      try:stamp,action=self.remote.get_nowait()
      except queue.Empty:break
      if isinstance(action,tuple):
       command,done,reply=action
       try:reply.append(now-stamp<2 and self.action(command))
       finally:done.set()
      elif now-stamp<2:self.action(action)
     self.update_playback(now)
     if now-self.last_refresh>3:self.refresh();self.last_refresh=now
     self.group_offset=max(0,min(self.group_offset,self.left_index))
     if self.left_index>=self.group_offset+8:self.group_offset=self.left_index-7
     if self.dirty:self.image_event.set();self.dirty=False
    pixels=self.pending_image
    if pixels and pixels is not last_pixels:self.video.upload(pixels);last_pixels=pixels
    if last_pixels:
     request=pathlib.Path('/run/pepisos-iptv-screenshot.request');shot='/var/lib/pepisos/iptv-screen.png' if request.exists() else None;self.video.present(bool(self.playing),shot,self.cursor if not self.playing or time.monotonic()-self.cursor_moved<2.5 else None)
     if shot:request.unlink(missing_ok=True)
    else:time.sleep(.005)
    elapsed=time.monotonic()-now
    if elapsed<1/60:time.sleep(1/60-elapsed)
    stamp=time.monotonic();frames+=1
    if last_frame:frame_times.append((stamp-last_frame)*1000)
    last_frame=stamp
    if now-last_report>1:
     pathlib.Path('/run/pepisos-iptv.json').write_text(json.dumps({'scene_ms':getattr(self,'draw_ms',None),'timings':self.video.timings,'fps':round(frames/max(.001,stamp-started),1),'frame_p95_ms':round(sorted(frame_times)[int((len(frame_times)-1)*.95)],1) if frame_times else None,'cursor_visible':not self.playing or time.monotonic()-self.cursor_moved<2.5,'modal':self.modal,'left_index':self.left_index,'channel_index':self.channel_index,'active':True,'menu':self.menu,'pane':self.pane,'groups':len(self.left),'channels':self.total,'playing':bool(self.playing),'attempt':self.recovery.attempt,'retry_in':None if self.recovery.due is None else round(max(0,self.recovery.due-now),1),'gpu':self.video.device,'video':self.video.snapshot}));last_report=now
     if stamp-started>10:started=stamp;frames=0
  finally:
   self.running=False;self.image_event.set();self.release_inputs();self.sock.close();PLAYBACK.unlink(missing_ok=True);pathlib.Path('/run/pepisos-iptv.sock').unlink(missing_ok=True);pathlib.Path('/run/pepisos-iptv.json').unlink(missing_ok=True);self.video.close();tty_mode(self.tty,0);os.close(self.tty)
if __name__=='__main__':
 app=IPTV();signal.signal(signal.SIGTERM,lambda *a:setattr(app,'running',False));signal.signal(signal.SIGINT,lambda *a:setattr(app,'running',False));app.loop()

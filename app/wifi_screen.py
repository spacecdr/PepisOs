"""Local Wi-Fi setup. Italian physical keyboard via xkbcommon, no display server."""
import ctypes as c, pathlib, re
from evdev import ecodes as E
from PIL import Image
from gpu_display import logical_draw
class Names(c.Structure):_fields_=[(k,c.c_char_p) for k in ('rules','model','layout','variant','options')]
class Keyboard:
 def __init__(self):
  self.lib=c.CDLL('libxkbcommon.so.0')
  def bind(name,args,result):fn=getattr(self.lib,name);fn.argtypes=args;fn.restype=result;return fn
  self.context=bind('xkb_context_new',[c.c_int],c.c_void_p)(0);settings={}
  try:settings=dict(re.findall(r'^(XKB\w+)="([^"\n]*)"',pathlib.Path('/etc/default/keyboard').read_text(),re.M))
  except OSError:pass
  names=Names(None,settings.get('XKBMODEL','pc105').encode(),settings.get('XKBLAYOUT','it').encode(),settings.get('XKBVARIANT','').encode(),settings.get('XKBOPTIONS','').encode())
  self.map=bind('xkb_keymap_new_from_names',[c.c_void_p,c.POINTER(Names),c.c_int],c.c_void_p)(self.context,c.byref(names),0);self.state=bind('xkb_state_new',[c.c_void_p],c.c_void_p)(self.map)
  if not self.state:raise RuntimeError('Mappa tastiera non disponibile')
  self.update=bind('xkb_state_update_key',[c.c_void_p,c.c_uint,c.c_int],c.c_int);self.get=bind('xkb_state_key_get_utf8',[c.c_void_p,c.c_uint,c.c_char_p,c.c_size_t],c.c_int)
 def feed(self,event):
  code=event.code+8
  if event.value!=2:self.update(self.state,code,int(bool(event.value)))
  if not event.value:return ''
  buf=c.create_string_buffer(64);self.get(self.state,code,buf,64);return buf.value.decode('utf-8',errors='ignore')
class WifiPanel:
 def __init__(self):self.keyboard=Keyboard();self.reset()
 def reset(self):self.tab='scan';self.index=0;self.offset=0;self.zone=0;self.form=False;self.password='';self.reveal=False;self.form_focus=0;self.selected=None;self.forget=None;self.error=''
 def open(self,ui):self.reset();ui.modal='network';ui.work.put(('/api/scan',{}))
 def rows(self,ui):return ui.s.get('saved' if self.tab=='saved' else 'networks',[])
 def choose(self,ui):
  rows=self.rows(ui)
  if not rows:return
  row=rows[min(self.index,len(rows)-1)]
  if self.tab=='saved':
   self.forget=dict(row);self.form_focus=0;return
  known=next((p for p in ui.s.get('saved',[]) if p['ssid']==row['ssid']),None)
  if known:
   ui.work.put(('/api/connect',{'uuid':known['uuid']}));self.error='Connessione alla rete salvata richiesta.';return
  security=row.get('security','OPEN').upper()
  if 'WEP' in security or '802.1X' in security or 'ENTERPRISE' in security:self.error='Sicurezza non supportata. Scegli una rete WPA personale o aperta.';return
  self.selected=dict(row);self.selected['key_mgmt']='open' if security in ('OPEN','--','') else 'sae' if 'WPA3' in security and 'WPA2' not in security else 'wpa-psk';self.password='';self.reveal=False;self.form=True;self.form_focus=0;self.error=''
  if self.selected['key_mgmt']=='open':self.connect(ui)
 def connect(self,ui):
  if not self.selected:return
  if self.selected['key_mgmt']!='open' and not (8<=len(self.password)<=63 or len(self.password)==64 and all(x in '0123456789abcdefABCDEF' for x in self.password)):
   self.error='La password richiede 8–63 caratteri oppure 64 cifre esadecimali.';return
  ui.work.put(('/api/connect',{'ssid':self.selected['ssid'],'password':self.password,'security':self.selected['key_mgmt']}));self.password='';self.form=False;self.error='Connessione richiesta. La rete sarà salvata solo se riesce.'
 def finish_forget(self,ui,confirmed):
  if confirmed and self.forget:
   ui.work.put(('/api/forget',{'uuid':self.forget['uuid']}))
   self.error='Rimozione della rete richiesta.'
  self.forget=None
 def button(self,ui,zone):
  if zone==1:ui.work.put(('/api/scan',{}));self.tab='scan';self.index=0
  elif zone==2:self.tab='saved' if self.tab=='scan' else 'scan';self.index=0;self.offset=0
  elif zone==3:ui.work.put(('/api/ap',{}));self.error='Apertura PepisOs-Setup richiesta.'
  elif zone==4:self.password='';ui.modal=None
 def event(self,ui,event):
  if event.type!=E.EV_KEY or E.BTN_MISC<=event.code<E.KEY_OK:return False
  text=self.keyboard.feed(event)
  if event.value not in (1,2):return True
  code=event.code
  if code in (E.KEY_VOLUMEUP,E.KEY_VOLUMEDOWN,E.KEY_MUTE,E.KEY_BRIGHTNESSUP,E.KEY_BRIGHTNESSDOWN):return False
  if self.forget:
   if event.value!=1:return True
   if code==E.KEY_ESC:self.finish_forget(ui,False)
   elif code in (E.KEY_TAB,E.KEY_LEFT,E.KEY_RIGHT):self.form_focus=1-self.form_focus
   elif code in (E.KEY_ENTER,E.KEY_KPENTER,E.KEY_SPACE):self.finish_forget(ui,self.form_focus==1)
   return True
  if self.form:
   if code==E.KEY_ESC:self.form=False;self.password='';self.error=''
   elif code==E.KEY_TAB:self.form_focus=(self.form_focus+1)%4
   elif code in (E.KEY_ENTER,E.KEY_KPENTER):
    if self.form_focus==1:self.reveal=not self.reveal
    elif self.form_focus==3:self.form=False;self.password=''
    else:self.connect(ui)
   elif code==E.KEY_BACKSPACE and self.form_focus==0:self.password=self.password[:-1]
   elif code==E.KEY_DELETE and self.form_focus==0:self.password=''
   elif text and self.form_focus==0 and len(self.password)<64 and all(ord(ch)>=32 for ch in text):self.password+=text
  else:
   if code==E.KEY_ESC:ui.modal=None;self.password=''
   elif code==E.KEY_TAB:self.zone=(self.zone+1)%5
   elif code in (E.KEY_LEFT,E.KEY_RIGHT):self.zone=(self.zone+(-1 if code==E.KEY_LEFT else 1))%5
   elif code in (E.KEY_UP,E.KEY_DOWN):self.zone=0;self.index=max(0,min(max(0,len(self.rows(ui))-1),self.index+(1 if code==E.KEY_DOWN else -1)))
   elif code in (E.KEY_ENTER,E.KEY_KPENTER,E.KEY_SPACE):self.choose(ui) if self.zone==0 else self.button(ui,self.zone)
  self.offset=max(0,min(self.offset,self.index))
  if self.index>=self.offset+6:self.offset=self.index-5
  return True
 def target(self,ui):
  x,y=ui.cursor
  if self.forget:
   boxes=[((145,480,600,540),0),((650,480,1135,540),1)]
   kind='forget'
  elif self.form:
   boxes=[((145,198,1135,259),0),((145,281,460,326),1),((145,480,600,540),3),((650,480,1135,540),2)]
   kind='form'
  else:
   if 140<=x<=1140 and 190<=y<526:
    row,dy=divmod(int(y-190),56)
    if dy<=49 and row+self.offset<len(self.rows(ui)):return 'row',row+self.offset
   boxes=[((140,580,355,625),1),((375,580,635,625),2),((655,580,915,625),3),((935,580,1140,625),4)]
   kind='button'
  return next(((kind,key) for (left,top,right,bottom),key in boxes if left<=x<=right and top<=y<=bottom),None)
 def click(self,ui):
  hit=self.target(ui)
  if hit is None:return
  kind,key=hit
  if kind=='forget':self.finish_forget(ui,key==1)
  elif kind=='form':
   self.form_focus=key
   if key==1:self.reveal=not self.reveal
   elif key==2:self.connect(ui)
   elif key==3:self.form=False;self.password=''
  elif kind=='row':self.index=key;self.zone=0;self.choose(ui)
  else:self.zone=key;self.button(ui,key)
 def draw(self,ui,im):
  from dashboard import txt,C
  shade=Image.new('RGBA',im.size,(0,0,0,180));im.paste(Image.alpha_composite(im.convert('RGBA'),shade).convert('RGB'));d=logical_draw(im)
  d.rounded_rectangle((105,100,1175,665),15,fill=C['bg'],outline=C['gold'],width=3)
  txt(d,(140,120),'CENTRALE WI-FI / '+('PASSWORD' if self.form else 'RETI SALVATE' if self.tab=='saved' else 'RETI DISPONIBILI'),25,'gold','serif')
  if self.forget:
   txt(d,(145,215),self.forget['ssid'],24,'ink','bold',970,translate=False)
   txt(d,(145,300),'Il profilo Wi-Fi salvato verrà eliminato.',19,'brass')
   for idx,box,name in [(0,(145,480,600,540),'ANNULLA'),(1,(650,480,1135,540),'DIMENTICA RETE')]:
    d.rounded_rectangle(box,8,fill=C['dark'],outline=C['gold'] if self.form_focus==idx else C['copper'],width=3)
    txt(d,(box[0]+20,box[1]+20),name,17,'gold','bold')
   return
  if self.form:
   txt(d,(145,162),self.selected['ssid'],22,'ink','bold',980,translate=False)
   d.rounded_rectangle((145,198,1135,259),8,fill=C['dark'],outline=C['gold'] if self.form_focus==0 else C['copper'],width=3)
   value=self.password if self.reveal else '•'*len(self.password);txt(d,(165,215),value+('│' if self.form_focus==0 else ''),24,'ink',maxw=940,translate=False)
   d.rounded_rectangle((145,281,460,326),7,outline=C['gold'] if self.form_focus==1 else C['copper'],width=2);txt(d,(160,293),'NASCONDI PASSWORD' if self.reveal else 'MOSTRA PASSWORD',15,'gold')
   txt(d,(145,350),'Digita con la tastiera fisica (layout italiano).',18,'dim')
   txt(d,(145,385),'INVIO collega · TAB cambia pulsante · ESC annulla',17,'dim')
   txt(d,(145,425),self.error or 'Le credenziali saranno conservate soltanto se la connessione riesce.',16,'red' if self.error else 'dim',maxw=980)
   for focus,box,label in [(3,(145,480,600,540),'ANNULLA'),(2,(650,480,1135,540),'COLLEGA E SALVA SE RIUSCITA')]:
    d.rounded_rectangle(box,8,fill=C['dark'],outline=C['gold'] if self.form_focus==focus else C['copper'],width=3 if self.form_focus==focus else 1);txt(d,(box[0]+20,box[1]+20),label,17,'gold','bold')
   txt(d,(145,590),'Mai salvate reti con password errata o connessione fallita.',16,'dim')
   return
  txt(d,(143,158),'Collegata: '+(ui.s.get('ssid') or 'nessuna')+' · IP '+(ui.s.get('ip') or 'in assegnazione'),16,'green' if ui.s.get('mode')=='connected' else 'dim',maxw=990)
  rows=self.rows(ui);saved={p['ssid'] for p in ui.s.get('saved',[])}
  for n,row in enumerate(rows[self.offset:self.offset+6]):
   idx=self.offset+n;y=190+n*56;selected=idx==self.index and self.zone==0
   d.rounded_rectangle((140,y,1140,y+49),6,fill=C['panel'],outline=C['gold'] if selected else C['copper'],width=3 if selected else 1)
   txt(d,(158,y+11),row['ssid'],19,'gold' if selected else 'ink','bold',650,translate=False)
   info='DIMENTICA RETE' if self.tab=='saved' else str(row.get('signal',0))+'% · '+row.get('security','')+(' · SALVATA' if row['ssid'] in saved else '')
   txt(d,(825,y+15),info,13,'brass',maxw=295)
  if not rows:txt(d,(160,300),'Nessuna rete memorizzata.' if self.tab=='saved' else ('Scansione in corso…' if ui.s.get('busy') else 'Nessuna rete. Premi SCANSIONA per aggiornare.'),20,'dim',maxw=900)
  txt(d,(145,540),ui.s.get('message') if ui.s.get('busy') else self.error or ui.s.get('message',''),14,'gold',maxw=990)
  for zone,box,label in [(1,(140,580,355,625),'SCANSIONA'),(2,(375,580,635,625),'MOSTRA SCANSIONE' if self.tab=='saved' else 'RETI SALVATE'),(3,(655,580,915,625),'AP PepisOs-Setup'),(4,(935,580,1140,625),'TORNA ALLA CONSOLE')]:
   d.rounded_rectangle(box,7,fill=C['dark'],outline=C['gold'] if self.zone==zone else C['copper'],width=3 if self.zone==zone else 1);txt(d,(box[0]+12,box[1]+15),label,13,'gold','bold')
  txt(d,(145,640),'↑ ↓ scegli · INVIO apri · TAB pulsanti · ESC indietro · Pannello web: http://'+(ui.s.get('ip') or '10.42.0.1'),12,'dim',maxw=990)

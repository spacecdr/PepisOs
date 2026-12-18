#!/usr/bin/python3
from ota_common import local_open
from display_session import tty_mode, terminal_open, CONSOLE_REMOTE
from voice import DRIFT_ACTIVE
import instruments
import ota_common
import language
"""Steampunk console, drawn directly to Linux /dev/fb0. No display server."""
import collections, copy, fcntl, glob, json, math, mmap, os, pathlib, queue, select, signal, struct, subprocess, threading, time, urllib.request
from gpu_display import logical_draw, render_size, scene_size, scaled_points
from functools import lru_cache
from types import SimpleNamespace
import socket
from PIL import Image, ImageDraw, ImageFont
from evdev import InputDevice, ecodes as E, list_devices
BASE=pathlib.Path('/opt/pepisos'); W,H=1280,720
RELEASE=ota_common.public_version((BASE/'RELEASE').read_text(encoding='ascii').strip())
FOOTER_SIZE=10
FOOTER=f'DIETPI  /  OFFICINA PepisOs  ·  ver. {RELEASE}'
C={'bg':'#101719','panel':'#192326','dark':'#0b1113','brass':'#ba9456','gold':'#e8c788','copper':'#9b613d','ink':'#f3e7ce','dim':'#9fa599','green':'#7dcea8','red':'#ec8a69'}
HEADER_HELP={
    'update':('Aggiornamento disponibile','Mostra la versione e le opzioni di installazione.'),
    'remote':('Desktop remoto','Apri una connessione VNC o RDP.'),
    'voice':('Comandi vocali','Attiva o disattiva il riconoscimento vocale italiano.'),
    'installer':('Installatore','Copia PepisOs e il bootloader su un disco o una partizione.'),
    'cast':('Ricezione','Ricevi audio e video da un telefono o duplica il suo schermo.'),
    'power':('Alimentazione','Sospendi, riavvia o spegni PepisOs.'),
}
fontcache={}
def font(size,kind='sans'):
    key=(size,kind)
    if key not in fontcache:
        if kind=='serif':
            path=BASE/'fonts/steamwreck/Steamwreck.otf'
            if not path.exists():path=BASE/'fonts/pirataone/PirataOne-Regular.ttf'
        else:
            name={'sans':'DejaVuSans','bold':'DejaVuSans-Bold','mono':'DejaVuSansMono'}[kind]
            path=pathlib.Path('/usr/share/fonts/truetype/dejavu')/(name+'.ttf')
        fontcache[key]=ImageFont.truetype(str(path),size)
    return fontcache[key]
def txt(d,xy,text,size=18,color='ink',kind='sans',maxw=None,translate=True):
    text=language.tr(str(text)) if translate else str(text)
    if maxw:
        while d.textlength(text,font=font(size,kind))>maxw and len(text)>1:text=text[:-2]+'…'
    face=font(size,kind)
    if kind=='serif':
        x,y=xy
        depth=max(2,round(size*.07))
        d.text((x+1,y+depth),text,font=face,fill='#100b08')
        d.text((x+1,y+depth-1),text,font=face,fill='#61412c')
    d.text(xy,text,font=face,fill=C.get(color,color))
def panel(d,box,selected=False):
    d.rounded_rectangle(box,12,fill=C['panel'],outline=C['gold' if selected else 'copper'],width=3 if selected else 2)
    x,y,r,b=box
    for px,py in [(x+12,y+12),(r-12,y+12),(x+12,b-12),(r-12,b-12)]:
        d.ellipse((px-3,py-3,px+3,py+3),fill=C['brass']);d.line((px-2,py+2,px+2,py-2),fill=C['dark'])
def gear(d,x,y,r,angle=0):
    points=[]
    for n in range(80):
        a=2*math.pi*n/80+angle; rr=r if n%8 in (1,2,3,4) else r*.82
        points.append((x+math.cos(a)*rr,y+math.sin(a)*rr))
    d.polygon(points,fill=C['dark'],outline=C['copper'])
    d.ellipse((x-r*.6,y-r*.6,x+r*.6,y+r*.6),outline=C['brass'],width=2)
    d.ellipse((x-5,y-5,x+5,y+5),fill=C['copper'])
def notice_lines(text,face,limit):
    def fits(line):
        left,_,right,_=face.getbbox(line)
        return right-left<=limit
    for paragraph in text.split('\n'):
        line=''
        for word in paragraph.split():
            joined=line+' '+word if line else word
            if fits(joined):
                line=joined
                continue
            if line:yield line
            line=''
            while not fits(word) and len(word)>1:
                lo,hi=1,len(word)
                while lo+1<hi:
                    mid=(lo+hi)//2
                    if fits(word[:mid]):lo=mid
                    else:hi=mid
                yield word[:lo]
                word=word[lo:]
            line=word
        yield line


@lru_cache(maxsize=32)
def notice_layout(title,value,size,viewport):
    scale={'small':.8,'medium':1,'large':1.25}.get(size,1)
    unit=lambda n:round(n*scale)
    margin=min(18,max(0,(min(viewport)-64)//4))
    max_width=max(1,viewport[0]-2*margin-3)
    max_height=max(1,viewport[1]-2*margin-4)
    faces=(font(unit(11),'bold'),font(unit(18),'bold'))
    inset=unit(55)
    padding=unit(12)
    longest=max((face.getlength(line) for text,face in zip((title,value),faces)
                 for line in text.split('\n')),default=0)
    width=min(max_width,max(unit(220),min(unit(370),math.ceil(longest)+inset+padding)))
    def wrap():
        return [(index,line) for index,text in enumerate((title,value))
                for line in notice_lines(text,faces[index],max(1,width-inset-padding))]
    lines=wrap()
    if len(lines)>5 and width<min(max_width,unit(570)):
        width=min(max_width,unit(570))
        lines=wrap()
    pages=[]
    page=[]
    y=unit(9)
    for index,line in lines:
        face=faces[index]
        left,top,right,bottom=face.getbbox(line or 'Ag')
        height=max(bottom-top,face.size)
        if page and y+height+padding>max_height:
            pages.append((page,min(max_height,max(unit(61),y+unit(6)))))
            page=[]
            y=unit(9)
        page.append((line,face,inset-left,y-top,index))
        y+=height+unit(4)
    pages.append((page,min(max_height,max(unit(61),y+unit(6)))))
    return width,margin,scale,pages


def notice_content(event,state,viewport):
    return notice_layout(language.tr(str(event['label'])).upper(),language.tr(str(event['text'])),
                         state.get('notification',{}).get('size','medium'),viewport)


def current_notice(local,state,viewport=(W,H)):
    events=[event for event in (local,state.get('osd')) if event]
    if not events:return None,0
    event=max(events,key=lambda e:e['time'])
    age=time.time()-event['time']
    if age<0:return None,0
    _,_,_,pages=notice_content(event,state,viewport)
    # A two-line control value keeps its original timing. Longer messages stay readable.
    for index,(lines,_) in enumerate(pages):
        duration=max(2.6,1.3*len(lines))
        if age<duration:
            opacity=min(1,age/.25 if index==0 else 1,(duration-age)/.55 if index==len(pages)-1 else 1)
            if index:event=dict(event,notice_page=index)
            return event,round(255*opacity*opacity*(3-2*opacity))
        age-=duration
    return None,0


def draw_notice(im,local,state,density=1):
    viewport=tuple(round(n/density) for n in im.size)
    event,alpha=current_notice(local,state,viewport)
    if not event or not alpha:return
    pos=state.get('notification',{}).get('position','top-right')
    width,m,scale,pages=notice_content(event,state,viewport)
    lines,h=pages[event.get('notice_page',0)]
    unit=lambda v:round(v*scale)
    plaque=Image.new('RGBA',scaled_points((width+3,h+4),density))
    d=logical_draw(plaque,density)
    d.rounded_rectangle((2,3,width+2,h+3),unit(10),fill=(0,0,0,85))
    d.rounded_rectangle((0,0,width-1,h-1),unit(10),fill=(20,29,30,246),outline=C['brass'],width=unit(2))
    d.line((unit(45),unit(12),unit(45),h-unit(12)),fill=C['copper'])
    gear(d,unit(24),h//2,unit(13))
    for x in (unit(8),width-unit(8)):
        for y in (unit(7),h-unit(7)):
            d.ellipse((x-1,y-1,x+1,y+1),fill=C['brass'])
    for line,face,x,y,index in lines:
        d.text((x,y),line,font=face,fill=C['ink'] if index else C['brass'])
    x=m if pos.endswith('left') else viewport[0]-width-m if pos.endswith('right') else (viewport[0]-width)//2
    y=m if pos.startswith('top') else viewport[1]-h-m if pos.startswith('bottom') else (viewport[1]-h)//2
    x,y=scaled_points((x,y),density)
    plaque.putalpha(plaque.getchannel('A').point(lambda a:a*alpha//255))
    if im.mode=='RGBA':im.alpha_composite(plaque,(x,y))
    else:im.paste(plaque,(x,y),plaque)


LAUNCH_TITLES={'retro':'RETROGAMING','iptv':'IPTV','browser':'CHROME'}

def launch_card(d,box,name,selected,online):
    left,top,right,bottom=box
    width,height=right-left,bottom-top
    panel(d,box,selected)
    cx=(left+right)//2
    cy=round(top+height*.36)
    radius=round(min(width*.26,height*.26))
    rim=C['gold' if selected else 'brass']
    # The brass rails and medallion share an axis with the title.
    for side in (-1,1):
        for offset in (-5,5):
            d.line((cx+side*(width//2-20),cy+offset,cx+side*radius,cy+offset),
                   fill=C['copper'] if offset>0 else C['brass'],width=2)
    for inset,color in [(0,'#6b4d35'),(2,'#c4a26a'),(4,'#352c24'),(7,'#8b7854'),(9,'#122223')]:
        r=radius-inset
        d.ellipse((cx-r,cy-r,cx+r,cy+r),fill=color)
    for n in range(32):
        angle=n*math.pi/16
        ux,uy=math.cos(angle),math.sin(angle)
        d.line((cx+(radius-13)*ux,cy+(radius-13)*uy,cx+(radius-10)*ux,cy+(radius-10)*uy),fill='#677063')
    def pt(x,y):return (round(cx+x*radius),round(cy+y*radius))
    def bounds(x,y,r,b):return (*pt(x,y),*pt(r,b))
    brass=C['gold'];copper=C['copper']
    if name=='retro':
        d.polygon([pt(-.69,.2),pt(-.48,.02),pt(.48,.02),pt(.69,.2)],fill='#966745',outline=brass)
        d.rounded_rectangle(bounds(-.69,.2,.69,.43),4,fill='#40352b',outline=brass,width=2)
        d.ellipse(bounds(-.48,.06,-.13,.19),fill='#1d2625',outline=C['brass'])
        d.line((pt(-.31,.1),pt(-.42,-.36)),fill=brass,width=6)
        d.ellipse(bounds(-.6,-.61,-.23,-.24),fill='#ad6245',outline=brass,width=2)
        d.ellipse(bounds(-.52,-.53,-.44,-.45),fill='#f9d1a0')
        for x in (.12,.39):d.ellipse(bounds(x-.08,.05,x+.08,.14),fill=brass,outline=copper)
    elif name=='iptv':
        d.rounded_rectangle(bounds(-.69,-.45,.69,.39),8,fill='#4c4231',outline=brass,width=3)
        d.rounded_rectangle(bounds(-.61,-.36,.41,.29),7,fill='#183131',outline=C['brass'],width=2)
        d.polygon([pt(-.21,-.23),pt(-.21,.17),pt(.12,-.03)],fill=brass)
        for y in (-.19,.04):d.ellipse(bounds(.47,y-.05,.58,y+.06),outline=brass,width=2)
        for x in (-.43,.43):d.line((pt(x,.39),pt(x*1.12,.51)),fill=C['brass'],width=3)
    else:
        d.ellipse(bounds(-.58,-.58,.58,.58),fill='#182e30',outline=brass,width=3)
        d.ellipse(bounds(-.27,-.57,.27,.57),outline=C['brass'],width=2)
        for y,span in ((-.28,.5),(0,.57),(.28,.5)):
            d.line((pt(-span,y),pt(span,y)),fill=C['brass'],width=2)
        d.arc(bounds(-.68,-.68,.68,.68),20,145,fill=copper,width=3)
    title=LAUNCH_TITLES[name]
    size=round(height*.30)
    while size>12 and font(size,'serif').getlength(title)>width*.85:size-=1
    face=font(size,'serif')
    l,t,r,b=face.getbbox(title)
    x=round(cx-(l+r)/2);y=round(top+height*.77-(t+b)/2)
    txt(d,(x,y),title,size,'gold','serif',translate=False)
    if name=='iptv' and not online:
        d.text((cx,round(top+height*.93)),language.tr('Internet assente'),anchor='mm',font=font(13,'bold'),fill=C['red'])


def bezel(d,box,selected=False):
    x,y,r,b=box
    d.rounded_rectangle(box,9,fill='#49372a',outline=C['gold' if selected else 'copper'],width=2)
    d.rounded_rectangle((x+3,y+3,r-3,b-3),7,fill='#233330',outline='#a38c60' if selected else '#6f6045')
    d.line((x+9,y+5,r-9,y+5),fill='#b29665' if selected else '#6c6953')
    d.line((x+8,b-5,r-8,b-5),fill='#0a1112',width=2)

def gauge(d,cx,cy,r,value,label,color='gold'):
    def ring(radius):
        return (cx-radius,cy-radius,cx+radius,cy+radius)
    def mark(angle,length):
        a=math.radians(angle)
        return cx+length*math.cos(a),cy+length*math.sin(a)
    for radius,fill in [(r+9,'#36291f'),(r+7,'#ad8555'),(r+4,'#42362a'),(r+2,'#ccb181'),(r,'#152424')]:
        d.ellipse(ring(radius),fill=fill)
    d.arc(ring(r+6),199,316,fill='#f0d7a2',width=2)
    d.arc(ring(r-4),145,395,fill='#53665b',width=3)
    v=max(0,min(100,value or 0))
    if value is not None and v:
        d.arc(ring(r-4),145,145+v*2.5,fill=C[color],width=3)
    for n in range(41):
        major=n%10==0;angle=145+n*6.25
        d.line((mark(angle,r-9),mark(angle,r-(17 if major else 12))),fill=C['gold' if major else 'brass'],width=2 if major else 1)
    if value is not None:
        angle=145+v*2.5
        d.polygon([mark(angle+180,7),mark(angle+90,3),mark(angle,r-12),mark(angle-90,3)],fill='#efaa74')
    d.ellipse(ring(5),fill='#96724b',outline='#f4deb2')
    d.ellipse(ring(2),fill='#263331')
    if value is None:label='—'
    d.rounded_rectangle((cx-33,cy+17,cx+33,cy+37),4,fill='#0b1516',outline='#69573e')
    label=language.tr(str(label))
    face=font(15,'bold')
    d.text((cx,cy+27),label,anchor='mm',font=face,fill=C[color])

def battery_instrument(d,s):
    value=s.get('battery')
    mode=s.get('battery_status')
    online=s.get('ac_online')
    charging=mode=='Charging' and online is not False
    discharging=mode=='Discharging' or online is False
    full=mode=='Full' and not discharging
    d.line((694,550,954,550),fill='#49534a')
    gauge(d,751,599,39,value,f'{value}%' if value is not None else '—','green')
    txt(d,(823,558),'BATTERIA',12,'brass','bold')
    ink=C['red' if value is not None and value<=15 and discharging else 'green']
    d.rounded_rectangle((824,583,881,606),5,fill=C['dark'],outline=C['brass'],width=2)
    d.rounded_rectangle((882,589,886,600),2,fill=C['brass'])
    for n in range(4):
        x=829+n*13
        d.rounded_rectangle((x,588,x+8,601),2,fill='#293835',outline='#546158')
        fraction=1 if full else min(1,max(0,(value or 0)/25-n))
        width=round(9*fraction)
        if width:d.rounded_rectangle((x,588,x+width-1,601),min(width//2,2),fill=ink)
    if discharging:
        d.line((902,585,902,601),fill=ink,width=3)
        d.line([(894,595),(902,603),(910,595)],fill=ink,width=3)
    elif charging:
        d.polygon([(904,582),(894,595),(903,595),(898,606),(910,591),(902,591)],fill=C['gold'])
    elif full:
        d.line([(894,595),(899,600),(909,587)],fill=ink,width=3)
    elif online:
        d.line((898,584,898,591),fill=C['gold'],width=2)
        d.line((906,584,906,591),fill=C['gold'],width=2)
        d.rounded_rectangle((895,590,909,599),3,fill=C['brass'])
        d.line((902,599,902,605),fill=C['brass'],width=2)
    else:
        txt(d,(897,584),'?',14,'dim','bold')
    mins=s.get('battery_minutes');watts=s.get('battery_watts')
    if charging or discharging:
        txt(d,(823,608),'FINE RICARICA' if charging else 'AUTONOMIA',11,'brass','bold')
        estimate=f'~{mins//60}h {mins%60:02d}m' if mins is not None else language.tr('In calcolo…')
        if watts:estimate+=f' · {watts:g} W'
        txt(d,(823,624),estimate,13,'ink','sans',134,translate=False)
    elif online and mode=='Not charging':
        txt(d,(823,616),'Ricarica in pausa',13,'dim','sans',134)
    d.line((694,648,954,648),fill='#49534a')
    energy_profile_line(d,s,650)


def processor_instrument(d,s):
    specs=s.get('machine_specs') or {}
    # Processor package with copper pins and a patinated die.
    for offset in range(0,39,9):
        x=706+offset;y=492+offset
        d.line((x,478,x,487),fill=C['brass'],width=3)
        d.line((x,534,x,542),fill=C['brass'],width=3)
        d.line((692,y,701,y),fill=C['brass'],width=3)
        d.line((747,y,755,y),fill=C['brass'],width=3)
    d.rounded_rectangle((699,485,748,536),6,fill='#34433c',outline=C['copper'],width=2)
    d.rounded_rectangle((705,491,742,530),3,fill=C['dark'],outline=C['brass'])
    d.text((724,511),'CPU',anchor='mm',font=font(13,'bold'),fill=C['gold'])
    text=(specs.get('cpu') or '').strip() or '—'
    first=''
    words=text.split()
    while words and d.textlength((first+' '+words[0]).strip(),font=font(15,'bold'))<=193:
        first=(first+' '+words.pop(0)).strip()
    txt(d,(764,482),first or words.pop(0),15,'ink','bold',193,translate=False)
    if words:txt(d,(764,504),' '.join(words),14,'ink','sans',193,translate=False)
    topology=[]
    for key,label in (('cores','core'),('threads','thread')):
        count=specs.get(key)
        if count:
            name=label+'s' if count!=1 and language.selected()=='en' else label
            topology.append(f'{count} {name}')
    txt(d,(764,528),' · '.join(topology),13,'brass','sans',193,translate=False)


def machine_instrument(d,s):
    specs=s.get('machine_specs') or {}
    for x,label,key in [(693,'RAM','ram_gib'),(832,'VOLUME SISTEMA','root_gib')]:
        d.rounded_rectangle((x,557,x+131,622),7,fill=C['dark'],outline='#555440')
        txt(d,(x+9,565),label,11,'brass','bold')
        amount=specs.get(key)
        txt(d,(x+9,586),f'{amount:g} GiB' if amount is not None else '—',17,'ink','bold',115)
    energy_profile_line(d,s,635)


def energy_profile_line(d,s,y):
    txt(d,(695,y+3),'PROFILO ENERGIA',11,'brass','bold')
    txt(d,(815,y),s.get('energy_label') or '—',14,'gold','bold',142)


ENERGY_BOXES={
    'resolution':(804,233,1050,272),
    'previous':(230,393,292,485), 'next':(988,393,1050,485),
    'apply':(622,517,1050,567), 'back':(230,517,448,567),
}
PROFILE_DETAILS={
    'eco':'Privilegia il risparmio energetico.',
    'low-power':'Privilegia il risparmio energetico.',
    'balanced':'Bilancia consumi e prestazioni.',
    'normal':'Bilancia consumi e prestazioni.',
    'balanced-performance':'Bilancia i consumi dando priorità alle prestazioni.',
    'performance':'Privilegia le prestazioni, con consumi maggiori.',
    'quiet':'Privilegia il funzionamento silenzioso.',
    'cool':'Privilegia una temperatura più bassa.',
}


def post(path,data):
    req=urllib.request.Request('http://127.0.0.1'+path,json.dumps(data).encode(),{'Content-Type':'application/json'})
    try:
        with local_open(req,timeout=3) as r:return json.load(r)
    except Exception:return {'error':'Operazione non disponibile'}

class Dashboard:
    def __init__(self,framebuffer=True):
        self.scene_size=(W,H);self.s={};self.cursor=[640,360];self.cursor_moved=time.monotonic();self.focus=0;self.modal=None;self.modal_focus=0;self.energy_choice=None;self.devices={};self.touch={};self.down={};self.last_device=0;self.osd=None;self.history=collections.deque([0]*90,maxlen=90);self.running=True;self.framebuffer=framebuffer;self.work=queue.Queue();self.last_touch_move=0;self.gpu=None;self.pending_frame=None;self.scene_event=threading.Event();self.scene_paused=False;self.input_clocks={};self.input_delays=collections.deque(maxlen=500);self.frame_times=collections.deque(maxlen=600)
        self.actions=[('retro',(40,145,344,408)),('iptv',(356,145,660,408)),('network',(1000,145,1240,370)),('volume_down',(57,605,119,649)),('mute',(130,605,252,649)),('volume_up',(263,605,326,649)),('brightness_down',(376,605,441,649)),('brightness_up',(574,605,639,649)),('browser',(672,145,976,408)),('energy',(672,432,976,674)),('voice',(930,32,984,83)),('remote',(994,32,1048,83)),('cast',(1058,32,1112,83)),('installer',(1122,32,1176,83)),('power',(1186,32,1240,83))]
        self.last_activity=time.monotonic()
        DRIFT_ACTIVE.unlink(missing_ok=True)
        self.drift=None
        self.drift_renderer=None
        self.drift_started=0
        self.fade_target=None
        self.fade_mid=0.
        self.fade_end=0.
        self.wake_keys=set()
        self.wake_contacts=set()
        from gpu_display import NewsTicker
        self.ticker=NewsTicker()
        self.idle_shown=False
        self.corner_since=None
        self.saver_options=None
        self.screens={}
        self.ignored_inputs={}
        self.keyboard_navigation=False
        order=['retro','iptv','browser','network','volume_down','mute','volume_up','brightness_down','brightness_up','energy','voice','remote','cast','installer','power']
        self.actions.sort(key=lambda item:order.index(item[0]))
        if framebuffer:
            from display_session import apply
            apply()
            self.fd=os.open('/dev/fb0',os.O_RDWR);self.width,self.height=map(int,pathlib.Path('/sys/class/graphics/fb0/virtual_size').read_text().split(','));self.scene_size=scene_size(self.width,self.height);self.stride=int(pathlib.Path('/sys/class/graphics/fb0/stride').read_text())
            if int(pathlib.Path('/sys/class/graphics/fb0/bits_per_pixel').read_text())!=32:raise RuntimeError('32-bit framebuffer required')
            self.fb=mmap.mmap(self.fd,self.stride*self.height,mmap.MAP_SHARED,mmap.PROT_READ|mmap.PROT_WRITE)
            self.fbinfo=bytearray(160);fcntl.ioctl(self.fd,0x4600,self.fbinfo,True)
            self.refresh_pending=True
            self.tty=os.open('/dev/tty1',os.O_RDWR|os.O_NOCTTY);tty_mode(self.tty,1)
            if os.environ.get('PEPISOS_RENDERER','gpu')!='fb':
                try:
                    from gpu_display import GPUDisplay
                    self.gpu=GPUDisplay(self.width,self.height)
                    self.scene_size=self.gpu.scene_size
                except Exception as e:
                    print('GPU unavailable; framebuffer fallback:',e,flush=True)
                    tty_mode(self.tty,1)
        threading.Thread(target=self.poll,daemon=True).start();threading.Thread(target=self.worker,daemon=True).start()
        from wifi_screen import WifiPanel
        self.wifi=WifiPanel()
        self.scene_thread=None
        if self.gpu:
            self.scene_thread=threading.Thread(target=self.scene_worker,daemon=True);self.scene_thread.start()
    def scene_worker(self):
        view=copy.copy(self);sequence=0;full=None;mic=None;network=None
        home_key=network_key=None
        while self.running:
            if self.scene_paused or self.drift is not None:time.sleep(.05);continue
            started=time.perf_counter()
            try:
                for key in ('scene_size','s','focus','modal','modal_focus','energy_choice','osd','keyboard_navigation','actions'):
                    setattr(view,key,getattr(self,key))
                state=view.s
                if view.modal or current_notice(view.osd,state)[0]:
                    if view.modal=='graphics-check':
                        trial=state.get('graphics_trial') or {}
                        popup_key=(view.scene_size,trial.get('id'),trial.get('until'),int(time.monotonic()))
                        if popup_key==home_key:
                            self.scene_event.wait(.1);self.scene_event.clear();continue
                    else:popup_key=None
                    frame=view.render(draw_cursor=False)
                    full=frame.tobytes('raw','RGBX');home_key=popup_key;network=mic=None
                else:
                    key=(view.base_signature(state),view.header_help(),state.get('ota'))
                    if key!=home_key:
                        frame=view.render(draw_cursor=False,meters=False)
                        full=frame.tobytes('raw','RGBX');canvas=logical_draw(frame)
                        home_key=key;network_key=None
                    info=state.get('instruments',{})
                    if info!=network_key:
                        instruments.draw_cpu_network(canvas,state,panel,txt,C)
                        network=frame.crop(scaled_points((1000,380,1241,567),frame.width/W)).tobytes('raw','RGBX')
                        network_key=info
                    instruments.draw_microphone(canvas,state,view.history,panel,txt,C)
                    mic=frame.crop(scaled_points((1000,576,1241,675),frame.width/W)).tobytes('raw','RGBX')
                sequence+=1
                self.pending_frame=(sequence,full,round((time.perf_counter()-started)*1000,2),network,mic)
            except Exception as e:print('Scene draw:',repr(e),flush=True)
            self.scene_event.wait(max(0,.1-(time.perf_counter()-started)));self.scene_event.clear()
    def worker(self):
        while self.running:
            path,data=self.work.get()
            if path=='/api/power':
                import power
                power.request(data['action'])
                reply={}
            else:reply=post(path,data)
            if reply.get('error'):self.osd={'label':'Attenzione','text':reply['error'],'time':time.time()}
            self.work.task_done()
    def poll(self):
        resume_mic=self.framebuffer
        full_due=0.;last_reading=None;current_zone=None
        readings=pathlib.Path('/run/pepisos-console-readings.json')
        while self.running:
            try:
                home=self.framebuffer and not self.scene_paused and self.drift is None
                now=time.monotonic()
                if not self.framebuffer or now>=full_due:
                    with local_open('http://127.0.0.1/api/status',timeout=2) as r:self.s=json.load(r)
                    if self.s.get('timezone')!=current_zone:
                        current_zone=self.s.get('timezone');time.tzset()
                    if resume_mic:
                        self.work.put(('/api/controls',{'action':'mic_suspend','value':False}))
                        resume_mic=False
                    full_due=now+1.
                if home:
                    try:
                        stamp=readings.stat().st_mtime_ns
                        if stamp!=last_reading:
                            with readings.open() as stream:sample=json.load(stream)
                            self.s={**self.s,**sample};last_reading=stamp
                    except (OSError,ValueError):pass
                if (self.s.get('artcraft_notice_pending') and (not self.scene_paused or not self.framebuffer) and self.drift is None
                      and not terminal_open() and not current_notice(self.osd,self.s)[0]):
                    event=post('/api/artcraft/notice',{})
                    if event.get('label'):self.notify(event['label'],event['text'])
            except Exception:pass
            time.sleep(.10 if not self.framebuffer or home else .5)
    def notify(self,label,text):self.osd={'label':label,'text':text,'time':time.time()}
    def input_devices(self):
        paths=set(list_devices())
        for path in self.ignored_inputs.keys()-paths:
            del self.ignored_inputs[path]
        for path in sorted(paths):
            if path in self.devices:continue
            dev=None
            try:
                info=os.stat(path)
                identity=(info.st_ino,info.st_ctime_ns)
                if self.ignored_inputs.get(path)==identity:continue
                dev=InputDevice(path);caps=dev.capabilities()
                from screen_touch import ScreenTouch
                axes=dict(caps.get(E.EV_ABS,[]))
                direct=E.INPUT_PROP_DIRECT in dev.input_props() and (
                    {E.ABS_X,E.ABS_Y}<=axes.keys() or {E.ABS_MT_POSITION_X,E.ABS_MT_POSITION_Y}<=axes.keys())
                self.screens.pop(path,None)
                self.touch.pop(path,None)
                if direct:self.screens[path]=ScreenTouch(dev,caps)
                keys=caps.get(E.EV_KEY,[])
                if not direct and not any(k in keys for k in [E.KEY_ENTER,E.KEY_VOLUMEUP,E.KEY_BRIGHTNESSUP,E.BTN_LEFT,E.BTN_TOUCH,E.KEY_PLAYPAUSE]):
                    self.ignored_inputs[path]=identity
                    dev.close();continue
                # Wayland and global hotkeys share the device; SDL input is ignored here.
                try:dev.set_clockid(time.CLOCK_MONOTONIC);self.input_clocks[path]='mono'
                except (AttributeError,OSError):self.input_clocks[path]='real'
                self.devices[path]=dev;print('Input:',dev.name,path,flush=True)
            except OSError:
                if dev:dev.close()
    @staticmethod
    def bottom_corner(cursor):
        x,y=cursor
        if y<H-12:return None
        if x<12:return 'left'
        if x>=W-12:return 'right'
        return None

    def wake_console(self):
        self.corner_since=None
        self.last_activity=time.monotonic()
        if self.drift is not None:
            self.transition(False,time.monotonic())
        elif self.fade_target is True:
            self.transition(False,time.monotonic())

    def transition(self,saver,now):
        if self.fade_target==saver:return
        self.fade_target=saver
        self.fade_mid=now+.22
        self.fade_end=now+.47

    def leave_drift(self):
        if self.drift is not None:
            DRIFT_ACTIVE.unlink(missing_ok=True)
            if self.drift_renderer:self.drift_renderer.close()
            self.drift_renderer=None
            self.drift=None
            self.scene_event.set()

    def visible_cursor(self,now=None):
        if now is None:now=time.monotonic()
        return tuple(self.cursor) if now-self.cursor_moved<10 else None

    def console_input(self,dev,ev):
        # Consume the wake gesture through release, including a touch device's
        # multi-event tap. A held Enter must not launch the focused application.
        key=(dev.path,ev.code)
        if ev.type==E.EV_KEY and key in self.wake_keys:
            if ev.value==0:self.wake_keys.discard(key)
            self.last_activity=time.monotonic()
            return
        if dev.path in self.wake_contacts:
            if ev.type==E.EV_KEY and ev.code in (E.BTN_TOUCH,E.BTN_TOOL_FINGER) and not ev.value:
                self.wake_contacts.discard(dev.path)
            elif ev.type==E.EV_ABS and ev.code==E.ABS_MT_TRACKING_ID and ev.value<0:
                self.wake_contacts.discard(dev.path)
            return
        touch_start=ev.type==E.EV_ABS and ev.code==E.ABS_MT_TRACKING_ID and ev.value>=0
        motion=ev.type==E.EV_REL and ev.value!=0
        activity=motion or touch_start or (ev.type==E.EV_KEY and ev.value in (1,2))
        if self.drift is not None or self.fade_target is not None:
            if activity:
                if touch_start or (ev.type==E.EV_KEY and ev.code in (E.BTN_TOUCH,E.BTN_TOOL_FINGER)):
                    self.wake_contacts.add(dev.path)
                elif ev.type==E.EV_KEY:self.wake_keys.add(key)
                if motion or touch_start:self.cursor_moved=time.monotonic()
                self.wake_console()
            return
        if activity or (ev.type==E.EV_ABS and (self.touch.get(dev.path,{}).get('touch') or
                                                getattr(self.screens.get(dev.path),'active',False))):
            self.last_activity=time.monotonic()
        before=self.bottom_corner(self.cursor)
        self.event(dev,ev)
        after=self.bottom_corner(self.cursor)
        pointer=(ev.type in (E.EV_REL,E.EV_ABS) and dev.path not in self.screens)
        if pointer and before!=after:
            cfg=self.s.get('screensaver') or {}
            self.corner_since=time.monotonic() if after and cfg.get('enabled') and not self.modal else None
        elif ev.type==E.EV_KEY and ev.value and ev.code not in (E.BTN_TOUCH,E.BTN_TOOL_FINGER):
            self.corner_since=None

    def drift_size(self):
        width,height=(self.gpu.width,self.gpu.height) if self.gpu else (self.width,self.height)
        return render_size(width,height,self.s.get('graphics',{}).get('scale','auto'))

    def update_drift(self,now):
        if self.fade_target is not None and now>=self.fade_mid:
            entering=self.fade_target
            self.fade_target=None
            if entering:
                from gpu_display import DriftField,DriftRenderer
                self.drift=DriftField(*self.drift_size())
                self.drift_output=(self.gpu.width,self.gpu.height) if self.gpu else (self.width,self.height)
                self.drift_started=now
                if self.gpu:self.drift_renderer=DriftRenderer(self.gpu,self.drift)
                DRIFT_ACTIVE.touch()
            else:self.leave_drift()
        if self.drift is not None and not DRIFT_ACTIVE.exists():
            self.wake_console()
            return
        cfg=self.s.get('screensaver')
        timing=(cfg['enabled'],cfg['minutes']) if cfg else None
        if timing!=self.saver_options:
            self.saver_options=timing
            self.wake_console()
            return
        if self.modal or terminal_open():
            self.wake_console()
            return
        if not cfg or not cfg['enabled']:
            self.corner_since=None
            return
        in_corner=self.corner_since is not None and now-self.corner_since>=1
        if in_corner or now>=getattr(self,'next_foreground_check',0):
            self.next_foreground_check=now+.25
            from power import playback_protected
            from voice import context
            try:on_console=pathlib.Path('/sys/class/tty/tty0/active').read_text().strip()=='tty1'
            except OSError:on_console=False
            was_blocked=getattr(self,'saver_blocked',False)
            self.saver_blocked=not on_console or playback_protected() or context()!='home'
            if was_blocked or self.saver_blocked:
                self.wake_console()
                return
        if self.saver_blocked or (self.drift is None and not in_corner and now-self.last_activity < cfg['minutes']*60):return
        if self.drift is None:
            self.transition(True,now)
            return
        self.drift.configure(cfg.get('quality','auto'),cfg.get('detail',2))
        self.drift.clock_enabled=cfg.get('clock',True)
        self.drift.clock_level=cfg.get('clock_level',1)

    def activate(self,name):
        self.wake_console()
        try:
            with ota_common.locked(ota_common.GATE,exclusive=False,wait=False):
                return self.activate_ready(name)
        except BlockingIOError:self.notify('Aggiornamento','Attendi il ritorno alla console')
    def activate_ready(self,name):
        if name=='update':self.modal='ota';self.modal_focus=0;return
        if name=='voice':self.work.put(('/api/voice',{'action':'toggle','key':'enabled'}));return
        if name=='energy':
            self.modal='energy'
            self.energy_choice=self.s.get('energy_profile')
            self.modal_focus='apply' if self.s.get('energy_profiles') else 'back'
            return
        if name=='power':self.modal='power';self.modal_focus=0;return
        if name in ('suspend','reboot','poweroff'):self.work.put(('/api/power',{'action':name}));self.modal=None;return
        if name in ('volume_up','volume_down','mute','brightness_up','brightness_down'):
            self.work.put(('/api/controls',{'action':name}));return
        if name=='network':self.wifi.open(self);return
        if name=='ap':self.work.put(('/api/ap',{}));self.modal=None;return
        if name in ('retro','iptv','browser','cast','installer','remote'):
            if name=='iptv' and not self.s.get('internet'):
                self.modal='offline';return
            try:config=json.loads(pathlib.Path('/etc/pepisos/apps.json').read_text())
            except Exception:config={}
            entry=config.get(name,{});command=entry.get('command',[])
            if name=='remote':command=['/usr/bin/systemctl','start','--wait','pepisos-remote.service']
            if not command:self.modal=name;return
            if not isinstance(command,list) or not all(isinstance(x,str) for x in command):self.notify('Configurazione','Comando non valido');return
            # Future integrations are fixed root-owned commands, never received from HTTP.
            post('/api/controls',{'action':'mic_suspend','value':True})
            time.sleep(.2)
            self.scene_paused=True
            if self.gpu:self.gpu.close();self.gpu=None
            self.release_inputs()
            if self.framebuffer:tty_mode(self.tty,0)
            try:subprocess.run(command,cwd=entry.get('cwd','/opt/pepisos'),check=False)
            finally:post('/api/controls',{'action':'mic_suspend','value':False})
            if self.framebuffer:
                tty_mode(self.tty,1);self.refresh_pending=True
                if self.scene_thread:
                    from gpu_display import GPUDisplay
                    self.gpu=GPUDisplay(self.width,self.height)
                    self.scene_size=self.gpu.scene_size
            self.wake_console();self.wake_keys.clear();self.wake_contacts.clear()
            self.scene_paused=False;self.scene_event.set()
            self.input_devices()
    def release_inputs(self):
        for dev in self.devices.values():
            try:dev.ungrab();dev.close()
            except OSError:pass
        self.devices={}
    def resolution_buttons(self):
        if self.modal=='render-scale':
            return [(k,(290,248+52*i,990,292+52*i)) for i,k in enumerate(('auto','75%','50%','back'))]
        choices=self.s.get('graphics',{}).get('choices',['auto'])
        page=max(0,min(getattr(self,'resolution_page',0),(len(choices)-1)//5))
        visible=choices[page*5:page*5+5]
        top,step,height=235,46,39
        items=[(mode,(290,top+step*i,990,top+step*i+height)) for i,mode in enumerate(visible)]
        y=top+len(visible)*step
        has_next=(page+1)*5<len(choices)
        if page or has_next:
            if page:items.append(('prev-page',(290,y,585,y+height)))
            if has_next:items.append(('next-page',(695,y,990,y+height)))
            y+=step
        items.append(('scale',(290,y,990,y+height)))
        items.append(('back',(290,y+step,990,y+step+height)))
        return items

    def choose_resolution(self,mode):
        if self.modal=='render-scale':
            if mode!='back':self.work.put(('/api/graphics',{'scale':mode}))
            self.modal='resolution';self.modal_focus=0
        elif mode in ('prev-page','next-page'):
            self.resolution_page=max(0,self.resolution_page+(1 if mode=='next-page' else -1))
            self.modal_focus=0
        elif mode=='scale':
            self.modal='render-scale';self.modal_focus=0
        else:
            self.modal='energy'
            if mode!='back':self.work.put(('/api/graphics',{'resolution':mode}))

    def graphics_confirmation(self):
        trial=self.s.get('graphics_trial')
        if not trial:
            if self.modal=='graphics-check':self.modal=getattr(self,'graphics_return',None)
            self.graphics_begun=None
            return
        if self.modal=='updating' or terminal_open():return
        if self.drift or self.fade_target is True:
            self.wake_console()
            return
        if self.modal!='graphics-check':
            self.graphics_return=self.modal
            self.modal='graphics-check'
        if trial['until'] is None and getattr(self,'graphics_begun',None)!=trial['id']:
            reply=post('/api/graphics/begin',{'id':trial['id']})
            if reply.get('trial'):
                self.graphics_begun=trial['id']
                self.s={**self.s,'graphics':reply,'graphics_trial':reply['trial']}
                self.last_device=0


    def energy_selection(self):
        options=self.s.get('energy_profiles') or []
        index=next((i for i,p in enumerate(options) if p['id']==self.energy_choice),0)
        return options,index
    def energy_target(self):
        x,y=self.cursor
        options,index=self.energy_selection()
        for name,(left,top,right,bottom) in ENERGY_BOXES.items():
            if name in ('previous','next') and len(options)<2:continue
            if name=='apply' and (not options or options[index]['id']==self.s.get('energy_profile')):continue
            if left<=x<=right and top<=y<=bottom:return name
    def energy_action(self,action):
        options,index=self.energy_selection()
        if action=='resolution':self.modal='resolution';self.modal_focus=0;self.resolution_page=0;return
        if action=='back':self.modal=None
        elif action in ('previous','next') and options:
            index=(index+(1 if action=='next' else -1))%len(options)
            self.energy_choice=options[index]['id']
            self.modal_focus='apply'
        elif action=='apply' and options and options[index]['id']!=self.s.get('energy_profile'):
            self.work.put(('/api/energy',{'profile':options[index]['id']}))
    def clickable(self):
        x,y=self.cursor
        inside=lambda b:b[0]<=x<=b[2] and b[1]<=y<=b[3]
        if self.modal=='updating':return False
        if self.modal=='ota':return any(inside(b) for b in [(230,530,600,580),(650,530,1050,580)])
        if self.modal=='graphics-check':return inside((455,397,825,464))
        if self.modal in ('resolution','render-scale'):return any(inside(b) for _,b in self.resolution_buttons())
        if self.modal=='energy':return self.energy_target() is not None
        if self.modal=='network':return self.wifi.target(self) is not None
        if self.modal=='power':return any(inside(b) for b in [(230,530,420,580),(440,530,630,580),(650,530,840,580),(860,530,1050,580)])
        if self.modal:return inside((230,530,1050,580))
        return any(inside(box) for _,box in self.actions)
    def ota_choice(self,action):
        if action!='defer' or (self.s.get('ota') or {}).get('phase')=='countdown':
            self.work.put(('/api/ota',{'action':action}))
        self.modal=None
    def click(self):
        x,y=self.cursor
        if self.modal=='updating':return
        if self.modal:
            if self.modal=='ota':
                if 530<=y<=580:
                    if 230<=x<=600:self.ota_choice('defer')
                    elif 650<=x<=1050:self.ota_choice('install')
                return
            if self.modal=='graphics-check':
                trial=self.s.get('graphics_trial') or {}
                if trial.get('until') and 455<=x<=825 and 397<=y<=464:
                    self.work.put(('/api/graphics/confirm',{'id':trial['id']}))
                return
            if self.modal in ('resolution','render-scale'):
                for mode,(l,t,r,b) in self.resolution_buttons():
                    if l<=x<=r and t<=y<=b:self.choose_resolution(mode);break
                return
            if self.modal=='energy':self.energy_action(self.energy_target());return
            if self.modal=='network':self.wifi.click(self);return
            if self.modal=='power':
                if 530<=y<=580:
                    if 230<=x<=420:self.modal=None
                    elif 440<=x<=630:self.activate('suspend')
                    elif 650<=x<=840:self.activate('reboot')
                    elif 860<=x<=1050:self.activate('poweroff')
                return
            if self.modal=='network' and 740<=x<=1050 and 530<=y<=580:self.activate('ap')
            elif 230<=x<=530 and 530<=y<=580:self.modal=None
            return
        for n,(name,box) in enumerate(self.actions):
            if box[0]<=x<=box[2] and box[1]<=y<=box[3]:self.focus=n;self.activate(name);break
    def scroll(self,value):
        if self.modal=='network':
            from types import SimpleNamespace
            self.wifi.event(self,SimpleNamespace(type=E.EV_KEY,code=E.KEY_UP if value>0 else E.KEY_DOWN,value=1))
    def event(self,dev,e):
        pointer_motion=e.type==E.EV_REL and e.code in (E.REL_X,E.REL_Y) and e.value!=0
        if pointer_motion:self.cursor_moved=time.monotonic()
        if self.modal=='updating' and not pointer_motion and e.type!=E.EV_ABS:return
        if dev.path in self.screens and (e.type!=E.EV_KEY or e.code>=E.BTN_MISC):
            self.screens[dev.path].event(self,e,W,H)
            return
        if e.type==E.EV_KEY and e.code==E.BTN_TOOL_DOUBLETAP:
            t=self.touch.setdefault(dev.path,{'x':None,'y':None,'touch':False,'distance':0})
            t['fingers']=2 if e.value else 1
            if e.value:t['two_finger']=True;t['scroll_y']=0
            return
        if e.type==E.EV_REL and e.code==E.REL_WHEEL:self.scroll(e.value);return
        if self.modal=='network' and self.wifi.event(self,e):return
        if e.type==E.EV_REL:
            self.keyboard_navigation=False
            if e.code==E.REL_X:self.cursor[0]=max(0,min(W-1,self.cursor[0]+e.value*1.4))
            elif e.code==E.REL_Y:self.cursor[1]=max(0,min(H-1,self.cursor[1]+e.value*1.4))
        elif e.type==E.EV_ABS:
            t=self.touch.setdefault(dev.path,{'x':None,'y':None,'touch':False,'distance':0})
            axis='x' if e.code==E.ABS_X else 'y' if e.code==E.ABS_Y else None
            if axis:
                old=t[axis];t[axis]=e.value
                if old is not None and t.get('fingers')==2:
                    if axis=='y':
                        a=dev.absinfo(e.code);delta=(e.value-old)/max(1,a.max-a.min)
                        if self.s.get('touchpad',{}).get('natural_scroll',False):delta=-delta
                        t['scroll_y']=t.get('scroll_y',0)+delta
                        if abs(t['scroll_y'])>=.025:self.scroll(-1 if t['scroll_y']>0 else 1);t['scroll_y']=0
                    return
                if old is not None and t['touch']:
                    self.keyboard_navigation=False
                    a=dev.absinfo(e.code);delta=(e.value-old)/max(1,a.max-a.min)*(W if axis=='x' else H)*1.6
                    if delta:self.cursor_moved=time.monotonic()
                    t['distance']+=abs(delta);idx=0 if axis=='x' else 1;self.cursor[idx]=max(0,min((W if idx==0 else H)-1,self.cursor[idx]+delta))
        elif e.type==E.EV_KEY:
            if e.code==E.BTN_TOUCH:
                t=self.touch.setdefault(dev.path,{'x':None,'y':None,'touch':False,'distance':0})
                if e.value:t.update(touch=True,start=time.monotonic(),distance=0,x=None,y=None,physical_click=False,two_finger=t.get('fingers')==2)
                else:
                    if self.s.get('touchpad',{}).get('tap',False) and not t.get('two_finger') and t.get('touch') and time.monotonic()-t.get('start',0)<.25 and t['distance']<12 and not t.get('physical_click'):self.click()
                    t['touch']=False
                return
            if e.code==E.BTN_LEFT:
                if e.value==1:
                    if dev.path in self.touch:self.touch[dev.path]['physical_click']=True
                    self.click()
                return
            if e.value not in (1,2):return
            hotkeys={E.KEY_VOLUMEUP:'volume_up',E.KEY_VOLUMEDOWN:'volume_down',E.KEY_MUTE:'mute',E.KEY_BRIGHTNESSUP:'brightness_up',E.KEY_BRIGHTNESSDOWN:'brightness_down'}
            if e.code in hotkeys:
                pass # Routed by pepisos-hotkeys
                return
            media={E.KEY_PLAYPAUSE:'Play / pausa',E.KEY_PLAY:'Play',E.KEY_PAUSE:'Pausa',E.KEY_NEXTSONG:'Successivo',E.KEY_PREVIOUSSONG:'Precedente',E.KEY_STOPCD:'Stop',E.KEY_MICMUTE:'Microfono'}
            if e.code==E.KEY_MICMUTE:
                pass # Routed by pepisos-hotkeys
                return
            if e.code in media:self.notify(media[e.code],'Nessun lettore attivo' if e.code!=E.KEY_MICMUTE else self.s.get('mic_status',''));return
            if self.modal=='graphics-check':return
            if self.modal in ('resolution','render-scale'):
                if e.code==E.KEY_ESC:self.modal='resolution' if self.modal=='render-scale' else 'energy';self.modal_focus=0
                elif e.code in (E.KEY_UP,E.KEY_DOWN,E.KEY_LEFT,E.KEY_RIGHT,E.KEY_TAB):
                    self.modal_focus=(self.modal_focus+(-1 if e.code in (E.KEY_UP,E.KEY_LEFT) else 1))%len(self.resolution_buttons())
                elif e.code in (E.KEY_ENTER,E.KEY_KPENTER,E.KEY_SPACE) and e.value==1:self.choose_resolution(self.resolution_buttons()[min(self.modal_focus,len(self.resolution_buttons())-1)][0])
                return
            if e.code==E.KEY_ESC:
                if self.modal=='ota':self.ota_choice('defer')
                else:self.modal=None
                return
            if self.modal=='energy':
                if e.code in (E.KEY_LEFT,E.KEY_RIGHT):
                    self.energy_action('previous' if e.code==E.KEY_LEFT else 'next')
                elif e.code in (E.KEY_TAB,E.KEY_UP,E.KEY_DOWN):
                    choices=('back','resolution','apply') if self.s.get('energy_profiles') else ('back','resolution')
                    self.modal_focus=choices[(choices.index(self.modal_focus)+1)%len(choices)] if self.modal_focus in choices else 'resolution'
                elif e.code in (E.KEY_ENTER,E.KEY_KPENTER,E.KEY_SPACE) and e.value==1:self.energy_action(self.modal_focus)
                return
            if self.modal:
                if e.code in (E.KEY_LEFT,E.KEY_RIGHT,E.KEY_UP,E.KEY_DOWN,E.KEY_TAB):self.modal_focus=(self.modal_focus+(-1 if e.code in (E.KEY_LEFT,E.KEY_UP) else 1))%(4 if self.modal=='power' else 2)
                elif e.code in (E.KEY_ENTER,E.KEY_KPENTER):
                    if self.modal=='ota':self.ota_choice('install' if self.modal_focus else 'defer')
                    elif self.modal=='power' and self.modal_focus:self.activate(('cancel','suspend','reboot','poweroff')[self.modal_focus])
                    elif self.modal=='network' and self.modal_focus==1:self.activate('ap')
                    else:self.modal=None
                return
            if e.code in (E.KEY_LEFT,E.KEY_RIGHT,E.KEY_DOWN,E.KEY_UP,E.KEY_TAB):self.keyboard_navigation=True
            if e.code in (E.KEY_RIGHT,E.KEY_DOWN,E.KEY_TAB):self.focus=(self.focus+1)%len(self.actions)
            elif e.code in (E.KEY_LEFT,E.KEY_UP):self.focus=(self.focus-1)%len(self.actions)
            elif e.code in (E.KEY_ENTER,E.KEY_KPENTER,E.KEY_SPACE):self.activate(self.actions[self.focus][0])
            elif e.code in (E.KEY_KPPLUS,E.KEY_EQUAL):self.activate('volume_up')
            elif e.code in (E.KEY_KPMINUS,E.KEY_MINUS):self.activate('volume_down')
    def render_base(self,s):
        im=Image.new('RGB',self.scene_size,C['bg']);d=logical_draw(im)
        for y in range(0,H,5):d.line((0,y,W,y),fill='#121b1d')
        gear(d,1188,55,76,.15);gear(d,1260,129,49,-.1)
        d.rounded_rectangle((15,14,1265,707),18,outline=C['copper'],width=3)
        txt(d,(42,14),'PepisOs',55,'gold','serif')
        txt(d,(43,71),'CONSOLE DI BORDO',27,'brass','serif')
        # Fixed digit centers keep the proportional clock steady as minutes change.
        clock_shift=58 if any(k=='update' for k,_ in self.actions) else 0
        for center,digit in zip((797,816,832,848,867),time.strftime('%H:%M')):
            left=round(center-clock_shift-font(50,'serif').getlength(digit)/2)
            txt(d,(left,14),digit,50,'gold','serif')
        txt(d,(787-clock_shift,72),time.strftime('%d . %m . %Y'),13,'dim')
        d.line((40,116,1240,116),fill=C['brass'],width=2)
        # Three destinations, all reachable with mouse and keyboard.
        for name,box in self.actions:
            if name in LAUNCH_TITLES:
                launch_card(d,box,name,self.actions[self.focus][0]==name and not self.modal,s.get('internet'))
        for name,box in self.actions:
            if name not in HEADER_HELP:continue
            x,y=(box[0]+box[2])//2,(box[1]+box[3])//2
            selected=self.actions[self.focus][0]==name and not self.modal
            bezel(d,box,selected)
            if name=='update':
                d.line((x,y-15,x,y+5),fill=C['green'],width=4)
                d.line([(x-8,y-2),(x,y+6),(x+8,y-2)],fill=C['green'],width=3)
                d.line([(x-14,y+7),(x-14,y+13),(x+14,y+13),(x+14,y+7)],fill=C['gold'],width=2)
            elif name=='voice':
                ink=C['green'] if s.get('voice_enabled') else C['dim']
                d.rounded_rectangle((x-5,y-16,x+5,y+4),5,outline=ink,width=3)
                d.arc((x-11,y-8,x+11,y+10),0,180,fill=ink,width=3)
                d.line((x,y+11,x,y+16),fill=ink,width=3);d.line((x-7,y+16,x+7,y+16),fill=ink,width=2)
                if not s.get('voice_enabled'):d.line((x-15,y+14,x+15,y-15),fill=C['red'],width=2)
            elif name=='remote':
                d.rounded_rectangle((x-16,y-13,x+16,y+8),3,outline=C['brass'],width=2)
                d.line((x,y+8,x,y+14),fill=C['gold'],width=2)
                d.line((x-9,y+15,x+9,y+15),fill=C['gold'],width=2)
                d.line([(x-7,y+2),(x+6,y-7),(x+6,y-1)],fill=C['green'],width=2)
                d.line((x,y-7,x+6,y-7),fill=C['green'],width=2)
            elif name=='installer':
                d.rounded_rectangle((x-17,y+4,x+17,y+17),3,outline=C['brass'],width=2)
                d.ellipse((x+9,y+8,x+13,y+12),fill=C['green'])
                d.line((x,y-17,x,y+3),fill=C['gold'],width=3)
                d.line([(x-8,y-4),(x,y+4),(x+8,y-4)],fill=C['gold'],width=3)
            elif name=='cast':
                d.line([(x-15,y+1),(x-15,y-12),(x+16,y-12),(x+16,y+11),(x+1,y+11)],fill=C['gold'],width=3)
                for radius in (8,14):
                    d.arc((x-15-radius,y+12-radius,x-15+radius,y+12+radius),270,360,fill=C['brass'],width=2)
                d.ellipse((x-17,y+10,x-13,y+14),fill=C['gold'])
            else:
                d.arc((x-14,y-13,x+14,y+15),305,595,fill=C['gold'],width=3)
                d.line((x,y-17,x,y+1),fill=C['gold'],width=3)
        # Instrument panel
        for box in [(40,432,344,674),(356,432,660,674),(672,432,976,674)]:panel(d,box,self.actions[self.focus][0]=='energy' and box[0]==672 and not self.modal)
        txt(d,(62,445),'VOLUME',13,'brass','bold');txt(d,(378,445),'LUMINOSITÀ',13,'brass','bold')
        gauge(d,192,534,52,s.get('volume'), 'MUTO' if s.get('muted') else str(s.get('volume','—'))+'%')
        gauge(d,508,534,52,s.get('brightness'),(str(s['brightness'])+'%' if s.get('brightness') is not None else '—'))
        present=s.get('battery_present',True if s.get('battery') is not None else None)
        if present is not None:
            txt(d,(694,445),'SPECIFICHE HARDWARE',13,'brass','bold')
            processor_instrument(d,s)
            if present:battery_instrument(d,s)
            else:machine_instrument(d,s)
        else:
            txt(d,(694,445),'RILEVAMENTO HARDWARE',13,'brass','bold')
        txt(d,(872,445),'Dettagli  ›',13,'gold','bold',85)
        for name,box in self.actions[3:]:
            if name not in ('volume_down','mute','volume_up','brightness_down','brightness_up'):continue
            selected=self.actions[self.focus][0]==name and not self.modal
            bezel(d,box,selected)
            if name=='mute':
                x,y=(box[0]+box[2])//2,(box[1]+box[3])//2
                ink=C['red' if s.get('muted') else 'gold']
                d.polygon([(x-12,y-4),(x-7,y-4),(x+2,y-11),(x+2,y+11),(x-7,y+4),(x-12,y+4)],fill=ink)
                slash=[(x-10,y-11),(x+11,y+10)]
                d.line(slash,fill=C['dark'],width=6)
                d.line(slash,fill=ink,width=2)
            else:
                cx,cy=(box[0]+box[2])//2,(box[1]+box[3])//2
                d.line((cx-7,cy,cx+7,cy),fill=C['gold'],width=3)
                if name.endswith('up'):d.line((cx,cy-7,cx,cy+7),fill=C['gold'],width=3)
        # Compact network card. The entire card opens configuration.
        selected=self.actions[self.focus][0]=='network' and not self.modal
        panel(d,(1000,145,1240,370),selected)
        instruments.heading(d,145,'RETE',txt)
        ap=s.get('mode')=='ap'
        ip=s.get('ip') or ('10.42.0.1' if ap else '')
        internet=s.get('internet')
        saved=f"{language.tr('Reti salvate')} · {len(s.get('saved',[]))}"
        d.text((1216,155),saved,font=font(11),fill=C['dim'],anchor='rt')
        title='PepisOs-Setup' if ap else s.get('ssid') or ('Wi-Fi assente' if s.get('mode')=='no_wifi' else 'In connessione')
        txt(d,(1024,176),title,18,'ink','bold',192,translate=not (ap or s.get('ssid')))
        light=C['green' if internet and not ap else 'gold']
        d.ellipse((1025,204,1031,210),fill=light)
        status='Collegati a PepisOs-Setup' if ap else 'Internet disponibile' if internet else 'Internet assente'
        txt(d,(1038,198),status,13,'dim',maxw=180)
        d.rounded_rectangle((1014,222,1226,334),8,fill='#101b1c',outline='#49534a')
        txt(d,(1024,228),'PANNELLO WEB',11,'brass','bold')
        txt(d,(1024,244),'http://pepisos.local',16,'ink',translate=False)
        txt(d,(1024,265),'http://'+ip if ip else 'In attesa di IP',13,'dim',maxw=192,translate=not ip)
        d.line((1024,287,1216,287),fill='#485048')
        txt(d,(1024,294),'TELECOMANDO',11,'brass','bold')
        txt(d,(1024,310),'http://telecomando.local',14,'ink',translate=False)
        txt(d,(1024,343),'Configura rete  →',13,'gold','bold')
        return im
    def base_signature(self,s):
        fields=('volume','muted','brightness','battery_present','battery','ac_online','battery_status',
                'battery_minutes','battery_watts','voice_enabled','ssid','ip','mode','internet','language')
        return (self.scene_size,len(self.actions),tuple(s.get(k) for k in fields),len(s.get('saved',[])),self.focus,bool(self.modal),
                time.strftime('%Y%m%d%H%M'),s.get('machine_specs'),
                s.get('energy_label'))

    def header_help(self):
        if self.keyboard_navigation:return self.actions[self.focus][0]
        cx,cy=self.cursor
        return next((key for key,(l,t,r,b) in self.actions if key in HEADER_HELP and l<=cx<=r and t<=cy<=b),None)

    def render(self,draw_cursor=True,meters=True):
        s=self.s
        key=self.base_signature(s)
        if getattr(self,'base_key',None)!=key:
            self.base_image=self.render_base(s);self.base_key=key
        im=self.base_image.copy();d=logical_draw(im)
        if meters:instruments.draw(d,s,self.history,panel,txt,C)
        txt(d,(43,688),'FRECCE  seleziona     INVIO  apri     MOUSE  punta e clicca     ESC  indietro',FOOTER_SIZE,'dim')
        d.text((W-40,688),FOOTER,font=font(10,'mono'),fill=C['brass'],anchor='rt')
        if not self.modal:
            name=self.header_help()
            if name in HEADER_HELP:
                title,description=HEADER_HELP[name]
                d.rounded_rectangle((803,89,1240,134),5,fill=C['dark'],outline=C['brass'])
                txt(d,(815,92),title,14,'gold','bold')
                txt(d,(815,113),description,12,'dim')
        if self.modal:self.draw_modal(d,im)
        if self.modal!='updating':draw_notice(im,self.osd,s,im.width/W)
        if draw_cursor and self.visible_cursor() is not None:
            from gpu_display import pointer_image
            icon=pointer_image(self.clickable());scale=im.width/W
            icon=icon.resize(scaled_points(icon.size,scale))
            im.paste(icon,scaled_points((self.cursor[0]-(8 if self.clickable() else 1),self.cursor[1]-1),scale),icon)
        return im
    def draw_energy(self,d):
        specs=self.s.get('machine_specs') or {}
        txt(d,(230,179),'Specifiche hardware',34,'gold','serif')
        txt(d,(230,232),specs.get('cpu') or '—',23,'ink','bold',550,translate=False)
        display=self.s.get('display_info') or {}
        if display.get('width') and display.get('height'):
            hz=display.get('refresh_hz')
            mode=f"{display['width']} × {display['height']}" + (f" · {hz:g} Hz" if hz else "")
            dimensions=" × ".join(str(n) for n in self.scene_size)
            txt(d,(230,263),language.tr('Schermo')+'  '+mode+'     '+language.tr('Disegno')+'  '+dimensions,14,'brass','sans',810,False)
        bezel(d,ENERGY_BOXES['resolution'],self.modal_focus=='resolution')
        txt(d,(823,244),'Cambia risoluzione',16,'gold','bold')
        for x,label,value in [(230,'PROCESSORI LOGICI',specs.get('threads')),
                              (514,'RAM',specs.get('ram_gib')),(794,'VOLUME SISTEMA',specs.get('root_gib'))]:
            d.line((x,282,x,325),fill=C['copper'],width=3)
            txt(d,(x+12,281),label,12,'brass','bold')
            metric='—' if value is None else str(value) if label=='PROCESSORI LOGICI' else f'{value:g} GiB'
            txt(d,(x+12,300),metric,18,'ink','bold',235)
        d.line((230,342,1050,342),fill='#5a5443')
        txt(d,(230,351),'Profilo energetico',25,'gold','serif')
        options,index=self.energy_selection()
        current=self.s.get('energy_profile')
        active=next((p['name'] for p in options if p['id']==current),None)
        if active:
            label=language.tr('In uso')+' · '+language.tr(active)
            d.text((1050,370),label,anchor='rm',font=font(15,'bold'),fill=C['green'])
        if options:
            choice=options[index]
            d.rounded_rectangle((304,393,976,485),8,fill=C['dark'],outline=C['brass'],width=2)
            d.ellipse((328,413,377,462),fill='#22312e',outline=C['copper'],width=3)
            gear(d,353,438,18)
            txt(d,(396,402),choice['name'],23,'gold','bold',470)
            txt(d,(396,444),PROFILE_DETAILS.get(choice['id'],'Profilo fornito dal firmware.'),15,'dim','sans',565)
            d.text((957,413),f'{index+1} / {len(options)}',anchor='ra',font=font(13,'mono'),fill=C['brass'])
            if len(options)>1:
                for name,sign in [('previous',-1),('next',1)]:
                    box=ENERGY_BOXES[name];bezel(d,box)
                    x=(box[0]+box[2])//2
                    d.line([(x-6*sign,426),(x+6*sign,439),(x-6*sign,452)],fill=C['gold'],width=3)
            applied=choice['id']==current
            bezel(d,ENERGY_BOXES['apply'],self.modal_focus=='apply' and not applied)
            d.text((836,542),language.tr('✓  Profilo in uso' if applied else 'Applica profilo'),anchor='mm',
                   font=font(18,'bold'),fill=C['green' if applied else 'gold'])
        else:
            txt(d,(230,421),'Questo computer non espone profili energetici regolabili.',19,'dim',maxw=810)
        bezel(d,ENERGY_BOXES['back'],self.modal_focus=='back')
        d.text((339,542),language.tr('Indietro'),anchor='mm',font=font(17,'bold'),fill=C['gold'])
        if len(options)>1:txt(d,(230,577),'← →  scegli profilo     Invio  applica     Esc  indietro',12,'dim')

    def draw_modal(self,d,im):
        if self.modal=='network':self.wifi.draw(self,im);return
        overlay=Image.new('RGBA',im.size,(0,0,0,175));im.paste(Image.alpha_composite(im.convert('RGBA'),overlay).convert('RGB'));d=logical_draw(im)
        panel(d,(190,160,1090,605),True)
        if self.modal=='updating':
            ota=self.s.get('ota') or {}
            percent=min(100,max(0,int(ota.get('progress',3))))
            txt(d,(238,218),'AGGIORNAMENTO PEPISOS',33,'gold','serif')
            txt(d,(240,303),ota.get('stage') or 'Preparazione in corso',24,'ink','bold',800)
            txt(d,(240,365),'Attendi il completamento. Non spegnere il computer.',21,'dim',maxw=800)
            d.rounded_rectangle((240,449,1040,476),9,fill=C['dark'],outline=C['brass'],width=2)
            if percent:d.rounded_rectangle((244,453,244+round(792*percent/100),472),6,fill=C['brass'])
            txt(d,(240,495),f'{percent}%',19,'gold','bold')
            return
        if self.modal=='graphics-check':
            trial=self.s.get('graphics_trial') or {}
            remaining=max(0,min(10,math.ceil((trial.get('until') or time.monotonic()+10)-time.monotonic())))
            d.rounded_rectangle((245,215,1035,500),16,fill=C['panel'],outline=C['brass'],width=3)
            txt(d,(295,246),'Mantieni questa risoluzione?',32,'gold','serif')
            mode=trial.get('resolution','auto')
            txt(d,(295,304),language.tr('Automatica') if mode=='auto' else mode,22,'ink','bold')
            txt(d,(295,350),language.tr('Ripristino automatico tra')+f' {remaining} s',19,'brass')
            bezel(d,(455,397,825,464),True);txt(d,(518,417),'Conferma sul dispositivo',18,'gold','bold')
            return
        if self.modal in ('resolution','render-scale'):
            scaling=self.modal=='render-scale'
            txt(d,(290,174),'Scala di rendering' if scaling else 'Risoluzione dello schermo',32,'gold','serif')
            for n,(mode,box) in enumerate(self.resolution_buttons()):
                bezel(d,box,n==self.modal_focus)
                label=language.tr({'auto':'Automatica','back':'Indietro','prev-page':'←','next-page':'→'}.get(mode,mode.replace('x',' × ')))
                if mode=='scale':
                    scale=self.s.get('graphics',{}).get('scale','auto')
                    label=language.tr('Scala di rendering')+'   '+(language.tr('Automatica')+' (100%)' if scale=='auto' else scale)+'   ›'
                if scaling and mode!='back':
                    size=self.s.get('graphics',{}).get('scale_sizes',{}).get(mode)
                    if mode=='auto':label+=' (100%)'
                    if size:label+='   ·   '+' × '.join(map(str,size))
                if mode==self.s.get('graphics',{}).get('scale' if scaling else 'resolution','auto'):label='✓  '+label
                txt(d,(box[0]+22,box[1]+8),label,17,'gold','bold',translate=False)
            return
        if self.modal=='energy':self.draw_energy(d);return
        title={'network':'CENTRALE DI COMUNICAZIONE','retro':'RETROGAMING','iptv':'IPTV','offline':'IPTV · SERVE INTERNET','power':'ALIMENTAZIONE','ota':'AGGIORNAMENTO PEPISOS'}[self.modal]
        txt(d,(230,190),title,27,'gold','serif')
        if self.modal=='ota':
            ota=self.s.get('ota',{})
            seconds=max(0,math.ceil(ota.get('deadline',0)-time.time()))
            label=f"PepisOs {ota.get('available','')}"
            if ota.get('phase')=='countdown':label+=f" · {seconds} s"
            txt(d,(230,285),label,29,'ink','bold')
            for n,(box,label) in enumerate([((230,530,600,580),'Rimanda di 24 ore' if ota.get('phase')=='countdown' else 'Annulla'),((650,530,1050,580),'Aggiorna ora')]):
                d.rounded_rectangle(box,7,fill=C['dark'],outline=C['gold' if self.modal_focus==n else 'copper'],width=2)
                txt(d,(box[0]+22,box[1]+15),label,17,'gold','bold')
            return
        if self.modal=='power':
            txt(d,(230,275),('Console inattiva. Come vuoi proseguire?' if self.s.get('idle_prompt') else 'Sospensione, riavvio e spegnimento solo su tua richiesta.'),19,'dim',maxw=810)
            txt(d,(230,325),'Sospendi conserva la sessione. Riavvia riaccende il sistema.',19,'dim',maxw=810)
            for n,(box,label) in enumerate([((230,530,420,580),'ANNULLA'),((440,530,630,580),'SOSPENDI'),((650,530,840,580),'RIAVVIA'),((860,530,1050,580),'SPEGNI')]):
                d.rounded_rectangle(box,7,fill=C['dark'],outline=C['gold' if self.modal_focus==n else 'copper'],width=3 if self.modal_focus==n else 1);txt(d,(box[0]+22,box[1]+15),label,16,'gold','bold')
            return
        if self.modal=='network':
            ap=self.s.get('mode')=='ap';ip=self.s.get('ip')
            lines=['Collega il telefono alla rete '+('PepisOs-Setup' if ap else (self.s.get('ssid') or 'Wi-Fi del PepisOs')),'Apri http://'+(ip or '10.42.0.1'),'Nessun nome utente o password per il pannello.','Puoi scansionare, aggiungere, collegare o dimenticare le reti.','Se sei offline, puoi attivare qui PepisOs-Setup.','Attivando l’AP, la connessione Wi-Fi corrente verrà interrotta.']
            for n,line in enumerate(lines):txt(d,(230,252+n*37),line,16,'ink' if n==1 else 'dim',maxw=620)
            if ip:
                try:
                    import qrcode
                    if getattr(self,'qr_ip',None)!=ip:
                        self.qr_image=qrcode.make('http://'+ip).convert('RGB').resize((160,160),Image.Resampling.NEAREST);self.qr_ip=ip
                    im.paste(self.qr_image.resize(scaled_points((160,160),im.width/W),Image.Resampling.NEAREST),scaled_points((885,255),im.width/W))
                    txt(d,(895,427),'PANNELLO WEB',11,'brass')
                except ImportError:pass
        else:
            lines={'retro':['Menu e avvio sono pronti: configureremo ora il motore di gioco.','Nessun emulatore o gioco è stato ancora installato.'],'iptv':['Internet è disponibile. Il sistema è pronto per il lettore IPTV.','Il lettore e le sorgenti saranno configurati nel prossimo passaggio.'],'offline':['La TV in streaming richiede una connessione Internet funzionante.','Apri RETE E CONFIGURAZIONE per collegare il PepisOs.']}[self.modal]
            for n,line in enumerate(lines):txt(d,(230,270+n*48),line,18,'dim',maxw=810)
        for n,(box,label) in enumerate([((230,530,530,580),'TORNA ALLA CONSOLE'),((740,530,1050,580),'ATTIVA PepisOs-Setup')]):
            if n and self.modal!='network':continue
            d.rounded_rectangle(box,6,fill=C['dark'],outline=C['gold' if self.modal_focus==n else 'copper'],width=3 if self.modal_focus==n else 1)
            txt(d,(box[0]+16,box[1]+16),label,14,'gold','bold')
    def receive_remote(self,listener):
        packet,address=listener.recvfrom(128)
        try:
            stamp,action=packet.decode('ascii').split()
            fresh=0<=time.monotonic()-float(stamp)<.85
        except (UnicodeError,ValueError):
            return
        keys={'up':E.KEY_UP,'down':E.KEY_DOWN,'left':E.KEY_LEFT,'right':E.KEY_RIGHT,
              'ok':E.KEY_ENTER,'back':E.KEY_ESC}
        volume=action in ('volume_up','volume_down','mute')
        allowed=(fresh and (action in keys or volume) and not terminal_open()
                 and self.modal not in ('updating','graphics-check'))
        try:listener.sendto(b'OK' if allowed else b'BUSY',address)
        except OSError:return  # The sender has already stopped waiting.
        if not allowed:return
        if volume:self.activate(action)
        else:
            device=SimpleNamespace(path='web-remote')
            for value in (1,0):
                self.console_input(device,SimpleNamespace(type=E.EV_KEY,code=keys[action],value=value))
        self.scene_event.set()

    def loop(self):
        layers=(None,None,None);last_visual=None
        markers=[(app,ota_common.launch_marker(app)) for app in ('retro','cast','iptv','browser')]
        last_report=0;last_present=None;frames=0;presented_frames=0;window=time.perf_counter()
        listener=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
        path=pathlib.Path(CONSOLE_REMOTE)
        path.unlink(missing_ok=True)
        listener.bind(CONSOLE_REMOTE)
        path.chmod(0o600)
        try:
            while self.running:
                now=time.monotonic()
                ota=self.s.get('ota') or {}
                countdown=ota.get('phase')=='countdown' and ota.get('deadline',0)>0
                added=any(key=='update' for key,_ in self.actions)
                if bool(ota.get('available'))!=added:
                    focused=self.actions[self.focus][0]
                    self.actions=[row for row in self.actions if row[0]!='update']
                    if not added:
                        index=next(i for i,row in enumerate(self.actions) if row[0]=='voice')
                        self.actions.insert(index,('update',(870,32,924,83)))
                    self.focus=next((i for i,row in enumerate(self.actions) if row[0]==focused),0)
                busy=ota.get('phase')=='installing'
                if busy:
                    if self.modal!='updating':
                        self.leave_drift()
                        self.fade_target=None
                        self.fade_mid=self.fade_end=0
                    self.modal='updating'
                    self.last_activity=now
                elif self.modal=='updating':self.modal=None
                if countdown and self.modal is None:
                    self.modal='ota';self.modal_focus=0
                elif self.modal=='ota' and not ota.get('available'):self.modal=None
                self.graphics_confirmation()
                for app,launch in markers:
                    if launch.exists() and not busy and self.modal!='graphics-check':
                        launch.unlink(missing_ok=True)
                        self.activate(app)
                        break
                if now-self.last_device>2:
                    quality=self.s.get("graphics",{}).get("scale","auto")
                    if self.gpu and self.gpu.refresh_output(quality):
                        self.scene_size=self.gpu.scene_size
                        self.scene_event.set()
                    elif self.framebuffer and not self.gpu:self.scene_size=scene_size(self.width,self.height,quality)
                    output=(self.gpu.width,self.gpu.height) if self.gpu else (self.width,self.height)
                    if self.drift and (self.drift_size()!=(self.drift.width,self.drift.height) or output!=self.drift_output):
                        self.drift_output=output
                        from gpu_display import DriftField,DriftRenderer
                        if self.drift_renderer:self.drift_renderer.close()
                        self.drift=DriftField(*self.drift_size())
                        self.drift_renderer=DriftRenderer(self.gpu,self.drift) if self.gpu else None
                    if self.framebuffer and not self.gpu and os.stat('/dev/fb0').st_ino!=os.fstat(self.fd).st_ino:
                        raise RuntimeError('Framebuffer replaced; restarting on current device')
                    self.input_devices();self.last_device=now
                # evdev wakes select immediately when the pointer or keyboard moves.
                wait=.032 if self.gpu and self.drift is None else 0
                ready=select.select([listener,*self.devices.values()],[],[],wait)[0]
                for dev in ready:
                    if dev is listener:
                        self.receive_remote(listener)
                        continue
                    try:
                        for ev in dev.read():
                            if ev.type in (E.EV_REL,E.EV_ABS,E.EV_KEY):
                                clock=time.monotonic() if self.input_clocks.get(dev.path)=='mono' else time.time()
                                delay=(clock-ev.timestamp())*1000
                                if 0<=delay<10000:self.input_delays.append(delay)
                            if not terminal_open():self.console_input(dev,ev)
                            if ev.type==E.EV_KEY and ev.value==1:self.scene_event.set()
                    except OSError:
                        self.devices.pop(dev.path,None)
                        try:dev.close()
                        except OSError:pass
                now=time.monotonic()
                prompt=self.s.get('idle_prompt',False)
                if prompt and not self.idle_shown and not countdown and not busy:
                    self.wake_console()
                    self.modal='power';self.modal_focus=0;self.idle_shown=True
                if self.idle_shown is True and (not prompt or self.modal!='power'):
                    if self.modal=='power':self.modal=None
                    if prompt:self.work.put(('/api/idle/dismiss',{}))
                    self.idle_shown='dismissed' if prompt else False
                if not prompt:self.idle_shown=False
                self.update_drift(now)
                alpha=round(255*max(0,min(1,1-(self.fade_mid-now)/.22 if now<self.fade_mid else (self.fade_end-now)/.25)))
                if self.gpu:self.gpu.fade=alpha
                saver=self.drift is not None
                display=self.s.get('news_display',{})
                enabled=display.get('saver' if saver else 'home',False)
                visible=enabled and not self.modal and (saver or now-self.last_activity>=10)
                strip=self.ticker.frame(now,visible,saver,display.get('saver_speed' if saver else 'home_speed',42),gpu_home=bool(self.gpu and not saver),density=self.drift.density if saver else self.scene_size[0]/W,surface_width=self.drift.width if saver else None)
                presented=True
                if self.drift_renderer:
                    request=pathlib.Path('/run/pepisos-screenshot.request')
                    shot='/var/lib/pepisos/gpu-screen.png' if request.exists() else None
                    self.drift_renderer.present(now-self.drift_started,shot,strip)
                    if shot:request.unlink(missing_ok=True)

                elif self.gpu:
                    presented=False
                    frame=self.pending_frame
                    if frame and len(frame[1])==self.gpu.scene_size[0]*self.gpu.scene_size[1]*4:
                        _,full,_,network,mic=frame
                        changed=not self.gpu.loaded or full is not layers[0]
                        if changed:self.gpu.upload(full)
                        if network is not None and (changed or network is not layers[1]):
                            self.gpu.upload_region(network,1000,380,241,187)
                        if mic is not None and (changed or mic is not layers[2]):
                            self.gpu.upload_region(mic,1000,576,241,99)
                        layers=(full,network,mic)
                        request=pathlib.Path('/run/pepisos-screenshot.request')
                        screenshot='/var/lib/pepisos/gpu-screen.png' if request.exists() else None
                        visual=(frame[0],self.visible_cursor(),self.clickable(),id(strip[0]) if strip else None,strip[1:] if strip else None,alpha)
                        if changed or visual!=last_visual or screenshot:
                            self.gpu.present(visual[1],screenshot,interactive=visual[2],news=strip)
                            last_visual=visual;presented=True
                            if screenshot:request.unlink(missing_ok=True)
                    else:time.sleep(.005)
                else:
                    im=self.drift.framebuffer(now-self.drift_started) if self.drift else self.render()
                    if strip:im.paste(strip,(0,im.height-strip.height) if saver else scaled_points((self.ticker.x,self.ticker.y),im.width/W),strip)
                    if alpha:im=Image.blend(im,Image.new('RGB',im.size),alpha/255)
                    if self.framebuffer:
                        if (self.width,self.height)!=im.size:
                            ratio=min(self.width/im.width,self.height/im.height)
                            im=im.resize(scaled_points(im.size,ratio),Image.Resampling.BILINEAR)
                            if im.size!=(self.width,self.height):
                                canvas=Image.new('RGB',(self.width,self.height))
                                canvas.paste(im,((self.width-im.width)//2,(self.height-im.height)//2));im=canvas
                        raw=im.tobytes('raw','BGRX')
                        if self.stride==self.width*4:os.pwrite(self.fd,raw,0)
                        else:
                            for y in range(self.height):self.fb[y*self.stride:y*self.stride+self.width*4]=raw[y*self.width*4:(y+1)*self.width*4]
                            os.pwrite(self.fd,self.fb[:],0)
                        if self.refresh_pending:
                            try:fcntl.ioctl(self.fd,0x4606,self.fbinfo)
                            except OSError as e:print('Framebuffer refresh:',e,flush=True)
                            self.refresh_pending=False
                    if not saver:time.sleep(.005)
                if saver:
                    cost=time.monotonic()-now
                    budget=self.drift.frame_budget(bool(self.gpu))
                    self.drift.observe(cost,bool(self.gpu))
                    time.sleep(max(0,budget-cost))
                stamp=time.perf_counter()
                if presented:
                    frames+=1;presented_frames+=1
                    if last_present:self.frame_times.append((stamp-last_present)*1000)
                    last_present=stamp
                if now-last_report>=1:
                    def percentile(values,p):
                        rows=sorted(values)
                        return round(rows[min(len(rows)-1,int((len(rows)-1)*p))],2) if rows else None
                    report={'screensaver':self.drift is not None,'focus':self.actions[self.focus][0],'modal':self.modal,'cursor':self.cursor,'cursor_visible':not saver and self.visible_cursor() is not None}
                    pathlib.Path('/run/pepisos-ui.json').write_text(json.dumps(report))
                    stats={'pid':os.getpid(),'presented_frames':presented_frames,'scene_size':self.scene_size,'output_size':(self.gpu.width,self.gpu.height) if self.gpu else (self.width,self.height),'backend':'kmsdrm-gles' if self.gpu else 'framebuffer','gpu':self.gpu.device if self.gpu else None,'fps':round(frames/max(.001,stamp-window),1),'frame_p95_ms':percentile(self.frame_times,.95),'input_p95_ms':percentile(self.input_delays,.95),'scene_draw_ms':self.pending_frame[2] if self.pending_frame else None}
                    if self.gpu and self.gpu.timer:
                        batch=self.gpu.timer.sample(now-last_report)
                        if not self.scene_paused:stats['console_gpu_percent']=batch
                    if saver:
                        stats.update(drift_size=(self.drift.width,self.drift.height),drift_quality=self.drift.quality,drift_sites=len(self.drift.sites))
                        recommended=getattr(self.drift,'recommendation',None)
                        if recommended and recommended!=getattr(self,'last_recommendation',None):
                            pathlib.Path('/run/pepisos-drift-advice').write_text(str(recommended))
                            self.last_recommendation=recommended
                    pathlib.Path('/run/pepisos-render.json').write_text(json.dumps(stats));last_report=now
                    if stamp-window>10:frames=0;window=stamp
        finally:
            listener.close();path.unlink(missing_ok=True)
            self.running=False;self.scene_event.set()
            if self.scene_thread:self.scene_thread.join(timeout=1)
            self.release_inputs()
            if self.drift_renderer:self.drift_renderer.close()
            if self.gpu:self.gpu.close()
            if self.framebuffer:tty_mode(self.tty,0);self.fb.close();os.close(self.fd);os.close(self.tty)
if __name__=='__main__':
    dashboard=Dashboard();signal.signal(signal.SIGTERM,lambda *a:setattr(dashboard,'running',False));signal.signal(signal.SIGINT,lambda *a:setattr(dashboard,'running',False));dashboard.loop()

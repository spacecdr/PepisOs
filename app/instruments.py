"""One-second dashboard instruments from kernel counters. History stays in RAM."""
import configparser
import functools
import ipaddress
import re
import tempfile
import json
import os
import platform
import shutil
import subprocess
import threading
from collections import deque
from datetime import datetime
from ota_common import locked
from pathlib import Path
import time

NET = Path('/sys/class/net')


def confirmed_wifi_profiles(directory=Path('/etc/NetworkManager/system-connections'),
                            timestamps=Path('/var/lib/NetworkManager/timestamps')):
    """Persistent infrastructure profiles with a successful NetworkManager activation."""
    history=configparser.RawConfigParser(strict=False)
    try:history.read(timestamps,encoding='utf-8')
    except (OSError,ValueError,configparser.Error):history.clear()
    verified={}
    for path in directory.glob('*'):
        if not path.is_file() or path.is_symlink() or path.name.startswith('.') or path.name.endswith(('~','.bak','.tmp')):continue
        profile=configparser.RawConfigParser(strict=False)
        try:
            profile.read(path,encoding='utf-8')
            uid=profile.get('connection','uuid',fallback='')
            if not uid or profile.get('connection','type',fallback='') not in ('wifi','802-11-wireless'):continue
            section='wifi' if profile.has_section('wifi') else '802-11-wireless'
            if profile.get(section,'mode',fallback='infrastructure')!='infrastructure':continue
            if max(profile.getint('connection','timestamp',fallback=0),history.getint('timestamps',uid,fallback=0))>0:
                verified[path]=uid
        except (OSError,ValueError,configparser.Error):continue
    return verified


def interface():
    active = {}
    for dev in NET.iterdir():
        if (dev / 'device').exists():
            try:
                if (dev / 'carrier').read_text().strip() == '1':
                    active[dev.name] = dev
            except OSError:
                continue
    routes = []
    for line in Path('/proc/net/route').read_text().splitlines()[1:]:
        fields = line.split()
        if fields[1] == '00000000' and int(fields[3], 16) & 1 and fields[0] in active:
            routes.append((int(fields[6]), fields[0]))
    def priority(name):
        return ((active[name]/'wireless').exists() or (active[name]/'phy80211').exists(),name)
    name = min(routes,key=lambda r:(priority(r[1])[0],r[0],r[1]))[1] if routes else min(active,key=priority,default=None)
    return active.get(name)


def ram_usage():
    """Return used and total KiB, excluding memory Linux can readily reclaim."""
    try:
        fields = {}
        with open('/proc/meminfo') as source:
            for line in source:
                name, _, value = line.partition(':')
                if name in ('MemTotal', 'MemAvailable'):
                    fields[name] = int(value.split()[0])
                    if len(fields) == 2:
                        break
        total = fields['MemTotal']
        available = fields['MemAvailable']
        if total > 0 and 0 <= available <= total:
            return total - available, total
    except (OSError, KeyError, ValueError, IndexError):
        pass
    return None


class GpuMeter:
    def __init__(self):
        self.refresh_at=0
        self.card=None
        self.busy=None
        self.temperature=None
        self.residency=None
        self.previous=None
        self.driver=''
        self.smi=None

    def discover(self):
        cards=sorted(p for p in Path('/sys/class/drm').glob('card[0-9]*') if p.name[4:].isdigit())
        # Prefer the GPU with the connected screen on hybrid machines.
        def connected(card):
            return any(p.read_text().strip()=='connected' for p in card.parent.glob(card.name+'-*/status'))
        self.card=next((card for card in cards if connected(card)),next(iter(cards),None))
        self.busy=self.temperature=self.residency=self.previous=self.smi=None
        self.driver=''
        if not self.card:return
        device=self.card/'device'
        self.driver=(device/'driver').resolve().name
        self.busy=next((p for p in (device/'gpu_busy_percent',self.card/'gt_busy_percent') if p.is_file()),None)
        self.temperature=next(device.glob('hwmon/hwmon*/temp1_input'),None)
        if self.driver=='i915':
            self.residency=next((p for p in (self.card/'gt/gt0/rc6_residency_ms',self.card/'power/rc6_residency_ms') if p.is_file()),None)
        if self.driver=='nvidia':self.smi=shutil.which('nvidia-smi')

    def sample(self):
        now=time.monotonic()
        result={'percent':None,'temperature':None,'source':'','driver':''}
        try:
            if now>=self.refresh_at:
                self.refresh_at=now+60
                self.discover()
            result['driver']=self.driver
            if self.temperature:
                result['temperature']=round(int(self.temperature.read_text())/1000)
            if self.busy:
                percent=int(self.busy.read_text())
            elif self.smi:
                bus=(self.card/'device').resolve().name
                percent=int(subprocess.check_output([self.smi,'-i',bus,'--query-gpu=utilization.gpu',
                            '--format=csv,noheader,nounits'],text=True,timeout=1))
            elif self.residency:
                idle=int(self.residency.read_text())
                old=self.previous
                self.previous=(now,idle)
                if old is None or idle<old[1] or now<=old[0]:return result
                percent=round(100-(idle-old[1])/(10*(now-old[0])))
                result['source']='residency'
                percent=max(0,min(percent,100))
            elif self.driver=='nouveau':
                stats=Path('/run/pepisos-render.json')
                if abs(time.time()-stats.stat().st_mtime)>3:return result
                percent=json.loads(stats.read_text()).get('console_gpu_percent')
                if not isinstance(percent,(int,float)):return result
                result['source']='console'
            else:return result
            if 0<=percent<=100:result['percent']=percent
        except (OSError,ValueError,subprocess.SubprocessError):pass
        return result


def monitor(publish):
    gpu = GpuMeter()
    prev_cpu = prev_net = None
    samples = deque(maxlen=60)
    while True:
        try:
            with open('/proc/stat') as stat:
                ticks = list(map(int, stat.readline().split()[1:9]))
            total, idle = sum(ticks), sum(ticks[3:5])
            load = None
            if prev_cpu and total > prev_cpu[0]:
                load = max(0, min(100, round(100 * (1 - (idle-prev_cpu[1])/(total-prev_cpu[0])))))
            prev_cpu = total, idle
            dev = interface()
            now = time.monotonic()
            rates = None
            if dev:
                counts = [int((dev/'statistics'/key).read_text()) for key in ('rx_bytes','tx_bytes')]
                if prev_net and prev_net[0] == dev and min(a-b for a,b in zip(counts,prev_net[2])) >= 0:
                    rates = [round((a-b)/(now-prev_net[1])) for a,b in zip(counts,prev_net[2])]
                else:
                    samples.clear()
                prev_net = dev, now, counts
            else:
                prev_net = None
                samples.clear()
            if rates is not None:
                samples.append(rates)
            kind = ('Wi-Fi' if (dev/'wireless').exists() else 'LAN') if dev else 'Offline'
            publish(instruments={'cpu':load, 'ram':ram_usage(), 'gpu':gpu.sample(), 'link':kind, 'device':dev.name if dev else '',
                                 'rates':rates, 'history':list(samples)})
        except (OSError, ValueError, IndexError):
            prev_net = None
            samples.clear()
            publish(instruments={})
        time.sleep(1)


def rate(value):
    if value is None:
        return '—'
    for unit in ('B/s','KiB/s','MiB/s','GiB/s'):
        if value < 1024 or unit == 'GiB/s':
            return f'{value:.0f} {unit}' if unit == 'B/s' else f'{value:.1f} {unit}'
        value /= 1024


def heading(draw,top,title,txt):
    txt(draw,(1024,top+8),title,13,'brass','bold')


def draw(draw, status, mic_history, panel, txt, colors):
    draw_cpu_network(draw,status,panel,txt,colors)
    draw_microphone(draw,status,mic_history,panel,txt,colors)


def draw_cpu_network(draw,status,panel,txt,colors):
    info = status.get('instruments', {})
    # Right column, directly below network settings.
    left,right=1000,1240
    cpu=info.get('cpu')
    panel(draw,(left,380,right,438))
    ram = info.get('ram')
    cpu_text = '—' if cpu is None else f'{cpu}%'
    ram_text = '—'
    ram_percent = None
    if ram:
        used, total = ram
        ram_percent = 100 * used / total
        ram_text = f'{used / 1048576:.1f}/{total / 1048576:.1f} GiB'

    for y, label, percent, reading, color in (
        (387, 'CPU', cpu, cpu_text, 'gold'),
        (411, 'RAM', ram_percent, ram_text, 'green'),
    ):
        txt(draw,(1024,y),label,13,'brass','bold')
        for i in range(10):
            x = 1062 + i * 6
            lit = percent is not None and percent > i * 10
            draw.rectangle((x,y+5,x+3,y+13),fill=colors[color if lit else 'dark'])
        txt(draw,(1129,y+1),reading,11,'ink','mono',95,translate=False)

    panel(draw,(left,448,right,566))
    heading(draw,448,'TRAFFICO',txt)
    txt(draw,(1110,457),' '.join(filter(None,[info.get('link'),info.get('device')])),11,'dim','mono',110,translate=False)
    rx,tx=info.get('rates') or (None,None)
    txt(draw,(1015,478),'IN  '+rate(rx),11,'green','mono',106)
    txt(draw,(1121,478),'OUT '+rate(tx),11,'gold','mono',110)
    x0,x1,top,bottom=1016,1223,501,555
    mid=(top+bottom)//2
    draw.rectangle((x0,top,x1,bottom),fill=colors['dark'])
    draw.line((x0,mid,x1,mid),fill=colors['copper'])
    history=info.get('history') or []
    peak=max([1]+[max(pair) for pair in history])
    for column,sign,color in [(0,-1,'green'),(1,1,'gold')]:
        points=[(x1-(len(history)-1-i)*(x1-x0)/59,mid+sign*pair[column]/peak*(mid-top-1))
                for i,pair in enumerate(history)]
        if len(points)>1:draw.line(points,fill=colors[color],width=2)

def draw_microphone(draw,status,mic_history,panel,txt,colors):
    panel(draw,(1000,576,1240,674))
    heading(draw,576,'MICROFONO',txt)
    available=status.get('mic_available')
    if available:
        reading=str(status.get('mic_db','—'))+' dBFS' if status.get('mic_signal') else 'IN ASCOLTO'
    else:
        reading={'paused':'IN PAUSA','disabled':'DISATTIVATO','probing':'VERIFICA','no_signal':'NO SEGNALE','missing':'ASSENTE'}.get(status.get('mic_state'),'IN AVVIO')
    txt(draw,(1121,583),reading,11,'green' if available else 'dim','mono',105)
    mic_history.append(status.get('mic_level',0))
    draw.rectangle((1016,608,1223,661),fill=colors['dark'])
    for i,value in enumerate(mic_history):
        h=max(1,min(24,value*.24))
        x=1017+round(i*205/max(1,mic_history.maxlen-1))
        draw.line((x,634-h,x,634+h),fill=colors['green'])


# Only diagnostic fields intended for the LAN panel enter this bounded history.
LOG_DIR = Path('/var/lib/pepisos')
BOOT_ID = Path('/proc/sys/kernel/random/boot_id')
_log_cache_lock = threading.Lock()
_journal_cache = (0, [], True)


def record_event(source, message, warning=False):
    path = LOG_DIR/'system-events.log'
    try:
        row = dict(time=time.time(), boot=BOOT_ID.read_text().strip(), source=source,
                   message=message, level='warning' if warning else 'info')
        with locked(LOG_DIR/'system-events.lock'):
            if path.exists() and path.stat().st_size >= 512*1024:
                path.replace(path.with_suffix('.log.1'))
            fd = os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
            with os.fdopen(fd, 'a', encoding='utf-8') as stream:
                stream.write(json.dumps(row, ensure_ascii=False)+'\n')
                if source=='Alimentazione':
                    stream.flush()
                    os.fsync(stream.fileno())
    except OSError:
        pass  # Diagnostics must not interrupt a power action or playback.


def stored_rows(path):
    for name in (path.with_suffix('.log.1'), path):
        try:
            with name.open('rb') as stream:
                for line in stream:
                    try:
                        row=json.loads(line)
                    except (ValueError,UnicodeError):
                        continue
                    if isinstance(row,dict):
                        yield row
        except FileNotFoundError:
            continue


def system_failures():
    """Systemd job results only. Raw service stdout can contain playlist credentials."""
    global _journal_cache
    with _log_cache_lock:
        stamp,rows,available=_journal_cache
        if stamp and time.monotonic()-stamp<8:return rows,available
        rows=[]
        try:
            out=subprocess.run(['journalctl','-b','-n','60','-o','json','--no-pager',
                                '--output-fields=UNIT,JOB_RESULT','_PID=1','JOB_RESULT=failed',
                                'JOB_RESULT=timeout','JOB_RESULT=dependency'],
                               capture_output=True,text=True,timeout=2,check=True)
            for line in out.stdout.splitlines():
                item=json.loads(line)
                unit=item.get('UNIT')
                if not isinstance(unit,str) or not unit.endswith('.service') or '@' in unit:continue
                rows.append(dict(time=int(item['__REALTIME_TIMESTAMP'])/1e6,
                                 boot=item['_BOOT_ID'],source='systemd',category='system',
                                 message=unit+' · '+item['JOB_RESULT'],level='warning'))
            available=True
        except (OSError,ValueError,KeyError,subprocess.SubprocessError):
            available=False
        _journal_cache=time.monotonic(),rows,available
        return rows,available


def read_events():
    boot=BOOT_ID.read_text().strip().replace('-','')
    events=[]
    for row in stored_rows(LOG_DIR/'system-events.log'):
        if all(isinstance(row.get(k),str) for k in ('boot','source','message','level')) and isinstance(row.get('time'),(int,float)):
            events.append({key:row[key] for key in ('boot','source','message','level','time')} | {'category':'system'})
    for row in stored_rows(LOG_DIR/'voice-events.log'):
        try:
            if not isinstance(row.get('avvio'),str):continue
            stamp=datetime.fromisoformat(row['ora']).timestamp()
            outcome=str(row['esito'])
            action=row.get('comando') or ''
            events.append(dict(time=stamp,boot=row['avvio'],category='voice',source='Voce',
                               message=str(row['frase'])[:160],outcome=outcome[:96],
                               action='tune' if action.startswith('tune:') else action[:40],
                               app=str(row.get('app',''))[:24],confidence=round(100*float(row['confidenza'])),
                               level='warning' if outcome=='errore di invio' else 'info'))
        except (ValueError,KeyError,TypeError,AttributeError):continue
    jobs,available=system_failures()
    events.extend(row.copy() for row in jobs)
    for row in events:
        row['current']=row.pop('boot').replace('-','')==boot
    events.sort(key=lambda row:row['time'],reverse=True)
    return events,available


_event_lock = threading.Lock()
_event_cache = (0, (), False)
PAGE_SIZES = (10,25,50,100)


def diagnostic_log(state, version, query=None):
    global _event_cache
    query = query or {}
    page = max(1, int(query.get('page','1')))
    size = int(query.get('size', PAGE_SIZES[0]))
    if size not in PAGE_SIZES:
        raise ValueError('Dimensione pagina non valida')
    cutoff = min(time.time(),float(query.get('before',time.time())))
    with _event_lock:
        stamp,events,available = _event_cache
        if not stamp or time.monotonic()-stamp >= 8:
            events,available = read_events()
            _event_cache = time.monotonic(),events,available
    source,boot,outcome = (query.get(key,'') for key in ('source','boot','outcome'))
    term = query.get('search','').strip().casefold()
    matches = []
    for event in events:
        if event['time'] > cutoff or (source and event['category'] != source):
            continue
        if boot and event['current'] != (boot=='current'):
            continue
        result = event.get('outcome','')
        if outcome=='sent' and result!='comando inoltrato':
            continue
        if outcome=='rejected' and not result.startswith(('scartato','comando rifiutato')):
            continue
        if outcome=='warning' and event['level']!='warning':
            continue
        if term and not any(term in event.get(key,'').casefold() for key in ('source','message','outcome','action','app')):
            continue
        matches.append(event)
    total = len(matches)
    pages = max(1,(total+size-1)//size)
    page = min(page,pages)
    start = (page-1)*size
    return dict(events=matches[start:start+size],size=size,total=total,page=page,pages=pages,before=cutoff,journal=available,version=version,kernel=platform.release(),
                uptime=int(float(Path('/proc/uptime').read_text().split()[0])),
                free_gib=round(shutil.disk_usage('/').free/1024**3,1),
                link=state.get('link',''),device=state.get('device',''))


# Feed content stays in /run so frequent console status requests remain small.
def migrate_preferences(settings):
    """Retire only superseded fields. Keep custom keys and per-display choices."""
    changed=False
    graphics=settings.get('graphics')
    if isinstance(graphics,dict) and 'resolution' in graphics:
        del graphics['resolution']
        changed=True
    news=settings.get('news')
    if isinstance(news,dict) and 'speed' in news:
        speed=news.pop('speed')
        for field in ('home_speed','saver_speed'):
            news.setdefault(field,speed if type(speed) is int and 15<=speed<=120 else 42)
        changed=True
    return changed


DEFAULT_NEWS = {'home_speed': 42, 'saver_speed': 42, 'home': True, 'saver': True, 'urls': ['https://www.ansa.it/sito/ansait_rss.xml']}
NEWS_FILE = Path('/run/pepisos-news.json')


def news_options(data):
    from urllib.parse import urlsplit
    if not isinstance(data, dict) or any(type(data.get(k)) is not bool for k in ('home','saver')):
        raise ValueError('Impostazioni notizie non valide')
    urls = data.get('urls')
    if not isinstance(urls, list) or len(urls)>12:
        raise ValueError('Inserisci al massimo 12 feed')
    result = []
    for url in urls:
        if not isinstance(url,str) or len(url)>2048:
            raise ValueError('Indirizzo del feed non valido')
        url = url.strip()
        parts = urlsplit(url)
        if parts.scheme not in ('http','https') or not parts.hostname or parts.username is not None or any(c.isspace() or ord(c)<32 for c in url):
            raise ValueError('Usa un indirizzo HTTP o HTTPS per ogni feed')
        if url not in result:
            result.append(url)
    options=dict(home=data['home'],saver=data['saver'],urls=result)
    for key in ('home_speed','saver_speed'):
        speed=data.get(key,data.get('speed',42))
        if type(speed) is not int or not 15<=speed<=120:
            raise ValueError('Scegli una velocità tra 15 e 120')
        options[key]=speed
    return options


def feed_items(raw):
    import re
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime
    from html import unescape
    from datetime import timezone

    class FeedTree(ET.TreeBuilder):
        def doctype(self,*args):
            raise ValueError('DTD non consentita')
    tree=ET.fromstring(raw,parser=ET.XMLParser(target=FeedTree()))
    def local(tag):return tag.rsplit('}',1)[-1]
    if local(tree.tag) not in ('rss','RDF','feed'):
        raise ValueError('Formato feed sconosciuto')
    items=[]
    for node in tree.iter():
        if local(node.tag) not in ('entry','item'):continue
        fields={local(child.tag):''.join(child.itertext()) for child in node}
        def clean(value,limit):
            return ' '.join(unescape(re.sub(r'<[^>]+>',' ',value)).split())[:limit]
        title=clean(fields.get('title',''),240)
        if not title:continue
        description=clean(fields.get('description') or fields.get('summary') or fields.get('content') or fields.get('encoded',''),600)
        stamp=fields.get('pubDate') or fields.get('published') or fields.get('date') or fields.get('updated','')
        when=0
        for parse in (parsedate_to_datetime,datetime.fromisoformat):
            try:
                dt=parse(stamp.strip())
                when=(dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
                break
            except (ValueError,TypeError,OverflowError,OSError):pass
        items.append((when,title,description))
    return sorted(items,key=lambda item:item[0],reverse=True)[:80]


class NewsReader:
    def __init__(self):
        self.changed=threading.Event()
        self.status={'items':0,'unavailable':0}
    def run(self,options):
        from ota_common import atomic
        from itertools import chain
        cache={}
        while True:
            self.changed.clear()
            cfg=options()
            urls=cfg['urls'] if cfg['home'] or cfg['saver'] else []
            cache={url:cache[url] for url in urls if url in cache}
            failed=0
            for url in urls:
                if self.changed.is_set():break
                try:
                    result=subprocess.run(['curl','-fsSL','--globoff','--proto','=http,https','--proto-redir','=http,https',
                        '--max-redirs','4','--max-time','10','--max-filesize','2097152','--',url],
                        stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True,timeout=12)
                    cache[url]=feed_items(result.stdout)
                except (OSError,ValueError,subprocess.SubprocessError,SyntaxError):failed+=1
            if self.changed.is_set():continue
            articles=[];seen=set()
            for stamp,title,description in sorted(chain.from_iterable(cache.values()),key=lambda row:row[0],reverse=True):
                key=title.casefold()
                if key not in seen:
                    seen.add(key);articles.append([title,description])
            try:atomic(NEWS_FILE,articles)
            except OSError:pass
            self.status={'items':len(articles),'unavailable':failed}
            self.changed.wait(60 if failed else 900)


# Keep network time in the original OTA file set for pre-inventory clients.

CONFIG = Path('/boot/dietpi.txt')
DROP_IN = Path('/etc/systemd/timesyncd.conf.d/90-pepisos.conf')
SYNCED = Path('/run/systemd/timesync/synchronized')
DIETPI = '/boot/dietpi/func/'


def run(*args, timeout=15):
    return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          env={**os.environ, 'LC_ALL':'C', 'G_INTERACTIVE':'0', 'MAX_LOOPS_CHECK':'35'},
                          timeout=timeout, check=True).stdout.strip()


@functools.lru_cache(maxsize=1)
def zones():
    return run('timedatectl', 'list-timezones').splitlines()


def zone():
    try:return str(Path('/etc/localtime').resolve().relative_to('/usr/share/zoneinfo'))
    except ValueError:return run('timedatectl', 'show', '-p', 'Timezone', '--value')


def enabled():
    try:config=CONFIG.read_text()
    except FileNotFoundError:return False
    return bool(re.search(r'^\s*CONFIG_NTP_MODE=[1-4]\s*$',config,re.M))


def server():
    try:return DROP_IN.read_text().split('NTP=')[-1].strip()
    except FileNotFoundError:return ''


def set_server(value):
    if not isinstance(value,str) or len(value)>253:raise ValueError('Server NTP non valido')
    value=value.strip()
    if not value:
        DROP_IN.unlink(missing_ok=True)
        return
    try:ipaddress.ip_address(value)
    except ValueError:
        if not all(re.fullmatch(r'[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?',label)
                   for label in value.rstrip('.').split('.')):raise ValueError('Server NTP non valido')
    # The controller's umask is 0077. timesyncd reads the drop-in unprivileged.
    try:DROP_IN.parent.mkdir(mode=0o755)
    except FileExistsError:pass
    else:DROP_IN.parent.chmod(0o755)
    with tempfile.NamedTemporaryFile(mode='w', dir=DROP_IN.parent, delete=False) as out:
        temp=Path(out.name)
        try:
            out.write('[Time]\nNTP=\nNTP='+value+'\n')
            out.flush()
            os.fchmod(out.fileno(),0o644)
            os.replace(temp,DROP_IN)
        finally:temp.unlink(missing_ok=True)


class NetworkClock:
    def __init__(self, report):
        self.report=report
        self.condition=threading.Condition()
        self.configure_lock=threading.Lock()
        self.network=None
        self.pending=False
        self.busy=False
        self.error=False
        self.auto=enabled()
        self.retry=0.
        try:self.last=int(SYNCED.stat().st_mtime)
        except FileNotFoundError:self.last=0

    def observe(self, network):
        with self.condition:
            if network!=self.network:
                self.network=network
                self.pending=bool(network)
                self.error=False
                self.retry=0.
                self.condition.notify()

    def status(self):
        try:stamp=int(SYNCED.stat().st_mtime)
        except FileNotFoundError:stamp=0
        with self.condition:
            if stamp:self.last=stamp
            return dict(zone=zone(), automatic=self.auto, server=server(), online=bool(self.network),
                        busy=self.busy or bool(self.pending and self.auto and self.network),
                        failed=self.error,last=self.last, now=int(time.time()))

    def configure(self, data):
        if not isinstance(data,dict) or len(data)!=1:raise ValueError('Impostazione oraria non valida')
        key,value=next(iter(data.items()))
        with self.configure_lock:
            if key=='zone' and isinstance(value,str) and value in zones():
                run('timedatectl','set-timezone',value)
                time.tzset()
                return
            if key=='automatic' and type(value) is bool:
                if value==self.auto:return
                run(DIETPI+'dietpi-set_software','ntpd-mode','2' if value else '0',timeout=40)
                self.auto=enabled()
                if self.auto!=value:raise OSError('NTP')
            elif key=='server':
                set_server(value)
            elif key=='sync' and value is True:
                if not self.auto:raise ValueError('Attiva la sincronizzazione automatica')
                if not self.network:raise ValueError('In attesa di Internet')
            else:raise ValueError('Impostazione oraria non valida')
            with self.condition:
                self.pending=bool(self.auto and self.network)
                self.retry=0.
                self.error=False
                self.condition.notify()

    def worker(self):
        while True:
            with self.condition:
                while not (self.auto and self.network and (self.pending or self.retry and time.monotonic()>=self.retry)):
                    delay=max(0,self.retry-time.monotonic()) if self.auto and self.network and self.retry else None
                    self.condition.wait(delay)
                self.pending=False
                self.retry=0.
                self.busy=True
            try:
                with self.configure_lock:
                    if not self.auto or not self.network:continue
                    run(DIETPI+'dietpi-timesync','1',timeout=55)
                    self.last=int(SYNCED.stat().st_mtime)
                self.report('Orario','Orario sincronizzato via NTP')
                self.error=False
            except (OSError,subprocess.SubprocessError):
                if not self.error:self.report('Orario','Server NTP non raggiunto',True)
                self.error=True
                self.retry=time.monotonic()+300
            finally:
                with self.condition:self.busy=False

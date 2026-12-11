"""One-second dashboard instruments from kernel counters. History stays in RAM."""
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


def monitor(publish):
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
            publish(instruments={'cpu':load, 'link':kind, 'device':dev.name if dev else '',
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
    info = status.get('instruments', {})
    # Right column, directly below network settings.
    left,right=1000,1240
    cpu=info.get('cpu')
    panel(draw,(left,380,right,438))
    heading(draw,380,'CPU',txt)
    txt(draw,(1181,387),'—' if cpu is None else f'{cpu}%',12,'ink','mono',48)
    for i in range(20):
        x=1016+i*10
        h=4+i//2
        draw.rectangle((x,426-h,x+6,426),fill=colors['gold' if cpu is not None and cpu>i*5 else 'dark'])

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

    panel(draw,(left,576,right,674))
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

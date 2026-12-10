"""One-second dashboard instruments from kernel counters. History stays in RAM."""
from collections import deque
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

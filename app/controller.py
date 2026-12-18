#!/usr/bin/python3
"""PepisOs appliance controller: network, local controls and unauthenticated LAN portal."""
import base64, configparser, glob, http.server, json, math, os, pathlib, queue, re, socket, socketserver, subprocess, threading, time, urllib.request, urllib.parse, uuid
import av_manager,rom_http,browser_http,cast_http
import ota_common,ota_http,language
import energy as energy_profiles
import touchpad
import instruments
network_clock=None
import secrets,pwd,functools
import shlex
import power
from voice import DRIFT_ACTIVE, Voice
import microphone
voice=None
av=None
ROOT=pathlib.Path('/opt/pepisos')
OTA_BUILD=(ROOT/'RELEASE').read_text(encoding='ascii').strip()
RELEASE=ota_common.public_version(OTA_BUILD)
DATA=pathlib.Path('/var/lib/pepisos')
AP='PepisOs-Setup'; AP_ID='pepisos-ap'; AP_IP='10.42.0.1'
lock=threading.RLock(); netlock=threading.Lock(); jobs=queue.Queue(); ap_hold_until=0
state={'mode':'starting','internet':False,'ssid':'','ip':'','gateway':'','saved':[],'networks':[],'message':'Avvio dei sistemi…','busy':False,'mic_level':0,'mic_peak':0,'mic_available':False,'mic_status':'Inizializzazione'}
def run(args, timeout=15):
    try:
        p=subprocess.run(args,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,env={**os.environ,'LC_ALL':'C'})
        return p.returncode,p.stdout.rstrip('\n')
    except (OSError,subprocess.TimeoutExpired): return 1,''
def nm(*args,timeout=15): return run(['nmcli','-w','12',*args],timeout)
# Latest display readings in tmpfs. Atomic replacement gives the console a
# coherent sample without an HTTP request for every microphone reading.
CONSOLE_READINGS=pathlib.Path('/run/pepisos-console-readings.json')
FAST_FIELDS=('mic_available','mic_state','mic_status','mic_signal','mic_db','mic_level',
             'brightness','volume','muted','osd')
next_meter_write=0.
def update(**kw):
    global next_meter_write
    changes=[]
    with lock:
        for key in ('mode','internet'):
            if key in kw and kw[key]!=state.get(key):
                message=('Internet disponibile' if kw[key] else 'Internet assente') if key=='internet' else 'Rete · '+str(kw[key])
                changes.append(message)
        state.update(kw)
        if 'internet' in kw and network_clock is not None:
            network_clock.observe((state.get('interface'),state.get('ssid'),state.get('gateway')) if kw['internet'] else None)
        now=time.monotonic()
        if 'osd' in kw or ('mic_level' in kw and now>=next_meter_write):
            next_meter_write=now+.085
            try:
                tmp=CONSOLE_READINGS.with_suffix('.tmp')
                tmp.write_text(json.dumps({k:state[k] for k in FAST_FIELDS if k in state}))
                tmp.replace(CONSOLE_READINGS)
            except OSError:pass  # Full status remains available on the next poll.

    for message in changes:instruments.record_event('Rete',message)
def read(p,default=''):
    try:return pathlib.Path(p).read_text().strip()
    except OSError:return default
def atomic(p,text,mode=0o600):
    p=pathlib.Path(p); p.parent.mkdir(parents=True,exist_ok=True)
    temp=p.with_suffix('.tmp'); fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,mode)
    with os.fdopen(fd,'w') as f:f.write(text)
    os.replace(temp,p)
def splitrow(line):
    return re.split(r'(?<!\\):',line.replace('\\\\','\x00'))
def fields(line): return [v.replace('\\:',':').replace('\x00','\\') for v in splitrow(line)]
network_changed=threading.Event()
profiles_changed=threading.Event()
network_events_ready=threading.Event()
profile_cache=None
profiles_due=0.

def network_events():
    from gi.repository import Gio,GLib
    context=GLib.MainContext.new()
    context.push_thread_default()
    nm_name='org.freedesktop.NetworkManager'
    def signal(bus,sender,path,iface,member,params,user_data):
        if iface=='org.freedesktop.DBus' or path.startswith('/org/freedesktop/NetworkManager/Settings'):
            profiles_changed.set()
        elif iface=='org.freedesktop.DBus.Properties':
            interface,props,invalid=params.unpack()
            keys=set(props).union(invalid)
            if not keys.intersection({'State','ActiveConnection','ActiveConnections','PrimaryConnection',
                                      'ActiveAccessPoint','Devices','Ip4Config','AddressData','Gateway',
                                      'RouteData','Interface','WirelessEnabled','Managed'}):return
        network_changed.set()
    try:
        bus=Gio.bus_get_sync(Gio.BusType.SYSTEM,None)
        for iface,member in [('org.freedesktop.DBus.Properties','PropertiesChanged'),
                             (nm_name+'.Settings',None),(nm_name+'.Settings.Connection',None),
                             (nm_name,'DeviceAdded'),(nm_name,'DeviceRemoved')]:
            bus.signal_subscribe(nm_name,iface,member,None,None,Gio.DBusSignalFlags.NONE,signal,None)
        bus.signal_subscribe('org.freedesktop.DBus','org.freedesktop.DBus','NameOwnerChanged',
                             '/org/freedesktop/DBus',nm_name,Gio.DBusSignalFlags.NONE,signal,None)
        network_events_ready.set();network_changed.set()
        GLib.MainLoop.new(context,False).run()
    finally:
        network_events_ready.clear();context.pop_thread_default()

def profiles():
    global profile_cache,profiles_due
    if profile_cache is not None and not profiles_changed.is_set() and time.monotonic()<profiles_due:
        return profile_cache
    profiles_changed.clear()
    result=[]
    code,rows=nm('-t','-f','UUID,NAME,TYPE','connection','show')
    if code:return profile_cache or []
    confirmed=set(instruments.confirmed_wifi_profiles().values())
    for line in rows.splitlines():
        r=fields(line)
        if len(r)==3 and r[0] in confirmed and r[2]=='802-11-wireless' and r[1]!=AP_ID:
            ssid=nm('--escape','no','-g','802-11-wireless.ssid','connection','show',r[0])[1]
            result.append({'uuid':r[0],'ssid':ssid})
    profile_cache=result;profiles_due=time.monotonic()+(120 if network_events_ready.is_set() else 3)
    return result
def wifi_interface():
    candidates=[]
    for line in nm('-t','-f','DEVICE,TYPE,STATE','device','status')[1].splitlines():
        row=fields(line)
        if len(row)==3 and row[1]=='wifi' and row[0]!='cbscan' and row[2]!='unmanaged':
            candidates.append((0 if row[2].startswith('connected') else 2 if row[2]=='unavailable' else 1,row[0]))
    return min(candidates)[1] if candidates else None

def scan():
    iface=wifi_interface()
    if not iface:
        update(networks=[],scan_error='Scheda Wi-Fi non rilevata')
        return []
    found={};ap=nm('-g','GENERAL.CONNECTION','device','show',iface)[1]==AP_ID
    if ap:
        # ath10k supports AP+station. A separate, unmanaged MAC lets us scan
        # while the main interface continues serving DHCP/HTTP.
        output='';code=1
        try:
            if pathlib.Path('/sys/class/net/cbscan').exists():run(['iw','dev','cbscan','del'])
            phy=(pathlib.Path('/sys/class/net')/iface/'phy80211').resolve(strict=True).name
            code,_=run(['iw','phy',phy,'interface','add','cbscan','type','managed'])
            if code:raise RuntimeError('scan interface')
            mac=[int(x,16) for x in read(pathlib.Path('/sys/class/net')/iface/'address').split(':')]
            mac[0]=(mac[0]|2)&254;mac[-1]^=128
            run(['ip','link','set','cbscan','address',':'.join(f'{v:02x}' for v in mac)])
            code,_=run(['ip','link','set','cbscan','up'])
            if code:raise RuntimeError('scan link')
            code,output=run(['iw','dev','cbscan','scan'],timeout=18)
        except Exception:code=1
        finally:
            run(['ip','link','set','cbscan','down']);run(['iw','dev','cbscan','del'])
        if code:
            update(scan_error='Scansione temporaneamente non disponibile; elenco precedente conservato.')
            return state['networks']
        for block in re.split(r'(?m)^BSS ',output)[1:]:
            name=re.search(r'(?m)^\s*SSID: (.*)$',block);sig=re.search(r'signal: ([-.0-9]+) dBm',block)
            if not name or not sig:continue
            ssid=name[1]
            # iw escapes non-printable octets.
            raw=re.sub(rb'\\x([0-9a-fA-F]{2})',lambda m:bytes([int(m[1],16)]),ssid.encode())
            ssid=raw.decode('utf-8',errors='replace')
            if not ssid or ssid==AP:continue
            security='OPEN'
            if 'RSN:' in block:security='WPA3' if 'SAE' in block and 'PSK' not in block else 'WPA2'
            elif 'WPA:' in block:security='WPA'
            elif 'Privacy' in block:security='WEP'
            if 'IEEE 802.1X' in block or '802.1X' in block:security+=' ENTERPRISE'
            signal=max(0,min(100,round(2*(float(sig[1])+100))))
            entry={'ssid':ssid,'signal':signal,'security':security}
            if ssid not in found or signal>found[ssid]['signal']:found[ssid]=entry
    else:
        nm('device','wifi','rescan','ifname',iface);time.sleep(1)
        rows=nm('-t','-f','SSID,SIGNAL,SECURITY','device','wifi','list','ifname',iface,'--rescan','no')[1]
        for line in rows.splitlines():
            r=fields(line)
            if len(r)!=3 or not r[0] or r[0]==AP:continue
            try:signal=int(r[1])
            except ValueError:continue
            entry={'ssid':r[0],'signal':signal,'security':r[2] or 'OPEN'}
            if r[0] not in found or signal>found[r[0]]['signal']:found[r[0]]=entry
    result=sorted(found.values(),key=lambda x:-x['signal'])
    update(networks=result,scan_time=time.time(),scan_error='');return result

def start_ap(manual=False):
    global ap_hold_until
    iface=wifi_interface()
    if not iface:
        update(message="Scheda Wi-Fi non rilevata")
        return False
    ap_hold_until=time.monotonic()+(300 if manual else 20)
    update(message='Apertura rete di configurazione…',internet=False)
    code,_=nm('connection','up',AP_ID,'ifname',iface,timeout=25)
    if code:update(message='Errore access point: riprovo tra pochi secondi')
    else:update(mode='ap',ip=AP_IP,interface=iface,link_type='Wi-Fi',ssid=AP,message='Collegati a PepisOs-Setup e apri http://10.42.0.1')
    return code==0

def activate(uid,rollback_uid=None):
    iface=wifi_interface()
    if not iface:
        update(message='Scheda Wi-Fi non rilevata')
        return False
    update(busy=True,internet=False,message='Connessione in corso: il Wi-Fi di configurazione può interrompersi…')
    nm('connection','down',AP_ID)
    code,_=nm('connection','up','uuid',uid,'ifname',iface,timeout=30)
    if code:
        if rollback_uid and rollback_uid!=uid:
            restored=nm('connection','up','uuid',rollback_uid,'ifname',iface,timeout=30)[0]==0
        else:restored=False
        if not restored:start_ap()
        update(message='Connessione non riuscita. Nessuna nuova rete salvata. Controlla password e segnale e riprova.')
    else:
        addresses=nm('-g','IP4.ADDRESS','device','show',iface)[1].splitlines()
        ip=addresses[0].split('/')[0] if addresses else ''
        update(mode='connected',ip=ip,interface=iface,link_type='Wi-Fi',ssid=nm('--escape','no','-g','802-11-wireless.ssid','connection','show',uid)[1],gateway=nm('-g','IP4.GATEWAY','device','show',iface)[1],message='Rete collegata. Verifica Internet in corso…')
    update(busy=False)
    return code==0

def validate_profile(ssid,password,security='wpa-psk'):
    if not isinstance(ssid,str) or not 1<=len(ssid.encode())<=32 or any(ord(c)<32 for c in ssid):raise ValueError('Nome rete non valido (1–32 byte).')
    if security not in ('wpa-psk','sae','open'):raise ValueError('Sicurezza non supportata: usare WPA2, WPA3 o rete aperta.')
    if not isinstance(password,str) or any(ord(c)<32 for c in password):raise ValueError('Password non valida.')
    if security!='open' and not (8<=len(password)<=63 or (len(password)==64 and re.fullmatch('[0-9a-fA-F]+',password))):raise ValueError('Password Wi-Fi: da 8 a 63 caratteri oppure 64 cifre esadecimali.')

def make_profile(ssid,password,security='wpa-psk',hidden=False,uid=None,temporary=False):
    if not isinstance(ssid,str) or not 1<=len(ssid.encode())<=32 or any(ord(c)<32 for c in ssid):raise ValueError('Nome rete non valido (1–32 byte).')
    if security not in ('wpa-psk','sae','open'):raise ValueError('Sicurezza non supportata: usare WPA2, WPA3 o rete aperta.')
    if security!='open' and (not isinstance(password,str) or not (8<=len(password)<=63 or (len(password)==64 and re.fullmatch('[0-9a-fA-F]+',password)))):raise ValueError('Password Wi-Fi: da 8 a 63 caratteri oppure 64 cifre esadecimali.')
    if any(ord(c)<32 for c in password):raise ValueError('Password non valida.')
    uid=uid or str(uuid.uuid4())
    c=configparser.ConfigParser(interpolation=None)
    c['connection']={'id':'PepisOs '+ssid,'uuid':uid,'type':'wifi','autoconnect':'false' if temporary else 'true','autoconnect-priority':'10','autoconnect-retries':'2'}
    c['wifi']={'mode':'infrastructure','ssid':';'.join(str(b) for b in ssid.encode())+';','hidden':str(bool(hidden)).lower(),'powersave':'2','cloned-mac-address':'permanent'}
    if security!='open':c['wifi-security']={'key-mgmt':security,'psk':password,'psk-flags':'0'}
    c['ipv4']={'method':'auto'};c['ipv6']={'method':'auto','addr-gen-mode':'default'}
    import io
    for section in c.sections():
        for key,value in c[section].items():
            c[section][key]=value.replace('\\','\\\\').replace('\t','\\t').replace(' ','\\s')
    buf=io.StringIO();c.write(buf,space_around_delimiters=False)
    path=(pathlib.Path('/run/NetworkManager/system-connections')/('pepisos-trial-'+uid+'.nmconnection') if temporary else pathlib.Path('/etc/NetworkManager/system-connections')/(uid+'.nmconnection'))
    atomic(path,buf.getvalue()); nm('connection','load',str(path)); return uid

def connect_candidate(data):
    iface=wifi_interface()
    if not iface:raise ValueError("Scheda Wi-Fi non rilevata")
    previous=nm('-g','GENERAL.CON-UUID','device','show',iface)[1]
    saved=profiles();rollback=previous if previous in {p['uuid'] for p in saved} else None
    old=next((p['uuid'] for p in saved if p['ssid']==data['ssid']),None)
    uid=make_profile(data['ssid'],data.get('password',''),data.get('security','wpa-psk'),data.get('hidden',False),temporary=True)
    trial=pathlib.Path('/run/NetworkManager/system-connections')/('pepisos-trial-'+uid+'.nmconnection')
    try:
        if activate(uid,rollback):
            permanent=pathlib.Path('/etc/NetworkManager/system-connections')/(uid+'.nmconnection')
            profile=trial.read_text().replace('autoconnect=false','autoconnect=true')
            atomic(permanent,profile.replace('[connection]\n','[connection]\ntimestamp='+str(int(time.time()))+'\n',1))
            if nm('connection','load',str(permanent))[0]:raise RuntimeError('Salvataggio rete non riuscito')
            trial.unlink(missing_ok=True)
            if old and old!=uid:nm('connection','delete','uuid',old)
            update(message='Rete collegata e conservata. Tutte le altre reti salvate sono mantenute.')
        else:nm('connection','delete','uuid',uid)
    except Exception:
        nm('connection','delete','uuid',uid);raise
    finally:trial.unlink(missing_ok=True);profiles_changed.set();update(saved=profiles())

def internet_reachable():
    for url,expected in [('http://network-test.debian.org/nm',b'NetworkManager is online'),('https://connectivitycheck.gstatic.com/generate_204',None)]:
        try:
            with urllib.request.urlopen(url,timeout=4) as response:
                if (response.status==204 if expected is None else response.read(128).strip()==expected):
                    return True
        except OSError:pass
    return False

def network_loop():
    started=time.monotonic(); last_good=started; last_scan=0; retry_after={}; last_internet=0
    refresh_at=0;connected=False;iface=None;wired=False
    while True:
        try:
            now=time.monotonic()
            refresh=(network_changed.is_set() or now>=refresh_at or not connected)
            if refresh:
                network_changed.clear()
                iface=wifi_interface()
                primary=instruments.interface()
                wired=primary and not (primary/'wireless').exists() and not (primary/'phy80211').exists()
                refresh_at=now+(60 if network_events_ready.is_set() else 3)
            if wired:
                if refresh:
                    routes=json.loads(run(['ip','-j','-4','route','show','default','dev',primary.name])[1] or '[]')
                    addresses=json.loads(run(['ip','-j','-4','addr','show','dev',primary.name])[1] or '[]')
                    ip=next((a['local'] for n in addresses for a in n['addr_info'] if a['scope']=='global'),'')
                    connected=bool(ip)
                    if connected:
                        update(mode='connected',ssid='Ethernet',ip=ip,interface=primary.name,link_type='Ethernet',gateway=routes[0].get('gateway','') if routes else '',saved=profiles(),message='Ethernet')
                if connected:
                    last_good=now
                    if now-last_internet>15:
                        update(internet=internet_reachable());last_internet=now
                    network_changed.wait(3)
                    continue
                wired=False
            if not iface:
                update(mode='no_wifi',internet=False,ip='',interface='',link_type='',ssid='',gateway='',networks=[],message='Scheda Wi-Fi non rilevata')
                connected=False;network_changed.wait(3)
                continue
            with netlock:
                if refresh:
                    active=nm('-g','GENERAL.CONNECTION','device','show',iface)[1]
                    ip=nm('-g','IP4.ADDRESS','device','show',iface)[1].splitlines()
                    gateway=nm('-g','IP4.GATEWAY','device','show',iface)[1]
                    ip=ip[0].split('/')[0] if ip else ''
                    saved=profiles(); is_ap=active==AP_ID; connected=bool(ip and not is_ap)
                    update(mode='ap' if is_ap else 'connected' if connected else 'searching',ssid=AP if is_ap else nm('--escape','no','-g','802-11-wireless.ssid','connection','show',active)[1] if connected else '',ip=ip,interface=iface if ip else '',link_type='Wi-Fi' if ip else '',gateway=gateway,saved=saved)
                now=time.monotonic()
                if connected:
                    last_good=now
                    if now-last_internet>15:
                        update(internet=internet_reachable()); last_internet=now
                else:update(internet=False)
                if connected and state['message'] in ('Avvio dei sistemi…','Scheda Wi-Fi non rilevata'):update(message='Connessione automatica alla rete salvata riuscita.')
                if now-last_scan>35:
                    networks=scan(); last_scan=now
                else:networks=state['networks']
                if not connected and not is_ap and now-last_good>25:start_ap()
                if is_ap and jobs.empty() and now>ap_hold_until and not run(['iw','dev',iface,'station','dump'])[1]:
                    visible={r['ssid'] for r in networks}
                    for p in saved:
                        if p['ssid'] in visible and now>retry_after.get(p['uuid'],0):
                            retry_after[p['uuid']]=now+180;activate(p['uuid']);break
        except Exception as e:
            print('Network loop:',type(e).__name__,flush=True)
        network_changed.wait(3)

def worker():
    while True:
        action,data=jobs.get()
        try:
            with netlock:
                update(busy=True)
                if action=='scan':scan()
                elif action=='connect':
                    iface=wifi_interface()
                    previous=nm('-g','GENERAL.CON-UUID','device','show',iface)[1] if iface else ''
                    if data!=previous:activate(data,previous if previous in {p['uuid'] for p in profiles()} else None)
                    else:update(message='Rete Wi-Fi già collegata.')
                elif action=='connect_new':connect_candidate(data)
                elif action=='ap':start_ap(manual=True)
                elif action=='forget':
                    if nm('connection','delete','uuid',data)[0]:raise ValueError('Rimozione rete non riuscita')
                    profiles_changed.set()
                    update(saved=profiles(),message='Rete Wi-Fi dimenticata.')
        except Exception as e:update(message='Operazione fallita: '+type(e).__name__)
        finally:
            if action!='scan':profiles_changed.set();network_changed.set()
            update(busy=False);jobs.task_done()

mic_suspended=pathlib.Path('/run/pepisos-browser.json').exists() or pathlib.Path('/run/pepisos-cast.json').exists() or pathlib.Path('/run/pepisos-retro.json').exists() or pathlib.Path('/run/pepisos-iptv.sock').exists()
settings={'volume':45,'muted':False,'mic_enabled':True}
try:settings.update(json.loads(read(DATA/'settings.json','{}')))
except Exception:pass
def screensaver_options(value):
    if not isinstance(value,dict) or type(value.get('enabled')) is not bool:
        raise ValueError('Impostazioni salvaschermo non valide')
    minutes=value.get('minutes')
    if type(minutes) is not int or not 1<=minutes<=240:
        raise ValueError('Scegli un intervallo da 1 a 240 minuti')
    clock=value.get('clock',True)
    level=value.get('clock_level',1)
    if type(clock) is not bool or type(level) is not int or not 1<=level<=5:
        raise ValueError('Impostazioni orologio non valide')
    quality=value.get('quality','auto')
    if quality not in ('auto','light','full','manual'):raise ValueError('Qualità di Deriva non valida')
    detail=value.get('detail',1 if quality=='light' else 4 if quality=='full' else 2)
    if type(detail) is not int or not 1<=detail<=4:raise ValueError('Dettaglio non valido')
    if quality in ('light','full'):quality='manual'
    return {'enabled':value['enabled'],'minutes':minutes,'clock':clock,'clock_level':level,'quality':quality,'detail':detail}

try:saver=screensaver_options(settings.get('screensaver'))
except ValueError:saver=screensaver_options({'enabled':True,'minutes':5})
try:idle_cfg=power.idle_options(settings.get('idle'),saver)
except ValueError:idle_cfg={'action':'ask','minutes':max(30,saver['minutes']+1 if saver['enabled'] else 1)}
try:news_cfg=instruments.news_options(settings.get('news'))
except ValueError:news_cfg=instruments.DEFAULT_NEWS
idle_monitor=power.IdleMonitor()
news_reader=instruments.NewsReader()
def notice_options(values):
    if not isinstance(values,dict):raise ValueError('Opzione notifica non valida')
    result={'position':'top-right','size':'medium',**values}
    if set(result)!={'position','size'} or result['position'] not in (
            'top-left','top-center','top-right','center','bottom-left','bottom-center','bottom-right') or result['size'] not in ('small','medium','large'):
        raise ValueError('Opzione notifica non valida')
    return result

try:notice_cfg=notice_options(settings.get('notification',{}))
except ValueError:notice_cfg=notice_options({})
from iptv_store import migrate_video_options,video_options
from gpu_display import RENDER_SCALES, render_size, scene_size

# Earlier development builds stored a rendering height under "resolution".
# Only explicit, confirmed physical modes belong in the per-output map.
def saved_graphics():
    cfg=settings.get('graphics',{})
    if not isinstance(cfg,dict):cfg={}
    return {'scale':cfg.get('scale','auto') if cfg.get('scale') in RENDER_SCALES else 'auto',
            'outputs':dict(cfg['outputs']) if isinstance(cfg.get('outputs'),dict) else {}}

update(video=video_options(settings),notification=notice_cfg,screensaver=saver,idle=idle_cfg,news_display={k:news_cfg[k] for k in ('home','saver','home_speed','saver_speed')})
control_lock=threading.Lock(); mixer=None
graphics_trial=None

def current_display():
    return (av.snapshot().get('display') or {}) if av else {}

def graphics_state(display):
    cfg=saved_graphics()
    choices=['auto',*display.get('modes',[])]
    selection=cfg['outputs'].get(display.get('connector'),'auto')
    result={'scale':cfg['scale'],'resolution':selection if selection in choices else 'auto','choices':choices}
    width,height=display.get('width'),display.get('height')
    result['scale_sizes']={k:render_size(width,height,k) for k in RENDER_SCALES} if width and height else {}
    if graphics_trial:result['trial']=dict(graphics_trial)
    return result

def restore_graphics():
    global graphics_trial
    graphics_trial=None
    update(graphics_trial=None)
    if av:
        try:av.configure_display(None,None)
        except (RuntimeError,OSError,subprocess.TimeoutExpired) as e:
            print('Ripristino video:',e,flush=True)  # The display worker retries its saved mode.

def expire_graphics(ticket):
    with control_lock:
        if graphics_trial and graphics_trial['id']==ticket:restore_graphics()

def save_graphics(cfg):
    atomic(DATA/'settings.json',json.dumps({**settings,'graphics':cfg}))
    settings['graphics']=cfg

def graphics_request(handler,data,action):
    global graphics_trial
    if not isinstance(data,dict):return handler.send(400,{'error':'Dati non validi'})
    if action!='request' and not handler.service_client():
        return handler.send(403,{'error':'Conferma dalla console del dispositivo'})
    with control_lock:
        display=current_display()
        current=graphics_state(display)
        if action=='request':
            if graphics_trial:return handler.send(409,{'error':'Una prova è già in attesa sulla console'})
            if set(data)=={'scale'} and isinstance(data['scale'],str) and data['scale'] in RENDER_SCALES:
                save_graphics({**saved_graphics(),'scale':data['scale']})
            elif set(data)=={'resolution'} and data['resolution'] in current['choices']:
                if data['resolution']!=current['resolution']:
                    graphics_trial={'id':uuid.uuid4().hex,'connector':display['connector'],'resolution':data['resolution'],'until':None}
                    update(graphics_trial=dict(graphics_trial))
            else:return handler.send(400,{'error':'Impostazione non supportata dallo schermo attivo'})
        elif not graphics_trial or data.get('id')!=graphics_trial['id']:
            return handler.send(409,{'error':'Prova terminata'})
        elif graphics_trial['connector']!=display.get('connector') or graphics_trial['resolution'] not in current['choices']:
            restore_graphics()
            return handler.send(409,{'error':'Lo schermo attivo è cambiato'})
        elif action=='begin' and graphics_trial['until'] is None:
            connector,mode=graphics_trial['connector'],graphics_trial['resolution']
            expected=display.get('preferred') if mode=='auto' else mode
            try:observed=av.configure_display(connector,mode)
            except (RuntimeError,OSError,subprocess.TimeoutExpired):observed=None
            if observed!=(connector,expected):
                restore_graphics()
                return handler.send(409,{'error':'Il monitor non ha applicato la risoluzione'})
            graphics_trial['until']=time.monotonic()+10
            update(graphics_trial=dict(graphics_trial))
            timer=threading.Timer(10,expire_graphics,args=(graphics_trial['id'],))
            timer.daemon=True;timer.start()
        elif action=='confirm':
            mode=graphics_trial['resolution']
            expected=display.get('preferred') if mode=='auto' else mode
            if (not graphics_trial['until'] or time.monotonic()>=graphics_trial['until']
                or expected!=f"{display.get('width')}x{display.get('height')}"):
                restore_graphics()
                return handler.send(409,{'error':'Prova terminata'})
            cfg=saved_graphics()
            cfg['outputs'][graphics_trial['connector']]=mode
            save_graphics(cfg)
            restore_graphics()
        return handler.send(200,graphics_state(current_display()))


def audio_control():
    global mixer
    for card in sorted(pathlib.Path('/proc/asound').glob('card[0-9]*')):
        card=card.name[4:]
        out=run(['amixer','-c',card,'scontrols'])[1]
        controls=re.findall("Simple mixer control '([^']+)'",out)
        for name in ['Master','DAC','PCM','Speaker','Headphone','DAC1']:
            if name in controls:
                val=run(['amixer','-c',card,'sget',name])[1]
                if 'pvolume' in val:
                    mixer=(card,name);return
    mixer=None

def volume_set():
    shared=av_manager.set_volume(settings['volume'],settings['muted'])
    if mixer and (not shared or read('/proc/asound/card'+mixer[0]+'/id')=='sofessx8336'):
        run(['amixer','-q','-M','-c',mixer[0],'sset',mixer[1],str(100 if shared else settings['volume'])+'%'])
        # ES8336 DAC has no mute switch: route mute to the output switches.
        for output in ('Headphone','Speaker') if read('/proc/asound/card'+mixer[0]+'/id')=='sofessx8336' else ():
            run(['amixer','-q','-c',mixer[0],'sset',output,'mute' if settings['muted'] else 'unmute'])

def number(path):
    try:return int(read(path))
    except ValueError:return None

def backlights():
    priority={'raw':0,'platform':1,'firmware':2}
    return sorted((p for p in pathlib.Path('/sys/class/backlight').glob('*') if (number(p/'max_brightness') or 0)>0),
                  key=lambda p:(priority.get(read(p/'type'),3),p.name))

def disk_inventory():
    root_id=run(['findmnt','-nro','MAJ:MIN','-M','/'],3)[1].strip()
    _,raw=run(['lsblk','-JbT','-e','1,7','-o','NAME,PATH,TYPE,SIZE,MODEL,TRAN,MAJ:MIN'],4)
    if not raw:return []
    def mounted_root(node):
        if node['maj:min']==root_id:return node['path']
        return next((path for child in node.get('children',[]) if (path:=mounted_root(child))),None)
    disks=[]
    for disk in json.loads(raw)['blockdevices']:
        if disk['type']!='disk' or re.fullmatch(r'(?:mmcblk\d+boot\d+|zram\d+|ram\d+)',disk['name']):continue
        model=disk['model'] or read(pathlib.Path('/sys/class/block')/disk['name']/'device/name')
        disks.append(dict(path=disk['path'],model=''.join(c for c in model if c.isprintable()).strip(),
                          size_gib=round(disk['size']/1024**3,1),bus=disk['tran'],system=mounted_root(disk)))
    return sorted(disks,key=lambda item:(not item['system'],item['path']))


def graphics_names(devices,renderer):
    vendors={'Intel Corporation':'Intel','NVIDIA Corporation':'NVIDIA',
             'Advanced Micro Devices, Inc. [AMD/ATI]':'AMD','ATI Technologies Inc':'ATI'}
    names=[]
    for vendor,device in devices:
        brand=vendors.get(vendor,vendor)
        # Match the actual renderer only on an unambiguous single-adapter system.
        if (len(devices)==1 and brand in ('Intel','AMD','NVIDIA')
                and re.search(r'\b'+brand+r'\b',renderer,re.I)
                and not re.search(r'llvmpipe|softpipe|software',renderer,re.I)):
            name=re.sub(r'^Mesa\s+|\((?:R|TM)\)','',renderer,flags=re.I)
            name=re.split(r'\s+\(',name,1)[0].split('/PCIe/')[0]
        else:
            labels=re.findall(r'\[([^\]]+)\]',device)
            name=next((x for x in labels if re.search(r'Radeon|GeForce|Quadro|Arc|Graphics|RTX|GTX',x,re.I)),device)
            model=re.search(r'\b((?:(?:UHD|HD|Iris(?: Plus| Xe)?|Arc) Graphics|GeForce|Quadro|Radeon)\b.*)',name,re.I)
            if model:name=model[1]
            name=re.sub(r'\s+(?:Integrated Graphics Controller|Graphics Controller|VGA compatible controller)$',
                        ' Graphics',name,flags=re.I)
        name=' '.join(name.split())
        if not name.lower().startswith(brand.lower()+' '):name=brand+' '+name
        names.append(name)
    return names


def audio_name(card,codecs):
    # HDMI and analog codecs can be endpoints on one physical sound card.
    analog=[c for c in codecs if not re.search(r'\b(?:HDMI|DisplayPort)\b',c,re.I)]
    if analog:return ' / '.join(dict.fromkeys(analog))
    if codecs:return codecs[0]
    return re.sub(r'^HDA (.+?) PCH$',r'\1 HDA',card)


@functools.lru_cache(maxsize=1)
def computer_specs():
    cpuinfo=read('/proc/cpuinfo')
    model=re.search(r'^model name\s*:\s*(.+)$',cpuinfo,re.M)
    cpu=model[1] if model else os.uname().machine
    cpu=re.sub(r'\((?:R|TM)\)|\s+@\s+.*$','',cpu,flags=re.I)
    cpu=' '.join(cpu.split())
    memory=re.search(r'^MemTotal:\s*(\d+) kB',read('/proc/meminfo'),re.M)
    topology=run(['lscpu','-p=SOCKET,CORE'],3)[1].splitlines()
    cores={row for row in topology if re.fullmatch(r'\d+,\d+',row)}
    dmi=pathlib.Path('/sys/class/dmi/id')
    names=[read(dmi/k) for k in ('sys_vendor','product_name')]
    machine=' '.join(s for s in dict.fromkeys(names) if s and s.lower() not in
                     ('to be filled by o.e.m.','system product name','system manufacturer','default string','unknown'))
    return dict(cpu=cpu,threads=os.cpu_count(),cores=len(cores) or None,machine=machine,
                ram_gib=round(int(memory[1])/1024**2,1) if memory else None)

def machine_specs():
    devices=[]
    for line in run(['lspci','-Dmm'],3)[1].splitlines():
        fields=shlex.split(line)
        if len(fields)>=4 and fields[1] in ('VGA compatible controller','3D controller','Display controller'):
            devices.append((fields[2],fields[3]))
    try:renderer=json.loads(read('/run/pepisos-render.json','{}')).get('gpu') or ''
    except ValueError:renderer=''
    graphics=graphics_names(devices,renderer)
    if not graphics:
        for card in pathlib.Path('/sys/class/drm').glob('card[0-9]*'):
            driver=card/'device/driver'
            if re.fullmatch(r'card\d+',card.name) and driver.exists():
                graphics.append(driver.resolve().name+' · '+card.name)
    audio=[]
    for card,name in re.findall(r'^\s*(\d+)\s+\[[^\]]+\]:\s*[^\n]*? - (.+)$',read('/proc/asound/cards'),re.M):
        codecs=[]
        for path in sorted(pathlib.Path('/proc/asound/card'+card).glob('codec#*')):
            try:
                with path.open() as stream:line=stream.readline().strip()
            except OSError:continue
            if line.startswith('Codec: '):codecs.append(line[7:])
        audio.append(audio_name(name,codecs))
    fs=os.statvfs('/')
    return dict(computer_specs(),graphics=graphics,audio_cards=audio,disks=disk_inventory(),
                root_gib=round(fs.f_blocks*fs.f_frsize/1024**3,1))


def battery_data(estimators):
    result=dict(battery=None,battery_status='',battery_minutes=None,battery_watts=None,battery_watts_average=None,battery_estimate_ready=False,ac_online=False)
    batteries=[]
    adapter_states=[]
    for p in sorted(pathlib.Path('/sys/class/power_supply').glob('*')):
        if read(p/'scope')=='Device':continue
        if read(p/'type')!='Battery':
            online=read(p/'online')
            if online in ('0','1'):adapter_states.append(online=='1')
        elif read(p/'present')!='0':batteries.append(p)
    result['ac_online']=any(adapter_states) if adapter_states else None
    result['battery_present']=bool(batteries)
    for p in batteries:
        capacity=number(p/'capacity')
        energy,full,power=(number(p/k) for k in ('energy_now','energy_full','power_now'))
        charge,charge_full,current=(number(p/k) for k in ('charge_now','charge_full','current_now'))
        if capacity is None:
            now,top=(energy,full) if full else (charge,charge_full)
            if now is not None and top:capacity=round(100*now/top)
        if capacity is None:continue
        voltage=number(p/'voltage_now') or number(p/'voltage_min_design')
        if voltage:
            if energy is None and charge is not None:energy=charge*voltage/1e6
            if full is None and charge_full:full=charge_full*voltage/1e6
            if power is None and current is not None:power=abs(current)*voltage/1e6
        mode=read(p/'status')
        result.update(battery=max(0,min(100,capacity)),battery_status=mode,battery_watts=round(abs(power)/1e6,1) if power else None)
        if energy is not None and full and power:
            result.update(estimators.setdefault(p,BatteryEstimator()).sample(mode,energy,full,abs(power)))
        break
    return result

def controls(action,value=None,*,brightness_step=5):
    global mic_suspended
    if action=='mic_suspend':mic_suspended=bool(value);return
    with control_lock:
        if action in ('mic_mute','mic_enabled'):
            was_enabled=settings['mic_enabled']
            settings['mic_enabled']=not settings['mic_enabled'] if action=='mic_mute' else bool(value)
            if settings['mic_enabled'] and not was_enabled:microphone.request_probe()
            label='Microfono';shown='ATTIVO' if settings['mic_enabled'] else 'DISATTIVATO'
            update(mic_enabled=settings['mic_enabled'])
        elif action.startswith('brightness'):
            for p in backlights():
                try:
                    maximum=int(read(p/'max_brightness'));cur=int(read(p/'brightness'))
                    val=int(value) if action=='brightness' else round(cur/maximum*100)+(brightness_step if action.endswith('up') else -brightness_step)
                    val=max(5,min(100,val));(p/'brightness').write_text(str(max(1,round(maximum*val/100))))
                except (OSError,ValueError):continue
                settings['brightness']=val;update(brightness=val);label='Luminosità';shown=str(val)+'%'
                break
            else:
                update(osd={'label':'Luminosità','text':'Controllo schermo non disponibile','time':time.time()})
                return
        else:
            if action in ('mute','volume_up','volume_down','voice_up','voice_down'):
                settings['volume']=max(0,min(100,int(state.get('volume',settings['volume']))))
                settings['muted']=bool(state.get('muted',settings['muted']))
            if action=='mute':
                if value is not None and type(value) is not bool:raise ValueError('Valore muto non valido')
                settings['muted']=not settings['muted'] if value is None else value
            elif action in ('volume','volume_up','volume_down','voice_up','voice_down'):
                settings['volume']=max(0,min(100,int(value) if action=='volume' else settings['volume']+({'volume_up':5,'volume_down':-5,'voice_up':10,'voice_down':-10}[action])));settings['muted']=False
            else:raise ValueError('Comando sconosciuto')
            volume_set();update(volume=settings['volume'],muted=settings['muted']);label='Volume';shown='MUTO' if settings['muted'] else str(settings['volume'])+'%'
        atomic(DATA/'settings.json',json.dumps(settings));update(osd={'label':label,'text':shown,'time':time.time()})

class BatteryEstimator:
    """Smooth ACPI power over ~one minute; restart on power-state changes."""
    def __init__(self):
        self.mode=None;self.average=None;self.last=None;self.started=None
    def sample(self,mode,energy,full,power,now=None):
        now=time.monotonic() if now is None else now
        if mode!=self.mode or mode not in ('Charging','Discharging') or power<=0:
            self.mode=mode;self.average=None;self.last=None;self.started=None
        if mode not in ('Charging','Discharging') or power<=0:
            return {'battery_minutes':None,'battery_watts_average':None,'battery_estimate_ready':False}
        if self.average is None:
            self.average=float(power);self.started=now
        else:
            weight=1-math.exp(-max(0,now-self.last)/60)
            self.average+=weight*(power-self.average)
        self.last=now
        remaining=max(0,full-energy) if mode=='Charging' else max(0,energy)
        minutes=round(remaining/self.average*60)
        return {'battery_minutes':minutes,'battery_watts_average':round(self.average/1e6,2),'battery_estimate_ready':now-self.started>=60}

inventory_changed=threading.Event()
mixer_changed=threading.Event()

def hardware_events():
    def changed(line):
        if line.startswith('UDEV'):
            inventory_changed.set();mixer_changed.set()
            if av:av.wake_audio()
    command=['udevadm','monitor','--udev']
    command+=['--subsystem-match='+s for s in ('block','sound','drm','pci','cpu')]
    av_manager.watch_lines(command,changed,inventory_changed.set)

def mixer_events():
    av_manager.watch_lines(['alsactl','monitor'],lambda line:mixer_changed.set(),mixer_changed.set)

def hardware_loop():
    estimators={};next_inventory=next_mixer_read=0.;alsa_volume=None;alsa_muted=None;last_audio=None;renderer=None
    last_battery=time.monotonic()
    while True:
        try:
            now=time.monotonic()
            # The dashboard can report the GPU after the controller starts.
            try:gpu=json.loads(read('/run/pepisos-render.json','{}')).get('gpu')
            except ValueError:gpu=renderer
            if inventory_changed.is_set() or now>=next_inventory or gpu!=renderer:
                inventory_changed.clear()
                next_inventory=now+300;renderer=gpu
                try:update(machine_specs=machine_specs())
                except (OSError,ValueError,KeyError) as error:print('Inventario hardware:',error,flush=True)
                previous=mixer;audio_control()
                if mixer and mixer!=previous:volume_set()
                mixer_changed.set()
            options=energy_profiles.choices();current=read(energy_profiles.PLATFORM) or settings.get('energy_profile');update(energy_profiles=options,energy_profile=current,energy_label=next((p['name'] for p in options if p['id']==current),'Non disponibile'))
            hw={'volume':settings['volume'],'muted':settings['muted'],'audio_available':bool(mixer),'brightness':None}
            audio=av.snapshot()['audio'] if av else {}
            shared=bool(audio.get('available'))
            if shared:
                hw['audio_available']=True
                if audio.get('volume') is not None:hw['volume']=audio['volume']
                if audio.get('muted') is not None:hw['muted']=audio['muted']
            elif mixer:
                if mixer_changed.is_set() or last_audio!=shared or now>=next_mixer_read:
                    mixer_changed.clear();next_mixer_read=now+30
                    out=run(['amixer','-M','-c',mixer[0],'sget',mixer[1]])[1]
                    values=re.findall(r'\[(\d+)%\]',out)
                    switches=re.findall(r'\[(on|off)\]',out)
                    alsa_volume=int(values[0]) if values else None
                    alsa_muted=all(v=='off' for v in switches) if switches else None
                if alsa_volume is not None:hw['volume']=alsa_volume
                if alsa_muted is not None:hw['muted']=alsa_muted
            last_audio=shared
            for p in backlights():
                current=number(p/'actual_brightness')
                if current is None:current=number(p/'brightness')
                if current is not None:
                    hw['brightness']=round(100*current/int(read(p/'max_brightness')))
                    break
            power=battery_data(estimators)
            now=time.monotonic()
            if power['battery_present']:
                last_battery=now
            elif now-last_battery<15:
                # Keep the last reading across driver startup or a short re-probe.
                power={}
            hw.update(power)
            update(**hw)
        except Exception as e:print('Hardware:',type(e).__name__,flush=True)
        time.sleep(1)

def spoken(action,app):
    if app=='drift':
        if action=='exit':
            try:DRIFT_ACTIVE.unlink()
            except FileNotFoundError:return False
            idle_monitor.reset()
            return True
        app='home'
    idle_monitor.reset()
    if action in ('up','down','mute'):
        controls('mute' if action=='mute' else 'voice_'+action)
    elif action in ('brightness_up','brightness_down'):
        controls(action,brightness_step=10)
    elif action in power.COMMANDS:
        update(osd={'label':'Alimentazione','text':{'poweroff':'Spegnimento','reboot':'Riavvio','suspend':'Sospensione'}[action],'time':time.time()})
        power.request(action,'Voce')
    elif app=='home' and action.startswith('tune:'):
        try:iptv_http.play_shortcut(action[5:],state.get('internet'),mic_suspended)
        except (ValueError,OSError) as exc:
            update(osd={'label':'IPTV','text':str(exc),'time':time.time()})
            return False
    elif app=='home' and action in ('retro','iptv','browser','cast'):
        if mic_suspended:return False
        if action=='iptv' and not state.get('internet'):return False
        ota_common.launch_marker(action).touch()
    elif app=='iptv' and (action in ('next','previous','exit') or action.startswith('tune:')):
        iptv_http.send_local(action)
    elif app=='remote' and action=='exit':
        pathlib.Path('/run/pepisos-remote/exit').touch()
    elif app=='cast' and action=='exit':
        import cast_control
        cast_control.command('exit')
    elif app=='browser' and action=='exit':
        import browser_control
        browser_control.command('exit')
    elif app=='retro' and action=='exit':
        pathlib.Path('/run/pepisos-retro-exit').touch()
    else:return False
    return True

def mic_loop():
    microphone.monitor(lambda: settings['mic_enabled'], voice, update)

import iptv_http

access=browser_http.WebAccess(DATA/'web-access.json')
service_keys=()

def start_service_keys():
    global service_keys
    directory=pathlib.Path('/run/pepisos-local-api')
    directory.mkdir(mode=0o711,exist_ok=True)
    directory.chmod(0o711)
    keys=[]
    for name in ('root','pepisos-display','pepisos-cast'):
        try:account=pwd.getpwnam(name)
        except KeyError:continue
        key=secrets.token_urlsafe(32)
        target=directory/name
        atomic(target,key)
        os.chown(target,account.pw_uid,account.pw_gid)
        keys.append(key)
    service_keys=tuple(keys)

class PortalServer(http.server.ThreadingHTTPServer):
    def server_bind(self):
        # The portal only needs a local name. HTTPServer's FQDN lookup can wait for
        # an unreachable LAN DNS server before the first local request is served.
        socketserver.TCPServer.server_bind(self)
        self.server_name=socket.gethostname()
        self.server_port=self.server_address[1]


class Handler(http.server.BaseHTTPRequestHandler):
    def authorized(self):
        return access.authorized(self) or self.service_client()

    def service_client(self):
        token=self.headers.get('X-PepisOs-Service','')
        return (self.client_address[0]=='127.0.0.1' and token.isascii() and
                any(secrets.compare_digest(token,key) for key in service_keys))

    def local_browser(self):
        return self.client_address[0]=='127.0.0.1' and self.headers.get('Host','').split(':')[0]=='127.0.0.1'

    server_version='PepisOs/'+RELEASE
    def log_message(self,*args):pass
    def send(self,code,body,ctype='application/json'):
        if isinstance(body,(dict,list)):body=json.dumps(body,ensure_ascii=False).encode()
        if isinstance(body,str):body=body.encode()
        if ctype.startswith('text/html'):
            body=body.replace(b'{{PEPISOS_RELEASE}}',RELEASE.encode('ascii'))
        self.send_response(code);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(body)))
        if getattr(self,'access_cookie',None):self.send_header('Set-Cookie',self.access_cookie)
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','SAMEORIGIN' if urllib.parse.urlsplit(self.path).path in ('/browser',) else 'DENY');self.end_headers()
        try:self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError):pass
    def remote_connections(self, data):
        if not isinstance(data,dict):
            return self.send(400,{'error':'Dati non validi'})
        # The controller runs as root. Read profiles and thumbnails as their owner.
        directory=pathlib.Path('/var/lib/pepisos-remote')
        try:
            try:directory.mkdir(mode=0o700)
            except FileExistsError:pass
            else:
                user=pwd.getpwnam('dietpi')
                os.chown(directory,user.pw_uid,user.pw_gid)
            proc=subprocess.run(['/usr/sbin/runuser','-u','dietpi','--','/usr/bin/python3',
                                 str(ROOT/'remote_store.py')],input=json.dumps(data),
                                capture_output=True,text=True,check=True,timeout=8)
            result=json.loads(proc.stdout)
        except (OSError,subprocess.SubprocessError,ValueError):
            return self.send(503,{'error':'Connessioni non disponibili'})
        if 'error' in result:return self.send(400,result)
        if data['action']=='preview':
            if 'image' not in result:return self.send(404,{})
            return self.send(200,base64.b64decode(result['image']),'image/png')
        return self.send(200,result)

    def do_GET(self):
        try:return self.serve_get()
        except (BrokenPipeError,ConnectionResetError):return
        except OSError as exc:
            self.log_error("Lettura del pannello fallita: %s",exc)
            self.close_connection=True
            return self.send(503,{'error':'Risorse di sistema temporaneamente non disponibili'})

    def serve_get(self):
        path=urllib.parse.urlsplit(self.path).path
        if not self.authorized() and not (self.local_browser() and path in ('/browser','/fonts/steamwreck.css','/language.js','/api/language','/api/artcraft/links')):
            return access.challenge(self,path)
        if path=='/switches.css':return self.send(200,(ROOT/'switches.css').read_bytes(),'text/css; charset=utf-8')
        if path=='/web-mute.js':return self.send(200,(ROOT/'web-mute.js').read_bytes(),'application/javascript; charset=utf-8')
        if path=='/api/mute':
            with lock:return self.send(200,{'muted':bool(state.get('muted',settings['muted']))})
        if path=='/api/remote/connections':return self.remote_connections({'action':'list'})
        if path.startswith('/api/remote/preview/'):
            return self.remote_connections({'action':'preview','id':path.rsplit('/',1)[1]})
        if path=='/api/artcraft':return self.send(200,browser_http.craft.snapshot())
        if path=='/api/artcraft/links':return self.send(200,browser_http.craft.links())
        if path=='/api/ssh':
            import ssh_access
            return self.send(200,ssh_access.status(self))
        if path=='/api/access':return self.send(200,{'enabled':access.verifier is not None})
        if path=='/language.js':return self.send(200,(ROOT/'language.js').read_bytes(),'application/javascript; charset=utf-8')
        if path=='/api/language':
            header=self.headers.get('Accept-Language','').strip()
            code=language.selected()
            if header and not language.PREF.exists():
                code=language.set_language(language.detect(header),initial=True)
            return self.send(200,{'language':code,'strings':language.catalog() if code=='en' else {}})
        if path=='/fonts/steamwreck.css':
            font_file=ROOT/'fonts/steamwreck/Steamwreck.otf'
            if not font_file.exists():font_file=ROOT/'fonts/pirataone/PirataOne-Regular.ttf'
            face=base64.b64encode(font_file.read_bytes()).decode('ascii')
            css="@font-face{font-family:Steamwreck;src:url(data:font/otf;base64,"+face+");font-weight:400;font-style:normal;font-display:swap}"
            css+='h1,h2,[data-panel="iptv"] h3{text-shadow:.025em .045em 0 #61412c,.035em .085em .025em #100b08}'
            return self.send(200,css,'text/css; charset=utf-8')
        if rom_http.get(self,path):return
        if iptv_http.get(self,path):return
        if browser_http.get(self,path):return
        if cast_http.get(self,path):return
        if path=='/api/log':
            with lock:link=dict(state.get('instruments') or {})
            try:
                query=dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query,max_num_fields=8))
                return self.send(200,instruments.diagnostic_log(link,RELEASE,query))
            except ValueError:return self.send(400,{'error':'Parametri del registro non validi'})
            except OSError:return self.send(503,{'error':'Registro non disponibile'})
        if path=='/api/voice':return self.send(200,voice.snapshot())
        if path=='/api/notification/image':
            import io
            from PIL import Image
            from dashboard import W,H,draw_notice
            try:options=notice_options(dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query,max_num_fields=2)))
            except ValueError:return self.send(400,{'error':'Opzione notifica non valida'})
            image=Image.new('RGBA',(W,H))
            draw_notice(image,dict(label='Volume',text='65%',time=time.time()-1),{'notification':options})
            output=io.BytesIO();image.save(output,'PNG')
            return self.send(200,output.getvalue(),'image/png')
        if path=='/api/notification':return self.send(200,state['notification'])
        if path=='/api/idle':return self.send(200,state['idle'])
        if path=='/api/news':return self.send(200,dict(instruments.news_options(settings.get('news',news_cfg)),**news_reader.status))
        if path=='/api/screensaver':
            try:advice=int(pathlib.Path('/run/pepisos-drift-advice').read_text())
            except (OSError,ValueError):advice=None
            return self.send(200,{**state['screensaver'],'recommended':advice})
        if path=='/api/graphics':
            with control_lock:return self.send(200,graphics_state(current_display()))
        if path=='/api/clock/zones':return self.send(200,instruments.zones())
        if path=='/api/clock':return self.send(200,network_clock.status())
        if path=='/api/video':return self.send(200,state['video'])
        if path=='/api/touchpad':return self.send(200,touchpad.options(settings))
        if path=='/api/av':return self.send(200,av.snapshot() if av else {})
        if path=='/api/ota':return self.send(200,ota_common.public_snapshot())
        if path=='/api/ota/active':return self.send(200,{'busy':bool(state.get('busy') or iptv_http.store.lock.locked() or rom_http.index_state['busy'] or any((rom_http.ROOT/'incoming').glob('*.part')))})
        if path=='/api/version':return self.send(200,{'name':'PepisOs','version':RELEASE,'release':OTA_BUILD})
        if path=='/api/status':
            with browser_http.craft.lock:
                craft_pending=bool(browser_http.craft.state['enabled'] and browser_http.craft.state.get('notices'))
            display=current_display()
            with control_lock:
                if graphics_trial and graphics_trial['connector']!=display.get('connector'):restore_graphics()
                graphics=graphics_state(display)
                with lock:status=dict(state)
                status['graphics']=graphics
            width,height=display.get('width'),display.get('height')
            # Direct framebuffer operation has no compositor output inventory.
            if not (width and height):
                try:width,height=map(int,pathlib.Path('/sys/class/graphics/fb0/virtual_size').read_text().split(','))
                except (ValueError,OSError):width=height=0
            status['display_info']={**display,'width':width,'height':height,
                                    'scene':scene_size(width,height,status['graphics']['scale']) if width and height else None}
            status.update(artcraft_notice_pending=craft_pending,idle_prompt=idle_monitor.prompt,version=RELEASE,release=OTA_BUILD,ota=ota_common.public_snapshot(),language=language.selected())
            return self.send(200,status)
        if path=='/api/captive':return self.send(200,{'captive':not state['internet'],'user-portal-url':'http://'+AP_IP+'/'})
        if state['internet'] and path in ('/generate_204','/gen_204'):return self.send(204,b'')
        if state['internet'] and path=='/hotspot-detect.html':return self.send(200,'<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>','text/html')
        if state['internet'] and path=='/connecttest.txt':return self.send(200,'Microsoft Connect Test','text/plain')
        if path.startswith('/api/'):return self.send(404,{'error':'Endpoint sconosciuto'})
        return self.send(200,(ROOT/'portal.html').read_bytes(),'text/html; charset=utf-8')
    def do_POST(self):
        try:
            with ota_common.locked(ota_common.GATE,exclusive=False,wait=False):
                return self.handle_post()
        except BlockingIOError:return self.send(503,{'error':'Aggiornamento in corso. Riprova tra poco.'})
    def handle_post(self):
        origin=self.headers.get('Origin')
        if origin and urllib.parse.urlsplit(origin).netloc!=self.headers.get('Host'):return self.send(403,{'error':'Origine non autorizzata'})
        path=urllib.parse.urlsplit(self.path).path
        browser_action=self.local_browser() and path=='/api/browser' and origin=='http://'+self.headers.get('Host','')
        if path!='/api/login' and not browser_action and not self.authorized():return access.challenge(self,path)
        if path=='/api/iptv/upload':return iptv_http.upload(self)
        if urllib.parse.urlsplit(self.path).path=='/api/roms/upload':return rom_http.upload(self)
        if self.headers.get('Content-Type','').split(';')[0]!='application/json':return self.send(415,{'error':'JSON richiesto'})
        try:
            length=int(self.headers.get('Content-Length','0'))
            if not 0<length<8192:raise ValueError('Richiesta non valida')
            data=json.loads(self.rfile.read(length));path=urllib.parse.urlsplit(self.path).path
            if path=='/api/remote/connections':
                if not isinstance(data,dict) or data.get('action') not in ('create','update','delete'):
                    return self.send(400,{'error':'Operazione non valida'})
                return self.remote_connections(data)
            if path=='/api/ssh':
                import ssh_access
                if not isinstance(data,dict):return self.send(400,{'error':'Dati non validi'})
                return ssh_access.post(self,data)
            if path in ('/api/login','/api/logout','/api/access'):
                if not isinstance(data,dict):return self.send(400,{'error':'Dati non validi'})
                return access.endpoint(self,path,data)
            if browser_action and not self.authorized() and data.get('action')!='navigate':return access.challenge(self,path)
            if path=='/api/clock':
                try:
                    network_clock.configure(data)
                    if 'zone' in data:update(timezone=data['zone'])
                    return self.send(200,network_clock.status())
                except ValueError as err:return self.send(400,{'error':str(err)})
                except (OSError,subprocess.SubprocessError):return self.send(503,{'error':'Impossibile applicare le impostazioni orarie'})
            if path=='/api/language':return self.send(200,{'language':language.set_language(data.get('language'))})
            if path=='/api/artcraft/notice':
                event=browser_http.craft.take_notice()
                if not event:return self.send(200,{})
                label=language.tr('ArtCraft · Aggiornate automaticamente' if event['kind']=='automatic' else 'ArtCraft · Aggiornamenti disponibili')
                apps=event['apps']
                text=apps[0] if len(apps)==1 else apps[0]+' (+'+str(len(apps)-1)+')'
                instruments.record_event('ArtCraft',label+' · '+', '.join(apps))
                return self.send(200,dict(label=label,text=text))
            if path=='/api/artcraft':
                try:return self.send(200,browser_http.craft.configure(data))
                except (ValueError,OSError) as exc:return self.send(409,{'error':str(exc)})
            if path=='/api/ota':return ota_http.post(self,data)
            if path!='/api/power':
                with idle_monitor.lock:idle_monitor.last=time.monotonic()
            if path=='/api/iptv/play-shortcut':
                try:iptv_http.play_shortcut(data.get('channel'),state.get('internet'),mic_suspended)
                except (ValueError,OSError) as exc:return self.send(409,{'error':str(exc) or 'Lettore non disponibile'})
                return self.send(200,{'ok':True})
            if path=='/api/voice':
                try:return self.send(200,voice.configure(data))
                except ValueError as err:return self.send(400,{'error':str(err)})
            if browser_http.post(self,path,data):return
            if cast_http.post(self,path,data):return
            if path=='/api/idle/dismiss':
                idle_monitor.reset()
                return self.send(200,{'ok':True})
            if path=='/api/notification/preview':
                update(osd=dict(label='Volume',text='65%',time=time.time()))
                return self.send(200,{'ok':True})
            if path in ('/api/graphics','/api/graphics/begin','/api/graphics/confirm'):
                return graphics_request(self,data,'request' if path=='/api/graphics' else path.rsplit('/',1)[1])
            if path in ('/api/news','/api/idle','/api/screensaver','/api/notification','/api/video'):
                key=path.rsplit('/',1)[1]
                with control_lock:
                    try:
                        if not isinstance(data,dict):raise ValueError('Dati non validi')
                        if key=='news':
                            previous=instruments.news_options(settings.get('news',news_cfg))
                            patch=dict(data)
                            if 'speed' in patch:
                                for field in ('home_speed','saver_speed'):patch.setdefault(field,patch['speed'])
                            options=instruments.news_options({**previous,**patch})
                        elif key=='video':
                            if not data or data.keys()-{'deinterlace','buffer'} or any(type(v) is not bool for v in data.values()):raise ValueError('Opzione video non valida')
                            options={**state['video'],**data}
                        elif key=='notification':options=notice_options({**state[key],**data})
                        elif key=='idle':options=power.idle_options({**state['idle'],**data},state['screensaver'])
                        else:
                            options=screensaver_options({**state['screensaver'],**data})
                            power.idle_options(state['idle'],options)
                    except ValueError as err:return self.send(400,{'error':str(err)})
                    atomic(DATA/'settings.json',json.dumps({**settings,key:options}))
                    settings[key]=options
                    if key=='news':
                        update(news_display={k:options[k] for k in ('home','saver','home_speed','saver_speed')})
                        if options['urls']!=previous['urls'] or (options['home'] or options['saver'])!=(previous['home'] or previous['saver']):
                            news_reader.changed.set()
                    else:
                        update(**{key:options})
                        if key not in ('video','graphics'):idle_monitor.reset()
                return self.send(200,options)
            if path=='/api/touchpad':
                with control_lock:
                    settings['touchpad']=touchpad.apply(data);atomic(DATA/'settings.json',json.dumps(settings));update(touchpad=settings['touchpad'])
                return self.send(200,{'ok':True})
            if path=='/api/energy':
                with control_lock:
                    options=energy_profiles.choices();names=[p['id'] for p in options];current=settings.get('energy_profile','normal')
                    desired=data.get('profile')
                    if data.get('action')=='next' and names:desired=names[(names.index(current)+1)%len(names)] if current in names else names[0]
                    if desired not in names:return self.send(400,{'error':'Profilo energetico non disponibile'})
                    settings['energy_profile']=energy_profiles.apply(desired);atomic(DATA/'settings.json',json.dumps(settings))
                    label=next(p['name'] for p in options if p['id']==desired);update(energy_profile=desired,energy_profiles=options,energy_label=label,osd={'label':'Energia','text':label,'time':time.time()})
                return self.send(200,{'ok':True})
            if path=='/api/power':
                power.request(data['action'],'Inattività' if idle_monitor.prompt and self.client_address[0]=='127.0.0.1' else 'Telegrafo');return self.send(202,{'ok':True})
            if rom_http.post(self,path,data):return
            if iptv_http.post(self,path,data):return
            if path=='/api/bluetooth':
                try:return self.send(202,av.request(data))
                except ValueError as error:return self.send(400,{'error':str(error)})
            if path=='/api/controls':controls(data['action'],data.get('value'));return self.send(200,{'ok':True})
            if state['busy'] or not jobs.empty():return self.send(409,{'error':'Operazione di rete in corso. Attendi.'})
            if path=='/api/scan':jobs.put(('scan',None))
            elif path=='/api/ap':jobs.put(('ap',None))
            elif path=='/api/connect':
                uid=data.get('uuid')
                if not uid and not data.get('password'):
                    uid=next((p['uuid'] for p in state['saved'] if p['ssid']==data.get('ssid')),None)
                if uid:
                    if uid not in {p['uuid'] for p in state['saved']}:raise ValueError('Rete sconosciuta')
                    jobs.put(('connect',uid))
                else:
                    validate_profile(data.get('ssid'),data.get('password',''),data.get('security','wpa-psk'))
                    jobs.put(('connect_new',{'ssid':data['ssid'],'password':data.get('password',''),'security':data.get('security','wpa-psk'),'hidden':bool(data.get('hidden',False))}))
            elif path=='/api/forget':
                uid=data.get('uuid')
                if uid not in {p['uuid'] for p in state['saved']}:raise ValueError('Rete sconosciuta')
                jobs.put(('forget',uid))
            else:return self.send(404,{'error':'Endpoint sconosciuto'})
            self.send(202,{'ok':True,'message':'Richiesta accettata. Se cambi rete, riconnettiti al PepisOs.'})
        except (ValueError,KeyError,TypeError):self.send(400,{'error':'Dati non validi. Verifica SSID, sicurezza e password (8–63 caratteri).'})
        except Exception:self.send(500,{'error':'Operazione non riuscita'})

def main():
    global av,voice,network_clock
    # Load GObject overrides before any event thread imports Gio or GLib.
    from gi.repository import Gio,GLib
    if instruments.migrate_preferences(settings) | migrate_video_options(settings):
        DATA.mkdir(parents=True,exist_ok=True)
        atomic(DATA/'settings.json',json.dumps(settings))
    network_clock=instruments.NetworkClock(instruments.record_event)
    update(timezone=instruments.zone())
    threading.Thread(target=network_clock.worker,daemon=True).start()
    start_service_keys()
    try:settings['energy_profile']=energy_profiles.apply(settings.get('energy_profile','normal'))
    except (OSError,ValueError) as err:print('Profilo energia:',err,flush=True)
    settings['touchpad']=touchpad.options(settings)
    try:touchpad.apply(settings['touchpad'])
    except (OSError,ValueError,subprocess.SubprocessError) as err:print('Touchpad:',err,flush=True)
    update(touchpad=settings['touchpad'])
    av=av_manager.Manager(settings);av.start();rom_http.start()
    DATA.mkdir(parents=True,exist_ok=True)
    instruments.record_event('Sistema','Avvio del servizio PepisOs '+RELEASE)
    for trial in pathlib.Path('/run/NetworkManager/system-connections').glob('pepisos-trial-*.nmconnection'):
        nm('connection','delete','uuid',trial.stem.removeprefix('pepisos-trial-'));trial.unlink(missing_ok=True)
    if 'brightness' in settings:controls('brightness',settings['brightness'])
    threading.Thread(target=browser_http.craft.schedule,daemon=True).start()
    threading.Thread(target=instruments.monitor,args=(update,),daemon=True).start()
    voice=Voice(iptv_http.store,spoken,update)
    threading.Thread(target=idle_monitor.run,args=(lambda:state['idle'],),daemon=True).start()
    threading.Thread(target=news_reader.run,args=(lambda:settings.get('news',news_cfg),),daemon=True).start()
    for fn in (worker,ota_common.schedule_process,network_events,network_loop,hardware_events,mixer_events,hardware_loop,voice.run,mic_loop):threading.Thread(target=fn,daemon=True).start()
    server=PortalServer(('0.0.0.0',80),Handler);server.daemon_threads=True;server.serve_forever()
if __name__=='__main__':main()

#!/usr/bin/python3
"""Local destination picker and independent UEFI clone worker."""
import configparser
import curses
import fcntl
import json
import os
import re
import shutil
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import time
from contextlib import contextmanager, ExitStack

STATE = Path('/run/pepisos-installer')
PLAN = STATE/'plan.json'
STATUS = STATE/'status'
GIB = 1024**3
ESP = 'c12a7328-f81f-11d2-ba4b-00a0c93ec93b'
LINUX = '0fc63daf-8483-4772-8e79-3d69d8477de4'
BASIC = 'ebd0a0a2-b9e5-4433-87c0-68b6b72699c7'
COLUMNS = 'NAME,PATH,TYPE,SIZE,RO,MOUNTPOINTS,MODEL,SERIAL,WWN,DISK-SEQ,PARTN,PARTUUID,PARTTYPE,FSTYPE,UUID'
RESIZE_HINT = 'Servono un disco GPT esterno al sistema avviato, una partizione dati ext4, NTFS o FAT16/32 pulita e una EFI FAT. Tutte le partizioni del disco devono essere smontate. Il limite tiene conto dei dati da copiare e dello spazio da lasciare al sistema esistente.'
ACTIVE_SERVICES = ['pepisos-controller','bluetooth']


def run(*args, **kw):
    return sp.run(args,check=True,**kw)


def output(*args):
    return sp.check_output(args,text=True).strip()


def put(path,text):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(text)
    tmp.replace(path)


def phase(message):
    put(STATUS,message)
    print(message,flush=True)


def inventory():
    return json.loads(output('lsblk','--json','--bytes','--tree','-o',COLUMNS))['blockdevices']


def available(node):
    return (not node['ro'] and not any(node['mountpoints'] or [])
            and not any((Path('/sys/class/block')/node['name']/'holders').iterdir())
            and not node.get('children'))


ROM_ROOT = Path('/var/lib/pepisos/retro')
IPTV_ROOT = Path('/var/lib/pepisos/iptv')
ARTCRAFT_ROOT = Path('/var/lib/pepisos/artcraft')
BROWSER_HOME = Path('/var/lib/pepisos-browser')
NM_PROFILES = Path('/etc/NetworkManager/system-connections')
OPTION_LABELS = {'roms':'ROM', 'iptv':'IPTV (lista, canali e cache)',
                 'chrome':'Profilo Chrome', 'wifi':'Reti Wi-Fi salvate', 'artcraft':'App ArtCraft installate'}


def content_options():
    # An installed release remains usable when ArtCraft is enabled again.
    try:
        installed=json.loads((ARTCRAFT_ROOT/'state.json').read_text()).get('installed',{})
    except FileNotFoundError:
        installed={}
    count=sum(1 for app,item in installed.items()
              if re.fullmatch(r'[a-z0-9][a-z0-9-]{0,50}',app)
              and re.fullmatch(r'[0-9a-f]{64}',item.get('sha',''))
              and (ARTCRAFT_ROOT/'apps'/app/item['sha']/'index.html').is_file())
    options=OPTION_LABELS.copy()
    if count:
        from language import tr
        options['artcraft']=tr(options['artcraft'])+f' ({count})'
    else:
        del options['artcraft']
    return options


def clone_preferences(dest,content):
    if content['artcraft']:return
    state=dest/ARTCRAFT_ROOT.relative_to('/')/'state.json'
    if state.is_file():
        from ota_common import atomic
        settings=json.loads(state.read_text())
        if any(settings.get(k) for k in ('installed','reported','notices')):
            atomic(state,{**settings,'installed':{},'reported':{},'notices':{}})


def validate_content(content):
    if (not isinstance(content,dict) or set(content)!=set(OPTION_LABELS)
            or any(type(value) is not bool for value in content.values())):
        raise ValueError('Opzioni di copia non valide')
    return content


def content_excludes(content):
    validate_content(content)
    apps=str(ARTCRAFT_ROOT/'apps')
    paths=[apps+'/*/.stage-*' if content['artcraft'] else apps]
    if not content['roms']:
        paths.extend(str(ROM_ROOT/name) for name in (
            'roms/*','import-dietserver/*','arcade-index.json','arcade-import-report.json',
            'import-source-manifest.json','import-verification.json','rom-settings.json',
            '.emulationstation/gamelists/*','.emulationstation/collections/*','playlists/*',
            'content_history.lpl','incoming/*'))
    if not content['iptv']:
        paths.extend([str(IPTV_ROOT)+'/*','/var/lib/pepisos/iptv-screen.png'])
    if not content['chrome']:
        paths.append(str(BROWSER_HOME)+'/*')
    if not content['wifi']:
        paths.extend([str(NM_PROFILES)+'/*','/etc/wpa_supplicant/*.conf',
                      '/var/lib/dietpi/dietpi-wifi.db','/boot/dietpi-wifi.txt','/var/lib/iwd/*',
                      '/var/lib/NetworkManager/*lease*','/var/lib/NetworkManager/seen-bssids',
                      '/var/lib/NetworkManager/timestamps','/var/lib/pepisos/network-test.json',
                      '/var/lib/pepisos/wifi-transaction-test.json','/var/lib/pepisos/scan-probe.txt',
                      '/var/lib/pepisos/fallback-test.json','/var/lib/pepisos/fallback-screen.png'])
    if not all(content[k] for k in ('wifi','chrome','iptv')):
        # Old maintenance snapshots and diagnostics can contain copies of private data.
        paths.extend(['/root/pepisos-backup/*','/root/.bash_history','/home/dietpi/.bash_history',
                      '/var/lib/dietpi/logs/*','/var/lib/pepisos/system-screen.png','/var/lib/pepisos/gpu-screen.png'])
    return paths


def sync_filters(content):
    filters=[]
    if not content['wifi']:
        for path in NM_PROFILES.iterdir():
            if path.is_symlink() or not path.is_file():continue
            profile=configparser.RawConfigParser(strict=False)
            try:
                profile.read(path,encoding='utf-8')
            except (UnicodeError,configparser.Error):
                continue
            kind=profile.get('connection','type',fallback='')
            setup=(profile.get('connection','id',fallback='')=='pepisos-ap'
                   and profile.get('wifi','mode',fallback='')=='ap')
            if setup or (kind and kind not in ('wifi','802-11-wireless')):
                # rsync interprets wildcards in filenames as filter patterns.
                escaped=''.join(('\\'+c if c in '\\*?[' else c) for c in str(path))
                filters.extend(['--include',escaped])
    for pattern in content_excludes(content):
        filters.extend(['--exclude',pattern])
    return filters


def empty_rom_folders(dest):
    # The ROM web manager expects a directory for each configured system.
    systems=json.loads((dest/ROM_ROOT.relative_to('/')/'systems.json').read_text())
    root=dest/ROM_ROOT.relative_to('/')/'roms'
    for name in systems:
        if name and name not in ('.','..') and Path(name).name==name:
            target=root/name
            target.mkdir(parents=True,exist_ok=True)
            folder=ROM_ROOT/'roms'/name
            if folder.is_dir() and not folder.is_symlink():
                attributes=folder.stat()
                os.chown(target,attributes.st_uid,attributes.st_gid)
                shutil.copystat(folder,target)


def omitted_size(content):
    # Count allocated blocks on the source filesystem, excluding mounts.
    paths=[p for key,p in [('roms',ROM_ROOT/'roms'),('iptv',IPTV_ROOT),('chrome',BROWSER_HOME),('artcraft',ARTCRAFT_ROOT/'apps')]
           if not content[key] and p.is_dir() and p.stat().st_dev==os.stat('/').st_dev]
    if not paths:return 0
    return sum(int(line.split(None,1)[0]) for line in output('du','-sx','-B1',*paths).splitlines())


def source(content):
    fs = os.statvfs('/')
    used = (fs.f_blocks-fs.f_bfree)*fs.f_frsize
    if output('findmnt','-no','FSTYPE','-M','/') != 'ext4':
        raise ValueError('Layout sorgente non supportato')
    disks=set()
    roots=[]
    for mount in ('/','/boot/efi'):
        device=output('findmnt','-no','SOURCE','-M',mount)
        uuid=output('findmnt','-no','UUID','-M',mount)
        # Reverse dependency traversal identifies every physical backing disk,
        # regardless of USB, SATA, NVMe, eMMC or kernel enumeration order.
        parents={line.split()[0] for line in output('lsblk','-srn','-o','PATH,TYPE',device).splitlines()
                 if line.split()[1]=='disk'}
        if not parents or not uuid:
            raise ValueError('Impossibile identificare il disco di avvio')
        disks.update(parents)
        roots.append(uuid)
    return disks,roots,int(max(0,used-omitted_size(content))*1.10)+GIB


def update_choices(content):
    from offline_update import identify
    disks,roots,_=source(dict.fromkeys(OPTION_LABELS,True))
    found=[]
    for disk in inventory():
        parts=disk.get('children',[])
        if disk['type']!='disk' or disk['path'] in disks or disk['ro'] or not disk['disk-seq']:continue
        if any(n.get('uuid') in roots for n in [disk,*parts]):continue
        for part in parts:
            if part['type']!='part' or part['fstype']!='ext4' or not part['uuid'] or not available(part):continue
            with tempfile.TemporaryDirectory() as tmp:
                try:
                    with mounted(part['path'],Path(tmp),'-o','ro,noload,nosuid,nodev,noexec'):
                        known=identify(Path(tmp))
                except (OSError,ValueError,sp.CalledProcessError):continue
            if known:
                found.append(dict(upgrade=list(known),root=part['path'],root_id=part['partuuid'],uuid=part['uuid'],
                                  disk=disk['path'],disk_seq=disk['disk-seq'],model=disk['model'] or disk['name'],
                                  size=part['size'],serial=disk['serial'] or ''))
    return found

def valid_plan(plan,content):
    if plan.get('resize'):
        for p in resize_choices(content):
            if all(p[k]==plan.get(k) for k in p if k not in ('minimum','maximum')):
                if set(plan)!=set(p)|{'allocate'}:return False
                n=plan.get('allocate')
                return type(n) is int and p['minimum']<=n<=p['maximum']
        return False
    return plan in (update_choices(content) if plan.get('upgrade') else choices(content))

def choices(content):
    validate_content(content)
    disks, roots, required = source(content)
    results = []
    for disk in inventory():
        parts = disk.get('children',[])
        if (disk['type']!='disk' or disk['path'] in disks or disk['ro'] or disk['size']<required
                or any(n['uuid'] in roots for n in [disk,*parts])
                or any(n['type']!='part' for n in parts)
                or not disk['disk-seq']):
            continue
        model = (disk['model'] or disk['name']).strip()
        identity = [disk['path'],disk['disk-seq'],disk['size'],disk['serial'],disk['wwn'],roots]
        def add(root=None,efi=None):
            results.append(dict(identity=identity, disk=disk['path'], model=model,
                                serial=disk['serial'] or '', size=(root or disk)['size'],
                                disk_size=disk['size'], root=root and root['path'], efi=efi and efi['path'],
                                root_id=root and root['partuuid'], efi_id=efi and efi['partuuid'],
                                layout=[[p['path'],p['partuuid'],p['uuid'],p['size']] for p in parts]))
        if (disk['size']>=required+513*1024**2 and not any(disk['mountpoints'] or [])
                and not any((Path('/sys/class/block')/disk['name']/'holders').iterdir())
                and all(available(p) for p in parts)):
            add()
        for root in parts:
            if root['size']<required or root['parttype'] not in (LINUX,BASIC) or not available(root):
                continue
            for efi in parts:
                if efi['parttype']==ESP and efi['fstype']=='vfat' and available(efi):
                    add(root,efi)
    return results


def probe(*args):
    return sp.check_output(args, text=True, stderr=sp.PIPE, env={**os.environ,'LC_ALL':'C'}).strip()


def ext4_geometry(device):
    fields = dict(line.split(':',1) for line in probe('dumpe2fs','-h',device).splitlines() if ':' in line)
    features = fields['Filesystem features'].split()
    if fields['Filesystem state'].strip() != 'clean' or {'needs_recovery','bigalloc','shared_blocks','stable_inodes'} & set(features):
        raise ValueError('Filesystem non ridimensionabile in sicurezza')
    block = int(fields['Block size'])
    minimum = int(probe('resize2fs','-P',device).rsplit(':',1)[1])
    used = int(fields['Block count']) - int(fields['Free blocks'])
    # Keep working space for ext4 metadata and for the original installation.
    keep = max(minimum,used)*block
    return block, keep + max(GIB, (keep+9)//10)


def fat_volume(part, target=None):
    """Use libparted's FAT mover on the partition device, never on its disk."""
    import ctypes as c
    import struct
    with open(part,'rb') as f:boot=f.read(512)
    logical=struct.unpack_from('<H',boot,11)[0]
    sector=int(probe('blockdev','--getss',part))
    if logical!=sector:raise ValueError('Settore FAT non supportato')
    total=struct.unpack_from('<H',boot,19)[0] or struct.unpack_from('<I',boot,32)[0]
    reserved=struct.unpack_from('<H',boot,14)[0]
    entries=struct.unpack_from('<H',boot,17)[0]
    fatsize=struct.unpack_from('<H',boot,22)[0] or struct.unpack_from('<I',boot,36)[0]
    if not boot[13] or not total:raise ValueError('Geometria FAT non valida')
    clusters=(total-reserved-boot[16]*fatsize-(entries*32+sector-1)//sector)//boot[13]
    if clusters<4085:raise ValueError('FAT12 non supportato')
    kind='FAT16' if clusters<65525 else 'FAT32'
    if target is not None and total*sector<=target:return kind,total*sector
    core=c.CDLL('libparted.so.2',mode=c.RTLD_GLOBAL)
    lib=c.CDLL('libparted-fs-resize.so.0')
    ptr=c.c_void_p
    num=c.c_longlong
    class Constraint(c.Structure):
        _fields_=[('start_align',ptr),('end_align',ptr),('start_range',ptr),('end_range',ptr),('min_size',num),('max_size',num)]
    def bind(name,result,*args):
        f=getattr(lib if name.startswith('ped_file_system_') else core,name)
        f.restype=result
        f.argtypes=args
        return f
    device=bind('ped_device_get',ptr,c.c_char_p)(os.fsencode(part))
    if not device:raise ValueError('Dispositivo FAT non disponibile')
    with ExitStack() as stack:
        stack.callback(bind('ped_device_destroy',None,ptr),device)
        geometry=bind('ped_geometry_new',ptr,ptr,num,num)
        geom=geometry(device,0,total)
        if not geom:raise ValueError('Geometria FAT non valida')
        stack.callback(bind('ped_geometry_destroy',None,ptr),geom)
        fs=bind('ped_file_system_open',ptr,ptr)(geom)
        if not fs:raise ValueError('Filesystem FAT non leggibile')
        stack.callback(bind('ped_file_system_close',c.c_int,ptr),fs)
        constraint=bind('ped_file_system_get_resize_constraint',c.POINTER(Constraint),ptr)(fs)
        if not constraint:raise ValueError('FAT non ridimensionabile')
        stack.callback(bind('ped_constraint_destroy',None,ptr),c.cast(constraint,ptr))
        minimum=constraint.contents.min_size*sector
        if target is None:return kind,minimum
        new=geometry(device,0,target//sector)
        if not new:raise ValueError('Dimensione FAT non valida')
        stack.callback(bind('ped_geometry_destroy',None,ptr),new)
        if (not bind('ped_constraint_is_solution',c.c_int,ptr,ptr)(constraint,new)
                or not bind('ped_file_system_resize',c.c_int,ptr,ptr,ptr)(fs,new,None)):
            raise ValueError('Riduzione FAT non riuscita')
    return kind,target


def donor_geometry(part,fstype):
    if fstype=='ext4':
        return 'ext4',ext4_geometry(part)[1]
    if fstype=='ntfs':
        probe('ntfs-3g.probe','--readwrite',part)
        value=probe('ntfsresize','-mP',part).splitlines()[-1]
        if not value.startswith('Minsize (in MB):'):raise ValueError('Stima NTFS non disponibile')
        minimum=int(value.split(':')[1])*1_000_000
        return 'NTFS',minimum+max(GIB,(minimum+9)//10)
    if fstype=='vfat':
        probe('fsck.fat','-n',part)
        kind,minimum=fat_volume(part)
        # Leave operational space while allowing FAT16 volumes below 2 GiB.
        return kind,minimum+max(64*1024**2,(minimum+9)//10)
    raise ValueError('Filesystem non supportato')


def shrink_donor(part,kind,remain):
    if kind=='NTFS':
        probe('ntfs-3g.probe','--readwrite',part)
        run('ntfsresize','-nP','-s',str(remain),part,input='y\n',text=True)
        run('ntfsresize','-P','-s',str(remain),part,input='y\n',text=True)
        import struct
        with open(part,'rb') as f:boot=f.read(512)
        end=(struct.unpack_from('<Q',boot,40)[0]+1)*struct.unpack_from('<H',boot,11)[0]
        if not 0<end<=remain:raise ValueError('Dimensione NTFS inattesa')
    elif kind in ('FAT16','FAT32'):
        fat_volume(part,remain)
        probe('fsck.fat','-n',part)
        with open(part,'rb') as f:b=f.read(512)
        sectors=int.from_bytes(b[19:21],'little') or int.from_bytes(b[32:36],'little')
        if not 0<sectors*int.from_bytes(b[11:13],'little')<=remain:raise ValueError('Dimensione FAT inattesa')
    else:
        run('e2fsck','-f','-n',part)
        block,keep=ext4_geometry(part)
        if remain<keep:raise ValueError('Spazio libero cambiato')
        blocks=remain//block
        def count():
            fields=dict(line.split(':',1) for line in probe('dumpe2fs','-h',part).splitlines() if ':' in line)
            return int(fields['Block count'])
        if count()>blocks:
            run('e2fsck','-f','-p',part)
            run('resize2fs',part,str(blocks))
        run('e2fsck','-f','-n',part)
        if count()*block>remain:raise ValueError('Dimensione ext4 inattesa')


def resize_choices(content):
    result=[]
    targets=choices(content)
    idle_disks={p['disk'] for p in targets if not p['root']}
    for p in targets:
        if not p['root'] or not p['root_id'] or p['disk'] not in idle_disks:
            continue
        try:
            table=json.loads(probe('sfdisk','--json',p['disk']))['partitiontable']
            parts=table['partitions']
            part=next(n for n in parts if n['node']==p['root'])
            fstype=probe('blkid','-s','TYPE','-o','value',p['root'])
            if (table['label']!='gpt' or part['type'].lower() not in (LINUX,BASIC) or part.get('attrs')
                    or fstype not in ('ext4','ntfs','vfat')):
                continue
            probe('sfdisk','--verify',p['disk'])
            kind,keep=donor_geometry(p['root'],fstype)
            sector=table['sectorsize']
            end=(part['start']+part['size'])*sector
            aligned_end=end//(1024**2)*(1024**2)
            limit=(aligned_end-part['start']*sector-keep)//GIB
            if limit<1:continue
            result.append(dict(p,resize=True,kind=kind,sector=sector,start=part['start'],end=end//sector,
                               maximum=limit,table=probe('sfdisk','--dump',p['disk'])))
        except (OSError,ValueError,KeyError,StopIteration,sp.CalledProcessError):
            continue
    if result:
        required=source(content)[2]
        low=(required+GIB-1)//GIB
        result=[dict(p,minimum=low) for p in result if p['maximum']>=low]
    return result


def resize_selected(p,value):
    if type(value) is not int or not p['minimum']<=value<=p['maximum']:
        raise ValueError('Spazio richiesto fuori intervallo')
    return dict(p,allocate=value)


def split_partition(p):
    import re
    import uuid
    part=p['root']
    disk=p['disk']
    sector=p['sector']
    end=p['end']*sector//(1024**2)*(1024**2)//sector
    size=p['allocate']*GIB//sector
    start=end-size
    remain=start-p['start']
    uid=str(uuid.uuid4())
    # Edit only the size field of the chosen partition. Preserve slot numbers,
    # GUIDs, attributes, boot loaders and data of every other GPT entry.
    lines=p['table'].splitlines()
    ix=next(i for i,s in enumerate(lines) if s.split(' :',1)[0].strip()==part)
    lines[ix],changes=re.subn(r'\bsize=\s*\d+',f'size={remain}',lines[ix],count=1)
    if changes!=1: raise ValueError('Tabella GPT inattesa')
    lines.append(f'start={start}, size={size}, type={LINUX}, uuid={uid}, name="PepisOs"')
    script='\n'.join(lines)+'\n'
    cmd=['sfdisk','--wipe','never','--wipe-partitions','never',disk]
    with open(disk,'rb') as guard:
        fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
        current=next(n for n in inventory() if n['path']==disk)
        if (current['disk-seq']!=p['identity'][1] or not all(available(n) for n in current['children'])
                or probe('sfdisk','--dump',disk)!=p['table']):
            raise ValueError('Disco cambiato o in uso')
        run(*cmd[:1],'--no-act',*cmd[1:],input=script,text=True)
        # Keep a recoverable record across reboot on the installation source.
        backup=Path('/var/lib/pepisos/installer-backups')
        backup.mkdir(mode=0o700,parents=True,exist_ok=True)
        (backup/(uid+'.sfdisk')).write_text(p['table']+'\n')
        os.sync()
        fstype=probe('blkid','-s','TYPE','-o','value',part)
        phase('Verifica del filesystem esistente')
        kind,keep=donor_geometry(part,fstype)
        if kind!=p['kind'] or remain*sector<keep:raise ValueError('Spazio libero cambiato')
        phase('Riduzione del filesystem · '+kind)
        shrink_donor(part,kind,remain*sector)
        phase('Creazione della nuova partizione PepisOs')
        run(*cmd,input=script,text=True)
    run('udevadm','settle')
    table=json.loads(probe('sfdisk','--json',disk))['partitiontable']['partitions']
    old=next(i for i in table if i['node']==part)
    new=next(i for i in table if i['uuid'].lower()==uid)
    if ((old['uuid'].lower(),old['start'],old['size'])!=(p['root_id'].lower(),p['start'],remain)
            or (new['start'],new['size'])!=(start,size)):
        raise RuntimeError('Geometria GPT inattesa')
    node=next(n for n in next(d for d in inventory() if d['path']==disk)['children']
              if n['path']==new['node'] and n['partuuid'].lower()==uid and n['size']==size*sector)
    if not available(node):raise ValueError('Nuova partizione in uso')
    return node['path']


def resize_packages_missing():
    from ctypes.util import find_library
    return not (shutil.which('ntfsresize') and shutil.which('ntfs-3g.probe') and find_library('parted-fs-resize'))


def install_resize_packages():
    env={**os.environ,'DEBIAN_FRONTEND':'noninteractive'}
    run('apt-get','-o','Acquire::Retries=1','update',env=env)
    run('apt-get','--no-install-recommends','-y','install','ntfs-3g','libparted-fs-resize0t64',env=env)


def dialog(*args):
    from language import tr
    args=[tr(a) if isinstance(a,str) else a for a in args]
    return sp.run(['dialog','--stdout','--title',tr('PepisOs · Installatore'),*map(str,args)],
                  stdout=sp.PIPE,text=True)


def label(p):
    from ota_common import public_version
    if p.get('upgrade'):return f"{p['root']} · {p['model']} · PepisOs {public_version(p['upgrade'][1]) or 'precedente'}"
    if p.get('resize'):
        return f"{p['root']} · {p['model']} · {p['kind']} · {p['minimum']}–{p['maximum']} GiB"
    item = 'Partizione '+p['root']+' + EFI '+p['efi'] if p['root'] else 'Disco intero '+p['disk']
    return f"{item}  ·  {p['model']}  ·  {p['size']/GIB:.1f} GiB"


def summary(p,content):
    validate_content(content)
    if p.get('upgrade'):
        from ota_common import public_version
        new=public_version((Path(__file__).parent/'RELEASE').read_text().strip())
        return label(p)+f'\n\nAggiorna il software PepisOs alla ver. {new}. Conserva partizioni, avvio, impostazioni, playlist e giochi.\n\nProcedere?'
    if p.get('resize'):
        from language import tr
        detail=tr('Riduce {part} da {old:.1f} a {new:.1f} GiB e crea una partizione da {size} GiB per PepisOs. Conserva i dati e i loader EFI esistenti su {efi}.').format(
            part=p['root'],old=p['size']/GIB,new=(p['end']*p['sector']//(1024**2)*(1024**2)-p['start']*p['sector'])/GIB-p['allocate'],size=p['allocate'],efi=p['efi'])
    elif p['root']:
        detail = (f"Formatta {p['root']} in ext4. Su {p['efi']} conserva il filesystem e aggiunge"
                  " il loader in EFI/PepisOs-<UUID>. Imposta quel loader come EFI/BOOT/BOOTX64.EFI,"
                  " conservando una copia dell’eventuale fallback precedente.")
    else:
        detail = (f"Cancella tutte le partizioni e i dati di {p['disk']}. Crea una nuova GPT,"
                  " una EFI da 512 MiB e una partizione ext4 nello spazio restante.")
    return (label(p)+'\nSerie: '+(p['serial'] or '—')+'\n\n'+detail+
            '\n\n'+'\n'.join(f"{text} · {('copia' if content[key] else 'escludi')}"
                              for key,text in content_options().items())+
            '\nCopia PepisOs, applicazioni, account e impostazioni. Installa GRUB UEFI x86-64 '
            'sulla destinazione e verifica il menu. Durante la sincronizzazione finale il pannello web sarà sospeso.\n\nProcedere?')


def active(unit):
    return sp.run(['systemctl','is-active','--quiet',unit]).returncode==0


def progress_screen(screen):
    import textwrap
    screen.nodelay(True)
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    previous = None
    while active('pepisos-clone'):
        screen.getch()  # Allow curses to process terminal resize events.
        rows, cols = screen.getmaxyx()
        message = STATUS.read_text() if STATUS.exists() else 'Preparazione…'
        state = (rows, cols, message)
        if state != previous and cols > 2 and rows > 2:
            width = min(68, cols - 2)
            lines = textwrap.wrap(message, width) or ['']
            left = (cols - width) // 2
            top = max(0, (rows - len(lines) - 2) // 2)
            screen.erase()
            screen.addnstr(top, left, 'PepisOs · Installazione', width, curses.A_BOLD)
            for y, line in enumerate(lines, top + 2):
                if y >= rows - 1:
                    break
                screen.addnstr(y, left, line, width)
            screen.refresh()
            previous = state
        time.sleep(1)


def watch():
    curses.wrapper(progress_screen)
    msg = STATUS.read_text() if STATUS.exists() else 'Stato non disponibile'
    dialog('--msgbox',msg,10,75)


def start_copy(dest,content):
    validate_content(content)
    STATE.mkdir(mode=0o700,exist_ok=True)
    with (STATE/'submission.lock').open('w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if active('pepisos-clone'):
            raise ValueError('È già in corso una copia.')
        if not valid_plan(dest,content):
            raise ValueError('Destinazione cambiata. Selezionala di nuovo.')
        put(PLAN,json.dumps({'destination':dest,'content':content}))
        put(STATUS,'Preparazione…')
        try:
            run('systemctl','start','pepisos-clone')
        except sp.CalledProcessError:
            PLAN.unlink(missing_ok=True)
            raise



def ui():
    STATE.mkdir(mode=0o700,exist_ok=True)
    if active('pepisos-clone'):
        watch()
        return
    content=dict.fromkeys(OPTION_LABELS,True)
    while True:
        action=dialog('--menu','Operazione',12,72,2,'clone','Installa una copia','upgrade','Aggiorna PepisOs esistente')
        if action.returncode:return
        if action.stdout=='upgrade':
            targets=update_choices(content)
            if not targets:
                dialog('--msgbox','Nessuna installazione PepisOs esterna disponibile.',8,68)
                continue
            items=[v for i,p in enumerate(targets,1) for v in (str(i),label(p))]
            choice=dialog('--menu','Installazione da aggiornare',16,82,8,*items)
            if choice.returncode:continue
            dest=targets[int(choice.stdout)-1]
            if dialog('--defaultno','--yes-label','Aggiorna','--yesno',summary(dest,content),0,0).returncode:continue
            try:start_copy(dest,content)
            except (OSError,ValueError,sp.CalledProcessError) as err:
                dialog('--msgbox',str(err),8,72)
                continue
            watch()
            return
        options=content_options()
        items=[v for key,text in options.items() for v in (key,text,'on' if content[key] else 'off')]
        result=dialog('--separate-output','--ok-label','Avanti','--cancel-label','Esci',
                      '--checklist','Contenuti da copiare · Spazio seleziona o deseleziona',15,76,len(options),*items)
        if result.returncode:return
        checked=set(result.stdout.splitlines())
        content={key:key in checked for key in OPTION_LABELS}
        mode=dialog('--menu','Modalità di installazione',14,76,3,'disk','Disco intero',
                    'part','Singola partizione','resize','Riduci e affianca')
        if mode.returncode:continue
        if mode.stdout=='resize' and resize_packages_missing():
            if dialog('--defaultno','--yesno','Installa da Debian gli strumenti FAT e NTFS disponibili via Internet?',9,74).returncode==0:
                try:install_resize_packages()
                except (OSError,sp.CalledProcessError) as error:dialog('--msgbox',str(error),8,72)
        targets=(resize_choices(content) if mode.stdout=='resize' else
                 [p for p in choices(content) if bool(p['root'])==(mode.stdout=='part')])
        if not targets and mode.stdout=='resize':
            dialog('--msgbox',RESIZE_HINT,9,75)
            continue
        if not targets:
            answer=dialog('--yes-label','Aggiorna','--no-label','Esci','--yesno',
                'Nessuna destinazione disponibile. Collega un disco con spazio sufficiente. '
                'Per copiare su una singola partizione servono una partizione dati e una EFI FAT sullo stesso disco, entrambe smontate.',10,72)
            if answer.returncode: return
            continue
        items = [v for i,p in enumerate(targets,1) for v in (str(i),label(p))]
        result = dialog('--cancel-label','Indietro','--menu','Seleziona la destinazione',18,90,10,*items)
        if result.returncode: continue
        dest=targets[int(result.stdout)-1]
        if dest.get('resize'):
            amount=dialog('--rangebox','Spazio per PepisOs (GiB)',9,68,dest['minimum'],dest['maximum'],dest['minimum']) if dest['minimum']!=dest['maximum'] else None
            if amount and amount.returncode:continue
            dest=resize_selected(dest,int(amount.stdout) if amount else dest['minimum'])
        if dialog('--defaultno','--yes-label','Conferma e installa','--no-label','Indietro','--yesno',
                  summary(dest,content),0,0).returncode: continue
        try:
            start_copy(dest,content)
        except (ValueError, OSError, sp.CalledProcessError) as error:
            dialog('--msgbox',str(error),8,72)
            continue
        watch()
        return


@contextmanager
def mounted(device, path, *options):
    path.mkdir(parents=True,exist_ok=True)
    run('mount',*options,device,path)
    try:
        yield path
    finally:
        run('umount','-R',path)


@contextmanager
def quiet_apps():
    units=[u for u in ACTIVE_SERVICES if active(u)]
    try:
        if units: run('systemctl','stop',*units)
        yield
    finally:
        if units: run('systemctl','start',*units)


def sync_files(dest,live,content):
    args=['rsync','-aHAXx','--numeric-ids','--delete-delay']
    for name in ('dev','proc','sys','run','tmp','var/tmp','var/log','boot/efi'):
        args+=['--exclude','/'+name+'/*']
    args+=sync_filters(content)
    # Preserve real DietPi user data under /mnt. -x skips mounted external volumes.
    # Work directory is under /run and cannot be reached through the source tree.
    if live:
        args += ['--info=progress2','--outbuf=L','--no-inc-recursive']
        import re
        # rsync reports progress on a carriage-return-delimited line. Universal
        # newlines yield one update per sample, with no filenames in the status.
        with sp.Popen([*args,'/',str(dest)+'/'],stdout=sp.PIPE,text=True,
                      env={**os.environ,'LC_ALL':'C'}) as process:
            for line in process.stdout:
                match=re.match(r'\s*[\d,]+\s+(\d+)%',line)
                if match:
                    put(STATUS,'Copia dei dati · '+match[1]+'%')
            code=process.wait()
    else:
        code=sp.run([*args,'/',str(dest)+'/']).returncode
    if code and not (live and code==24):
        raise RuntimeError(f'Copia rsync interrotta (codice {code})')


def configure(dest,root_uuid,efi_uuid):
    fstab=dest/'etc/fstab'
    lines=[]
    found=set()
    for line in fstab.read_text().splitlines():
        fields=line.split()
        if len(fields)>=2 and fields[0][0]!='#' and fields[1] in ('/','/boot/efi'):
            target=fields[1]
            fields[0]='UUID='+({'/':root_uuid,'/boot/efi':efi_uuid}[target])
            line='\t'.join(fields)
            found.add(target)
        lines.append(line)
    if len(found)!=2: raise RuntimeError('fstab incompleto')
    fstab.write_text('\n'.join(lines)+'\n')
    with ExitStack() as stack:
        stack.enter_context(mounted('/dev',dest/'dev','--rbind'))
        run('mount','--make-rslave',dest/'dev')
        stack.enter_context(mounted('proc',dest/'proc','-t','proc'))
        stack.enter_context(mounted('sysfs',dest/'sys','-t','sysfs'))
        stack.enter_context(mounted('tmpfs',dest/'run','-t','tmpfs'))
        if output('chroot',dest,'grub-probe','--target=fs_uuid','/')!=root_uuid:
            raise RuntimeError('UUID destinazione inatteso')
        run('chroot',dest,'update-initramfs','-u','-k','all')
        run('chroot',dest,'update-grub')
        run('chroot',dest,'grub-script-check','/boot/grub/grub.cfg')
    cfg=(dest/'boot/grub/grub.cfg').read_text()
    if 'root=UUID='+root_uuid not in cfg or 'initrd' not in cfg:
        raise RuntimeError('Menu di avvio incompleto')


def install_loader(dest,esp,uid,work,shared=False):
    # Load the partition and filesystem drivers before locating the clone.
    # GRUB enters normal mode once, after this early configuration sets prefix.
    stub=work/'grub.cfg'
    stub.write_text(f'search.fs_uuid {uid} root\nset prefix=($root)/boot/grub\n')
    image=work/'loader.efi'
    modules=('part_gpt','part_msdos','fat','ext2','search','search_fs_uuid',
             'normal','test','echo','ls','configfile','linux','gzio')
    run('grub-script-check',stub)
    run('grub-mkimage','-O','x86_64-efi','-p','/boot/grub','-c',stub,
        '-o',image,*modules)
    run('grub-file','--is-x86_64-efi',image)
    data=image.read_bytes()
    if data[:2]!=b'MZ': raise RuntimeError('Immagine EFI non valida')
    vendor=esp/'EFI'/('PepisOs-'+uid)
    fallback=esp/'EFI/BOOT/BOOTX64.EFI'
    vendor.mkdir(parents=True,exist_ok=True)
    fallback.parent.mkdir(parents=True,exist_ok=True)
    targets=[vendor/'grubx64.efi']
    if not shared or not fallback.exists():targets.append(fallback)
    if fallback in targets and fallback.exists():
        (vendor/'previous-BOOTX64.EFI').write_bytes(fallback.read_bytes())
    for target in targets:
        tmp=target.with_suffix('.new')
        tmp.write_bytes(data)
        if tmp.read_bytes()!=data: raise RuntimeError('Verifica EFI fallita')
        tmp.replace(target)
    os.sync()


def register_shared_loader(disk,efi,uid):
    partno=output('lsblk','-dnro','PARTN',efi)
    loader='\\EFI\\PepisOs-'+uid+'\\grubx64.efi'
    # Append a firmware entry without changing the existing default.
    if not shutil.which('efibootmgr'):
        phase('Installazione completata · UEFI: '+loader)
        return
    order=sp.run(['efibootmgr'],capture_output=True,text=True)
    entries=next((x.split(':',1)[1].strip().split(',') for x in order.stdout.splitlines() if x.startswith('BootOrder:')),[])
    registered=False
    if order.returncode==0 and entries:
        import re
        # --create-only leaves BootOrder intact even if registration is interrupted.
        new=sp.run(['efibootmgr','--create-only','-d',disk,'-p',partno,'-L','PepisOs','-l',loader],
                   capture_output=True,text=True)
        if new.returncode==0:
            current=sp.run(['efibootmgr','-v'],capture_output=True,text=True)
            match=next((m for line in current.stdout.splitlines() if loader.lower() in line.lower()
                        and (m:=re.match(r'^Boot([0-9A-Fa-f]{4})\*?\s',line))),None)
            if match:
                num=match[1]
                registered=num in entries or sp.run(['efibootmgr','--bootorder',','.join([*entries,num])]).returncode==0
    phase('Installazione completata · '+('PepisOs · ' if registered else '')+'UEFI: '+loader)


def clone():
    request=json.loads(PLAN.read_text())
    plan=request['destination']
    content=request['content']
    if isinstance(content,dict) and set(content)=={'roms','iptv'}:
        content={**content,'chrome':True,'wifi':True}  # Earlier confirmed plan.
    if isinstance(content,dict) and set(content)==set(OPTION_LABELS)-{'artcraft'}:
        content={**content,'artcraft':True}  # Older plans copied the entire app library.
    validate_content(content)
    PLAN.unlink()
    if not valid_plan(plan,content): raise RuntimeError('Disco cambiato o in uso')
    if plan.get('upgrade'):
        from offline_update import update
        phase('Aggiornamento applicazioni PepisOs')
        with tempfile.TemporaryDirectory(dir=STATE) as folder:
            with mounted(plan['root'],Path(folder),'-o','nosuid,nodev,noexec') as dest:
                if output('findmnt','-no','UUID','-M',dest)!=plan['uuid']:raise ValueError('Disco cambiato')
                update(dest,plan['upgrade'])
        phase('Aggiornamento completato. Destinazione smontata.')
        return
    disk=plan['disk']
    root,efi=plan['root'],plan['efi']
    with tempfile.TemporaryDirectory(dir=STATE) as folder:
        work=Path(folder)
        if plan.get('resize'):
            # Check shared EFI space before modifying the donor.
            with mounted(efi,work/'check-esp','-o','ro') as esp:
                if shutil.disk_usage(esp).free<8*1024**2:raise ValueError('Spazio EFI insufficiente')
            root=split_partition(plan)
        elif not root:
            phase('Creazione della tabella GPT e delle partizioni')
            run('sfdisk','--lock=yes','--wipe','always','--wipe-partitions','always',disk,
                input=f'label: gpt\nsize=512MiB,type={ESP}\ntype={LINUX}\n',text=True)
            run('udevadm','settle')
            parts=next(d for d in inventory() if d['path']==disk)['children']
            nodes={int(p['partn']):p['path'] for p in parts}
            efi,root=nodes[1],nodes[2]
            run('mkfs.vfat','-F','32','-n','PEPISOSEFI',efi)
        with mounted(efi,work/'esp') as esp:
            fs=os.statvfs(esp)
            old_loader=esp/'EFI/BOOT/BOOTX64.EFI'
            needed=8*1024**2+(old_loader.stat().st_size if old_loader.exists() and not plan.get('resize') else 0)
            if fs.f_bavail*fs.f_frsize<needed: raise RuntimeError('Spazio EFI insufficiente')
            phase('Formattazione della partizione di destinazione')
            run('mkfs.ext4','-F','-m','1','-L','PepisOs',root)
            uid=output('blkid','-s','UUID','-o','value',root)
            efi_uid=output('blkid','-s','UUID','-o','value',efi)
            with mounted(root,work/'root') as dest:
                phase('Copia di sistema, applicazioni e dati')
                sync_files(dest,True,content)
                phase('Sincronizzazione finale dei dati')
                with quiet_apps():
                    sync_files(dest,False,content)
                    clone_preferences(dest,content)
                if not content['roms']: empty_rom_folders(dest)
                phase('Preparazione del kernel e del menu GRUB')
                # grub-probe sees the intended ESP inside the target.
                with mounted(efi,dest/'boot/efi'):
                    configure(dest,uid,efi_uid)
                phase('Installazione e verifica del bootloader UEFI')
                install_loader(dest,esp,uid,work,shared=bool(plan.get('resize')))
        if plan.get('resize'):
            register_shared_loader(disk,efi,uid)
            return
        phase('Completato. Destinazione smontata. Puoi scollegarla e avviarla in modalità UEFI.')


def main():
    mode=sys.argv[1] if len(sys.argv)>1 else 'ui'
    if mode=='window':
        from display_session import apply
        if not apply(): raise RuntimeError('Display non disponibile')
        os.environ['GDK_BACKEND']='wayland'
        from installer_window import open_window
        open_window(sys.modules[__name__])
        while active('pepisos-clone'):
            time.sleep(1)
    elif mode=='ui':
        if os.geteuid()!=0:
            raise SystemExit('Avvia con sudo pepisos-installa')
        ui()
    elif mode=='list':
        print(json.dumps(choices(dict.fromkeys(OPTION_LABELS,True)),ensure_ascii=False))
    elif mode=='copy':
        import ota_common
        with ota_common.locked(ota_common.GATE,exclusive=False), (STATE/'lock').open('w') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            try: clone()
            except Exception as exc:
                phase('Installazione interrotta: '+str(exc))
                raise


if __name__=='__main__':
    main()

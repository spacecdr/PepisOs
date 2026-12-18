#!/usr/bin/python3
"""Local destination picker and independent UEFI clone worker."""
import configparser
import curses
import fcntl
import hashlib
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
COLUMNS = 'NAME,PATH,TYPE,SIZE,RO,MOUNTPOINTS,MODEL,SERIAL,WWN,DISK-SEQ,PARTN,PARTUUID,PARTTYPE,FSTYPE,UUID,PTTYPE'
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
    with (STATE/'steps').open('a') as log:log.write(message+'\n')
    print(message,flush=True)


def inventory():
    return json.loads(output('lsblk','--json','--bytes','--tree','-o',COLUMNS))['blockdevices']


def filesystem_usage(node, swap):
    """Return measured (used, total) bytes, or None when no reliable counter exists."""
    def measured(used, total):
        return (used, total) if 0 <= used <= total and total > 0 else None

    if node.get('fsused') is not None and node.get('fssize'):
        return measured(int(node['fsused']), int(node['fssize']))
    path = node['path']
    if path in swap:
        return swap[path]
    if node.get('fstype') not in ('ext2','ext3','ext4','ntfs'):
        return None
    ext = node['fstype'].startswith('ext')
    args = ['dumpe2fs','-h',path] if ext else ['ntfsinfo','-m',path]
    try:
        result = sp.run(args, capture_output=True, text=True, timeout=2, check=True,
                        env={**os.environ,'LC_ALL':'C'})
        fields = {}
        for line in result.stdout.splitlines():
            match = re.fullmatch(r'\s*([^:]+):\s*(\d+)(?:\s.*)?',line)
            if match:
                fields[match[1].strip()] = int(match[2])
        unit, total, free = (('Block size','Block count','Free blocks') if ext else
                             ('Cluster Size','Volume Size in Clusters','Free Clusters'))
        return measured((fields[total]-fields[free])*fields[unit], fields[total]*fields[unit])
    except (OSError, KeyError, sp.SubprocessError):
        return None


def disk_overview():
    columns = 'NAME,PATH,TYPE,SIZE,START,MODEL,TRAN,PTTYPE,FSTYPE,FSSIZE,FSUSED,MOUNTPOINTS'
    nodes = json.loads(output('lsblk','--json','--bytes','--tree','-o',columns))['blockdevices']
    swap = {}
    for line in Path('/proc/swaps').read_text().splitlines()[1:]:
        path, _, total, used, *_ = line.split()
        swap[path] = (int(used)*1024, int(total)*1024)

    def visit(node):
        node['usage'] = filesystem_usage(node,swap)
        for child in node.get('children',[]):
            visit(child)
        node['system'] = bool({'/', '/boot/efi'}.intersection(node.get('mountpoints') or [])) or any(
            child['system'] for child in node.get('children',[]))

    disks = [n for n in nodes if n['type']=='disk' and not re.fullmatch(r'mmcblk\d+boot[01]',n['name'])]
    for disk in disks:
        visit(disk)
    return disks


def available(node):
    return (not node['ro'] and not any(node['mountpoints'] or [])
            and not any((Path('/sys/class/block')/node['name']/'holders').iterdir())
            and not node.get('children'))


ROM_ROOT = Path('/var/lib/pepisos/retro')
IPTV_ROOT = Path('/var/lib/pepisos/iptv')
ARTCRAFT_ROOT = Path('/var/lib/pepisos/artcraft')
REMOTE_ROOT = Path('/var/lib/pepisos-remote')
BROWSER_HOME = Path('/var/lib/pepisos-browser')
NM_PROFILES = Path('/etc/NetworkManager/system-connections')
OPTION_LABELS = {'roms':'ROM', 'iptv':'IPTV (lista, canali e cache)',
                 'chrome':'Profilo Chrome', 'wifi':'Reti Wi-Fi salvate', 'artcraft':'App ArtCraft installate',
                 'remote':'Desktop remoto (profili e credenziali)'}


def has_roms():
    try:systems=json.loads((ROM_ROOT/'systems.json').read_text())
    except (OSError,ValueError):return False
    sources=[(ROM_ROOT/'roms'/system,set(spec.get('extensions',[]))) for system,spec in systems.items()]
    sources.append((ROM_ROOT/'import-dietserver',set().union(*(ext for _,ext in sources))))
    for folder,extensions in sources:
        for base,dirs,files in os.walk(folder):
            dirs[:]=[d for d in dirs if not d.startswith('.')]
            for name in files:
                if not name.startswith('.') and Path(name).suffix.lower() in extensions and (Path(base)/name).is_file():
                    return True
    return False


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
    from instruments import confirmed_wifi_profiles
    options=OPTION_LABELS.copy()
    if not has_roms():del options['roms']
    try:generation=(IPTV_ROOT/'current').read_text().strip()
    except OSError:generation=''
    if not re.fullmatch('catalogue-[a-f0-9]{32}',generation) or not (IPTV_ROOT/generation/'playlist.m3u').is_file():
        del options['iptv']
    profile=BROWSER_HOME/'profile'/'Default'
    if not any((profile/file).is_file() for file in ('Preferences','History','Cookies','Network/Cookies')):
        del options['chrome']
    if not confirmed_wifi_profiles(NM_PROFILES):del options['wifi']
    if count:
        from language import tr
        options['artcraft']=tr(options['artcraft'])+f' ({count})'
    else:
        del options['artcraft']
    try:
        profiles = json.loads((REMOTE_ROOT/'connections.json').read_text())
    except FileNotFoundError:
        profiles = {}
    count = sum(isinstance(row, dict) and row.get('protocol') in ('VNC', 'RDP')
                for row in profiles.values())
    if count:
        from language import tr
        options['remote'] = f"{tr(options['remote'])} ({count})"
    else:
        del options['remote']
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


PRIVATE_PATHS = (
    '/etc/machine-id','/var/lib/dbus/machine-id','/var/lib/systemd/random-seed',
    '/etc/ssh/ssh_host_*','/etc/dropbear/*host_key','/etc/dropbear/authorized_keys',
    '.ssh','.bash_history','/var/lib/NetworkManager/secret_key','/var/lib/bluetooth/*',
    '/root/pepisos-backup','/root/pepisos-before','/root/pepisos-stage',
    '/root/corebook-*','/var/backups/pepisos-layout-*','/opt/.pepisos-offline-recovery',
    '/var/lib/corebook','/var/lib/pepisos/installer-backups','/var/lib/pepisos/ota/*',
    '/var/lib/pepisos/*-events.log*','/var/lib/pepisos/*-screen.png',
    '/var/lib/pepisos/*-test.json','/var/lib/pepisos/scan-probe.txt',
    '/var/lib/dietpi/logs/*','/opt/pepisos/*.md','/opt/pepisos/verify*.py',
    '/opt/pepisos/network-rollback.sh','/opt/pepisos/migrate-network.sh',
    '/opt/pepisos/fix-emmc-device-path.py','/opt/pepisos/install_retro_cores.py',
)


def content_excludes(content):
    validate_content(content)
    apps=str(ARTCRAFT_ROOT/'apps')
    paths=[*PRIVATE_PATHS,apps+'/*/.stage-*' if content['artcraft'] else apps]
    if not content['remote']:
        paths.append(str(REMOTE_ROOT))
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
        paths.extend(['/etc/wpa_supplicant/*.conf',
                      '/var/lib/dietpi/dietpi-wifi.db','/boot/dietpi-wifi.txt','/var/lib/iwd/*',
                      '/var/lib/NetworkManager/*lease*','/var/lib/NetworkManager/seen-bssids',
                      '/var/lib/NetworkManager/timestamps','/var/lib/pepisos/network-test.json',
                      '/var/lib/pepisos/wifi-transaction-test.json','/var/lib/pepisos/scan-probe.txt',
                      '/var/lib/pepisos/fallback-test.json','/var/lib/pepisos/fallback-screen.png'])
    return paths


def sync_filters(content):
    filters=[]
    from ota_common import APP
    version_file=APP/'RELEASE'
    if version_file.is_file():
        release=version_file.read_text().strip()
        from ota_common import version
        version(release)
        prefix='/usr/share/pepisos/system-release/'
        for suffix in ('','-full','-dev'):
            filters.extend(['--include',prefix+release+suffix+'/'])
        filters.extend(['--exclude',prefix+'*'])
    from instruments import confirmed_wifi_profiles
    verified=confirmed_wifi_profiles(NM_PROFILES) if content['wifi'] else {}
    for path in NM_PROFILES.glob('*'):
        if path.is_symlink() or not path.is_file():continue
        profile=configparser.RawConfigParser(strict=False)
        try:
            profile.read(path,encoding='utf-8')
        except (UnicodeError,configparser.Error):
            continue
        kind=profile.get('connection','type',fallback='')
        setup=(profile.get('connection','id',fallback='')=='pepisos-ap'
               and profile.get('wifi','mode',fallback='')=='ap')
        if setup or path in verified or (kind and kind not in ('wifi','802-11-wireless')):
            # rsync interprets wildcards in filenames as filter patterns.
            escaped=''.join(('\\'+c if c in '\\*?[' else c) for c in str(path))
            filters.extend(['--include',escaped])
    filters.extend(['--exclude',str(NM_PROFILES)+'/*'])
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
    paths=[p for key,p in [('roms',ROM_ROOT/'roms'),('iptv',IPTV_ROOT),('chrome',BROWSER_HOME),('artcraft',ARTCRAFT_ROOT/'apps'),('remote',REMOTE_ROOT)]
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


def upgrade_esp(root,parts):
    from offline_update import inside
    fstab=inside(root,'etc/fstab')
    if not fstab.is_file():return {}
    sources=[fields[0] for line in fstab.read_text().splitlines()
             if len(fields:=line.partition('#')[0].split())>=2 and fields[1]=='/boot/efi']
    if len(sources)!=1:return {}
    for part in parts:
        if part.get('parttype')!=ESP or part.get('fstype')!='vfat' or not available(part):continue
        uid,part_id=part.get('uuid'),part.get('partuuid')
        if not uid or not part_id:continue
        ids=('UUID='+uid,'PARTUUID='+part_id,'/dev/disk/by-uuid/'+uid,'/dev/disk/by-partuuid/'+part_id)
        if sources[0].lower() in (key.lower() for key in ids):
            return {'efi':part['path'],'efi_id':part_id}
    return {}


def update_choices(content):
    from offline_update import identify,can_update
    disks,roots,_=source(dict.fromkeys(OPTION_LABELS,True))
    found=[]
    for disk in inventory():
        parts=disk.get('children',[])
        if disk.get('pttype')!='gpt' or disk['type']!='disk' or disk['path'] in disks or disk['ro'] or not disk['disk-seq']:continue
        if any(n.get('uuid') in roots for n in [disk,*parts]):continue
        for part in parts:
            if part['type']!='part' or part['fstype']!='ext4' or not part['uuid'] or not available(part):continue
            with tempfile.TemporaryDirectory() as tmp:
                try:
                    with mounted(part['path'],Path(tmp),'-o','ro,noload,nosuid,nodev,noexec'):
                        known=identify(Path(tmp))
                        if known and not can_update(Path(tmp),*known):continue
                        esp=upgrade_esp(Path(tmp),parts) if known else {}
                except (OSError,ValueError,sp.CalledProcessError):continue
            if known:
                found.append(dict(upgrade=list(known),root=part['path'],root_id=part['partuuid'],uuid=part['uuid'],
                                  disk=disk['path'],disk_seq=disk['disk-seq'],model=disk['model'] or disk['name'],
                                  size=part['size'],serial=disk['serial'] or '',**esp))
    return found

def valid_plan(plan,content):
    if plan.get('resize'):
        for p in resize_choices(content):
            if all(p[k]==plan.get(k) for k in p if k not in ('minimum','maximum')):
                if set(plan)!=set(p)|{'allocate'}:return False
                n=plan.get('allocate')
                return type(n) is int and p['minimum']<=n<=p['maximum']
        return False
    if plan.get('upgrade'):
        for candidate in update_choices(content):
            if 'efi' not in plan:
                candidate={k:v for k,v in candidate.items() if k not in ('efi','efi_id')}
            if plan==candidate:return True
        return False
    return plan in choices(content)

def destination_with_content(plan,content):
    candidates=resize_choices(content) if plan.get('resize') else choices(content)
    for candidate in candidates:
        if all(plan.get(key)==value for key,value in candidate.items() if key not in ('minimum','maximum')):
            return candidate
    raise ValueError('Destinazione cambiata o spazio insufficiente. Riduci i dati selezionati o scegli un’altra destinazione.')


def choices(content):
    validate_content(content)
    disks, roots, required = source(content)
    results = []
    for disk in inventory():
        parts = disk.get('children',[])
        if (disk.get('pttype')!='gpt' or disk['type']!='disk' or disk['path'] in disks or disk['ro'] or disk['size']<required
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
    start,size,remain=resize_geometry(p)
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
        return f"{p['root']} · {p['model']} · {p['kind']} · {p['minimum']}–{p['maximum']} GiB · EFI {p['efi']}"
    item = 'Partizione '+p['root']+' + EFI '+p['efi'] if p['root'] else 'Disco intero '+p['disk']
    return f"{item}  ·  {p['model']}  ·  {p['size']/GIB:.1f} GiB"


BOOT_WARNING = 'Senza il bootloader EFI, per avviare questa copia dovrai configurare un altro boot manager o installare GRUB in seguito.'
LOADER_LABEL = 'Bootloader EFI di PepisOs'
FALLBACK_LABEL = 'Avvio UEFI standard (BOOTX64.EFI)'

PORTABLE_INTRO = 'Seleziona la destinazione per verificare il percorso di avvio UEFI standard.'
PORTABLE_CHANGED = 'Il percorso di avvio UEFI standard è cambiato o non è accessibile. Seleziona di nuovo la destinazione.'
PORTABLE_MESSAGES = {
    'new': 'EFI/BOOT è assente. L’avvio UEFI standard è proposto attivo. Verrà creato BOOTX64.EFI per avviare PepisOs scegliendo il disco dal firmware, anche su un altro PC x86-64.',
    'empty': 'EFI/BOOT è vuota. L’avvio UEFI standard è proposto attivo. Verrà aggiunto BOOTX64.EFI per avviare PepisOs scegliendo il disco dal firmware.',
    'neighbours': 'EFI/BOOT contiene altri file. BOOTX64.EFI è libero e l’avvio UEFI standard è proposto attivo. Verrà aggiunto solo BOOTX64.EFI. Scegliendo il disco dal firmware potrà partire PepisOs.',
    'taken': 'BOOTX64.EFI è già presente. Lascio spento l’avvio UEFI standard per conservare il gestore attuale. Se lo attivi, scegliendo il disco dal firmware partirà il GRUB di PepisOs.',
    'unknown': 'Il percorso EFI/BOOT/BOOTX64.EFI non è verificabile. Lo switch di avvio UEFI standard è bloccato per proteggere il contenuto della EFI.',
}
FREE_PORTABLE = ('new','empty','neighbours')


def portable_contents(esp):
    # The ESP is mounted as vfat, so names are case-insensitive.
    efi=esp/'EFI'
    try:folders={p.name.casefold() for p in efi.iterdir() if p.is_dir()}
    except FileNotFoundError:return 'new',[]
    markers={'microsoft':'Windows','apple':'Apple / macOS','oc':'OpenCore',
             'ubuntu':'Ubuntu','debian':'Debian','fedora':'Fedora','opensuse':'openSUSE',
             'arch':'Arch Linux','linux':'Linux','redhat':'Red Hat'}
    hints=[name for key,name in markers.items() if key in folders]
    try:
        children=[p.name.casefold() for p in (efi/'BOOT').iterdir()]
    except FileNotFoundError:return 'new',hints
    except NotADirectoryError:return 'unknown',hints
    if 'bootx64.efi' in children:return 'taken',hints
    return ('neighbours' if children else 'empty'),hints


def inspect_portable(plan):
    try:
        if not plan.get('efi_id') or output('blkid','-s','PARTUUID','-o','value',plan['efi'])!=plan['efi_id']:
            return 'unknown',[]
        with tempfile.TemporaryDirectory() as folder:
            with mounted(plan['efi'],Path(folder),'-t','vfat','-o','ro,nosuid,nodev,noexec') as esp:
                inspection=portable_contents(esp)
                if inspection[0]=='taken':
                    with (esp/'EFI/BOOT/BOOTX64.EFI').open('rb') as current:
                        return (*inspection,hashlib.file_digest(current,'sha256').hexdigest())
                return inspection
    except (OSError,sp.SubprocessError):return 'unknown',[]


def portable_message(plan,inspection):
    from language import tr
    state,hints=inspection[:2]
    lines=[plan['efi']+' · '+tr(PORTABLE_MESSAGES[state])]
    if hints:lines.append(tr('Cartelle EFI rilevate')+' · '+', '.join(hints))
    return '\n'.join(lines)


def verify_portable(plan,boot):
    if mode_of(plan) not in ('part','resize') or not boot['fallback']:return
    inspection=inspect_portable(plan)
    if boot.get('replace_sha256'):
        if inspection[0]=='taken' and inspection[2:]==(boot['replace_sha256'],):return
    elif inspection[0] in FREE_PORTABLE:return
    raise ValueError(PORTABLE_CHANGED)


def mode_of(p):
    if p.get('upgrade'):return 'upgrade'
    if p.get('resize'):return 'resize'
    return 'part' if p.get('root') else 'disk'


def default_boot(mode):
    return {'loader':mode!='upgrade','fallback':mode=='disk'}


def boot_settings(p,boot):
    mode=mode_of(p)
    if boot is None:boot=default_boot(mode)
    if (not isinstance(boot,dict) or set(boot)-{'replace_sha256'}!={'loader','fallback'}
            or any(type(boot[k]) is not bool for k in ('loader','fallback'))
            or ('replace_sha256' in boot and (mode not in ('part','resize') or not boot['fallback']
                or not isinstance(boot['replace_sha256'],str) or not re.fullmatch('[a-f0-9]{64}',boot['replace_sha256'])))
            or (boot['fallback'] and not boot['loader'])
            or (mode=='disk' and not all(boot.values()))
            or (mode!='disk' and boot['loader'] and not p.get('efi'))):
        raise ValueError('Opzioni EFI incompatibili con la destinazione')
    return boot


def boot_detail(p,boot):
    from language import tr
    if not boot['loader']:
        return tr('Avvio esistente conservato.') if p.get('upgrade') else tr(BOOT_WARNING)
    if mode_of(p)=='disk':return tr('Nuova EFI con GRUB e avvio UEFI standard (BOOTX64.EFI).')
    if boot.get('replace_sha256'):
        portable='Sostituisce EFI/BOOT/BOOTX64.EFI con GRUB di PepisOs. Salva il file originale nella cartella EFI dedicata a PepisOs.'
    elif boot['fallback'] and mode_of(p) in ('part','resize'):
        portable='Aggiunge EFI/BOOT/BOOTX64.EFI soltanto se il file è assente.'
    else:
        portable=('Crea EFI/BOOT soltanto se la cartella è assente.' if boot['fallback']
                  else 'Mantiene intatto EFI/BOOT.')
    return tr('GRUB dedicato a PepisOs')+' · '+p['efi']+'\n'+tr(portable)


def resize_geometry(p):
    sector=p['sector']
    end=p['end']*sector//(2**20)*(2**20)//sector
    size=p['allocate']*GIB//sector
    start=end-size
    return start,size,start-p['start']


def final_layout(plan):
    """Project the confirmed operation onto the target's current GPT in bytes."""
    mode=mode_of(plan)
    disk=plan['disk']
    device=json.loads(output('lsblk','-bJ','-o','PATH,SIZE,FSTYPE,PARTTYPE,LOG-SEC',disk))['blockdevices'][0]
    size=device['size']
    def row(name,offset,length,fs,role=''):
        return dict(name=name,start=offset,size=length,fs=fs or '—',role=role)
    if mode=='disk':
        offset=2**20
        efi=512*2**20
        # The partitioner chooses the final usable GPT sector and alignment.
        parts=[row('EFI',offset,efi,'FAT32','EFI'),
               row('PepisOs',offset+efi,size-offset-efi,'ext4','PepisOs')]
    else:
        table=json.loads(output('sfdisk','--json',disk))['partitiontable']
        if table['label']!='gpt':raise ValueError('Destinazione cambiata. Selezionala di nuovo.')
        sector=table['sectorsize']
        nodes={p['path']:p for p in device.get('children',[])}
        parts=[]
        for part in table['partitions']:
            path=part['node']
            fs=nodes.get(path,{}).get('fstype')
            length=part['size']
            role='EFI' if part['type'].lower()==ESP else ''
            if path==plan['root']:
                if mode=='resize':
                    start,new_size,length=resize_geometry(plan)
                    parts.append(row('PepisOs',start*sector,new_size*sector,'ext4','PepisOs'))
                else:role,fs='PepisOs','ext4'
            parts.append(row(path,part['start']*sector,length*sector,fs,role))
    return dict(disk=disk,model=plan['model'],size=size,parts=sorted(parts,key=lambda p:p['start']),approx=mode=='disk')


def record_partition_sizes(disk):
    # After partitioning, resolve the projected ranges to the actual GPT entries.
    layout_file=STATE/'layout.json'
    if not layout_file.is_file():return
    try:
        layout=json.loads(layout_file.read_text())
        table=json.loads(output('sfdisk','--json',disk))['partitiontable']
        actual=sorted(table['partitions'],key=lambda p:p['start'])
        if layout['disk']!=disk or len(actual)!=len(layout['parts']):return
        for row,part in zip(layout['parts'],actual):
            row.update(name=part['node'],start=part['start']*table['sectorsize'],size=part['size']*table['sectorsize'])
        layout['approx']=False
        put(layout_file,json.dumps(layout))
    except (OSError,ValueError,KeyError,sp.SubprocessError):return


def operation_text(plan):
    from language import tr
    templates={'disk':'Cancella tutte le partizioni di {target} e crea una nuova GPT.',
               'part':'Formatta {target} in ext4 per installare PepisOs.',
               'resize':'Riduce {target} e assegna {size} GiB alla nuova partizione PepisOs.',
               'upgrade':'Aggiorna PepisOs su {target} conservando dati e impostazioni.'}
    return tr(templates[mode_of(plan)]).format(target=plan.get('root') or plan['disk'],size=plan.get('allocate'))


def partition_title(part):
    values=[part['name']]
    if part['role'] and part['role']!=part['name']:values.append(part['role'])
    return ' · '.join([*values,part['fs']])


def partition_size(layout,part):
    size=part['size']
    unit,scale=('GiB',GIB) if size>=GIB else ('MiB',2**20)
    prefix='≈ ' if layout['approx'] and part['role']=='PepisOs' else ''
    return f'{prefix}{size/scale:.1f} {unit}'


def read_job_file(name):
    try:return (STATE/name).read_text().strip()
    except FileNotFoundError:return ''


def reboot():
    run('systemctl','reboot')


def active(unit):
    return sp.run(['systemctl','is-active','--quiet',unit]).returncode==0


def terminal_columns(screen,title,left,layout,offset=0,footer=''):
    import textwrap
    from language import tr
    rows,cols=screen.getmaxyx()
    mid=cols//2
    width=max(1,mid-3)
    screen.erase()
    def line(y,x,text,attr=0):
        if 0<=y<rows-1 and x<cols-1:screen.addnstr(y,x,text,max(0,min(width,cols-x-1)),attr)
    line(0,0,tr(title),curses.A_BOLD)
    lines=[]
    for text,attr in left:
        for part in text.splitlines() or ['']:
            lines.extend((segment,attr) for segment in textwrap.wrap(part,width) or [''])
    right=[]
    if layout:
        right.extend([(tr('Disco dopo l’installazione'),curses.A_BOLD),(layout['model'],0),
                      (layout['disk']+' · GPT',0)])
        colors=(curses.COLOR_YELLOW,curses.COLOR_GREEN,curses.COLOR_CYAN,curses.COLOR_MAGENTA)
        available=curses.has_colors() and curses.COLOR_PAIRS>len(colors)
        if available:
            for index,color in enumerate(colors,1):curses.init_pair(index,color,curses.COLOR_BLACK)
        for index,p in enumerate(layout['parts']):
            tone=1 if p['role']=='EFI' else 2 if p['role']=='PepisOs' else 3+index%2
            right.append(('▌ '+partition_title(p)+' · '+partition_size(layout,p),curses.color_pair(tone) if available else 0))
    right=[(segment,attr) for text,attr in right for segment in textwrap.wrap(text,width)]
    available=max(1,rows-4)
    offset=min(max(0,offset),max(0,max(len(lines),len(right))-available))
    for x,column in ((0,lines),(mid+1,right)):
        for y,(text,attr) in enumerate(column[offset:offset+available],2):line(y,x,text,attr)
    if footer and rows>1:screen.addnstr(rows-1,0,footer,max(1,cols-1),curses.A_BOLD)
    screen.refresh()
    return offset


def terminal_review(screen,plan,content,boot,layout):
    from language import tr
    left=[(operation_text(plan),curses.A_BOLD),(boot_detail(plan,boot),0)]
    if not plan.get('upgrade'):
        left.append((tr('Dati da copiare'),curses.A_BOLD))
        for key,title in content_options().items():
            selected=content[key]
            left.append((('✓ ' if selected else '− ')+tr(title),0 if selected else curses.A_DIM))
    offset=0
    while True:
        offset=terminal_columns(screen,'Riepilogo installazione',left,layout,offset,
                                tr('Invio · Conferma    Esc · Indietro    ↑ ↓ · Scorri'))
        key=screen.getch()
        if key in (10,13,curses.KEY_ENTER):return True
        if key==27:return False
        if key==curses.KEY_DOWN:offset+=1
        if key==curses.KEY_UP:offset-=1


def terminal_install(dest,content,boot):
    try:
        layout=final_layout(dest)
        if not curses.wrapper(terminal_review,dest,content,boot,layout):return False
        if dialog('--defaultno','--yes-label','Avvia aggiornamento' if dest.get('upgrade') else 'Avvia installazione',
                  '--no-label','Annulla','--yesno',operation_text(dest),0,72).returncode:return False
        start_copy(dest,content,boot,layout)
        watch()
        return True
    except (OSError,ValueError,sp.CalledProcessError) as err:
        dialog('--msgbox',str(err),8,72)
        return False


def progress_screen(screen):
    from language import tr
    screen.timeout(800)
    layout=None
    offset=0
    while active('pepisos-clone'):
        message=read_job_file('status') or 'Preparazione…'
        match=re.search(r'(\d+)%$',message)
        left=[(tr(message),curses.A_BOLD)]
        if match:
            width=min(30,max(4,screen.getmaxyx()[1]//2-6))
            filled=min(width,int(match[1])*width//100)
            left.append(('['+'#'*filled+'-'*(width-filled)+']',0))
        left.extend(('✓ '+tr(s),curses.A_DIM) for s in reversed(read_job_file('steps').splitlines()[:-1]))
        try:layout=json.loads(read_job_file('layout.json'))
        except ValueError:pass
        offset=terminal_columns(screen,'Installazione in corso',left,layout,offset)
        key=screen.getch()
        if key==curses.KEY_DOWN:offset+=1
        if key==curses.KEY_UP:offset-=1


def watch():
    from language import tr
    curses.wrapper(progress_screen)
    msg=read_job_file('status') or 'Stato non disponibile'
    if read_job_file('success')!='1':
        dialog('--msgbox',msg,10,75)
        return
    answer=dialog('--defaultno','--yes-label','Riavvia','--no-label','Continua a usare PepisOs','--yesno',
                  tr(msg)+'\n\n'+tr('Riavviare il computer o continuare con il sistema in uso?'),0,76)
    if answer.returncode==0:reboot()


def start_copy(dest,content,boot=None,layout=None):
    validate_content(content)
    boot=boot_settings(dest,boot)
    STATE.mkdir(mode=0o700,exist_ok=True)
    with (STATE/'submission.lock').open('w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if active('pepisos-clone'):
            raise ValueError('È già in corso una copia.')
        if not valid_plan(dest,content):
            raise ValueError('Destinazione cambiata. Selezionala di nuovo.')
        verify_portable(dest,boot)
        put(STATE/'layout.json',json.dumps(layout if layout is not None else final_layout(dest)))
        put(STATE/'steps','')
        (STATE/'success').unlink(missing_ok=True)
        put(PLAN,json.dumps({'destination':dest,'content':content,'boot':boot}))
        put(STATUS,'Preparazione…')
        try:
            run('systemctl','start','pepisos-clone')
        except sp.CalledProcessError:
            PLAN.unlink(missing_ok=True)
            raise



def shared_boot_controls(screen,plan,inspection):
    """Show the EFI finding alongside the controls; users can act immediately."""
    import textwrap
    from language import tr
    free=inspection[0] in FREE_PORTABLE
    loader=True
    fallback=free
    focus=0
    notice=portable_message(plan,inspection)
    expires=time.monotonic()+20
    try:curses.curs_set(0)
    except curses.error:pass
    screen.keypad(True)
    curses.mousemask(curses.ALL_MOUSE_EVENTS)
    curses.mouseinterval(120)
    while True:
        height,width=screen.getmaxyx()
        screen.erase()
        def line(y,text,style=0):
            if 0<=y<height and width>2:
                screen.addnstr(y,1,text,width-2,style)
        line(0,plan['root']+' · '+plan['efi'],curses.A_BOLD)
        titles=[tr(LOADER_LABEL),tr(FALLBACK_LABEL),tr('Avanti'),tr('Indietro')]
        enabled=[True,loader and inspection[0]!='unknown',True,True]
        values=[loader,loader and fallback]
        for index,title in enumerate(titles):
            prefix=('[x] ' if values[index] else '[ ] ') if index<2 else ''
            line(2+index,prefix+title,curses.A_REVERSE if index==focus else (0 if enabled[index] else curses.A_DIM))
        if height>=12:line(height-1,tr('Frecce per scegliere · Spazio per cambiare · Invio per confermare'))
        if notice and time.monotonic()<expires:
            row=7
            for paragraph in notice.splitlines():
                for text in textwrap.wrap(paragraph,max(1,width-3)):
                    line(row,text)
                    row+=1
            screen.timeout(max(1,int((expires-time.monotonic())*1000)))
        else:
            notice=''
            screen.timeout(-1)
        screen.refresh()
        key=screen.getch()
        if key in (-1,curses.KEY_RESIZE):continue
        if key==27:return None
        if key==curses.KEY_MOUSE:
            try:_,x,y,_,buttons=curses.getmouse()
            except curses.error:continue
            notice=''
            index=y-2
            if (not buttons & (curses.BUTTON1_CLICKED|curses.BUTTON1_PRESSED)
                    or not 0<=index<4 or not enabled[index] or x<1 or x>len(titles[index])+(4 if index<2 else 0)):continue
            focus=index
        elif key in (curses.KEY_DOWN,curses.KEY_UP,9,curses.KEY_BTAB):
            step=-1 if key in (curses.KEY_UP,curses.KEY_BTAB) else 1
            focus=(focus+step)%4
            while not enabled[focus]:focus=(focus+step)%4
            continue
        elif key not in (10,13,32,curses.KEY_ENTER):continue
        notice=''
        if focus==0:
            loader=not loader
            if not loader:
                notice=tr(BOOT_WARNING)
                expires=time.monotonic()+20
        elif focus==1:fallback=not fallback
        elif focus==2:
            boot={'loader':loader,'fallback':loader and fallback}
            if boot['fallback'] and inspection[0]=='taken':boot['replace_sha256']=inspection[2]
            return boot
        else:return None


def choose_boot(plan):
    mode=mode_of(plan)
    boot=default_boot(mode)
    if mode=='disk' or not plan.get('efi'):return boot
    if mode in ('part','resize'):
        return curses.wrapper(shared_boot_controls,plan,inspect_portable(plan))
    choice=dialog('--defaultno','--yesno','Installare il bootloader EFI dedicato a PepisOs?',8,72)
    if choice.returncode not in (0,1):return None
    boot['loader']=choice.returncode==0
    if boot['loader']:
        choice=dialog('--defaultno','--yesno','Creare BOOTX64.EFI se la cartella EFI/BOOT è assente?',8,72)
        if choice.returncode not in (0,1):return None
        boot['fallback']=choice.returncode==0
    return boot


def ui():
    STATE.mkdir(mode=0o700,exist_ok=True)
    if active('pepisos-clone'):
        watch()
        return
    content=dict.fromkeys(OPTION_LABELS,False)
    while True:
        mode=dialog('--menu','Modalità di installazione',15,76,4,'disk','Disco intero',
                    'part','Singola partizione','resize','Riduci e affianca','upgrade','Aggiorna PepisOs')
        if mode.returncode:return
        if mode.stdout=='upgrade':
            targets=update_choices(content)
            if not targets:
                dialog('--msgbox','Nessuna installazione PepisOs esterna disponibile.',8,68)
                continue
            items=[v for i,p in enumerate(targets,1) for v in (str(i),label(p))]
            choice=dialog('--menu','Installazione da aggiornare',16,82,8,*items)
            if choice.returncode:continue
            dest=targets[int(choice.stdout)-1]
            boot=choose_boot(dest)
            if boot is None:continue
            if terminal_install(dest,content,boot):return
            continue
        if mode.stdout=='resize' and resize_packages_missing():
            if dialog('--defaultno','--yesno','Installa da Debian gli strumenti FAT e NTFS disponibili via Internet?',9,74).returncode==0:
                try:install_resize_packages()
                except (OSError,sp.CalledProcessError) as error:dialog('--msgbox',str(error),8,72)
        base=dict.fromkeys(OPTION_LABELS,False)
        targets=(resize_choices(base) if mode.stdout=='resize' else
                 [p for p in choices(base) if bool(p['root'])==(mode.stdout=='part')])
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
        boot=choose_boot(dest)
        if boot is None:continue
        ready=False
        while not ready:
            options=content_options()
            if not options:
                content=dict.fromkeys(OPTION_LABELS,False)
                ready=True
                break
            items=[v for key,text in options.items() for v in (key,text,'on' if content[key] else 'off')]
            result=dialog('--separate-output','--ok-label','Avanti','--cancel-label','Indietro',
                          '--checklist','PepisOs sempre incluso · Seleziona i dati facoltativi con Spazio',15,76,len(options),*items)
            if result.returncode:break
            checked=set(result.stdout.splitlines())
            content={key:key in checked for key in OPTION_LABELS}
            try:
                dest=destination_with_content(dest,content)
                ready=True
            except (OSError,ValueError,sp.CalledProcessError) as err:
                dialog('--msgbox',str(err),0,76)
        if not ready:continue
        if dest.get('resize'):
            amount=dialog('--rangebox','Spazio per PepisOs (GiB)',9,68,dest['minimum'],dest['maximum'],dest['minimum']) if dest['minimum']!=dest['maximum'] else None
            if amount and amount.returncode:continue
            dest=resize_selected(dest,int(amount.stdout) if amount else dest['minimum'])
        if terminal_install(dest,content,boot):return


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


def new_identity(dest):
    """Only for a freshly formatted target. Never rotate keys during an upgrade."""
    import uuid
    from offline_update import inside
    from ota_common import APP,DATA,atomic,read
    if dest.resolve()==Path('/'):raise ValueError('Destinazione non valida')
    machine=inside(dest,'etc/machine-id')
    with machine.open('x') as out:out.write(uuid.uuid4().hex+'\n')
    machine.chmod(0o444)
    bus=inside(dest,'var/lib/dbus/machine-id')
    bus.parent.mkdir(exist_ok=True,parents=True)
    bus.symlink_to('../../../etc/machine-id')
    if inside(dest,'usr/sbin/sshd').is_file():
        keys=inside(dest,'etc/ssh')
        if any(keys.glob('ssh_host_*')):raise ValueError('Chiavi SSH già presenti sulla copia')
        run('ssh-keygen','-q','-A','-f',str(dest),stdout=sp.DEVNULL)
        if not (keys/'ssh_host_ed25519_key').is_file():raise RuntimeError('Chiave SSH mancante')
    journal=inside(dest,'var/lib/pepisos/ota')
    journal.mkdir(mode=0o700,parents=True,exist_ok=True)
    atomic(journal/'state.json',{'auto':read(DATA/'state.json',{}).get('auto') is True})
    release=(APP/'RELEASE').read_text().strip()
    if read(DATA/'development.json',None)==release:
        atomic(journal/'development.json',release)
    (journal/'system-pending').touch()


def configure(dest,root_uuid,efi_uuid):
    new_identity(dest)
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


def install_loader(dest,esp,uid,work,boot,shared,allow_shared_directory=False):
    # Load the partition and filesystem drivers before locating the clone.
    # GRUB enters normal mode once, after this early configuration sets prefix.
    stub=work/'grub.cfg'
    stub.write_text(f'search.fs_uuid {uid} root\nset prefix=($root)/boot/grub\n')
    image=work/'loader.efi'
    modules=('part_gpt','part_msdos','fat','ext2','search','search_fs_uuid',
             'normal','test','echo','ls','configfile','linux','gzio')
    run('grub-script-check',stub)
    from offline_update import inside
    modules_dir=inside(dest,'usr/lib/grub/x86_64-efi')
    run('grub-mkimage','-d',modules_dir,'-O','x86_64-efi','-p','/boot/grub','-c',stub,
        '-o',image,*modules)
    run('grub-file','--is-x86_64-efi',image)
    data=image.read_bytes()
    if data[:2]!=b'MZ': raise RuntimeError('Immagine EFI non valida')
    vendor=esp/'EFI'/('PepisOs-'+uid)
    fallback=esp/'EFI/BOOT/BOOTX64.EFI'
    vendor.mkdir(parents=True,exist_ok=True)
    def write(target,exclusive=False):
        with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as handle:
            tmp=Path(handle.name)
            try:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
                if tmp.read_bytes()!=data:raise RuntimeError('Verifica EFI fallita')
                if exclusive:
                    # VFAT has no hard links. Publish the verified image without replacing a racing writer.
                    import ctypes
                    rename=ctypes.CDLL(None,use_errno=True).renameat2
                    if rename(-100,os.fsencode(tmp),-100,os.fsencode(target),1)!=0:
                        err=ctypes.get_errno()
                        raise OSError(err,os.strerror(err),str(target))
                else:tmp.replace(target)
            finally:tmp.unlink(missing_ok=True)
    write(vendor/'grubx64.efi')
    if boot['fallback'] and shared and allow_shared_directory:
        fallback.parent.mkdir(exist_ok=True)
        expected=boot.get('replace_sha256')
        if expected:
            # Keep the loader the user actually saw. A changed file requires a new selection.
            backup=vendor/('BOOTX64-'+expected+'.bak')
            with tempfile.NamedTemporaryFile(dir=vendor,delete=False) as handle:
                saved=Path(handle.name)
                try:
                    with fallback.open('rb') as current:shutil.copyfileobj(current,handle)
                    handle.flush()
                    os.fsync(handle.fileno())
                    with saved.open('rb') as check:
                        if hashlib.file_digest(check,'sha256').hexdigest()!=expected:raise ValueError(PORTABLE_CHANGED)
                    saved.replace(backup)
                finally:saved.unlink(missing_ok=True)
        write(fallback,exclusive=not expected)
    elif boot['fallback']:
        try:fallback.parent.mkdir(exist_ok=not shared)
        except FileExistsError:
            if not shared:raise
            # A pre-existing shared directory belongs to its owner, even if empty.
        else:
            try:write(fallback)
            except Exception:
                if shared:fallback.parent.rmdir()
                raise
    os.sync()


def register_shared_loader(disk,efi,uid):
    loader='\\EFI\\PepisOs-'+uid+'\\grubx64.efi'
    if not shutil.which('efibootmgr'):return False
    def list_entries():
        return sp.run(['efibootmgr','-v'],capture_output=True,text=True)
    partno=output('lsblk','-dnro','PARTN',efi)
    part_id=output('blkid','-s','PARTUUID','-o','value',efi).lower()
    def entry(result):
        for line in result.stdout.splitlines():
            match=re.match(r'^Boot([0-9A-Fa-f]{4})\*?\s',line)
            if match and loader.lower() in line.lower() and part_id in line.lower():return match[1]
    result=list_entries()
    if result.returncode:return False
    num=entry(result)
    if not num:
        created=sp.run(['efibootmgr','--create-only','-d',disk,'-p',partno,'-L','PepisOs','-l',loader],
                       capture_output=True,text=True)
        if created.returncode:return False
        result=list_entries()
        num=entry(result)
    if not num:return False
    order=next((x.split(':',1)[1].strip().split(',') for x in result.stdout.splitlines()
                if x.startswith('BootOrder:')),[])
    if num in order:return True
    # Append only, keeping every existing boot option and its relative order.
    return bool(order and order[0]) and sp.run(['efibootmgr','--bootorder',','.join([*order,num])]).returncode==0


def clone():
    request=json.loads(PLAN.read_text())
    plan=request['destination']
    content=request['content']
    if isinstance(content,dict) and set(content)=={'roms','iptv'}:
        content={**content,'chrome':True,'wifi':True}  # Earlier confirmed plan.
    if isinstance(content,dict) and set(content)==set(OPTION_LABELS)-{'artcraft','remote'}:
        content={**content,'artcraft':True}  # Older plans copied the entire app library.
    if isinstance(content,dict) and set(content)==set(OPTION_LABELS)-{'remote'}:
        content={**content,'remote':True}  # Old plans copied this directory with the OS.
    validate_content(content)
    boot=boot_settings(plan,request.get('boot'))
    PLAN.unlink()
    if not valid_plan(plan,content): raise RuntimeError('Disco cambiato o in uso')
    verify_portable(plan,boot)
    if plan.get('upgrade'):
        from offline_update import update
        phase('Aggiornamento applicazioni PepisOs')
        with tempfile.TemporaryDirectory(dir=STATE) as folder:
            with mounted(plan['root'],Path(folder),'-o','nosuid,nodev,noexec') as dest:
                if output('findmnt','-no','UUID','-M',dest)!=plan['uuid']:raise ValueError('Disco cambiato')
                update(dest,plan['upgrade'])
                if boot['loader']:
                    with tempfile.TemporaryDirectory(dir=STATE) as folder_efi:
                        work=Path(folder_efi)
                        with mounted(plan['efi'],work/'esp','-o','nodev,nosuid,noexec') as esp:
                            install_loader(dest,esp,plan['uuid'],work,boot,shared=True)
        if boot['loader'] and not register_shared_loader(plan['disk'],plan['efi'],plan['uuid']):
            phase('Aggiornamento completato. GRUB disponibile in EFI/PepisOs-'+plan['uuid']+'/grubx64.efi.')
            return
        phase('Aggiornamento completato. Destinazione smontata.')
        return
    disk=plan['disk']
    root,efi=plan['root'],plan['efi']
    with tempfile.TemporaryDirectory(dir=STATE) as folder:
        work=Path(folder)
        if root and boot['loader']:
            # Check shared EFI space before modifying the donor.
            with mounted(efi,work/'check-esp','-o','ro') as esp:
                needed=8*1024**2
                if boot.get('replace_sha256'):needed+=(esp/'EFI/BOOT/BOOTX64.EFI').stat().st_size
                if shutil.disk_usage(esp).free<needed:raise ValueError('Spazio EFI insufficiente')
        if plan.get('resize'):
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
        phase('Formattazione della partizione di destinazione')
        run('mkfs.ext4','-F','-m','1','-L','PepisOs',root)
        record_partition_sizes(disk)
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
            # The menu and initramfs live on the root filesystem. Keep the ESP
            # outside the chroot so hooks cannot change other systems' boot files.
            configure(dest,uid,efi_uid)
            if boot['loader']:
                phase('Installazione e verifica del bootloader UEFI')
                with mounted(efi,work/'esp','-o','nodev,nosuid,noexec') as esp:
                    install_loader(dest,esp,uid,work,boot,shared=bool(plan['root']),allow_shared_directory=True)
        if plan['root'] and boot['loader'] and not register_shared_loader(disk,efi,uid):
            phase('Installazione completata. GRUB disponibile in EFI/PepisOs-'+uid+'/grubx64.efi.')
        elif boot['loader']:
            phase('Completato. Destinazione smontata. Puoi scollegarla e avviarla in modalità UEFI.')
        else:
            phase('Destinazione smontata. '+BOOT_WARNING)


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
        print(json.dumps(choices(dict.fromkeys(OPTION_LABELS,False)),ensure_ascii=False))
    elif mode=='copy':
        import ota_common
        with ota_common.locked(ota_common.GATE,exclusive=False), (STATE/'lock').open('w') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            try:
                clone()
                put(STATE/'success','1')
            except Exception as exc:
                phase('Installazione interrotta: '+str(exc))
                raise


if __name__=='__main__':
    main()

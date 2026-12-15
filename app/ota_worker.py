"""Verify signed Git tags; apply a complete application release on an idle appliance."""
from ota_common import launch_marker,NETWORK_RETRY,REPAIR_RETRY
from ota_common import local_open
import json
import os
import re
import shutil
import stat
import subprocess as sp
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from ota_common import APP,CONFIG,DATA,FILES,GATE,REPO,atomic,locked,read,snapshot,state,sync_dir,version

UNITS=['pepisos-dashboard.service','pepisos-controller.service']
CACHE=DATA/'release.git'
TRANSACTION=DATA/'transaction'
MARKER=TRANSACTION/'ready.json'
BOOT=Path('/proc/sys/kernel/random/boot_id')

def git(*args,timeout=90):
    env=dict(os.environ,GIT_TERMINAL_PROMPT='0',GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL='/dev/null',LC_ALL='C')
    return sp.check_output(['git','-c','gpg.format=ssh','-c','gpg.ssh.allowedSignersFile='+str(CONFIG/'allowed_signers'),
                            *map(str,args)],env=env,timeout=timeout,stderr=sp.PIPE)

class RepositoryUnavailable(Exception):
    pass

def remote_git(*args):
    try:return git(*args,timeout=1800 if 'fetch' in args else 90)
    except sp.TimeoutExpired as exc:raise RepositoryUnavailable() from exc
    except sp.CalledProcessError as exc:
        # Keep repository/authentication errors and malformed tags distinguishable
        # from network unavailability. Run git in the C locale (see git()).
        error=(exc.stderr or b'').lower()
        transient=(b'could not resolve',b'failed to connect',b'could not connect',b'network is unreachable',
                   b'connection timed out',b'connection reset',b'network is down',b'tls connection was non-properly terminated',
                   b'the requested url returned error: 5',b'http/2 stream',b'early eof',b'failure when receiving data')
        if any(reason in error for reason in transient):raise RepositoryUnavailable() from exc
        raise

def check():
    tags=remote_git('ls-remote','--tags','--refs',REPO).decode().splitlines()
    releases={}
    for line in tags:
        oid,ref=line.split()
        match=re.fullmatch(r'refs/tags/v([0-9]{1,5}\.[0-9]{1,5})',ref)
        if match and re.fullmatch('[a-f0-9]{40,64}',oid):
            releases[match[1]]=oid
    if not releases:raise ValueError('Nessuna release pubblicata')
    latest=max(releases,key=version)
    if not CACHE.exists():git('init','--bare',CACHE)
    tag='v'+latest
    remote_git('-C',CACHE,'fetch','--depth=1','--no-tags',REPO,'refs/tags/'+tag)
    oid=git('-C',CACHE,'rev-parse','FETCH_HEAD').decode().strip()
    if oid!=releases[latest]:raise ValueError('Release cambiata durante la verifica')
    git('-C',CACHE,'verify-tag',oid)
    header=git('-C',CACHE,'cat-file','tag',oid).split(b'\n\n',1)[0].splitlines()
    if ('tag '+tag).encode() not in header:raise ValueError('Nome release firmata errato')
    if git('-C',CACHE,'show',oid+':app/RELEASE').decode().strip()!=latest:raise ValueError('Versione incoerente')
    git('-C',CACHE,'update-ref','refs/pepisos/verified',oid)
    installed=(APP/'RELEASE').read_text().strip()
    available=latest if version(latest)>version(installed) else ''
    with state() as s:
        if s.get('available')!=available:
            s.update(manual=False,deadline=0,deferred_until=0,phase='available' if available else 'current')
        s.update(available=available,oid=oid,checked=int(time.time()),error='')

def get_json(path):
    with local_open('http://127.0.0.1'+path,timeout=3) as r:return json.load(r)

def idle():
    from voice import context
    if context()!='home':return False
    if any(launch_marker(app).exists() for app in ('retro','iptv','cast','browser')):return False
    for unit in ('pepisos-clone','pepisos-installer','pepisos-terminal'):
        if sp.run(['systemctl','is-active','--quiet',unit]).returncode==0:return False
    try:
        # The launcher pauses dashboard reporting in sub-apps. Treat stale frames as busy.
        ui=read(Path('/run/pepisos-ui.json'),{})
        if abs(time.time()-Path('/run/pepisos-ui.json').stat().st_mtime)>6 or ui.get('modal') not in (None,'ota','updating'):return False
        return not get_json('/api/ota/active')['busy']
    except (OSError,ValueError,KeyError):return False

def materialize(oid,folder):
    rows=git('-C',CACHE,'ls-tree','-r','-z',oid,'app/').split(b'\0')
    present=set()
    for row in filter(None,rows):
        meta,path=row.split(b'\t',1)
        mode,kind,blob=meta.split()
        name=path.decode().removeprefix('app/')
        if name not in FILES or kind!=b'blob' or mode not in (b'100644',b'100755'):
            raise ValueError('Contenuto applicativo non valido')
        data=git('-C',CACHE,'cat-file','blob',blob.decode())
        if len(data)>4*1024*1024:raise ValueError('File applicativo troppo grande')
        if APP.name=='corebook' and name!='offline_update.py' and Path(name).suffix in ('.py','.cfg','.html'):
            from offline_update import legacy_text
            data=legacy_text(data.decode()).encode()
        if name.endswith('.py'):compile(data,name,'exec')
        (folder/name).write_bytes(data)
        (folder/name).chmod(0o755 if name=='installer.py' else 0o644)
        present.add(name)
    if present!=set(FILES):raise ValueError('Pacchetto incompleto')

def copy_atomic(src,dst):
    if dst.is_symlink() or (dst.exists() and not dst.is_file()):raise ValueError('Destinazione non regolare')
    fd,name=tempfile.mkstemp(dir=dst.parent,prefix='.pepisos-update-')
    os.close(fd)
    try:
        shutil.copyfile(src,name)
        os.chmod(name,stat.S_IMODE(src.stat().st_mode))
        with open(name,'rb') as f:os.fsync(f.fileno())
        os.replace(name,dst)
    finally:Path(name).unlink(missing_ok=True)

def backup(app,transaction,files):
    if (transaction/'ready.json').exists():raise RuntimeError('Ripristino pendente')
    transaction.mkdir(mode=0o700,parents=True,exist_ok=True)
    absent=[]
    for name in files:
        p=app/name
        if p.is_symlink():raise ValueError('File applicativo simbolico')
        if p.exists():copy_atomic(p,transaction/name)
        else:absent.append(name)
    atomic(transaction/'ready.json',{'files':list(files),'absent':absent})

def restore(app,transaction):
    record=read(transaction/'ready.json',None)
    if not record:return
    if (transaction/'system.json').exists():
        from offline_update import restore_system
        restore_system(app.parent.parent,transaction)
    for name in record['files']:
        if name not in FILES:raise ValueError('Backup non valido')
        if name in record['absent']:(app/name).unlink(missing_ok=True)
        else:copy_atomic(transaction/name,app/name)
    sync_dir(app)
    finish(transaction)

def finish(transaction):
    (transaction/'ready.json').unlink(missing_ok=True)
    sync_dir(transaction)
    shutil.rmtree(transaction)

def healthy(release):
    previous=None
    for _ in range(25):
        try:
            frame=Path('/run/pepisos-render.json').stat().st_mtime_ns
            if get_json('/api/version')['release']==release and previous is not None and frame!=previous:
                if (APP/'remote_desktop.py').is_file() and version(release)>=(3,5):
                    sp.run(['systemd-run','--quiet','--wait','--collect','-p','User=dietpi',
                            '-p','SupplementaryGroups=video','-p','RuntimeDirectory=pepisos-remote-check',
                            '-E','XDG_RUNTIME_DIR=/run/pepisos-remote-check','-E','GDK_BACKEND=wayland',
                            '/usr/bin/python3',str(APP/'remote_desktop.py'),'--check-display'],check=True,timeout=25)
                return
            previous=frame
        except (OSError,ValueError,KeyError):pass
        time.sleep(1)
    raise RuntimeError('Verifica di console e web fallita')

def capsule_from_tag(oid,release,stage):
    import tarfile
    from offline_update import save_capsule
    git('-C',CACHE,'verify-tag',oid)
    tag_header=git('-C',CACHE,'cat-file','tag',oid).split(b'\n\n',1)[0].splitlines()
    if ('tag v'+release).encode() not in tag_header:raise ValueError('Tag diverso dalla release richiesta')
    if git('-C',CACHE,'show',oid+':app/RELEASE').decode().strip()!=release:
        raise ValueError('Inventario richiesto per una release diversa')
    metadata = json.loads(git('-C', CACHE, 'show', oid + ':system-release/manifest.json')) if git('-C', CACHE, 'ls-tree', oid, 'system-release') else {}
    expected = metadata.get('full_manifest_sha256')
    if expected:
        import hashlib
        if not re.fullmatch('[a-f0-9]{64}', expected):
            raise ValueError('Impronta inventario non valida')
        full_tag = 'system-v' + release
        ref = 'refs/pepisos/system/' + release
        remote_git('-C', CACHE, 'fetch', '--depth=1', '--no-tags', REPO, '+refs/tags/' + full_tag + ':' + ref)
        oid = git('-C', CACHE, 'rev-parse', ref).decode().strip()
        git('-C', CACHE, 'verify-tag', oid)
        header = git('-C', CACHE, 'cat-file', 'tag', oid).split(b'\n\n', 1)[0].splitlines()
        manifest = git('-C', CACHE, 'show', oid + ':system-release/manifest.json')
        if ('tag ' + full_tag).encode() not in header or hashlib.sha256(manifest).hexdigest() != expected:
            raise ValueError('Firma o impronta dell’inventario di sistema non corrispondente')
    target=stage/'system-release'
    if git('-C',CACHE,'ls-tree',oid,'system-release'):
        archive=stage/'managed.tar'
        git('-C',CACHE,'archive','--format=tar','--output='+str(archive),oid,'system-release')
        with tarfile.open(archive) as tar:
            for member in tar:
                if member.isdir():continue
                if not member.isfile() or not re.fullmatch(r'system-release/(manifest\.json|objects/[0-9a-f]{64})',member.name):
                    raise ValueError('Formato archivio di sistema non valido')
                dest=stage/member.name
                dest.parent.mkdir(parents=True,exist_ok=True)
                with tar.extractfile(member) as stream,dest.open('xb') as out:shutil.copyfileobj(stream,out)
        archive.unlink()
        return save_capsule(target,Path('/'),release)
    if version(release)>version('3.1'):raise ValueError('Release priva del relativo inventario di sistema')
    return None


def reconcile_installed():
    # Also runs after a pre-manifest updater installs the new worker.
    from offline_update import system_capsule,provision_system
    if APP.name!='pepisos':return
    release=(APP/'RELEASE').read_text().strip()
    payload=system_capsule(Path('/'),release)
    ready=read(DATA/'system-ready.json',{})
    configured=ready.get('release')==release
    if configured and payload.name.endswith('-full'):
        import hashlib
        manifest = payload / 'manifest.json'
        configured = manifest.is_file() and ready.get('manifest') == hashlib.sha256(manifest.read_bytes()).hexdigest()
    pending=(DATA/'system-pending').is_file()
    unit=Path('/etc/systemd/system/pepisos-mdns-alias.service')
    if configured and (payload/'manifest.json').is_file() and not pending and unit.is_file() and (unit.parent/'multi-user.target.wants'/unit.name).is_file():
        REPAIR_RETRY.unlink(missing_ok=True);return
    if version(release)<=version('3.1') and not (configured or pending):
        REPAIR_RETRY.unlink(missing_ok=True);return
    atomic(REPAIR_RETRY,time.monotonic()+300)
    retry=Path('/run/pepisos-system-repair-attempt')
    if retry.exists() and time.time()-retry.stat().st_mtime<300:return
    if not idle():
        atomic(REPAIR_RETRY,time.monotonic()+5);return
    with locked(GATE,wait=False):
        retry.touch()
        if not payload.is_dir():
            # A later network check can advance the verified ref past this installation.
            try:oid=git('-C',CACHE,'rev-parse','refs/pepisos/verified').decode().strip()
            except sp.CalledProcessError:oid=''
            if not oid or git('-C',CACHE,'show',oid+':app/RELEASE').decode().strip()!=release:
                if not CACHE.exists():git('init','--bare',CACHE)
                remote_git('-C',CACHE,'fetch','--depth=1','--no-tags',REPO,'refs/tags/v'+release)
                oid=git('-C',CACHE,'rev-parse','FETCH_HEAD').decode().strip()
            with tempfile.TemporaryDirectory(dir=DATA) as stage:
                payload=capsule_from_tag(oid,release,Path(stage))
        if payload:
            progress(55,'Completamento dei componenti di sistema')
            provision_system(Path('/'),payload,release)
            (DATA/'system-pending').unlink(missing_ok=True)
            retry.unlink(missing_ok=True);REPAIR_RETRY.unlink(missing_ok=True)
            with state() as current:
                if current.get('phase') in ('error','installing'):current.update(phase='current',error='',progress=100,stage='')


def progress(percent,stage):
    with state() as s:s.update(phase='installing',progress=percent,stage=stage)

def install(s,folder):
    # Readers that launch applications or start uploads share this lock.
    with locked(GATE,wait=False):
        if not idle():return False
        with state() as current:
            if current.get('available')!=s['available'] or not due(current):return False
            current.update(phase='installing',deadline=0,progress=8,stage='Verifica e download del sistema')
        payload=capsule_from_tag(s['oid'],s['available'],folder)
        files=[n for n in FILES if n!='RELEASE']+['RELEASE']
        progress(32,'Preparazione del ripristino')
        backup(APP,TRANSACTION,files)
        try:
            if payload and APP.name=='pepisos':
                from offline_update import provision_system
                progress(45,'Installazione dei componenti di sistema')
                provision_system(Path('/'),payload,s['available'],TRANSACTION)
            progress(75,'Aggiornamento della console')
            # Keep the existing console visible while replacing the files it loaded.
            for name in files:copy_atomic(folder/name,APP/name)
            sync_dir(APP)
            progress(88,'Riavvio della console e del Telegrafo')
            if (APP/'ota_display.py').exists():
                sp.run(['systemd-run','--quiet','--collect','--unit=pepisos-update-display',
                        '/usr/bin/python3',str(APP/'ota_display.py')],check=False)
            sp.run(['systemctl','restart',*reversed(UNITS)],check=True)
            progress(94,'Verifica della console e del desktop remoto')
            healthy(s['available'])
            finish(TRANSACTION)
        except Exception:
            sp.run(['systemctl','stop',*UNITS])
            restore(APP,TRANSACTION)
            sp.run(['systemctl','start',*reversed(UNITS)],check=True)
            raise
        return True

def due(s):
    return s.get('manual') or (s.get('auto') and 0<s.get('deadline',0)<=time.time()
                              and s.get('deferred_until',0)<=time.time())

def retire_gparted(root=Path('/')):
    """Remove only the packaged rescue entry, keeping other GRUB entries intact."""
    from offline_update import inside
    hook=inside(root,'etc/grub.d/12_pepisos_gparted')
    iso=inside(root,'boot/live/gparted.iso')
    if not hook.exists() and not iso.exists():return
    cfg=inside(root,'boot/grub/grub.cfg')
    text=cfg.read_text()
    marker='/etc/grub.d/12_pepisos_gparted'
    clean=re.sub(r'^### BEGIN '+re.escape(marker)+r' ###\n.*?^### END '+re.escape(marker)+r' ###\n','',text,flags=re.M|re.S)
    if 'gparted.iso' in clean or 'pepisos-gparted' in clean:
        raise ValueError('Configurazione GRUB personalizzata: verificare GParted Live')
    if clean!=text:
        if 'menuentry ' not in clean or 'initrd' not in clean:raise ValueError('Menu GRUB incompleto')
        with tempfile.TemporaryDirectory(dir=cfg.parent) as tmp:
            candidate=Path(tmp)/'grub.cfg'
            candidate.write_text(clean)
            shutil.copymode(cfg,candidate)
            sp.run(['grub-script-check',candidate],check=True)
            copy_atomic(candidate,cfg)
            sync_dir(cfg.parent)
    hook.unlink(missing_ok=True)
    iso.unlink(missing_ok=True)


def process():
    # Also covers an upgrade performed by a previous-generation updater.
    boot_marker=Path('/run/pepisos-boot-display-configured')
    if not boot_marker.exists():
        from offline_update import configure_boot_display
        with locked(GATE,wait=False):configure_boot_display(Path('/'))
        boot_marker.touch()
    if Path('/etc/grub.d/12_pepisos_gparted').exists() or Path('/boot/live/gparted.iso').exists():
        with locked(GATE,wait=False):retire_gparted()
    reconcile_installed()
    s=snapshot()
    if not s.get('available'):
        if APP.name=='corebook':
            from offline_update import migrate_installed_layout
            if not migrate_installed_layout():atomic(REPAIR_RETRY,time.monotonic()+30)
        return
    if version(s['available'])<=version((APP/'RELEASE').read_text().strip()):
        with state() as current:current.update(available='',phase='current',manual=False,deadline=0)
        return
    if not s.get('manual') and (not s.get('auto') or s.get('deferred_until',0)>time.time()):return
    free=idle()
    with state() as s:
        if not s.get('manual'):
            if not s.get('auto') or s.get('deferred_until',0)>time.time():return
            if not free:
                s.update(deadline=0,phase='waiting')
                return
            if not s.get('deadline') or s.get('boot')!=BOOT.read_text().strip():
                s.update(deadline=time.time()+60,boot=BOOT.read_text().strip(),phase='countdown')
                return
        if not free:
            s.update(phase='waiting')
            return
        if not due(s):return
    with tempfile.TemporaryDirectory(dir=DATA) as d:
        git('-C',CACHE,'verify-tag',s['oid'])
        materialize(s['oid'],Path(d))
        try:done=install(s,Path(d))
        except BlockingIOError:return
    if done:
        with state() as current:current.update(available='',phase='installed',progress=100,stage='',manual=False,deadline=0,error='')


def network_ready():
    for args in (('route','get','1.1.1.1'),('-6','route','get','2606:4700:4700::1111')):
        if sp.run(['ip',*args],stdout=sp.DEVNULL,stderr=sp.DEVNULL).returncode==0:return True
    return False

def defer_network_check():
    retry=read(NETWORK_RETRY,{})
    delay=min(900,max(30,retry.get('delay',0)*2))
    atomic(NETWORK_RETRY,dict(delay=delay,after=time.monotonic()+delay))
    with state() as s:s.update(checking=False,network_pending=True,error='')
    print('Controllo OTA in attesa della rete',flush=True)

def repair():
    with locked(GATE,wait=False):
        if MARKER.exists():
            sp.run(['systemctl','stop',*UNITS],check=True)
            try:restore(APP,TRANSACTION)
            finally:sp.run(['systemctl','start',*reversed(UNITS)],check=True)
        elif TRANSACTION.exists():
            shutil.rmtree(TRANSACTION)
        # Discard only the downloadable cache; the worker lock covers all git writers.
        if CACHE.exists():shutil.rmtree(CACHE)
        for marker in (NETWORK_RETRY,REPAIR_RETRY,Path('/run/pepisos-system-repair-attempt')):
            marker.unlink(missing_ok=True)
        with state() as s:
            s.update(available='',oid='',manual=False,deadline=0,phase='current',
                     error='',checking=False,deferred_until=0,progress=0,stage='')
    sp.run(['systemctl','start','--no-block','pepisos-ota-check.service'],check=True)

def main(mode):
    DATA.mkdir(mode=0o700,parents=True,exist_ok=True)
    with locked(DATA/'worker.lock',wait=mode in ('check','recover')):
        if mode=='repair':return repair()
        if mode=='recover':
            if MARKER.exists():
                restore(APP,TRANSACTION)
                with state() as s:s.update(phase='error',error='Aggiornamento interrotto: versione precedente ripristinata.',manual=False,deadline=0,deferred_until=time.time()+86400)
            elif snapshot().get('phase')=='installing':
                with state() as s:s.update(phase='error',manual=False,deadline=0,error='Aggiornamento interrotto. Apri Sistema → Aggiornamenti.')
            return
        if mode=='process' and NETWORK_RETRY.exists():
            if time.monotonic()>=read(NETWORK_RETRY,{}).get('after',0):
                if network_ready():sp.run(['systemctl','start','--no-block','pepisos-ota-network.service'],check=True)
                else:defer_network_check()
        if mode in ('network','check'):
            if mode=='network':
                stamp=Path('/run/pepisos-ota-network')
                if not NETWORK_RETRY.exists() and stamp.exists() and 0<=time.time()-stamp.stat().st_mtime<120:return
            if not network_ready():
                defer_network_check()
                return
            with state() as s:s.update(checking=True)
            try:
                check()
                Path('/run/pepisos-ota-network').touch()
                NETWORK_RETRY.unlink(missing_ok=True)
                with state() as s:s.update(network_pending=False)
            except RepositoryUnavailable:
                defer_network_check()
                return
            finally:
                with state() as s:s.update(checking=False)
        process()

if __name__=='__main__':
    mode=sys.argv[1]
    try:main(mode)
    except BlockingIOError:
        if mode=='process':atomic(REPAIR_RETRY,time.monotonic()+5)
    except Exception as exc:
        print(type(exc).__name__,str(exc),flush=True)
        with state() as s:
            if mode in ('network','check'):
                NETWORK_RETRY.unlink(missing_ok=True)
                s.update(network_pending=False,error='Verifica GitHub non riuscita. Riprova quando la rete è disponibile.')
            else:
                s.update(error='Aggiornamento non completato. Verifica il registro del servizio.',phase='error',
                         manual=False,deadline=0,deferred_until=time.time()+86400)
        raise

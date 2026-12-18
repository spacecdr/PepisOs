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
    return sp.check_output(['git','-c','http.lowSpeedLimit=1','-c','http.lowSpeedTime=30','-c','gpg.format=ssh','-c','gpg.ssh.allowedSignersFile='+str(CONFIG/'allowed_signers'),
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
        transient=(b'operation too slow',b'could not resolve',b'failed to connect',b'could not connect',b'network is unreachable',
                   b'connection timed out',b'connection reset',b'network is down',b'tls connection was non-properly terminated',
                   b'the requested url returned error: 5',b'http/2 stream',b'early eof',b'failure when receiving data')
        if any(reason in error for reason in transient):raise RepositoryUnavailable() from exc
        raise

def cache_in_use(cache, lock_info):
    """Also catch Git children that outlived their 2.7 OTA worker."""
    for process in Path('/proc').iterdir():
        if not process.name.isdecimal():
            continue
        try:
            # Git can close shallow.lock before committing its rename.
            name = (process / 'comm').read_text(errors='replace').strip()
            if name == 'git' or name.startswith('git-'):
                cwd = (process / 'cwd').resolve(strict=True)
                if cwd == cache or cache in cwd.parents:
                    return True
                env = (process / 'environ').read_bytes().split(b'\0')
                args = (process / 'cmdline').read_bytes().split(b'\0')
                for value in [*args, *env]:
                    if value.startswith((b'--git-dir=', b'GIT_DIR=')):
                        if (cwd / os.fsdecode(value.split(b'=', 1)[1])).resolve() == cache:
                            return True
                    elif value == os.fsencode(cache):
                        return True
            for fd in (process / 'fd').iterdir():
                try:
                    if os.path.samestat(fd.stat(), lock_info):
                        return True
                except FileNotFoundError:
                    continue
        except (FileNotFoundError, ProcessLookupError):
            continue
    return False


def recover_shallow_lock(cache):
    # All appliance OTA writers take worker.lock before entering this function.
    lock = cache / 'shallow.lock'
    try:
        info = lock.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISREG(info.st_mode):
        raise RuntimeError('Il lock Git non è un file regolare: ' + str(lock))
    if cache_in_use(cache.resolve(), info):
        raise RuntimeError('Git sta usando la cache OTA. Attendi che finisca e rilancia lo stesso comando.')
    try:
        current = lock.lstat()
    except FileNotFoundError:
        return
    if not os.path.samestat(current, info) or current.st_ctime_ns != info.st_ctime_ns:
        raise RuntimeError('Il lock Git è cambiato. Rilancia il comando al termine del download in corso.')
    lock.unlink()
    print('Rimosso il lock residuo del download OTA precedente.', flush=True)


def ensure_cache():
    recover_shallow_lock(CACHE)
    if not CACHE.exists():git('init','--bare',CACHE)


def eligible(target):
    installed=(APP/'RELEASE').read_text().strip()
    return (version(target)>version(installed) or
            (target==installed and read(DATA/'development.json',None)==installed))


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
    if not eligible(latest):
        with state() as s:
            s.update(manual=False,deadline=0,available='',oid='',checked=int(time.time()),error='',phase='current')
        return
    ensure_cache()
    tag='v'+latest
    remote_git('-C',CACHE,'fetch','--depth=1','--no-tags',REPO,'refs/tags/'+tag)
    oid=git('-C',CACHE,'rev-parse','FETCH_HEAD').decode().strip()
    if oid!=releases[latest]:raise ValueError('Release cambiata durante la verifica')
    git('-C',CACHE,'verify-tag',oid)
    header=git('-C',CACHE,'cat-file','tag',oid).split(b'\n\n',1)[0].splitlines()
    if ('tag '+tag).encode() not in header:raise ValueError('Nome release firmata errato')
    if git('-C',CACHE,'show',oid+':app/RELEASE').decode().strip()!=latest:raise ValueError('Versione incoerente')
    git('-C',CACHE,'update-ref','refs/pepisos/verified',oid)
    available=latest
    with state() as s:
        if s.get('available')!=available:
            s.update(manual=False,deadline=0,deferred_until=0,phase='available' if available else 'current')
        s.update(available=available,oid=oid,checked=int(time.time()),error='')

def get_json(path):
    with local_open('http://127.0.0.1'+path,timeout=3) as r:return json.load(r)

def waiting_reason():
    from voice import context
    if context()!='home' or any(launch_marker(app).exists() for app in ('retro','iptv','cast','browser')):
        return 'Chiudi l’app aperta per avviare l’aggiornamento'
    for unit in ('pepisos-clone','pepisos-installer','pepisos-terminal'):
        if sp.run(['systemctl','is-active','--quiet',unit]).returncode==0:
            return 'Chiudi il terminale' if unit=='pepisos-terminal' else 'Installatore in uso'
    try:
        path=Path('/run/pepisos-ui.json')
        ui=read(path,{})
        if abs(time.time()-path.stat().st_mtime)>6:return 'Avvio della schermata principale'
        if ui.get('modal') not in (None,'ota','updating'):return 'Chiudi la finestra aperta sulla console'
        if get_json('/api/ota/active')['busy']:return 'Completamento delle operazioni di rete o di importazione'
    except (OSError,ValueError,KeyError):return 'Collegamento al Telegrafo'
    return ''


def idle():
    return not waiting_reason()


def maintenance_idle():
    # A missing dashboard/controller must not block its own repair forever.
    try:reason=waiting_reason()
    except ImportError:reason='Collegamento al Telegrafo'
    if not reason:return True
    if reason not in ('Avvio della schermata principale','Collegamento al Telegrafo'):return False
    for unit in UNITS:
        result=sp.run(['systemctl','show','-p','ActiveState','--value',unit],capture_output=True,text=True)
        if result.stdout.strip() in ('inactive','failed'):return True
    return False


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
    if transaction.exists():shutil.rmtree(transaction)
    transaction.mkdir(mode=0o700,parents=True,exist_ok=True)
    absent=[]
    for name in files:
        p=app/name
        if p.is_symlink():raise ValueError('File applicativo simbolico')
        if p.exists():copy_atomic(p,transaction/name)
        else:absent.append(name)
    journal=app.parent.parent/'var/lib'/app.name/'ota'
    metadata={}
    for name in ('system-ready.json','development.json','system-pending'):
        p=journal/name
        metadata[name]=p.read_text() if p.is_file() else None
    atomic(transaction/'ready.json',{'files':list(files),'absent':absent,'metadata':metadata})
    sync_dir(transaction.parent)

def restore(app,transaction):
    if (transaction/'committed.json').exists():raise RuntimeError('Aggiornamento già completato')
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
    journal=app.parent.parent/'var/lib'/app.name/'ota'
    for name in ('system-ready.json','development.json','system-pending'):
        if name not in record.get('metadata',{}):continue
        value=record['metadata'][name]
        if value is None:(journal/name).unlink(missing_ok=True)
        else:
            journal.mkdir(mode=0o700,parents=True,exist_ok=True)
            if name=='system-pending':(journal/name).touch()
            else:atomic(journal/name,json.loads(value))
    if journal.exists():sync_dir(journal)
    finish(transaction)

def finish(transaction):
    (transaction/'ready.json').unlink(missing_ok=True)
    sync_dir(transaction)
    shutil.rmtree(transaction,ignore_errors=True)

def verify_portal(release):
    # A cached version number alone also responds after loss of the USB disk.
    if get_json('/api/version').get('release')!=release:raise ValueError('Versione inattesa')
    status=get_json('/api/status')
    if (status.get('release')!=release or not status.get('mode') or
        not isinstance(status.get('ota'),dict) or type(status.get('internet')) is not bool):
        raise ValueError('Stato del Telegrafo incompleto')
    for url,mime,marker in (('/','text/html',b'id="settings-tabs"'),
                            ('/language.js','application/javascript',b'/api/language'),
                            ('/switches.css','text/css',b'role="switch"')):
        with local_open('http://127.0.0.1'+url,timeout=3) as response:
            if response.headers.get_content_type()!=mime or marker not in response.read(2*1024*1024):
                raise ValueError('Risorsa del Telegrafo non disponibile: '+url)


def healthy(release):
    previous=None
    for _ in range(25):
        try:
            report=read(Path('/run/pepisos-render.json'),{})
            frame=(report.get('pid'), report.get('presented_frames',0))
            if frame[1]>0 and previous is not None and frame[0]==previous[0] and frame[1]>previous[1]:
                verify_portal(release)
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


def retry_failed_checks():
    # A previous client may have failed at boot without a route. Queue only
    # failed check jobs, never clear unrelated failures or block on worker.lock.
    for job in ('network','check'):
        unit='pepisos-ota-'+job+'.service'
        if sp.run(['systemctl','is-failed','--quiet',unit]).returncode==0:
            sp.run(['systemctl','start','--no-block',unit],check=True,timeout=5)


def mark_ready(payload,release):
    import hashlib
    retry_failed_checks()
    atomic(DATA/'system-ready.json',dict(release=release,checks=2,
           manifest=hashlib.sha256((payload/'manifest.json').read_bytes()).hexdigest()))
    (DATA/'system-pending').unlink(missing_ok=True)
    REPAIR_RETRY.unlink(missing_ok=True)


def prune_completed(payload,release):
    """Worker lock held. Only remove recognised, superseded OTA material."""
    if MARKER.exists() or not (payload/'manifest.json').is_file():return
    for folder in payload.parent.iterdir():
        match=re.fullmatch(r'([0-9]{1,5}\.[0-9]{1,5})(-dev|-full)?',folder.name)
        if not match or folder==payload or folder.is_symlink() or not folder.is_dir():continue
        old=match[1]
        if version(old)>version(release):continue
        if old==release and (match[2]!='-dev' or read(DATA/'development.json',None)==release):continue
        manifest=folder/'manifest.json'
        if not manifest.is_file() or manifest.is_symlink():continue
        if {p.name for p in folder.iterdir()}-{'manifest.json','objects'}:continue
        doc=read(manifest,{})
        if doc.get('format')!=1 or doc.get('release')!=old or not doc.get('files'):continue
        objects=folder/'objects'
        if objects.is_symlink() or not objects.is_dir():continue
        hashes={entry.get('hash') for entry in doc['files'].values()}
        if any(f.name not in hashes or f.is_symlink() or not f.is_file() for f in objects.iterdir()):continue
        shutil.rmtree(folder)
    if (CACHE.is_dir() and not CACHE.is_symlink() and (CACHE/'HEAD').is_file()
            and not snapshot().get('available') and not cache_in_use(CACHE.resolve(),CACHE.stat())):
        shutil.rmtree(CACHE)


def maintenance_cleanup(payload,release):
    try:prune_completed(payload,release)
    except (OSError,ValueError,TypeError,AttributeError) as exc:
        print('Pulizia OTA rinviata:',exc,flush=True)


def commit_update(payload,release,*,installing):
    progress(97,'Conferma dei controlli e sincronizzazione')
    if payload:
        mark_ready(payload,release)
        if installing:(DATA/'development.json').unlink(missing_ok=True)
    # Persist files and readiness before committing. A crash before the durable
    # decision restores the in-flight changes, after it only finalises status.
    os.sync()
    atomic(TRANSACTION/'committed.json',dict(release=release,installing=installing))
    complete_status()
    if payload:maintenance_cleanup(payload,release)


def complete_status():
    record=read(TRANSACTION/'committed.json',None)
    if not record:return False
    if (APP/'RELEASE').read_text().strip()!=record['release']:
        raise RuntimeError('Stato finale OTA incoerente')
    with state() as current:
        if record['installing']:
            current.update(available='',oid='',phase='installed',manual=False,deadline=0,deferred_until=0)
        else:current.update(phase='available' if current.get('available') else 'current')
        current.update(error='',progress=100,stage='',checking=False)
    finish(TRANSACTION)
    return True


def aligned(root,payload,release):
    from offline_update import repair_system,missing_packages,system_manifest
    try:
        repair_system(root,payload,release,verify=True)
        return not missing_packages(system_manifest(payload,release))
    except (ValueError,OSError) as exc:
        print('Verifica OTA:',exc,flush=True)
        return False


def reconcile_installed():
    # Earlier clients may have installed only FILES, or marked ready before testing.
    import hashlib
    from offline_update import system_capsule,provision_system,missing_packages,system_manifest,prepare_packages
    if APP.name!='pepisos':return
    release=(APP/'RELEASE').read_text().strip()
    payload=system_capsule(Path('/'),release)
    ready=read(DATA/'system-ready.json',{})
    manifest=payload/'manifest.json'
    pending=DATA/'system-pending'
    if (ready.get('release')==release and ready.get('checks')==2 and manifest.is_file()
        and ready.get('manifest')==hashlib.sha256(manifest.read_bytes()).hexdigest()
        and not pending.exists()):
        # Health metadata is not proof of the contents still on disk.
        audit=Path('/run/pepisos-ota-verified')
        if audit.exists() and 0<=time.time()-audit.stat().st_mtime<3*3600:
            REPAIR_RETRY.unlink(missing_ok=True)
            return
        if aligned(Path('/'),payload,release):
            audit.touch()
            REPAIR_RETRY.unlink(missing_ok=True)
            maintenance_cleanup(payload,release)
            return
        pending.touch()
    if version(release)<=version('3.1') and not pending.exists():return
    retry=Path('/run/pepisos-system-repair-attempt')
    if retry.exists() and time.time()-retry.stat().st_mtime<300:
        atomic(REPAIR_RETRY,time.monotonic()+300)
        return False
    if not maintenance_idle():
        atomic(REPAIR_RETRY,time.monotonic()+10)
        return False
    if not manifest.is_file() and not network_ready():
        defer_network_check()
        atomic(REPAIR_RETRY,time.monotonic()+60)
        return False
    with locked(GATE,wait=False):
        if not maintenance_idle():
            atomic(REPAIR_RETRY,time.monotonic()+10)
            return False
        progress(5,'Controllo dei componenti installati')
        retry.touch()
        atomic(REPAIR_RETRY,time.monotonic()+310)
        if not manifest.is_file():
            progress(12,'Download e verifica del sistema')
            ensure_cache()
            remote_git('-C',CACHE,'fetch','--depth=1','--no-tags',REPO,'refs/tags/v'+release)
            oid=git('-C',CACHE,'rev-parse','FETCH_HEAD').decode().strip()
            with tempfile.TemporaryDirectory(dir=DATA) as stage:
                payload=capsule_from_tag(oid,release,Path(stage))
        progress(22,'Verifica dei pacchetti e dei driver')
        missing=missing_packages(system_manifest(payload,release))
        if missing:
            if not network_ready():
                retry.unlink(missing_ok=True)
                defer_network_check()
                return False
            progress(28,'Download dei pacchetti mancanti')
            prepare_packages(missing)
        progress(35,'Preparazione del ripristino')
        backup(APP,TRANSACTION,[])
        try:
            progress(40,'Installazione dei componenti mancanti')
            changes=provision_system(Path('/'),payload,release,TRANSACTION,packages_prepared=True,progress=progress)
            if changes or missing or not idle():
                restart_console()
            progress(94,'Verifica di console, Telegrafo e desktop remoto')
            healthy(release)
            commit_update(payload,release,installing=False)
        except Exception:
            if MARKER.exists() and not (TRANSACTION/'committed.json').exists():
                restore(APP,TRANSACTION)
                sp.run(['systemctl','restart',*reversed(UNITS)],check=False)
            raise
        retry.unlink(missing_ok=True)


def restart_console():
    progress(88,'Riavvio della console e del Telegrafo')
    if (APP/'ota_display.py').exists():
        sp.run(['systemd-run','--quiet','--collect','--unit=pepisos-update-display',
                '/usr/bin/python3',str(APP/'ota_display.py')],check=False)
    sp.run(['systemctl','restart',*reversed(UNITS)],check=True)


def progress(percent,stage):
    with state() as s:s.update(phase='installing',progress=percent,stage=stage)

def install(s,folder):
    with locked(GATE,wait=False):
        if not eligible(s['available']):raise ValueError('Aggiornamento a una versione precedente o già installata')
        if not idle():return False
        with state() as current:
            if current.get('available')!=s['available'] or not due(current):return False
            current.update(phase='installing',deadline=0,progress=4,stage='Verifica della firma e della versione')
        git('-C',CACHE,'verify-tag',s['oid'])
        materialize(s['oid'],folder)
        if (folder/'RELEASE').read_text().strip()!=s['available']:raise ValueError('Release inattesa')
        progress(10,'Download e verifica dei componenti di sistema')
        payload=capsule_from_tag(s['oid'],s['available'],folder)
        if payload and APP.name=='pepisos':
            from offline_update import missing_packages,system_manifest,prepare_packages
            progress(22,'Verifica dei pacchetti e dei driver')
            missing=missing_packages(system_manifest(payload,s['available']))
            if missing:
                progress(26,'Download dei pacchetti mancanti')
                prepare_packages(missing)
        files=[n for n in FILES if n!='RELEASE']+['RELEASE']
        progress(32,'Preparazione del ripristino')
        backup(APP,TRANSACTION,files)
        try:
            if payload and APP.name=='pepisos':
                from offline_update import provision_system
                progress(45,'Installazione dei componenti di sistema')
                provision_system(Path('/'),payload,s['available'],TRANSACTION,packages_prepared=True,progress=progress)
            progress(75,'Aggiornamento della console')
            # Keep the existing console visible while replacing the files it loaded.
            for name in files:copy_atomic(folder/name,APP/name)
            sync_dir(APP)
            if payload and APP.name=='pepisos':
                from offline_update import repair_system
                progress(81,'Verifica del sistema e della console installata')
                repair_system(Path('/'),payload,s['available'],verify=True)
            restart_console()
            progress(94,'Verifica di console, Telegrafo e desktop remoto')
            healthy(s['available'])
            commit_update(payload,s['available'],installing=True)
        except Exception:
            if not MARKER.exists() or (TRANSACTION/'committed.json').exists():raise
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
    if APP.name=='corebook':
        from offline_update import migrate_installed_layout
        if not migrate_installed_layout():atomic(REPAIR_RETRY,time.monotonic()+30)
        else:atomic(REPAIR_RETRY,time.monotonic()+3)
        return
    s=snapshot()
    # A newer requested release supersedes any missing intermediate inventory.
    if not (s.get('available') and eligible(s['available'])
            and (s.get('manual') or s.get('auto'))):
        if reconcile_installed() is False:return
    s=snapshot()
    if not s.get('available'):return
    if not eligible(s['available']):
        with state() as current:current.update(available='',phase='current',manual=False,deadline=0)
        return
    if not s.get('manual') and (not s.get('auto') or s.get('deferred_until',0)>time.time()):return
    if s.get('network_pending') and NETWORK_RETRY.exists():return
    free=idle()
    reason='' if free else waiting_reason()
    with state() as s:
        if not s.get('manual'):
            if not s.get('auto') or s.get('deferred_until',0)>time.time():return
            if not free:
                s.update(deadline=0,phase='waiting',stage=reason)
                return
            if not s.get('deadline') or s.get('boot')!=BOOT.read_text().strip():
                s.update(deadline=time.time()+60,boot=BOOT.read_text().strip(),phase='countdown')
                return
        if not free:
            s.update(phase='waiting',stage=reason)
            return
        if not due(s):return
    if not network_ready():
        defer_network_check()
        return
    with tempfile.TemporaryDirectory(dir=DATA) as d:
        try:install(s,Path(d))
        except BlockingIOError:
            if snapshot().get('phase')=='installing':raise RuntimeError('Operazione di sistema occupata')
            return


def network_ready():
    for args in (('route','get','1.1.1.1'),('-6','route','get','2606:4700:4700::1111')):
        if sp.run(['ip',*args],stdout=sp.DEVNULL,stderr=sp.DEVNULL).returncode==0:return True
    return False

def defer_network_check():
    retry=read(NETWORK_RETRY,{})
    delay=min(900,max(30,retry.get('delay',0)*2))
    atomic(NETWORK_RETRY,dict(delay=delay,after=time.monotonic()+delay))
    with state() as s:
        if s.get('phase')=='installing':
            s.update(phase='waiting',stage='In attesa della rete',progress=0,deadline=0)
        s.update(checking=False,network_pending=True,error='')
    print('Controllo OTA in attesa della rete',flush=True)

def repair():
    with locked(GATE,wait=False):
        if complete_status():return
        if MARKER.exists():
            sp.run(['systemctl','stop',*UNITS],check=True)
            try:restore(APP,TRANSACTION)
            finally:sp.run(['systemctl','start',*reversed(UNITS)],check=True)
        elif TRANSACTION.exists():
            shutil.rmtree(TRANSACTION)
        (DATA/'system-pending').touch()
        atomic(REPAIR_RETRY,time.monotonic()+5)
        # Discard only the downloadable cache; the worker lock covers all git writers.
        recover_shallow_lock(CACHE)
        if CACHE.exists() and not cache_in_use(CACHE.resolve(),CACHE.stat()):shutil.rmtree(CACHE)
        for marker in (NETWORK_RETRY,Path('/run/pepisos-system-repair-attempt')):
            marker.unlink(missing_ok=True)
        with state() as s:
            s.update(available='',oid='',manual=False,deadline=0,phase='current',
                     error='',checking=False,deferred_until=0,progress=0,stage='')
    sp.run(['systemctl','start','--no-block','pepisos-ota-check.service'],check=True)

def main(mode):
    DATA.mkdir(mode=0o700,parents=True,exist_ok=True)
    with locked(DATA/'worker.lock',wait=mode in ('network','check','recover')):
        if (TRANSACTION/'committed.json').exists():
            complete_status()
            if mode in ('recover','repair'):return
        if mode not in ('recover','repair') and MARKER.exists():
            raise RuntimeError('Aggiornamento interrotto. Esegui Ripristina aggiornamenti.')
        if mode=='repair':return repair()
        if mode!='recover':recover_shallow_lock(CACHE)
        if mode=='recover':
            if MARKER.exists():
                restore(APP,TRANSACTION)
                with state() as s:s.update(phase='error',error='Aggiornamento interrotto. Operazione incompleta annullata.',manual=False,deadline=0,deferred_until=time.time()+86400)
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
    except RepositoryUnavailable:
        defer_network_check()
    except BlockingIOError:
        if mode=='process':atomic(REPAIR_RETRY,time.monotonic()+5)
    except Exception as exc:
        print(type(exc).__name__,str(exc),flush=True)
        with state() as s:
            if mode in ('network','check') and s.get('phase')!='installing':
                NETWORK_RETRY.unlink(missing_ok=True)
                s.update(network_pending=False,error='Verifica GitHub non riuscita. Riprova quando la rete è disponibile.')
            else:
                s.update(error='Aggiornamento non completato. Verifica il registro del servizio.',phase='error',
                         manual=False,deadline=0,deferred_until=time.time()+86400)
        raise

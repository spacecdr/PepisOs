"""Verify signed Git tags; apply a complete application release on an idle appliance."""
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

def git(*args):
    env=dict(os.environ,GIT_TERMINAL_PROMPT='0',GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL='/dev/null')
    return sp.check_output(['git','-c','gpg.format=ssh','-c','gpg.ssh.allowedSignersFile='+str(CONFIG/'allowed_signers'),
                            *map(str,args)],env=env,timeout=90,stderr=sp.PIPE)

def check():
    tags=git('ls-remote','--tags','--refs',REPO).decode().splitlines()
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
    git('-C',CACHE,'fetch','--depth=1','--no-tags',REPO,'refs/tags/'+tag)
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
    if any((Path('/run')/name).exists() for name in ('pepisos-retro-launch','pepisos-iptv-launch','pepisos-cast-launch')):return False
    for unit in ('pepisos-clone','pepisos-installer','pepisos-terminal'):
        if sp.run(['systemctl','is-active','--quiet',unit]).returncode==0:return False
    try:
        # The launcher pauses dashboard reporting in sub-apps. Treat stale frames as busy.
        ui=read(Path('/run/pepisos-ui.json'),{})
        if abs(time.time()-Path('/run/pepisos-ui.json').stat().st_mtime)>6 or ui.get('modal') not in (None,'ota'):return False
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
            if get_json('/api/version')['release']==release and previous is not None and frame!=previous:return
            previous=frame
        except (OSError,ValueError,KeyError):pass
        time.sleep(1)
    raise RuntimeError('Verifica di console e web fallita')

def install(s,folder):
    # Readers that launch applications or start uploads share this lock.
    with locked(GATE,wait=False):
        if not idle():return False
        with state() as current:
            if current.get('available')!=s['available'] or not due(current):return False
            current.update(phase='installing',deadline=0)
        files=[n for n in FILES if n!='RELEASE']+['RELEASE']
        backup(APP,TRANSACTION,files)
        try:
            sp.run(['systemctl','stop',*UNITS],check=True)
            for name in files:copy_atomic(folder/name,APP/name)
            sync_dir(APP)
            sp.run(['systemctl','start',*reversed(UNITS)],check=True)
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
    if Path('/etc/grub.d/12_pepisos_gparted').exists() or Path('/boot/live/gparted.iso').exists():
        with locked(GATE,wait=False):retire_gparted()
    s=snapshot()
    if not s.get('available'):return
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
        with state() as current:current.update(available='',phase='installed',manual=False,deadline=0,error='')

def main(mode):
    DATA.mkdir(mode=0o700,parents=True,exist_ok=True)
    with locked(DATA/'worker.lock',wait=mode in ('check','recover')):
        if mode=='recover':
            if MARKER.exists():
                restore(APP,TRANSACTION)
                with state() as s:s.update(phase='error',error='Aggiornamento interrotto: versione precedente ripristinata.',manual=False,deadline=0,deferred_until=time.time()+86400)
            return
        if mode in ('network','check'):
            if mode=='network':
                stamp=Path('/run/pepisos-ota-network')
                if stamp.exists() and 0<=time.time()-stamp.stat().st_mtime<120:return
                stamp.touch()
            with state() as s:s.update(checking=True)
            try:check()
            finally:
                with state() as s:s.update(checking=False)
        process()

if __name__=='__main__':
    mode=sys.argv[1]
    try:main(mode)
    except BlockingIOError:pass
    except Exception as exc:
        print(type(exc).__name__,str(exc),flush=True)
        with state() as s:
            if mode in ('network','check'):
                s.update(error='Verifica GitHub non riuscita. Riprova quando la rete è disponibile.')
            else:
                s.update(error='Aggiornamento non completato. Verifica il registro del servizio.',phase='error',
                         manual=False,deadline=0,deferred_until=time.time()+86400)
        raise

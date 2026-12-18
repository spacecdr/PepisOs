"""Non-destructive application updates for previously installed removable systems."""
import os
import shutil
import tempfile
from pathlib import Path
import sys
# Recovery runs in isolation even if /opt was interrupted halfway through a move.
if __name__!='__main__' or sys.argv[1:2]!=['--recover-layout']:
    from ota_common import APP,CONFIG,FILES,version
    from ota_worker import copy_atomic, backup, restore, finish

def inside(root,name):
    path=root/name
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError('Percorso di installazione non valido')
    return path

def identify(root):
    for directory in ('pepisos','corebook'):
        app=inside(root,'opt/'+directory)
        unit=inside(root,'etc/systemd/system/'+directory+'-controller.service')
        if not (app/'controller.py').is_file() or not unit.is_file():continue
        if '/opt/'+directory+'/controller.py' not in unit.read_text():continue
        if not inside(root,'var/lib/'+directory+'/retro').is_dir():continue
        rel=inside(root,'opt/'+directory+'/RELEASE')
        prior=rel.read_text().strip() if rel.exists() else ''
        if prior:version(prior)
        return directory,prior
    return None

def legacy_text(text,canonical=False):
    # Keep the older runtime namespace, including its service accounts and audio socket.
    # Public branding, OTA endpoints, release tags and new maintenance files stay canonical.
    import re
    src,dst=('corebook','pepisos') if canonical else ('pepisos','corebook')
    for prefix in ('/opt/','/etc/','/var/lib/'):
        text=re.sub(re.escape(prefix+src)+r"""(?=/|['"])""",prefix+dst,text)
    tokens=('audio','controller','dashboard','display','hotkeys','keep-awake','browser','cast','wayland',
            'retro','iptv','game','render','ui','screenshot','ap','trial','backup','airplay')
    text=re.sub(r'\b'+src+r'-(?=(?:'+'|'.join(tokens)+r')(?:\b|-))',dst+'-',text)
    text=text.replace('/etc/corebook/ota','/etc/pepisos/ota')
    return text.replace(src+'_internal',dst+'_internal').replace(src+'_hdmi_',dst+'_hdmi_')

def target_text(text,directory):
    if directory not in ('corebook','pepisos'):raise ValueError('Installazione sconosciuta')
    return legacy_text(text,canonical=directory=='pepisos')


def development(root,release,directory='pepisos'):
    from ota_common import read
    return read(inside(root,'var/lib/'+directory+'/ota/development.json'),None)==release


def can_update(root,directory,prior):
    new=(APP/'RELEASE').read_text().strip()
    if not prior or version(prior)<version(new):return True
    if prior==new and inside(root,'opt/.pepisos-offline-recovery/ready.json').is_file():return True
    return prior==new and development(root,new,directory) and not development(Path('/'),new)


def ensure_ota_link(root,name):
    family='multi-user.target' if name.endswith('.service') else 'timers.target'
    link=inside(root,'etc/systemd/system/'+family+'.wants')/name
    link.parent.mkdir(parents=True,exist_ok=True)
    if link.is_symlink():
        # An absolute target belongs to the mounted OS, not the installer host.
        logical='/'+str(link.parent.relative_to(root))
        if os.path.normpath(os.path.join(logical,os.readlink(link)))!='/etc/systemd/system/'+name:
            raise ValueError('Unità OTA non valida')
    elif link.exists():raise ValueError('Collegamento OTA occupato')
    else:link.symlink_to('../'+name)


def update(root,expected):
    found=identify(root)
    if found is None or list(found)!=expected:raise ValueError('Installazione cambiata')
    directory,prior=found
    new=(APP/'RELEASE').read_text().strip()
    app=inside(root,'opt/'+directory)
    if prior and version(prior)>version(new):raise ValueError('Versione di destinazione più recente')
    tx=inside(root,'opt/.pepisos-offline-recovery')
    if (tx/'ready.json').exists():
        restore(app,tx)
        directory,prior=identify(root)
    if not can_update(root,directory,prior):raise ValueError('Versione già attuale o più recente')
    capsule=system_capsule(Path('/'),new)
    if capsule.is_dir():
        target_payload=save_capsule(capsule,root,new,preview=development(Path('/'),new))
    elif version(new)>version('3.1'):
        raise ValueError('Inventario di sistema mancante nella sorgente')
    if shutil.disk_usage(app).free<48*1024**2:raise ValueError('Spazio insufficiente')
    if tx.exists():shutil.rmtree(tx)
    with tempfile.TemporaryDirectory(dir=app.parent) as temp:
        prepared=Path(temp)
        for name in FILES:
            path=prepared/name
            shutil.copy2(APP/name,path)
            if directory=='corebook' and name!='offline_update.py' and path.suffix in ('.py','.cfg','.html'):
                path.write_text(target_text(path.read_text(),directory))
            if name.endswith('.py'):compile(path.read_bytes(),name,'exec')
        files=[n for n in FILES if n!='RELEASE']+['RELEASE']
        # Install support files first. They are safe with the previous release and
        # never point to a not-yet-installed entry point until units are enabled.
        for path in infrastructure():
            if not (Path('/')/path).is_file():raise ValueError('Componente OTA mancante')
            inside(root,path)
        backup(app,tx,files)
        try:
            for name in files:copy_atomic(prepared/name,app/name)
            # OTA infrastructure is copied from the installed application, never from destination user data.
            for path in infrastructure():
                src=Path('/')/path
                target=inside(root,path);target.parent.mkdir(parents=True,exist_ok=True)
                if path.endswith('.service'):
                    adapted=prepared/'unit'
                    adapted.write_text(target_text(src.read_text(),directory))
                    adapted.chmod(0o644);copy_atomic(adapted,target)
                else:copy_atomic(src,target)
            # Recognition requires a matching offline model on older installations.
            for model in ('vosk-model-small-en-us-0.15','vosk-model-small-it-0.22'):
                source=APP/'voice-runtime'/model
                dest=inside(root,'opt/'+directory+'/voice-runtime/'+model)
                if source.is_dir() and not dest.exists():
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                        staging=Path(tmp)/model
                        shutil.copytree(source,staging)
                        os.replace(staging,dest)
            for name in ('pepisos-ota-network.timer','pepisos-ota-process.timer','pepisos-ota-recover.service'):
                ensure_ota_link(root,name)
            from ota_worker import retire_gparted
            retire_gparted(root)
            if capsule.is_dir():
                if directory=='pepisos':provision_system(root,target_payload,new,tx)
                # Package installation and running services are checked on target boot.
                journal=inside(root,'var/lib/'+directory+'/ota')
                journal.mkdir(parents=True,exist_ok=True)
                from ota_common import atomic
                if development(Path('/'),new):atomic(journal/'development.json',new)
                else:(journal/'development.json').unlink(missing_ok=True)
                (journal/'system-ready.json').unlink(missing_ok=True)
                (journal/'system-pending').touch()
            configure_boot_display(root)
            os.sync();finish(tx)
        except Exception:
            restore(app,tx)
            raise

def infrastructure():
    return ['etc/pepisos/ota/allowed_signers','etc/NetworkManager/conf.d/93-pepisos-route-priority.conf','etc/NetworkManager/dispatcher.d/95-pepisos-ota',
            *['etc/systemd/system/pepisos-ota-'+n for n in
              ('network.service','network.timer','process.service','process.timer','check.service','recover.service')]]

# This module ships unchanged in both layouts, including to pre-migration OTA clients.
# The same capsule is staged by OTA and the removable installer. Its signed
# manifest describes distribution files; persistent user trees are never mirrored.
SYSTEM_CAPSULE='usr/share/pepisos/system-release'

def system_capsule(root,release,*,preview=None):
    version(release)
    if preview is None:preview=development(root,release)
    if preview:return inside(root,SYSTEM_CAPSULE+'/'+release+'-dev')
    directory = inside(root, SYSTEM_CAPSULE + '/' + release)
    # Older workers store the small, signed first-stage inventory at this path.
    # Keep it usable across power loss while the complete inventory is installed.
    import json
    manifest = directory / 'manifest.json'
    if manifest.is_file() and json.loads(manifest.read_bytes()).get('full_manifest_sha256'):
        return inside(root, SYSTEM_CAPSULE + '/' + release + '-full')
    return directory


def save_capsule(source,root,release,*,preview=False):
    import json
    from ota_common import sync_dir
    dest=system_capsule(root,release,preview=preview)
    manifest=(source/'manifest.json').read_bytes()
    if json.loads(manifest)['release']!=release:raise ValueError('Inventario di un’altra release')
    if dest.exists():
        if (dest/'manifest.json').read_bytes()!=manifest:raise ValueError('Inventari diversi per la stessa release')
        return dest
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staged=Path(tmp)/'payload'
        shutil.copytree(source,staged)
        os.sync()
        os.rename(staged,dest)
        sync_dir(dest.parent)
    return dest


def system_manifest(payload,release):
    import json
    manifest=json.loads((payload/'manifest.json').read_text())
    if manifest.get('format')!=1 or manifest.get('release')!=release or not manifest.get('files'):
        raise ValueError('Inventario di sistema non valido')
    return manifest


def retired_paths(root,manifest):
    import re
    base=inside(root,'etc/systemd/system')
    for unit in manifest.get('retired_units',[]):
        if not re.fullmatch(r'pepisos-[a-z0-9_-]+\.(?:service|timer)',unit):
            raise ValueError('Servizio da rimuovere non valido')
        for path in [base/unit,*base.glob('*.wants/'+unit)]:
            if str(path.relative_to(root)) in manifest['files']:
                raise ValueError('Servizio ancora previsto dal sistema')
            inside(root,str(path.parent.relative_to(root)))
            if path.is_symlink() or path.is_file():yield path


def retired_files(root,manifest):
    """Only retire known distribution objects. Never unlink a customised file."""
    import hashlib
    for name,identities in manifest.get('retired_files',{}).items():
        rel=Path(name)
        if (rel.is_absolute() or '..' in rel.parts or name!=rel.as_posix() or name in manifest['files']
                or not name.startswith(('opt/pepisos/','etc/systemd/system/','usr/local/bin/pepisos-',
                                        'usr/local/sbin/pepisos-','usr/share/plymouth/themes/pepisos/',
                                        'boot/grub/themes/pepisos/','usr/lib/systemd/system-sleep/pepisos-'))):
            raise ValueError('File obsoleto non valido')
        dest=inside(root,str(rel.parent))/rel.name
        if dest.is_symlink():
            identity='link:'+os.path.normpath(os.path.join('/'+str(rel.parent),os.readlink(dest)))
        elif dest.is_file():
            with dest.open('rb') as f:identity=hashlib.file_digest(f,'sha256').hexdigest()
        else:continue
        if identity in identities:yield dest


def repair_system(root,payload,release,transaction=None,*,report=None,verify=False):
    """Validate the entire plan and new objects before replacing any target."""
    import gzip,hashlib,stat
    manifest=system_manifest(payload,release)
    changes=[]
    root=root.resolve()
    with tempfile.TemporaryDirectory(dir=root/'var/tmp') as temp:
        prepared=Path(temp)
        count=len(manifest['files'])
        for index,(name,entry) in enumerate(manifest['files'].items()):
            if report and index%max(1,count//10)==0:
                report(index/count)

            rel=Path(name)
            if rel.is_absolute() or '..' in rel.parts:raise ValueError('Percorso di sistema non valido')
            dest=root/rel
            inside(root,str(rel.parent))
            if dest.is_dir() and not dest.is_symlink():raise ValueError('Directory inattesa: '+name)
            if entry.get('default') and os.path.lexists(dest):continue
            if 'link' in entry:
                value=entry['link']
                if dest.is_symlink():
                    previous=os.readlink(dest)
                    # Preserve a working relative link equivalent to the image's absolute link.
                    if os.path.normpath(os.path.join('/'+str(rel.parent),previous))==value:continue
                changes.append((dest,None,value))
                continue
            if dest.is_file() and not dest.is_symlink() and stat.S_IMODE(dest.stat().st_mode)==entry['mode']:
                with dest.open('rb') as f:
                    if hashlib.file_digest(f,'sha256').hexdigest()==entry['hash']:continue
            staged=prepared/str(len(changes))
            with gzip.open(payload/'objects'/entry['hash'],'rb') as stream, staged.open('wb') as out:
                shutil.copyfileobj(stream,out)
            with staged.open('rb') as f:
                if staged.stat().st_size!=entry['size'] or hashlib.file_digest(f,'sha256').hexdigest()!=entry['hash']:
                    raise ValueError('Componente di sistema danneggiato: '+name)
            staged.chmod(entry['mode'])
            changes.append((dest,staged,None))
        obsolete=set(retired_paths(root,manifest))|set(retired_files(root,manifest))
        changes.extend((dest,None,None) for dest in sorted(obsolete))
        if verify and changes:
            raise ValueError('Componente non allineato: '+str(changes[0][0].relative_to(root)))
        if report:report(1)
        # Save originals before the first change. Replaying a partially completed
        # operation is safe; an ordinary write failure restores this invocation.
        if transaction is not None:
            from ota_common import atomic
            archive=transaction/'system-originals'
            archive.mkdir()
            rows=[]
            for i,(dest,_,_) in enumerate(changes):
                existing=os.path.lexists(dest)
                if existing:shutil.copy2(dest,archive/str(i),follow_symlinks=False)
                rows.append([str(dest.relative_to(root)),existing])
            os.sync()
            atomic(transaction/'system.json',rows)
        rollback=[]
        try:
            for i,(dest,staged,link) in enumerate(changes):
                parents=[]
                parent=dest.parent
                while not parent.exists():
                    parents.append(parent)
                    parent=parent.parent
                for directory in reversed(parents):
                    directory.mkdir()
                    directory.chmod(0o755)
                old=prepared/('old-'+str(i))
                existed=os.path.lexists(dest)
                if existed:shutil.copy2(dest,old,follow_symlinks=False)
                rollback.append((dest,old if existed else None))
                if staged is None and link is None:
                    dest.unlink()
                    continue
                with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                    new=Path(tmp)/'new'
                    if link is not None:new.symlink_to(link)
                    else:shutil.copy2(staged,new)
                    os.replace(new,dest)
        except BaseException:
            for dest,old in reversed(rollback):
                if old is None:dest.unlink(missing_ok=True)
                else:
                    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                        restored=Path(tmp)/'original';shutil.copy2(old,restored,follow_symlinks=False)
                        os.replace(restored,dest)
            raise
    return [str(p.relative_to(root)) for p,_,_ in changes]


def restore_system(root,transaction):
    import json
    journal=transaction/'system.json'
    if not journal.exists():return
    rows=json.loads(journal.read_text())
    for i,(name,existed) in reversed(list(enumerate(rows))):
        rel=Path(name)
        if rel.is_absolute() or '..' in rel.parts:raise ValueError('Percorso di ripristino non valido')
        dest=inside(root,str(rel.parent))/rel.name
        if not existed:
            dest.unlink(missing_ok=True)
            continue
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            restored=Path(tmp)/'original'
            shutil.copy2(transaction/'system-originals'/str(i),restored,follow_symlinks=False)
            os.replace(restored,dest)
    if root==Path('/'):
        import subprocess
        subprocess.run(['systemctl','daemon-reload'],check=True)
        from ota_common import read
        for unit in read(transaction/'retired-active.json',[]):
            subprocess.run(['systemctl','start','--no-block',unit],check=True)


def missing_packages(manifest):
    import subprocess as sp
    result=sp.check_output(['dpkg-query','-W','-f=${Package} ${db:Status-Status}\\n'],text=True)
    installed={p for line in result.splitlines() for p,_,s in [line.partition(' ')] if s=='installed'}
    wanted=set(manifest['packages'])
    if 'openssh-server' in installed:wanted-= {'dropbear','dropbear-bin'}
    if 'libjack0' in installed:wanted.discard('libjack-jackd2-0')
    return sorted(wanted-installed)


def apt(*args):
    import subprocess
    subprocess.run(['apt-get','--no-remove','--no-install-recommends','-o','DPkg::Lock::Timeout=60',
                    '-o','Acquire::Retries=0','-o','Acquire::http::Timeout=15','-o','Acquire::https::Timeout=15',
                    '-o','Dpkg::Options::=--force-confold',*args],
                   env=dict(os.environ,DEBIAN_FRONTEND='noninteractive'),check=True)


def prepare_packages(missing):
    apt('update')
    apt('--download-only','install','-y',*missing)


def configure_sessions(root):
    """DietPi can deliberately mask logind. Skip only its optional PAM profile."""
    import subprocess
    mask=root/'etc/systemd/system/systemd-logind.service'
    common=root/'etc/pam.d/common-session'
    if not (mask.is_symlink() and os.readlink(mask)=='/dev/null' and common.is_file()
            and (root/'usr/share/pam-configs/systemd').is_file()
            and (root/'usr/sbin/pam-auth-update').is_file()):return
    if not any(row.split()==['session','optional','pam_systemd.so'] for row in common.read_text().splitlines()):return
    command=['/usr/sbin/pam-auth-update','--disable','systemd']
    subprocess.run((['chroot',str(root)] if root!=Path('/') else [])+command,
                   env=dict(os.environ,DEBIAN_FRONTEND='noninteractive'),check=True,timeout=45)


def provision_system(root,payload,release,transaction=None,*,packages_prepared=False,progress=None):
    import subprocess as sp
    from ota_common import atomic
    root=root.resolve()
    manifest=system_manifest(payload,release)
    if root==Path('/'):
        missing=missing_packages(manifest)
        if missing:
            if not packages_prepared:prepare_packages(missing)
            apt('--no-download','install','-y',*missing)
    # Use the destination account database, preserving existing UIDs and homes.
    for name in ('pepisos-display','pepisos-browser','pepisos-cast','pepisos-mdns'):
        if any(line.startswith(name+':') for line in (root/'etc/passwd').read_text().splitlines()):continue
        command=['useradd','--system','--shell','/usr/sbin/nologin']
        if name=='pepisos-mdns':command+=['--user-group','--no-create-home','--home-dir','/nonexistent']
        else:command+=['--gid','video','--groups','audio,input,render','--create-home','--home-dir','/var/lib/'+name]
        sp.run((['chroot',str(root)] if root!=Path('/') else [])+command+[name],check=True)
    active=[]
    if root==Path('/'):
        # Validate before passing any names from the inventory to systemd.
        retired={p.name for p in retired_paths(root,manifest)}
        active=[u for u in retired if sp.run(['systemctl','is-active','--quiet',u]).returncode==0]
        if active and transaction:atomic(transaction/'retired-active.json',active)
    def report(fraction):
        if progress:progress(46+int(fraction*12),'Confronto dei file di sistema')
    changes=repair_system(root,payload,release,transaction,report=report)
    if root==Path('/'):configure_sessions(root)
    if progress:progress(60,'Allineamento dei servizi e dei timer')
    if root==Path('/'):
        if active:sp.run(['systemctl','stop',*active],check=True)
        sp.run(['systemctl','daemon-reload'],check=True)
        # Only units enabled by the image. Never launch recovery, installers or apps.
        enabled={Path(k).name for k in manifest['files'] if '.target.wants/pepisos-' in k}
        enabled-= {'pepisos-ota-recover.service','pepisos-hardware-log.service'}
        sp.run(['systemctl','start','avahi-daemon'],check=True)
        for unit in sorted(enabled):
            if unit in ('pepisos-controller.service','pepisos-dashboard.service'):continue
            updated=('etc/systemd/system/'+unit in changes)
            restart=updated and (unit.endswith('.timer') or unit in ('pepisos-mdns-alias.service','pepisos-hotkeys.service'))
            sp.run(['systemctl','restart' if restart else 'start',unit],check=True)
        if missing_packages(manifest):raise RuntimeError('Pacchetti di sistema incompleti')
    if progress:progress(66,'Verifica dei file e dei collegamenti')
    repair_system(root,payload,release,verify=True)
    return changes


def quiet_boot(text):
    return ''.join(line.replace('quiet splash','quiet splash systemd.show_status=false rd.systemd.show_status=false',1)
                   if 'quiet splash' in line and 'systemd.show_status=' not in line else line
                   for line in text.splitlines(keepends=True))

def configure_boot_display(root):
    """Update only the PepisOs boot entries, preserving recovery/other systems."""
    import subprocess
    grub=inside(root,'boot/grub/grub.cfg')
    for prefix in ('pepisos','corebook'):
        theme=inside(root,'etc/default/grub.d/90-'+prefix+'.cfg')
        if not theme.is_file():continue
        targets=[theme]
        # Only the managed Linux sections belong to the running installation.
        if grub.is_file():targets.append(grub)
        display=inside(root,'etc/systemd/system/'+prefix+'-display.service.d/10-plymouth.conf')
        if display.is_file():targets.append(display)
        for p in targets:
            text=p.read_text()
            if p==display:new=text.replace('/usr/bin/plymouth quit\n','/usr/bin/plymouth quit --retain-splash\n')
            elif p==grub:
                import re
                new=re.sub(r'(?ms)^### BEGIN /etc/grub.d/10_linux ###$.*?^### END /etc/grub.d/10_linux ###$',
                           lambda m:quiet_boot(m[0]),text)
            else:new=quiet_boot(text)
            if new==text:continue
            with tempfile.TemporaryDirectory(dir=p.parent) as tmp:
                candidate=Path(tmp)/p.name;candidate.write_text(new)
                shutil.copymode(p,candidate)
                if p==grub:subprocess.run(['grub-script-check',candidate],check=True)
                copy_atomic(candidate,p)

def migrate_installed_layout():
    """Called by the maintenance worker after a release is installed or at next boot."""
    import time
    from ota_common import GATE,locked
    from ota_worker import idle
    old=Path('/opt/corebook')
    if not old.is_dir():return False
    if identify(Path('/'))!=('corebook',(old/'RELEASE').read_text().strip()):
        return False
    # A previous updater may have left after installing the application, before
    # completing its transaction. Leave transaction recovery to that updater.
    if (Path('/var/lib/corebook/ota/transaction/ready.json')).exists():return False
    retry=Path('/run/pepisos-layout-attempt')
    if retry.exists() and time.time()-retry.stat().st_mtime<300:return False
    with locked(GATE,wait=False):
        if not idle():return False
        retry.touch()
        from ota_worker import progress
        progress(5,'Migrazione dei percorsi e dei servizi precedenti')
        migrate_live()
    return True


def migrate_live():
    import json
    import pwd
    import re
    import subprocess as sp
    import time
    from ota_common import atomic
    base=Path('/opt/corebook')
    newbase=Path('/opt/pepisos')
    home=Path('/var/lib/corebook')
    if not base.exists():return
    if newbase.exists():raise ValueError('Entrambe le installazioni sono presenti in /opt')
    run=lambda *args:sp.run(list(map(str,args)),check=True)
    names=('dashboard','hotkeys','controller','display','audio','keep-awake')
    units=lambda prefix:[prefix+'-'+n+'.service' for n in names]
    backup=Path(tempfile.mkdtemp(prefix='pepisos-layout-',dir='/var/backups'))
    journal=backup/'undo.json'
    undo=[]
    def record(*entry):
        undo.append(list(map(str,entry)));atomic(journal,undo)
    def backup_file(p):
        dest=backup/'original'/p.relative_to('/')
        dest.parent.mkdir(parents=True,exist_ok=True)
        run('cp','-a','--',p,dest)
        record('restore',dest,p)

    moves=set();edits={};links={}
    def collect(p,inspect=True):
        if 'corebook' in p.name:moves.add(p)
        if p.is_symlink():
            link=os.readlink(p)
            if 'corebook' in link:links[p]=link.replace('corebook','pepisos')
            return
        if not inspect or not p.is_file():return
        if p.suffix.lower() in ('.png','.jpg','.ttf','.otf','.pf2','.so','.zip','.sqlite'):return
        raw=p.read_bytes()
        if b'\0' in raw:return
        try:text=raw.decode()
        except UnicodeDecodeError:return
        if p.parent==base and p.name in FILES:
            if p.name=='offline_update.py':return
            text=target_text(text,'pepisos')
        elif p.parent==Path('/etc/NetworkManager/system-connections'):
            text=re.sub(r'^id=corebook-ap$', 'id=pepisos-ap',text,flags=re.M)
        else:
            text=text.replace('corebook','pepisos')
        if p.parent==Path('/etc/default/grub.d') and p.name in ('90-corebook.cfg','90-pepisos.cfg'):
            text=quiet_boot(text)
        if p.name=='10-plymouth.conf' and 'display.service.d' in str(p):
            text=text.replace('/usr/bin/plymouth quit\n','/usr/bin/plymouth quit --retain-splash\n')
        if text.encode()!=raw:edits[p]=text.encode()
    def tree(folder):
        if not folder.is_dir():return
        for parent,dirs,files in os.walk(folder):
            for name in dirs+files:collect(Path(parent)/name)
    for p in base.iterdir():
        if p.is_file() and p.suffix not in ('.md','.png'):collect(p)
    for d in ('boot-theme','retro-theme'):tree(base/d)
    retro=home/'retro'
    for p in retro.iterdir():
        if p.suffix in ('.json','.cfg','.lpl'):collect(p)
    for d in ('config','tools','playlists','.emulationstation/themes','.emulationstation/collections'):tree(retro/d)
    for p in (retro/'.emulationstation').glob('*.cfg'):collect(p)
    for p in (retro/'.emulationstation/gamelists').glob('*/gamelist.xml'):
        # Rewrite absolute system paths only; preserve user-authored titles and metadata.
        raw=p.read_bytes();data=raw.replace(b'/var/lib/corebook/',b'/var/lib/pepisos/').replace(b'/opt/corebook/',b'/opt/pepisos/')
        if data!=raw:edits[p]=data
    for parent,dirs,files in os.walk(retro/'bios'):
        for name in dirs+files:
            p=Path(parent)/name
            if p.is_symlink():collect(p)
    for d in ('/etc/systemd/system','/etc/corebook','/etc/default/grub.d','/etc/NetworkManager/conf.d',
              '/etc/NetworkManager/dnsmasq-shared.d','/etc/systemd/logind.conf.d','/etc/opt/chrome/policies/managed',
              '/etc/pulse/client.conf.d','/usr/share/plymouth/themes/corebook','/boot/grub/themes/corebook'):
        tree(Path(d))
    for p in map(Path,('/etc/plymouth/plymouthd.conf','/etc/asound.conf','/etc/sudoers.d/pepisos-terminal',
            '/etc/samba/smb.conf','/etc/apparmor.d/samba/smbd-shares','/boot/grub/grub.cfg','/etc/default/gmediarender',
            '/usr/local/bin/pepisos-installa','/usr/local/share/fonts/pepisos/Steamwreck.otf')):
        collect(p)
    for p in Path('/etc/NetworkManager/system-connections').glob('*.nmconnection'):collect(p)
    for p in (base,home,Path('/boot/grub/themes/corebook'),Path('/usr/share/plymouth/themes/corebook'),
              *(Path('/var/lib/corebook-'+s) for s in ('browser','cast','display'))):
        if p.exists():moves.add(p)

    # Keep the canonical signing key installed by the older updater. Merge
    # disjoint directories only; never replace pre-existing destination content.
    destinations={p:p.with_name(p.name.replace('corebook','pepisos')) for p in moves}
    oldconf=Path('/etc/corebook');newconf=Path('/etc/pepisos')
    if newconf.is_dir():
        for p in oldconf.iterdir():destinations[p]=newconf/p.name
    else:destinations[oldconf]=newconf
    for a,b in destinations.items():
        if not a.exists() and not a.is_symlink():raise FileNotFoundError(a)
        if os.path.lexists(b):raise FileExistsError(b)
    users=[]
    for role in ('display','cast','browser'):
        try:u=pwd.getpwnam('corebook-'+role)
        except KeyError:continue
        try:pwd.getpwnam('pepisos-'+role)
        except KeyError:pass
        else:raise ValueError('Account di destinazione già presente: '+role)
        users.append((role,u.pw_dir))

    # Older MAME wrappers carry the absolute path in an ELF string literal.
    # Both names fit in the original slot, so offsets and the ELF layout stay fixed.
    manifest=retro/'keymap-manifest.json'
    if manifest.is_file():
        import hashlib
        data=json.loads(edits.get(manifest,manifest.read_bytes()))
        for year in ('2000','2003'):
            n='mame'+year
            p=base/'libretro'/(n+'-keymap_libretro.so')
            if not p.is_file():continue
            raw=p.read_bytes()
            old=('/opt/corebook/libretro/'+n+'_libretro.so').encode()+b'\0'
            if old not in raw:continue
            if not raw.startswith(b'\x7fELF') or raw.count(old)!=1:raise ValueError('Wrapper MAME sconosciuto')
            edits[p]=raw.replace(old,old.replace(b'corebook',b'pepisos')+b'\0')
            data['files'][p.name]=hashlib.sha256(edits[p]).hexdigest()
        if (base/'retro_keymap.c') in edits:data['source_sha256']=hashlib.sha256(edits[base/'retro_keymap.c']).hexdigest()
        edits[manifest]=json.dumps(data,indent=2).encode()
    for p,data in edits.items():
        if p.suffix=='.py':compile(data,str(p),'exec')
    # A stable recovery entry point survives power loss between directory renames.
    recovery=Path('/etc/systemd/system/pepisos-layout-recovery.service')
    link=Path('/etc/systemd/system/sysinit.target.wants')/recovery.name
    if recovery.exists() or link.is_symlink():raise ValueError('Ripristino migrazione già predisposto')
    shutil.copy2(Path(__file__),backup/'recover.py')
    atomic(journal,[])
    recovery.write_text('[Unit]\nDescription=PepisOs layout recovery\nDefaultDependencies=no\nAfter=local-fs.target\nBefore=sysinit.target\n[Service]\nType=oneshot\nExecStart=/usr/bin/python3 -I '+str(backup/'recover.py')+' --recover-layout '+str(journal)+'\n')
    link.parent.mkdir(parents=True,exist_ok=True);link.symlink_to('../'+recovery.name)
    os.sync()
    try:
        run('systemctl','stop',*units('corebook'))
        for p,data in edits.items():
            backup_file(p)
            with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:tmp=Path(f.name)
            try:
                run('cp','--preserve=all',p,tmp);tmp.write_bytes(data);os.replace(tmp,p)
            finally:tmp.unlink(missing_ok=True)
        for p,target in links.items():
            backup_file(p);tmp=p.with_name(p.name+'.pepisos-tmp')
            tmp.symlink_to(target);os.replace(tmp,p)
        for a,b in sorted(destinations.items(),key=lambda row:-len(row[0].parts)):
            record('move',b,a);a.rename(b)
        if oldconf.is_dir():
            record('chmod',newconf,newconf.stat().st_mode & 0o7777);newconf.chmod(oldconf.stat().st_mode & 0o7777)
            oldmode=oldconf.stat().st_mode & 0o7777
            record('mkdir',oldconf,oldmode);oldconf.rmdir()
        for role,oldhome in users:
            old='corebook-'+role;new='pepisos-'+role
            record('user',new,old,oldhome)
            run('usermod','-l',new,'-d','/var/lib/'+new,old)
        run('systemctl','daemon-reload');run('nmcli','connection','reload')
        configure_boot_display(Path('/'))
        run('grub-script-check','/boot/grub/grub.cfg')
        for image in Path('/boot').glob('initrd.img-*'):
            if image.is_file() and not image.is_symlink() and (Path('/lib/modules')/image.name[11:]).is_dir():
                backup_file(image);run('update-initramfs','-u','-k',image.name[11:])
        run('systemctl','start',*units('pepisos'))
        for _ in range(40):
            frame=Path('/run/pepisos-render.json')
            if frame.exists() and time.time()-frame.stat().st_mtime<3:
                start=frame.stat().st_mtime_ns;time.sleep(1.3)
                if frame.stat().st_mtime_ns!=start:break
            time.sleep(.5)
        else:raise RuntimeError('Console rinominata non disponibile')
        run('/usr/bin/python3','-c',"import sys,json;sys.path.insert(0,'/opt/pepisos');from ota_common import local_open;assert json.load(local_open('http://127.0.0.1/api/version',timeout=4))['release']==open('/opt/pepisos/RELEASE').read().strip()")
        for u in units('pepisos'):run('systemctl','is-active','--quiet',u)
        for service in ('smbd','pepisos-mdns-alias'):
            if sp.run(['systemctl','is-active','--quiet',service]).returncode==0:
                run('systemctl','reload' if service=='smbd' else 'restart',service)
        os.sync()
        (backup/'complete').touch();os.sync()
    except BaseException:
        sp.run(['systemctl','stop',*units('pepisos')],capture_output=True)
        rollback_layout(journal)
        run('systemctl','daemon-reload');run('nmcli','connection','reload')
        run('systemctl','start',*units('corebook'))
        raise
    finally:
        if (backup/'complete').exists() or (backup/'restored').exists():
            link.unlink(missing_ok=True);recovery.unlink(missing_ok=True);run('systemctl','daemon-reload')
    shutil.rmtree(backup)
    print('Migrazione PepisOs completata.',flush=True)


def rollback_layout(journal):
    import json,pwd,subprocess
    if (journal.parent/'complete').exists() or (journal.parent/'restored').exists():return
    for kind,*args in reversed(json.loads(journal.read_text())):
        if kind=='restore':subprocess.run(['cp','-a','--remove-destination','--',*args],check=True)
        elif kind=='move':
            src,dst=map(Path,args)
            if os.path.lexists(src):src.rename(dst)
        elif kind=='chmod':Path(args[0]).chmod(int(args[1]))
        elif kind=='mkdir':Path(args[0]).mkdir(mode=int(args[1]),exist_ok=True)
        elif kind=='user':
            try:pwd.getpwnam(args[0])
            except KeyError:continue
            subprocess.run(['usermod','-l',args[1],'-d',args[2],args[0]],check=True)
    (journal.parent/'restored').touch()
    os.sync()

if __name__=='__main__' and sys.argv[1:2]==['--recover-layout']:
    journal=Path(sys.argv[2])
    rollback_layout(journal)
    unit=Path('/etc/systemd/system/pepisos-layout-recovery.service')
    (unit.parent/'sysinit.target.wants'/unit.name).unlink(missing_ok=True)
    unit.unlink(missing_ok=True)
    import subprocess
    subprocess.run(['systemctl','daemon-reload'],check=True)
    # Boot may already have queued the new names before rolling back.
    if Path('/opt/corebook').is_dir():
        subprocess.run(['systemctl','--no-block','start','corebook-dashboard.service','corebook-hotkeys.service','corebook-keep-awake.service'],check=True)

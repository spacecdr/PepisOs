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


def update(root,expected):
    found=identify(root)
    if found is None or list(found)!=expected:raise ValueError('Installazione cambiata')
    directory,prior=found
    new=(APP/'RELEASE').read_text().strip()
    if prior and (version(prior)>version(new) or (prior==new and directory!='corebook')):raise ValueError('Versione già attuale o più recente')
    app=inside(root,'opt/'+directory)
    if shutil.disk_usage(app).free<48*1024**2:raise ValueError('Spazio insufficiente')
    tx=inside(root,'opt/.pepisos-offline-recovery')
    if (tx/'ready.json').exists():
        restore(app,tx)
    if tx.exists():shutil.rmtree(tx)
    with tempfile.TemporaryDirectory(dir=app.parent) as temp:
        prepared=Path(temp)
        for name in FILES:
            path=prepared/name
            shutil.copy2(APP/name,path)
            if name!='offline_update.py' and path.suffix in ('.py','.cfg','.html'):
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
                family='multi-user.target' if name.endswith('.service') else 'timers.target'
                link=inside(root,'etc/systemd/system/'+family+'.wants')/name
                link.parent.mkdir(parents=True,exist_ok=True)
                if link.is_symlink():
                    if link.resolve()!=inside(root,'etc/systemd/system/'+name):raise ValueError('Unità OTA non valida')
                elif not link.exists():link.symlink_to('../'+name)
            from ota_worker import retire_gparted
            retire_gparted(root)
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
    print('Migrazione PepisOs completata. Backup:',backup,flush=True)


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

"""Non-destructive application updates for previously installed removable systems."""
import os
import shutil
import tempfile
from pathlib import Path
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

def legacy_text(text):
    # Keep the older runtime namespace, including its service accounts and audio socket.
    # Public branding, OTA endpoints, release tags and new maintenance files stay canonical.
    import re
    for old in ('/opt/pepisos/','/etc/pepisos/','/var/lib/pepisos/'):
        text=text.replace(old,old.replace('pepisos','corebook'))
    for old in ('/opt/pepisos','/etc/pepisos','/var/lib/pepisos'):
        text=text.replace(old+"'",old.replace('pepisos','corebook')+"'")
    old_tokens=('audio','controller','dashboard','display','hotkeys','keep-awake','browser','cast','wayland',
                'retro','iptv','game','render','ui','screenshot','ap','trial','backup','airplay')
    text=re.sub(r'\bpepisos-(?=(?:'+'|'.join(old_tokens)+r')(?:\b|-))','corebook-',text)
    text=text.replace('/etc/corebook/ota','/etc/pepisos/ota')
    return text.replace('pepisos_internal','corebook_internal').replace('pepisos_hdmi_', 'corebook_hdmi_')

def update(root,expected):
    found=identify(root)
    if found is None or list(found)!=expected:raise ValueError('Installazione cambiata')
    directory,prior=found
    new=(APP/'RELEASE').read_text().strip()
    if prior and version(prior)>=version(new):raise ValueError('Versione già attuale o più recente')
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
            if directory=='corebook' and name!='offline_update.py' and path.suffix in ('.py','.cfg','.html'):
                path.write_text(legacy_text(path.read_text()))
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
                if directory=='corebook' and path.endswith('.service'):
                    adapted=prepared/'unit'
                    adapted.write_text(legacy_text(src.read_text()))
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
                if not link.is_symlink():link.symlink_to('../'+name)
            from ota_worker import retire_gparted
            retire_gparted(root)
            os.sync();finish(tx)
        except Exception:
            restore(app,tx)
            raise

def infrastructure():
    return ['etc/pepisos/ota/allowed_signers','etc/NetworkManager/conf.d/93-pepisos-route-priority.conf','etc/NetworkManager/dispatcher.d/95-pepisos-ota',
            *['etc/systemd/system/pepisos-ota-'+n for n in
              ('network.service','network.timer','process.service','process.timer','check.service','recover.service')]]

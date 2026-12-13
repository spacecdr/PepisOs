"""Shared OTA state and the list of application files managed by releases."""
import fcntl
import json
import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path

APP=Path('/opt/pepisos')
DATA=Path('/var/lib/pepisos/ota')
CONFIG=Path('/etc/pepisos/ota')
GATE=Path('/run/pepisos-maintenance.lock')
REPO='https://github.com/spacecdr/PepisOs.git'
def launch_marker(application, runtime=Path('/run')):
    if application not in ('retro','iptv','cast','browser'):
        raise ValueError('Applicazione sconosciuta')
    namespace = Path(__file__).resolve().parent.name
    return runtime / ((namespace if namespace=='corebook' else 'pepisos')+'-'+application+'-launch')

FILES = tuple("""
RELEASE language.py language.js en.json airplay_display.py app_exit.py audio_health.py audit_arcade.py av_manager.py
browser_control.py browser_home.html browser_http.py browser_launcher.py cast_control.py
cast_http.py cast_launcher.py cast_overlay.py controller.py dashboard.py display_session.py
energy.py gpu_display.py graphics_vt.py hotkeys.py installer.py installer_window.py instruments.py
iptv_app.py iptv_http.py iptv_panel.html iptv_remote.html iptv_store.py iptv_video.py mdns_alias.py
media_key.py microphone.py ota_common.py ota_http.py ota_worker.py offline_update.py
panel_extensions.html portal.html power.py retro-runtime.cfg retro_gamepad.py retro_info.py retro_launcher.py
retro_tool.py rom_http.py run_emulator.py screen_touch.py terminal_overlay.py touchpad.py
voice.py wifi_screen.py
""".split())

# Numeric tags and RELEASE are the transport ABI for already installed updaters.
# Public names may differ when a release consolidates previously published builds.
def public_version(build):
    return {'2.11':'2.7'}.get(build,build)

def public_snapshot():
    info=snapshot()
    if info.get('available'):info['available']=public_version(info['available'])
    return info

def version(value):
    if not re.fullmatch(r'(?:0|[1-9][0-9]{0,4})\.(?:0|[1-9][0-9]{0,4})',value):
        raise ValueError('Versione non valida')
    return tuple(map(int,value.split('.')))

def read(path, default):
    try:return json.loads(path.read_text())
    except FileNotFoundError:return default

def atomic(path, value):
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False,mode='w') as stream:
        temp=Path(stream.name)
        try:
            json.dump(value,stream)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temp,path)
            sync_dir(path.parent)
        finally:temp.unlink(missing_ok=True)

def sync_dir(path):
    fd=os.open(path,os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)

@contextmanager
def locked(path,exclusive=True,wait=True):
    with path.open('a') as fd:
        mode=fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        fcntl.flock(fd, mode if wait else mode|fcntl.LOCK_NB)
        yield

@contextmanager
def state():
    DATA.mkdir(mode=0o700,parents=True,exist_ok=True)
    with locked(DATA/'lock'):
        info=read(DATA/'state.json',{})
        original=dict(info)
        yield info
        if original!=info:atomic(DATA/'state.json',info)

def snapshot():
    return read(DATA/'state.json',{})


# The display and casting helpers use the local API independently of web logins.
def local_service_key():
    import pwd
    user='root' if os.getuid()==0 else pwd.getpwuid(os.getuid()).pw_name
    if user not in ('root','pepisos-display','pepisos-cast'):return ''
    try:return (Path('/run/pepisos-local-api')/user).read_text().strip()
    except OSError:return ''


def local_open(request,timeout):
    from urllib.request import Request,urlopen
    if isinstance(request,str):request=Request(request)
    key=local_service_key()
    if key:request.add_header('X-PepisOs-Service',key)
    return urlopen(request,timeout=timeout)

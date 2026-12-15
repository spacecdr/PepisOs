"""Build the OTA system payload from the clean Linux root used for the USB image."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import stat

# Each glob is a distribution-owned path. User collections, accounts, host keys,
# NetworkManager profiles and appliance preferences must never enter the payload.
FILES = """
usr/lib/systemd/system-sleep/pepisos-ota-resume opt/pepisos/ota_display.py opt/pepisos/ssh_access.py opt/pepisos/console_theme.py opt/pepisos/remote_desktop.py opt/pepisos/remote_store.py opt/pepisos/remote_proxy.py opt/pepisos/switches.css opt/pepisos/web-mute.js opt/pepisos/remote_thumbnail.so opt/pepisos/*.sh opt/pepisos/retro_keymap.c opt/pepisos/setup_retro.py
opt/pepisos/bin/**/* opt/pepisos/fonts/**/* opt/pepisos/libretro/* opt/pepisos/retro-theme/**/*
opt/pepisos/retro-metadata/* opt/pepisos/voice-runtime/**/*
etc/systemd/system/pepisos-*.service etc/systemd/system/pepisos-*.timer
etc/systemd/system/*target.wants/pepisos-* etc/systemd/system/pepisos-display.service.wants/*
etc/systemd/system/pepisos-display.service.d/*.conf etc/systemd/system/seatd.service.d/pepisos.conf
etc/NetworkManager/conf.d/*-pepisos*.conf etc/NetworkManager/dispatcher.d/95-pepisos-ota
etc/pepisos/apps.json etc/pepisos/pulse.pa etc/pepisos/sway.conf
etc/asound.conf etc/avahi/avahi-daemon.conf etc/avahi/services/telecomando.service
etc/default/grub.d/90-pepisos.cfg boot/grub/themes/pepisos/* usr/share/plymouth/themes/pepisos/*
usr/local/bin/pepisos-installa usr/lib/x86_64-linux-gnu/libretro/snes9x_libretro.so
var/lib/pepisos/retro/.emulationstation/themes/pepisos/**/*
""".split()
# Seed only missing defaults. Established profiles and settings belong to the user.
DEFAULTS = """
etc/pepisos/touchpad.conf var/lib/pepisos/retro/systems.json var/lib/pepisos/retro/retroarch.cfg
var/lib/pepisos/retro/.emulationstation/es_systems.cfg var/lib/pepisos/retro/.emulationstation/es_settings.cfg
var/lib/pepisos/retro/.emulationstation/es_input.cfg var/lib/pepisos/retro/autoconfig/*.cfg
""".split()
REQUIRED = """network-manager dnsmasq-base iw wpasupplicant rfkill python3-evdev python3-pil python3-dbus python3-gi
python3-qrcode python3-websocket python3-numpy gir1.2-gtk-3.0 sway seatd pulseaudio pulseaudio-utils
python3-gi-cairo remmina remmina-plugin-rdp remmina-plugin-vnc pulseaudio-module-bluetooth bluez alsa-utils alsa-ucm-conf libasound2-plugins git openssh-client curl
ca-certificates chromium retroarch retroarch-assets libretro-nestopia libretro-gambatte libretro-mgba
libretro-core-info libmpv2 mpv uxplay gmediarender gstreamer1.0-gl gstreamer1.0-plugins-good
gstreamer1.0-plugins-bad gstreamer1.0-libav fonts-dejavu-core mesa-va-drivers intel-media-va-driver
libfreeimage3 libvlc5 vlc-plugin-base libsdl2-2.0-0 libspeexdsp1 rsync dialog python3-cairo
gir1.2-vte-2.91 xkb-data acl sudo libgl1-mesa-dri grub-efi-amd64-bin dosfstools efibootmgr ntfs-3g
libparted-fs-resize0t64 plymouth plymouth-themes avahi-daemon avahi-utils""".split()


def build(root, output):
    if output.exists():
        raise ValueError('Use an empty output path')
    output.mkdir(parents=True)
    (output/'objects').mkdir()
    entries = {}
    for pattern in FILES + DEFAULTS:
        paths = sorted(root.glob(pattern))
        if not paths:
            raise ValueError('Missing from clean image: '+pattern)
        for path in paths:
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                continue
            name = path.relative_to(root).as_posix()
            if stat.S_ISLNK(mode):
                entry = {'link':os.readlink(path)}
            elif stat.S_ISREG(mode):
                data = path.read_bytes()
                digest = hashlib.sha256(data).hexdigest()
                entry = {'hash':digest,'mode':stat.S_IMODE(mode),'size':len(data)}
                blob = output/'objects'/digest
                if not blob.exists():
                    blob.write_bytes(gzip.compress(data, compresslevel=6, mtime=0))
            else:
                raise ValueError('Unexpected file type: '+name)
            if pattern in DEFAULTS:
                entry['default'] = True
            entries[name] = entry
    # Resolve the package set from this image, including runtime dependencies and firmware.
    # Keep kernel upgrades on its architecture's metapackage instead of pinning an old ABI.
    import re
    from email.parser import Parser
    status=(root/'var/lib/dpkg/status').read_text()
    packages=set()
    for block in status.strip().split('\n\n'):
        record=Parser().parsestr(block)
        name=record.get('Package','')
        if record.get('Status')=='install ok installed' and not re.fullmatch(r'linux-image-\d.*',name):
            packages.add(name)
    if not set(REQUIRED)<=packages or 'linux-image-amd64' not in packages:
        raise ValueError('Incomplete x86-64 image package inventory')
    packages.add('pciutils')  # Named graphics controllers in the central status panel.
    manifest = {'format':1,'release':(root/'opt/pepisos/RELEASE').read_text().strip(),
                'files':entries,'packages':sorted(packages)}
    (output/'manifest.json').write_text(json.dumps(manifest,sort_keys=True,indent=1)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('clean_root',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    build(args.clean_root,args.output)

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
usr/lib/systemd/system-sleep/pepisos-ota-resume opt/pepisos/ota_display.py opt/pepisos/ssh_access.py opt/pepisos/console_theme.py opt/pepisos/remote_desktop.py opt/pepisos/remote_store.py opt/pepisos/remote_proxy.py opt/pepisos/switches.css opt/pepisos/web-mute.js opt/pepisos/remote_thumbnail.so opt/pepisos/audio-init.sh opt/pepisos/keep-awake.sh opt/pepisos/portable-hardware-log.sh opt/pepisos/wait-display.sh opt/pepisos/retro_keymap.c opt/pepisos/setup_retro.py
opt/pepisos/bin/**/* opt/pepisos/fonts/**/* opt/pepisos/libretro/* opt/pepisos/retro-theme/**/*
opt/pepisos/retro-metadata/* opt/pepisos/voice-runtime/**/*
etc/systemd/system/pepisos-*.service etc/systemd/system/pepisos-*.timer
etc/systemd/system/*target.wants/pepisos-* etc/systemd/system/pepisos-display.service.wants/*
etc/systemd/system/fake-hwclock-load.service.d/pepisos.conf
etc/systemd/system/pepisos-display.service.d/*.conf etc/systemd/system/seatd.service.d/pepisos.conf
etc/NetworkManager/conf.d/*-pepisos*.conf etc/NetworkManager/dispatcher.d/95-pepisos-ota
etc/pepisos/apps.json etc/pepisos/pulse.pa etc/pepisos/sway.conf
etc/asound.conf etc/avahi/avahi-daemon.conf etc/avahi/services/telecomando.service
etc/default/grub.d/90-pepisos.cfg boot/grub/themes/pepisos/* usr/share/plymouth/themes/pepisos/*
usr/local/sbin/pepisos-wifi usr/local/bin/pepisos-installa usr/lib/x86_64-linux-gnu/libretro/snes9x_libretro.so
var/lib/pepisos/retro/.emulationstation/themes/pepisos/**/*
""".split()
# Seed only missing defaults. Established profiles and settings belong to the user.
DEFAULTS = """
etc/pepisos/touchpad.conf var/lib/pepisos/retro/systems.json var/lib/pepisos/retro/retroarch.cfg
var/lib/pepisos/retro/.emulationstation/es_systems.cfg var/lib/pepisos/retro/.emulationstation/es_settings.cfg
var/lib/pepisos/retro/.emulationstation/es_input.cfg var/lib/pepisos/retro/autoconfig/*.cfg
""".split()
REQUIRED = """network-manager dnsmasq-base iw wpasupplicant rfkill pciutils usbutils
firmware-atheros firmware-ath9k-htc firmware-brcm80211 firmware-carl9170 firmware-iwlwifi
firmware-mediatek firmware-realtek firmware-libertas firmware-ti-connectivity firmware-zd1211 python3-evdev python3-pil python3-dbus python3-gi
python3-qrcode python3-websocket python3-numpy gir1.2-gtk-3.0 sway seatd pulseaudio pulseaudio-utils
python3-gi-cairo remmina remmina-plugin-rdp remmina-plugin-vnc pulseaudio-module-bluetooth bluez alsa-utils alsa-ucm-conf libasound2-plugins git openssh-client curl
ca-certificates chromium retroarch retroarch-assets libretro-nestopia libretro-gambatte libretro-mgba
libretro-core-info libmpv2 mpv uxplay gmediarender gstreamer1.0-gl gstreamer1.0-plugins-good
gstreamer1.0-plugins-bad gstreamer1.0-libav fonts-dejavu-core mesa-va-drivers intel-media-va-driver
libfreeimage3 libvlc5 vlc-plugin-base libsdl2-2.0-0 libspeexdsp1 rsync dialog python3-cairo
gir1.2-vte-2.91 xkb-data acl sudo libgl1-mesa-dri grub-efi-amd64-bin dosfstools efibootmgr ntfs-3g
libparted-fs-resize0t64 plymouth plymouth-themes avahi-daemon avahi-utils""".split()


def retired_services(entries, previous):
    # Carry the union forward so a machine skipping releases sees every removal.
    prefix='etc/systemd/system/'
    def owned(files):
        return {key[len(prefix):] for key in files
                if key.startswith(prefix+'pepisos-') and '/' not in key[len(prefix):]
                and key.endswith(('.service','.timer'))}
    return sorted((owned(previous['files']) | set(previous.get('retired_units',[]))) - owned(entries))


LEGACY_TOOLS={
    'verify.py':'1198e448cae93f401c2dd51564232e0f4c64cc2272302cb28dc1a4fcaa70f0f2',
    'verify_audio_zap.py':'5eb400f0cab2176ff7cf2b3587174df09708671a18b99f7da0b38757a3e8de1d',
    'verify_fallback.py':'da9108c7a2e2855223ad512d85d30c84d04cca228ba1ed77586653b53be3e8bd',
    'verify_iptv.py':'7dd5c64d73fb6fe76c37118c5345930df2f5e73ffa8b1b5e9029f61d41647c7b',
    'verify_iptv_import.py':'289905733d7653f6a56f3e21141c66dc20d220ccc8dff7ac64db83ba791d9afb',
    'verify_network.py':'786dfc525caf205d3b53483e3f83e7e2199aac73895fbf7f0928db403e275084',
    'verify_power.py':'5253443424f68727e3b0eb55b5bf1a33852f48477ce00836bdf835e87c5a6083',
    'verify_wifi_screen.py':'cbbf87bc8d9403500d644d6c4d26132c1030c87a0f41cae44aa92b2b2986e869',
    'migrate-network.sh':'97a76c97411b2d113835bf24797f927977dd27c1dc4e1300bc183386f0778204',
    'network-rollback.sh':'a9706da7f731260994fc224a5be9435e87d91e7b65c0e2828b8924ac1abf7790',
    'fix-emmc-device-path.py':'69687ca4631d9734d9941905575b62b2a11400165acf69c3370e377e514c513d',
    'install_retro_cores.py':'13e46e40d25f70c5377b1c6b8e498e771893d4835b454e63f3a02049e4941065',
    'VERSION':'232bbdfe66408a7d76632dce187e8c2db5433730c5f5d0802101edd67f4c6592',
}


def retired_files(entries,previous):
    retired={k:set(v) for k,v in previous.get('retired_files',{}).items()}
    # Pre-inventory diagnostic scripts. Only exact, known snapshots are retired.
    for name,digest in LEGACY_TOOLS.items():
        retired.setdefault('opt/pepisos/'+name,set()).add(digest)
    for k,v in previous['files'].items():
        if v.get('default') or not k.startswith(('opt/pepisos/','etc/systemd/system/',
                'usr/local/bin/pepisos-','usr/local/sbin/pepisos-','usr/share/plymouth/themes/pepisos/',
                'boot/grub/themes/pepisos/','usr/lib/systemd/system-sleep/pepisos-')):continue
        identity=v.get('hash') or 'link:'+os.path.normpath(os.path.join('/'+str(Path(k).parent),v['link']))
        if k not in entries:retired.setdefault(k,set()).add(identity)
    return {k:sorted(v) for k,v in retired.items() if k not in entries}


def application_files():
    # Read the checked-out allowlist, never execute Python from the mounted image.
    import runpy
    app=Path(__file__).resolve().parents[1]/'app'
    return ['opt/pepisos/'+n for n in runpy.run_path(str(app/'ota_common.py'))['FILES']]


def build(root, output, previous=None):
    if previous is None:
        previous=Path(__file__).resolve().parents[1]/'system-release/manifest.json'
    prior=json.loads(previous.read_bytes())
    if not prior.get('files') or prior.get('full_manifest_sha256'):
        raise ValueError('Previous full inventory required')
    if output.exists():
        raise ValueError('Use an empty output path')
    output.mkdir(parents=True)
    (output/'objects').mkdir()
    entries = {}
    for pattern in FILES + DEFAULTS + application_files():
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
                'files':entries,'packages':sorted(packages),
                'retired_files':retired_files(entries,prior),'retired_units':retired_services(entries,prior)}
    (output/'manifest.json').write_text(json.dumps(manifest,sort_keys=True,indent=1)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('clean_root',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--previous',type=Path,help='Previous complete manifest, including retired services')
    args = parser.parse_args()
    build(args.clean_root,args.output,args.previous)

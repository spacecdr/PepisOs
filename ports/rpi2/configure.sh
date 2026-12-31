#!/bin/bash
set -Eeuo pipefail
export DEBIAN_FRONTEND=noninteractive
base=/opt/pepisos
state=/var/lib/pepisos
cd "$state/build"
echo '3/5 · Console, audio, browser e desktop remoto'
for name in pepisos-display pepisos-browser pepisos-cast; do
    id "$name" >/dev/null 2>&1 || useradd --system --shell /usr/sbin/nologin --gid video --groups audio,input,render --create-home --home-dir "/var/lib/$name" "$name"
done
id pepisos-mdns >/dev/null 2>&1 || useradd --system --shell /usr/sbin/nologin --user-group --no-create-home --home-dir /nonexistent pepisos-mdns
usermod -aG video,input,render,audio dietpi
if [[ $(readlink /etc/systemd/system/systemd-logind.service || :) == /dev/null && -f /usr/share/pam-configs/systemd ]]; then
    pam-auth-update --disable systemd
fi
visudo -c -f /etc/sudoers.d/pepisos-terminal
gcc -O2 -shared -fPIC remote_thumbnail.c -o "$base/remote_thumbnail.so" $(pkg-config --cflags --libs gtk+-3.0)
for core in mame2000 mame2003; do
    gcc -O2 -shared -fPIC -I. "-DCORE_PATH=\"$base/libretro/${core}_libretro.so\"" "$base/retro_keymap.c" -ldl -o "$base/libretro/$core-keymap_libretro.so"
done
for core in gambatte nestopia mgba; do
    path=$(dpkg -L "libretro-$core" | grep "/${core}_libretro.so$")
    test -f "$path"
    ln -sf "$path" "$base/libretro/"
done
python3 -m compileall -q "$base"
python3 "$base/setup_retro.py"
echo '4/5 · EmulationStation e scrcpy'
bash compile.sh
touch "$state/arm-build-ok"
rm -rf -- "$state/build/es" "$state/build/scrcpy"
echo '5/5 · Migrazione rete e attivazione dei servizi'
if [[ ! -s /etc/wpa_supplicant/wpa_supplicant.conf && -s /var/lib/dietpi/dietpi-wifi.db ]]; then
    /boot/dietpi/func/dietpi-wifidb 1
fi
python3 network.py
rm -f /etc/modprobe.d/dietpi-disable_{wifi,bluetooth,vcsm,rpi_codec,rpi_audio}.conf
install -d /etc/NetworkManager/dnsmasq-shared.d
echo 'address=/#/10.42.0.1' > /etc/NetworkManager/dnsmasq-shared.d/pepisos.conf
systemctl daemon-reload
systemctl disable dropbear.service gmediarender.service
systemctl disable networking.service dietpi-wifi-monitor.service NetworkManager-wait-online.service || true
systemctl enable seatd.service NetworkManager.service avahi-daemon.service bluetooth.service getty@tty2.service
systemctl enable pepisos-{audio,controller,dashboard,display,graphics-vt,hotkeys,keep-awake,mdns-alias}.service
printf 'auto lo\niface lo inet loopback\n' > /etc/network/interfaces
if [[ $(readlink /etc/systemd/system/getty@tty1.service || :) != /dev/null ]]; then
    systemctl disable getty@tty1.service
    systemctl mask getty@tty1.service
fi
rm -f /etc/systemd/system/dropbear.service.d/firstboot.conf
chmod 600 /var/lib/dietpi/dietpi-wifi.db /etc/wpa_supplicant/wpa_supplicant.conf 2>/dev/null || :
if test -s /etc/NetworkManager/system-connections/pepisos-first.nmconnection; then
    rm -f /var/lib/dietpi/dietpi-wifi.db /etc/wpa_supplicant/wpa_supplicant.conf
fi
sync
touch "$state/arm-ready"
sync
echo 'PepisOs · Configurazione completata.'

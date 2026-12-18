#!/bin/sh
# Run as root on the clean Debian amd64 build host before generating image and OTA inventory.
set -eu
root=${1:?Indicare la radice Linux montata di PepisOs}
test -f "$root/opt/pepisos/RELEASE"
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
chroot "$root" apt-get update
chroot "$root" env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    linux-image-amd64 pciutils usbutils rfkill firmware-atheros firmware-ath9k-htc \
    firmware-brcm80211 firmware-carl9170 firmware-iwlwifi firmware-mediatek firmware-realtek \
    firmware-libertas firmware-ti-connectivity firmware-zd1211
install -Dm755 "$here/../bootstrap/pepisos-wifi" "$root/usr/local/sbin/pepisos-wifi"

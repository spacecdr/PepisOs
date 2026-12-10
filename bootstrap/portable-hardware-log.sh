#!/bin/sh
# One compact hardware inventory per recent boot, kept outside DietPi's RAM log.
set -eu
umask 077
dir=/var/lib/pepisos/hardware
mkdir -p "$dir"
out=$(mktemp "$dir/.boot.XXXXXX")
trap 'rm -f "$out"' EXIT
{
    cat /proc/sys/kernel/random/boot_id
    cat /sys/class/dmi/id/sys_vendor /sys/class/dmi/id/product_name || true
    uname -r
    lspci -nnk || true
    lsusb || true
    cat /proc/asound/cards || true
    for p in /sys/class/power_supply/* /sys/class/backlight/*; do
        [ -d "$p" ] && echo "$p" && cat "$p/type" || true
    done
    nmcli -t -f DEVICE,TYPE,STATE device status || true
    cat /proc/bus/input/devices | grep -E '^N: Name=|^H: Handlers=' || true
    systemctl --failed --no-pager --plain || true
    journalctl -k -b --no-pager -o cat | grep -Ei 'Direct firmware load.*failed|firmware: failed to load' | tail -40 || true
} >"$out" 2>&1
[ ! -f "$dir/latest" ] || cp -p "$dir/latest" "$dir/previous"
mv "$out" "$dir/latest"

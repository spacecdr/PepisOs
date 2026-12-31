#!/bin/bash
set -eu
umask 077
file=/boot/dietpi-wifi.txt
# Enable wired fallback even if the Pi has no integrated wireless radio.
if [[ -e /sys/class/net/eth0 ]]; then
    ip link set eth0 up || :
    sleep 3
fi
chmod 600 "$file"
if grep -Eq "^aWIFI_SSID\[0\]=.+" "$file" && ! grep -Fxq "aWIFI_SSID[0]=''" "$file"; then
    echo 'PepisOs · profilo Wi-Fi configurato.'
    if grep -qs '^1$' /sys/class/net/eth*/carrier; then
        # Import provisioned credentials, then let DietPi use Ethernet for the download.
        /boot/dietpi/func/dietpi-wifidb 1
        sed -i 's/^AUTO_SETUP_NET_WIFI_ENABLED=.*/AUTO_SETUP_NET_WIFI_ENABLED=0/' /boot/dietpi.txt
    fi
    exit 0
fi
if grep -qs '^1$' /sys/class/net/eth*/carrier; then
    sed -i 's/^AUTO_SETUP_NET_WIFI_ENABLED=.*/AUTO_SETUP_NET_WIFI_ENABLED=0/' /boot/dietpi.txt
    exit 0
fi
exec </dev/tty1 >/dev/tty1 2>&1
export TERM=linux
while true; do
    ssid=$(whiptail --title 'PepisOs · Raspberry Pi' --inputbox 'Nome della rete WPA2. Per usare il cavo Ethernet premi Annulla.' 10 66 3>&1 1>&2 2>&3) || break
    [[ -n $ssid && $ssid != *\"* && $ssid != *\\* ]] || continue
    password=$(whiptail --title 'PepisOs' --passwordbox 'Password Wi-Fi' 9 60 3>&1 1>&2 2>&3) || continue
    key=$(printf '%s\n' "$password" | wpa_passphrase "$ssid" | awk -F= '/^[[:space:]]*psk=/{print $2}')
    unset password
    [[ $key =~ ^[[:xdigit:]]{64}$ ]] || continue
    printf '\naWIFI_SSID[0]=%q\naWIFI_KEY[0]=%q\n' "$ssid" "$key" >> "$file"
    exit 0
done
sed -i 's/^AUTO_SETUP_NET_WIFI_ENABLED=.*/AUTO_SETUP_NET_WIFI_ENABLED=0/' /boot/dietpi.txt

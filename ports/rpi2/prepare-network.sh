#!/bin/bash
# Called only by the unattended bootstrap, before each DietPi stage.
set -eu
export TERM=linux
while true; do
    if curl --fail --silent --location --connect-timeout 6 --max-time 15 \
        --output /dev/null https://deb.debian.org/debian/dists/trixie/InRelease &&
       curl --fail --silent --location --connect-timeout 6 --max-time 15 \
        --output /dev/null https://dietpi.com/apt/dists/trixie/InRelease; then
        exit 0
    fi
    echo 'PepisOs · In attesa di Internet. Verifica Wi-Fi o collega il cavo Ethernet. Nuovo tentativo fra 15 secondi.'
    if [[ -d /sys/class/net/eth0 ]] && ! ip -4 -o addr show dev eth0 | grep -q 'inet '; then
        ip link set eth0 up || :
        if grep -qs '^1$' /sys/class/net/eth0/carrier; then
            if ! ifquery eth0 >/dev/null 2>&1; then
                /boot/dietpi/dietpi-network apply eth0 || :
            fi
            timeout 40 ifup eth0 || :
        fi
    fi
    sleep 15
done

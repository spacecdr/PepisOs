#!/bin/bash
# Called during the first DietPi upgrade, before it rewrites /etc/issue.d.
set -eu
cd /boot/dietpi
sed -i -e 's/Default Login:/PepisOs - primo accesso/g' \
    -e 's/Password = dietpi (or custom dietpi\.txt entry)/Password iniziale = pepisos (salvo personalizzazione)/g' func/dietpi-banner
sed -i 's/with password "dietpi", respectively the one you chose via "dietpi\.txt"/with the PepisOs default password "pepisos" or your custom password/g' dietpi-login

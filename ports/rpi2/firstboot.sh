#!/bin/bash
# Own tty1 until the appliance is ready. Tty2 remains an emergency shell.
set -Eeuo pipefail
state=/var/lib/pepisos
mkdir -p "$state"
exec > >(tee -a "$state/firstboot.log") 2>&1
trap 'echo "PepisOs · Errore alla riga $LINENO. Riprovo tra 45 secondi. Diagnostica con Ctrl+Alt+F2."' ERR
export G_DIETPI_LOGIN=1 G_INTERACTIVE=0 DEBIAN_FRONTEND=noninteractive TERM=linux
/bin/bash /boot/pepisos-progress.sh &
progress=$!
trap 'kill "$progress" 2>/dev/null || :' EXIT
test -e /boot/dietpi/.install_stage
if [[ ! -d /lib/modules/$(uname -r) ]]; then
    echo "Moduli kernel mancanti, controlla il boot su tty2"
    exit 1
fi
if [[ -f /run/pepisos-attempt ]]; then rm -f /run/pepisos-attempt; fi
stage=$(cat /boot/dietpi/.install_stage)
echo "PepisOs · Preparazione DietPi · fase $stage"
if [[ $stage == 0 || $stage == 1 ]]; then
    if [[ $stage == 0 ]]; then
        device=$(findmnt -Ufnro SOURCE /)
        tune2fs -l "$device" | grep 'Filesystem features:.*has_journal'
    fi
    sed 's/^AUTO_SETUP_AUTOMATED=.*/AUTO_SETUP_AUTOMATED=1/' /boot/dietpi.txt > /boot/dietpi.txt.arm
    chmod 600 /boot/dietpi.txt.arm
    mv /boot/dietpi.txt.arm /boot/dietpi.txt
    # Replace the standalone ICMP test
    # in a private copy. curl verifies TLS and APT still verifies signatures.
    for step in dietpi-update dietpi-software; do
        stage=$(cat /boot/dietpi/.install_stage)
        [[ $stage != 2 ]] || break
        if [[ $step == dietpi-update && $stage == 1 ]]; then continue; fi
        source=/boot/dietpi/$step
        test "$(grep -c '^[[:space:]]*G_CHECK_NET[[:space:]]*$' "$source")" = 1
        sed 's@^[[:space:]]*G_CHECK_NET[[:space:]]*$@/bin/bash /boot/pepisos-network.sh || exit 1@' "$source" > "/run/pepisos-$step"
        # DietPi replaces its login scripts before regenerating the first-run issue.
        if [[ $step == dietpi-update ]]; then
            sed 's@^\([[:space:]]*\)/boot/dietpi/func/dietpi-banner issue$@\1/bin/bash /boot/pepisos-login-hints.sh\n\1/boot/dietpi/func/dietpi-banner issue@' "/run/pepisos-$step" > "/run/pepisos-update.tmp"
            mv "/run/pepisos-update.tmp" "/run/pepisos-$step"
        fi
        bash -n "/run/pepisos-$step"
        if [[ $step == dietpi-update ]]; then
            bash "/run/pepisos-$step" 1
            test "$(cat /boot/dietpi/.install_stage)" = 1
            if [[ ! -d /lib/modules/$(uname -r) ]]; then
                echo 'PepisOs · Riavvio dopo aggiornamento del kernel'
                sync
                systemctl reboot --no-block
                exit 0
            fi
        else
            bash "/run/pepisos-$step"
        fi
    done
fi
test "$(cat /boot/dietpi/.install_stage)" = 2
if [[ ! -e $state/arm-ready ]]; then
    # DietPi has a local hook but does not propagate failures of custom scripts.
    if [[ -e /run/pepisos-attempt ]]; then
        rm -f /run/pepisos-attempt
        exit 1
    fi
    bash /boot/Automation_Custom_Script.sh
fi
test -e "$state/arm-ready"
sync
echo 'PepisOs · Configurazione completata. Riavvio.'
systemctl reboot --no-block

#!/bin/bash
set -Eeuo pipefail
state=/var/lib/pepisos
mkdir -p "$state"
exec 8>/run/pepisos-arm.lock
flock -n 8 || exit 1
[[ ! -e $state/arm-ready ]] || exit 0
touch /run/pepisos-attempt
exec > >(tee -a "$state/arm-install.log") 2>&1
trap 'echo "PepisOs · Installazione interrotta alla riga $LINENO. Verrà ripresa automaticamente."' ERR
export DEBIAN_FRONTEND=noninteractive
test "$(dpkg --print-architecture)" = @ARCH@
grep -aEq '@MODEL@' /proc/device-tree/model
echo '1/5 · Verifica PepisOs 3.6 ARM'
echo '@SHA256@  /boot/pepisos-arm.tgz' | sha256sum -c -
if [[ ! -e $state/arm-extracted ]]; then
    tar xzf /boot/pepisos-arm.tgz -C /
    touch "$state/arm-extracted"
fi
cd "$state/build"
if [[ ! -e $state/arm-packages ]]; then
    echo '2/5 · Download e installazione pacchetti ARM'
    mkdir -p "$state/apt-lists/partial"
    # Also used by apt-extracttemplates, which ignores apt-get CLI flags.
    conf=/etc/apt/apt.conf.d/99pepisos-firstboot
    policy=/usr/sbin/policy-rc.d
    cleanup() {
        if cmp -s /boot/pepisos-apt.conf "$conf"; then rm -f "$conf"; fi
        if grep -qs '^# PepisOs bootstrap$' "$policy"; then rm -f "$policy"; fi
    }
    trap cleanup EXIT
    install -m644 /boot/pepisos-apt.conf "$conf"
    if [[ ! -e $policy && ! -L $policy ]]; then
        printf '#!/bin/sh\n# PepisOs bootstrap\nexit 101\n' > "$policy"
        chmod 755 "$policy"
    fi
    /bin/bash /boot/pepisos-network.sh
    apt-get update
    dpkg --force-confold --configure -a || apt-get -o Dpkg::Use-Pty=0 -y --no-remove -f install
    test -s "$state/apt-lists/deb.debian.org_debian_dists_trixie_main_binary-@ARCH@_Packages"
    mapfile -t packages < packages
    apt-get -o Dpkg::Use-Pty=0 -y --no-install-recommends --no-remove install "${packages[@]}"
    test -z "$(dpkg --audit)"
    touch "$state/arm-packages"
    apt-get clean
    cleanup
    trap - EXIT
    rm -rf -- "$state/apt-lists" "$state/apt-lists-cache.bin"
fi
bash configure.sh

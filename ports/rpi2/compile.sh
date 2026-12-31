#!/bin/bash
set -euo pipefail
cd /var/lib/pepisos/build
base=/opt/pepisos
install -d "$base/bin"
# Use the verified Pi 2 binary if included. Keep a native source fallback.
if [[ ! -x "$base/bin/emulationstation" ]]; then
    mkdir -p es
    tar xzf es.tar.gz -C es --strip-components=1
    if [[ -f emulationstation.armhf ]] && ldd ./emulationstation.armhf >/run/pepisos-es-libs && ! grep -q "not found" /run/pepisos-es-libs; then
        install -m755 emulationstation.armhf es/emulationstation
    else
        cmake -S es -B es/build -DUSE_MESA_GLES=ON -DCMAKE_BUILD_TYPE=Release
        cmake --build es/build --parallel 1
    fi
    cp -a es/resources "$base/bin/"
    install -m755 es/emulationstation "$base/bin/emulationstation"
fi
if [[ ! -x /usr/local/bin/scrcpy || ! -f /usr/local/share/scrcpy/scrcpy-server ]]; then
    mkdir -p scrcpy
    tar xzf scrcpy.tar.gz -C scrcpy --strip-components=1
    cp scrcpy-server scrcpy/
    cd scrcpy
    meson setup build --buildtype=release --strip -Dprebuilt_server="$PWD/scrcpy-server"
    ninja -C build -j2 install
fi
ldd -r "$base/bin/emulationstation" > /run/pepisos-es-libs
if grep -E 'not found|undefined symbol' /run/pepisos-es-libs; then exit 1; fi
"$base/bin/emulationstation" --help >/dev/null
test -s /usr/local/share/scrcpy/scrcpy-server
/usr/local/bin/scrcpy --version

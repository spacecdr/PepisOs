#!/bin/sh
# Keep the PepisOs UCM workaround local to its codec. Other cards use PA/udev.
set -eu
profile=/run/pepisos-audio-profile.pa
n=0
while [ ! -e /dev/snd/controlC0 ] && [ "$n" -lt 50 ]; do
    n=$((n+1))
    sleep 0.2
done
if [ -d /proc/asound/sofessx8336 ] && alsaucm -c hw:sofessx8336 set _verb HiFi set _enadev Speaker set _enadev Mic 2>/dev/null; then
    for setting in 'Headphone Mixer:80%' 'DAC:65%' 'ADC:70%' 'ADC PGA Gain:45%' 'Internal Mic:on' 'Headphone:100%' 'Speaker:on'; do
        amixer -q -c sofessx8336 sset "${setting%:*}" "${setting#*:}" || true
    done
    cat > "$profile.tmp" <<'PA'
load-module module-alsa-sink device=plughw:CARD=sofessx8336,DEV=0 sink_name=pepisos_internal sink_properties=device.description=PepisOs rate=48000 channels=2
set-default-sink pepisos_internal
PA
else
    echo 'load-module module-udev-detect' > "$profile.tmp"
fi
chmod 644 "$profile.tmp"
mv "$profile.tmp" "$profile"

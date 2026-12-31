#!/bin/bash
# Show useful progress even during quiet APT phases, without consuming stdin.
set -u
log=/var/lib/pepisos/arm-install.log
start=$SECONDS
while sleep 12; do
    elapsed=$((SECONDS-start))
    if [[ ! -e /var/lib/pepisos/arm-extracted ]]; then
        printf 'PepisOs · Preparazione DietPi e verifica file · %02d:%02d · Non spegnere\n' "$((elapsed/60))" "$((elapsed%60))"
        continue
    fi
    [[ -e "$log" ]] || continue
    phase=$(grep -E '^[1-5]/5 · ' "$log" | tail -1)
    if [[ $phase != '2/5 · '* ]]; then
        printf 'PepisOs · %s · %02d:%02d · Non spegnere\n' "$phase" "$((elapsed/60))" "$((elapsed%60))"
        continue
    fi
    count=$(awk '/^2\/5 · /{n=0;c=0;t=0} / newly installed,/{t=$3} /^Unpacking /{n++} /^Setting up /{c++} END{if(t>0)printf " · estratti %d/%d · configurati %d",n,t,(c>t?t:c)}' "$log")
    echo "PepisOs · $(date +%H:%M:%S) · APT · $(du -sm /var/cache/apt/archives 2>/dev/null | cut -f1) MiB in cache$count"
done

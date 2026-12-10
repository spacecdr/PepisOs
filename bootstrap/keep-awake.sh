#!/bin/sh
# Never blank consoles automatically. Explicit suspend/poweroff remain available.
if [ -w /sys/module/kernel/parameters/consoleblank ]; then
    printf '0\n' > /sys/module/kernel/parameters/consoleblank
fi
for console in /dev/tty1 /dev/tty2 /dev/tty3 /dev/tty4 /dev/tty5 /dev/tty6; do
    [ -c "$console" ] || continue
    TERM=linux setterm --blank 0 --powerdown 0 --powersave off < "$console" > "$console" 2>/dev/null || true
done

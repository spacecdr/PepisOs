#!/bin/sh
# EFI fb0 is replaced by i915; opening it before that leaves an orphan mmap.
n=0
while [ "$n" -lt 150 ]; do
    name=$(cat /sys/class/graphics/fb0/name 2>/dev/null || true)
    if [ -c /dev/fb0 ] && { [ "$n" -ge 25 ] || { [ -n "$name" ] && [ "$name" != simple ] && [ "$name" != simpledrmdrmfb ] && [ "$name" != "EFI VGA" ]; }; }; then
        /usr/bin/chvt 1
        exit 0
    fi
    n=$((n+1))
    sleep 0.2
done
echo 'Framebuffer not ready' >&2
exit 1

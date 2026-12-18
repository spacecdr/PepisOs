#!/usr/bin/python3
"""Give Sway exclusive graphical use of tty1 while seatd runs without VT binding."""
from array import array
import fcntl
import json
import os
from pathlib import Path
import sys

STATE = Path('/run/pepisos-vt-state')
KDSETMODE, KDGETMODE = 0x4B3A, 0x4B3B
KDGKBMODE, KDSKBMODE = 0x4B44, 0x4B45
KD_GRAPHICS, K_OFF = 1, 4


def mode(fd, code):
    value = array('i',[0])
    fcntl.ioctl(fd,code,value,True)
    return value[0]


def main():
    fd=os.open('/dev/tty1',os.O_RDWR|os.O_NOCTTY)
    try:
        if sys.argv[1]=='start':
            if not STATE.exists():
                STATE.write_text(json.dumps([mode(fd,KDGETMODE),mode(fd,KDGKBMODE)]))
            fcntl.ioctl(fd,KDSETMODE,KD_GRAPHICS)
            fcntl.ioctl(fd,KDSKBMODE,K_OFF)
        elif STATE.exists():
            display,keyboard=json.loads(STATE.read_text())
            fcntl.ioctl(fd,KDSKBMODE,keyboard)
            fcntl.ioctl(fd,KDSETMODE,display)
            STATE.unlink()
    finally:
        os.close(fd)


if __name__=='__main__':
    main()

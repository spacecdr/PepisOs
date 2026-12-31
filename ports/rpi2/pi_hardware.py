"""Rendering budget and decoder selection. A connector mode is never a render cap."""
from pathlib import Path
import os, re


def detect():
    try:
        model = Path('/proc/device-tree/model').read_bytes().decode('ascii', 'ignore')
    except OSError:
        return 0
    match = re.match(r'Raspberry Pi ([2345])\b', model)
    return int(match[1]) if match else 0


def devices():
    names = set()
    for path in Path('/sys/class/video4linux').glob('video*/name'):
        try:
            if os.access('/dev/'+path.parent.name, os.R_OK | os.W_OK):
                names.add(path.read_text().strip())
        except OSError:
            continue
    return names


def budget(model):
    return (1920,1080) if model in (4,5) else (1280,720)


def codecs(model, names):
    h264 = model in (2,3,4) and 'bcm2835-codec-decode' in names
    hevc = model in (4,5) and any(n.startswith(('rpivid','rpi-hevc-dec')) for n in names)
    return h264, hevc


MODEL = detect()
WIDTH, HEIGHT = budget(MODEL)
H264, HEVC = codecs(MODEL, devices())
HWDEC = ','.join(k for k,ok in (('v4l2m2m',H264),('drm',HEVC)) if ok) or 'no'
CODECS = ','.join(k for k,ok in (('h264',H264),('hevc',HEVC)) if ok) or 'all'
OUTPUT = 'dmabuf-wayland' if H264 else 'gpu'


def auto_factor(width,height):
    return min(1.0, WIDTH/max(1,width), HEIGHT/max(1,height))


def mirror_args():
    # UxPlay 1.71 takes the GStreamer fragment as one argument. Only drop
    # decoded frames: dropping H.264 reference frames corrupts later frames.
    return ['-s',f'{WIDTH}x{HEIGHT}@30','-fps','30','-vsync','no',
            *(['-bt709'] if H264 else []), '-vd','decodebin',
            '-vc','queue leaky=downstream max-size-buffers=2 max-size-bytes=0 max-size-time=0 ! videoconvert',
            '-vs','waylandsink']


def android_args():
    return ['--vo='+('dmabuf-wayland,gpu' if H264 else 'gpu'),
            '--opengl-es=yes','--gpu-context=wayland','--hwdec-codecs=h264',
            '--hwdec='+('v4l2m2m' if H264 else 'no')]

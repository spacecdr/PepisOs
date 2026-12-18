"""Absolute evdev touchscreen input for the console and IPTV surfaces."""
import subprocess
import time
from evdev import ecodes as E

class ScreenTouch:
    def __init__(self, dev, caps):
        axes = dict(caps.get(E.EV_ABS, []))
        self.mt = E.ABS_MT_POSITION_X in axes and E.ABS_MT_POSITION_Y in axes
        self.xcode, self.ycode = ((E.ABS_MT_POSITION_X, E.ABS_MT_POSITION_Y)
                                  if self.mt else (E.ABS_X, E.ABS_Y))
        self.axes = [axes[self.xcode], axes[self.ycode]]
        self.slot = 0
        self.position = [None, None]
        self.active = self.released = False
        self.matrix = (1, 0, 0, 0, 1, 0)
        data = subprocess.run(['udevadm','info','-q','property','-n',dev.path],
                              capture_output=True,text=True,timeout=2).stdout
        for line in data.splitlines():
            if line.startswith('LIBINPUT_CALIBRATION_MATRIX='):
                try: values = tuple(map(float,line.split('=',1)[1].split()))
                except ValueError: continue
                if len(values)==6:self.matrix=values

    def event(self, ui, ev, width, height):
        if ev.type==E.EV_ABS:
            if ev.code==E.ABS_MT_SLOT:self.slot=ev.value
            elif self.slot==0:
                if ev.code==E.ABS_MT_TRACKING_ID:
                    self.released |= ev.value<0 and self.active
                    self.active=ev.value>=0
                elif ev.code in (self.xcode,self.ycode):
                    idx=int(ev.code==self.ycode)
                    axis=self.axes[idx]
                    self.position[idx]=(ev.value-axis.min)/max(1,axis.max-axis.min)
        elif ev.type==E.EV_KEY and ev.code==E.BTN_TOUCH:
            self.released |= ev.value==0 and self.active
            self.active=bool(ev.value)
        elif ev.type==E.EV_SYN and ev.code==E.SYN_REPORT:
            click=self.released
            self.released=False
            if (self.active or click) and None not in self.position:
                x,y=self.position
                a,b,c,d,e,f=self.matrix
                x,y=a*x+b*y+c,d*x+e*y+f
                display=ui.gpu or getattr(ui,'video',None) or ui
                if hasattr(display,'width') and hasattr(display,'height'):
                    w,h=display.width,display.height
                    scale=min(w/width,h/height)
                    x=(x*w-(w-width*scale)/2)/(width*scale)
                    y=(y*h-(h-height*scale)/2)/(height*scale)
                if 0<=x<=1 and 0<=y<=1:
                    point=[round(x*(width-1)),round(y*(height-1))]
                    if ui.cursor!=point:ui.cursor_moved=time.monotonic()
                    ui.cursor[:]=point
                    ui.keyboard_navigation=False
                    if click:ui.click()

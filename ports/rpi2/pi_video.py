"""Raspberry Pi video path. Send V4L2 frames to Wayland and draw the menu separately."""
import ctypes as c
import os
import queue
import threading
import time

from PIL import Image
import pi_hardware as pi
from display_session import apply
from iptv_video import Video as Base, bind, Event, EndFile, P, I, buffer_options


class Video(Base):
    def __init__(self, deinterlace=False, buffer=False):
        if not apply():
            raise RuntimeError('Sessione Wayland assente')
        os.environ['GDK_BACKEND'] = 'wayland'
        import gi
        gi.require_version('Gtk', '3.0')
        gi.require_version('GtkLayerShell', '0.1')
        from gi.repository import Gtk, Gdk, GtkLayerShell as Layer
        self.gtk = Gtk
        self.window = win = Gtk.Window()
        win.set_visual(win.get_screen().get_rgba_visual())
        win.set_app_paintable(True)
        Layer.init_for_window(win)
        Layer.set_namespace(win, 'pepisos-iptv')
        Layer.set_layer(win, Layer.Layer.OVERLAY)
        Layer.set_keyboard_mode(win, Layer.KeyboardMode.NONE)
        for edge in (Layer.Edge.TOP, Layer.Edge.LEFT, Layer.Edge.RIGHT, Layer.Edge.BOTTOM):
            Layer.set_anchor(win, edge, True)
        win.connect('draw', self.draw)
        win.connect('realize', lambda w: w.get_window().set_cursor(
            Gdk.Cursor.new_for_display(w.get_display(), Gdk.CursorType.BLANK_CURSOR)))
        display = win.get_display()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        geometry = monitor.get_geometry()
        self.width, self.height = geometry.width, geometry.height
        self.device = 'VC4 · Wayland'
        self.surface = self.last_draw = None
        self.cursor = None
        self.opacity = 0
        self.timings = {}
        self.commands, self.events = queue.Queue(), queue.Queue()
        self.snapshot = {}
        self.generation = self.frames_rendered = 0
        self.running = True
        self.m = c.CDLL('libmpv.so.2')
        for name, args, restype in (
            ('mpv_create', [], P), ('mpv_initialize', [P], I),
            ('mpv_set_option_string', [P,c.c_char_p,c.c_char_p], I),
            ('mpv_get_property_string', [P,c.c_char_p], P),
            ('mpv_command', [P,c.POINTER(c.c_char_p)], I),
            ('mpv_wait_event', [P,c.c_double], c.POINTER(Event)),
            ('mpv_free', [P], None), ('mpv_terminate_destroy', [P], None)):
            setattr(self, name, bind(self.m, name, args, restype))
        self.handle = self.mpv_create()
        if not self.handle:
            raise RuntimeError('mpv non disponibile')
        options = {
            'vo':pi.OUTPUT, 'hwdec':pi.HWDEC, 'hwdec-codecs':pi.CODECS,
            'gpu-context':'wayland', 'opengl-es':'yes', 'fullscreen':'yes',
            'profile':'fast', 'gpu-hwdec-interop':'auto', 'video-sync':'audio',
            'deinterlace':'auto' if deinterlace else 'no', 'framedrop':'vo',
            'ao':'pulse', 'audio-device':'auto', 'audio-samplerate':'48000',
            'audio-channels':'stereo', 'audio-format':'s16', 'gapless-audio':'yes',
            'audio-stream-silence':'yes', 'volume':'100', 'config':'no',
            'terminal':'no', 'idle':'yes', 'keep-open':'no', 'osc':'no',
            'cursor-autohide':'always', 'input-default-bindings':'no',
            'input-vo-keyboard':'no', 'input-cursor':'no', 'ytdl':'no',
            'osd-level':'0', 'network-timeout':'15', 'demuxer-max-bytes':'16777216',
            **buffer_options(buffer)}
        for key, value in options.items():
            if self.mpv_set_option_string(self.handle,key.encode(),value.encode()) < 0:
                print('IPTV opzione non disponibile',key,flush=True)
        if self.mpv_initialize(self.handle) < 0:
            raise RuntimeError('Inizializzazione mpv fallita')
        self.worker = threading.Thread(target=self.control, daemon=True)
        self.worker.start()

    def send(self,*args):
        data = (c.c_char_p*(len(args)+1))(*(str(a).encode() for a in args),None)
        return self.mpv_command(self.handle,data)

    def control(self):
        generation = 0
        last = 0
        entry = started = source = None
        direct = True
        properties = ('current-vo','video-codec','deinterlace','demuxer-cache-duration',
                      'cache','cache-pause','cache-pause-initial','container-fps','time-pos',
                      'pause','paused-for-cache','video-params/w','video-params/h',
                      'hwdec-current','audio-codec-name','aid','mute','volume','current-ao',
                      'audio-device','audio-pts','frame-drop-count','decoder-frame-drop-count',
                      'avsync','estimated-vf-fps','estimated-frame-number','vo-configured')

        def tune(args, fast):
            self.send('set','vo',pi.OUTPUT if fast else 'gpu')
            self.send('set','hwdec',pi.HWDEC if fast else 'no')
            self.send('set','aid','auto')
            if self.send(*args) < 0:
                self.events.put((generation,'end',4))
                return None
            value = self.prop('playlist/0/id')
            return int(value) if value is not None else None

        while self.running:
            while not self.commands.empty():
                generation,args = self.commands.get_nowait()
                if args[0]=='loadfile':
                    source, direct, started = args, True, None
                    entry = tune(source,True)
                else:
                    if args[0]=='stop':
                        source = entry = started = None
                    self.send(*args)
            event = self.mpv_wait_event(self.handle,.025).contents
            if event.id==6 and event.data:
                started = c.c_int64.from_address(event.data).value
            elif event.id==7 and event.data:
                end = EndFile.from_address(event.data)
                if entry is not None and end.entry==entry:
                    if end.reason==5 and end.count>0:
                        entry=end.insert
                    elif end.reason==4 and direct and source and end.error in (-12,-13,-14,-15,-16,-17,-18):
                        direct,started=False,None
                        entry=tune(source,False)
                    elif end.reason not in (2,3):
                        self.events.put((generation,'end',end.reason))
            elif event.id==8 and entry is not None and entry==started:
                self.events.put((generation,'loaded',None))
            if time.monotonic()-last<.33:
                continue
            last=time.monotonic()
            snap={k:self.prop(k) for k in properties}
            if (source and direct and started==entry and entry is not None and
                    snap['current-vo']=='dmabuf-wayland' and snap['hwdec-current']=='no'
                    and snap['video-params/w']):
                direct,started=False,None
                entry=tune(source,False)
                continue
            snap.update(generation=generation,moving_video=False)
            self.snapshot=snap

    def upload(self,pixels,box,size):
        import cairo
        x,y,r,b=box
        image=Image.frombytes('RGBA',(r-x,b-y),pixels)
        data=bytearray(image.convert('RGBa').tobytes('raw','BGRa'))
        self.surface=cairo.ImageSurface.create_for_data(data,cairo.FORMAT_ARGB32,r-x,b-y)
        self.xy,self.size=(x,y),size
        self.last_draw=None

    def draw(self,win,ctx):
        import cairo
        self.width,self.height=win.get_allocated_width(),win.get_allocated_height()
        ctx.set_operator(cairo.OPERATOR_CLEAR)
        ctx.paint()
        ctx.set_operator(cairo.OPERATOR_OVER)
        def viewport(w,h):
            scale=min(self.width/w,self.height/h)
            ctx.translate((self.width-w*scale)/2,(self.height-h*scale)/2)
            ctx.scale(scale,scale)
        if self.opacity and self.surface:
            ctx.save()
            viewport(*self.size)
            ctx.set_source_surface(self.surface,*self.xy)
            ctx.paint_with_alpha(self.opacity)
            ctx.restore()
        if self.cursor:
            viewport(1280,720)
            ctx.translate(*self.cursor)
            ctx.move_to(1,1)
            for x,y in ((5,25),(11,18),(19,19)):
                ctx.line_to(x,y)
            ctx.close_path()
            ctx.set_source_rgb(.95,.91,.81)
            ctx.fill_preserve()
            ctx.set_source_rgb(.05,.07,.07)
            ctx.stroke()
        return True

    def present(self,video=True,screenshot=None,cursor=None,overlay=True,opacity=1.):
        self.cursor=cursor
        self.opacity=round(opacity,2) if overlay else 0
        state=(self.cursor,self.opacity)
        if state!=self.last_draw:
            self.last_draw=state
            if self.opacity or cursor:
                if not self.window.get_visible():
                    self.window.show_all()
                self.window.queue_draw()
            elif self.window.get_visible():
                self.window.hide()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)
        if screenshot:
            if video:
                self.command('screenshot-to-file',screenshot,'video')
            elif self.surface:
                self.surface.write_to_png(screenshot)

    def close(self):
        self.running=False
        self.worker.join(timeout=3)
        self.window.destroy()
        if not self.worker.is_alive():
            self.mpv_terminate_destroy(self.handle)

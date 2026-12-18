"""SDL KMS/GLES video compositor and libmpv. All GL stays on the main thread."""
import ctypes as c, os, queue, threading, time
from pathlib import Path
from PIL import Image, ImageDraw
P=c.c_void_p;I=c.c_int;U=c.c_uint;F=c.c_float
class Param(c.Structure):_fields_=[('type',I),('data',P)]
class FBO(c.Structure):_fields_=[('fbo',I),('w',I),('h',I),('format',I)]
PROC=c.CFUNCTYPE(P,P,c.c_char_p)
class Init(c.Structure):_fields_=[('proc',PROC),('ctx',P)]
class DRM(c.Structure):_fields_=[('fd',I),('crtc',I),('connector',I),('atomic',P),('render_fd',I)]
class Event(c.Structure):_fields_=[('id',I),('error',I),('userdata',c.c_uint64),('data',P)]
class EndFile(c.Structure):
 _fields_=[('reason',I),('error',I),('entry',c.c_int64),('insert',c.c_int64),('count',I)]

def bind(lib,name,args,result):
 fn=getattr(lib,name);fn.argtypes=args;fn.restype=result;return fn
def hwdec_mode(render_node=Path('/sys/class/drm/renderD128/device')):
 # GK107M on the iMac13,2 can fault the Nouveau video engine on a VA-API probe.
 # Keep the GLES compositor active and avoid probing this specific decoder.
 try:
  if ((render_node/'vendor').read_text().strip()=='0x10de' and
      (render_node/'device').read_text().strip()=='0x0fe0' and
      (render_node/'driver').resolve().name=='nouveau'):
   return 'no'
 except OSError:pass
 return 'vaapi,vaapi-copy'

def video_target(width,height,limit_hd):
 if limit_hd:
  scale=min(1.,1920/width,1080/height)
  return max(1,round(width*scale)),max(1,round(height*scale))
 return width,height

BUFFER_SECONDS=12
def buffer_options(enabled):
 return {'cache':'yes' if enabled else 'no',
         'cache-secs':str(BUFFER_SECONDS if enabled else 1),
         'demuxer-readahead-secs':str(BUFFER_SECONDS if enabled else 1),
         'cache-pause':'no',
         'cache-pause-initial':'no'}

class Video:
 def __init__(self,deinterlace=False,buffer=False):
  from display_session import apply
  if not apply():os.environ['SDL_VIDEODRIVER']='kmsdrm'
  os.environ['PULSE_SERVER']='unix:/run/pepisos-audio/native';self.s=c.CDLL('libSDL2-2.0.so.0');self.gl=c.CDLL('libGLESv2.so.2');self.m=c.CDLL('libmpv.so.2');self.timings={};self.commands=queue.Queue();self.events=queue.Queue();self.running=True;self.snapshot={};self.generation=0;self.frames_rendered=0
  for name,args,res in [('SDL_Init',[U],I),('SDL_GL_SetAttribute',[I,I],I),('SDL_CreateWindow',[c.c_char_p,I,I,I,I,U],P),('SDL_GL_CreateContext',[P],P),('SDL_GL_GetProcAddress',[c.c_char_p],P),('SDL_GL_SetSwapInterval',[I],I),('SDL_GL_SwapWindow',[P],None),('SDL_GL_GetDrawableSize',[P,c.POINTER(I),c.POINTER(I)],None),('SDL_PollEvent',[P],I),('SDL_ShowCursor',[I],I),('SDL_GL_DeleteContext',[P],None),('SDL_DestroyWindow',[P],None),('SDL_Quit',[],None)]:setattr(self,name,bind(self.s,name,args,res))
  if self.SDL_Init(0x20|0x4000)<0:raise RuntimeError('SDL video non disponibile')
  self.SDL_GL_SetAttribute(17,3);self.SDL_GL_SetAttribute(18,0);self.SDL_GL_SetAttribute(21,4);self.SDL_GL_SetAttribute(5,1)
  self.window=self.SDL_CreateWindow(b'PepisOs IPTV',0,0,1920,1080,0x1001|2|4|0x2000);self.context=self.SDL_GL_CreateContext(self.window)
  if not self.context:raise RuntimeError('Impossibile creare contesto GLES')
  self.SDL_ShowCursor(0)
  print('IPTV SDL cursor hidden:',self.SDL_ShowCursor(-1)==0,flush=True)
  self.SDL_GL_SetSwapInterval(0);w=I();h=I();self.SDL_GL_GetDrawableSize(self.window,c.byref(w),c.byref(h));self.width,self.height=w.value,h.value
  specs=[('glGetString',[U],c.c_char_p),('glCreateShader',[U],U),('glShaderSource',[U,I,c.POINTER(c.c_char_p),c.POINTER(I)],None),('glCompileShader',[U],None),('glGetShaderiv',[U,U,c.POINTER(I)],None),('glGetShaderInfoLog',[U,I,c.POINTER(I),c.c_char_p],None),('glCreateProgram',[],U),('glAttachShader',[U,U],None),('glBindAttribLocation',[U,U,c.c_char_p],None),('glLinkProgram',[U],None),('glUseProgram',[U],None),('glGenTextures',[I,c.POINTER(U)],None),('glBindTexture',[U,U],None),('glTexParameteri',[U,U,I],None),('glTexImage2D',[U,I,I,I,I,I,U,U,P],None),('glActiveTexture',[U],None),('glGetUniformLocation',[U,c.c_char_p],I),('glUniform1i',[I,I],None),('glUniform1f',[I,F],None),('glGenBuffers',[I,c.POINTER(U)],None),('glBindBuffer',[U,U],None),('glBufferData',[U,c.c_ssize_t,P,U],None),('glVertexAttribPointer',[U,I,U,U,I,P],None),('glEnableVertexAttribArray',[U],None),('glDrawArrays',[U,I,I],None),('glViewport',[I,I,I,I],None),('glDisable',[U],None),('glEnable',[U],None),('glBlendFunc',[U,U],None),('glGenFramebuffers',[I,c.POINTER(U)],None),('glFramebufferTexture2D',[U,U,U,U,I],None),('glBindFramebuffer',[U,U],None),('glClearColor',[F,F,F,F],None),('glClear',[U],None),('glReadPixels',[I,I,I,I,U,U,P],None),('glPixelStorei',[U,I],None)]
  for name,args,res in specs:setattr(self,name,bind(self.gl,name,args,res))
  self.device=self.glGetString(0x1f01).decode();print('IPTV GPU:',self.device,flush=True)
  if 'llvmpipe' in self.device.lower():raise RuntimeError('GPU hardware richiesta')
  vs=b'attribute vec2 pos; attribute vec2 uv; varying vec2 tex; void main(){tex=uv;gl_Position=vec4(pos,0.,1.);}'
  fs=b'precision mediump float; varying vec2 tex; uniform sampler2D image; uniform float opacity; void main(){vec4 c=texture2D(image,tex);gl_FragColor=vec4(c.rgb,c.a*opacity);}'
  def shader(kind,src):
   obj=self.glCreateShader(kind);p=c.c_char_p(src);self.glShaderSource(obj,1,c.byref(p),None);self.glCompileShader(obj);ok=I();self.glGetShaderiv(obj,0x8b81,c.byref(ok))
   if not ok.value:raise RuntimeError('Shader compilation failed')
   return obj
  self.program=self.glCreateProgram();self.glAttachShader(self.program,shader(0x8b31,vs));self.glAttachShader(self.program,shader(0x8b30,fs));self.glBindAttribLocation(self.program,0,b'pos');self.glBindAttribLocation(self.program,1,b'uv');self.glLinkProgram(self.program);self.opacity=self.glGetUniformLocation(self.program,b'opacity')
  self.texture=U();self.glGenTextures(1,c.byref(self.texture));self.glBindTexture(0xde1,self.texture);self.glTexParameteri(0xde1,0x2801,0x2601);self.glTexParameteri(0xde1,0x2800,0x2601);self.glTexParameteri(0xde1,0x2802,0x812f);self.glTexParameteri(0xde1,0x2803,0x812f)
  self.pointer=U();self.glGenTextures(1,c.byref(self.pointer));self.glBindTexture(0xde1,self.pointer);self.glTexParameteri(0xde1,0x2801,0x2601);self.glTexParameteri(0xde1,0x2800,0x2601);self.glTexParameteri(0xde1,0x2802,0x812f);self.glTexParameteri(0xde1,0x2803,0x812f);cursor=Image.new('RGBA',(24,30),(0,0,0,0));ImageDraw.Draw(cursor).polygon([(1,1),(5,25),(11,18),(19,19)],fill='#f3e7ce',outline='#0b1113');self.glTexImage2D(0xde1,0,0x1908,24,30,0,0x1908,0x1401,c.c_char_p(cursor.tobytes()))
  hwdec=hwdec_mode();self.limit_hd=hwdec=='no'
  self.target=video_target(self.width,self.height,self.limit_hd)
  vertices=(F*16)(-1,1,0,0, -1,-1,0,1, 1,1,1,0, 1,-1,1,1);self.vertices=vertices;self.video_texture=U();self.glGenTextures(1,c.byref(self.video_texture));self.glBindTexture(0xde1,self.video_texture);self.glTexParameteri(0xde1,0x2801,0x2601);self.glTexParameteri(0xde1,0x2800,0x2601);self.glTexParameteri(0xde1,0x2802,0x812f);self.glTexParameteri(0xde1,0x2803,0x812f);self.glTexImage2D(0xde1,0,0x1908,*self.target,0,0x1908,0x1401,None);self.video_fbo=U();self.glGenFramebuffers(1,c.byref(self.video_fbo));self.glBindFramebuffer(0x8d40,self.video_fbo);self.glFramebufferTexture2D(0x8d40,0x8ce0,0xde1,self.video_texture,0);self.glClearColor(0,0,0,1);self.glClear(0x4000);self.glBindFramebuffer(0x8d40,0);self.vbo=U();self.glGenBuffers(1,c.byref(self.vbo));self.glBindBuffer(0x8892,self.vbo);self.glBufferData(0x8892,c.sizeof(vertices),vertices,0x88e4)
  for name,args,res in [('mpv_create',[],P),('mpv_set_option_string',[P,c.c_char_p,c.c_char_p],I),('mpv_initialize',[P],I),('mpv_command',[P,c.POINTER(c.c_char_p)],I),('mpv_get_property_string',[P,c.c_char_p],P),('mpv_free',[P],None),('mpv_wait_event',[P,c.c_double],c.POINTER(Event)),('mpv_render_context_create',[c.POINTER(P),P,c.POINTER(Param)],I),('mpv_render_context_render',[P,c.POINTER(Param)],I),('mpv_render_context_update',[P],c.c_uint64),('mpv_render_context_report_swap',[P],None),('mpv_render_context_free',[P],None),('mpv_terminate_destroy',[P],None)]:setattr(self,name,bind(self.m,name,args,res))
  self.handle=self.mpv_create()
  for k,v in {'vo':'libmpv','hwdec':hwdec,'gpu-hwdec-interop':'no' if hwdec=='no' else 'auto','deinterlace':'auto' if deinterlace else 'no','ao':'pulse','audio-device':'auto','audio-samplerate':'48000','audio-channels':'stereo','audio-format':'s16','gapless-audio':'yes','audio-stream-silence':'yes','audio-spdif':'','terminal':'no','config':'no','idle':'yes','keep-open':'no','input-default-bindings':'no','input-vo-keyboard':'no','osc':'no','ytdl':'no','network-timeout':'15',**buffer_options(buffer),'demuxer-max-bytes':'67108864','msg-level':'all=no','volume':'100','video-sync':'audio','video-timing-offset':'0','framedrop':'vo','opengl-es':'yes'}.items():self.mpv_set_option_string(self.handle,k.encode(),v.encode())
  if self.mpv_initialize(self.handle)<0:raise RuntimeError('mpv initialize failed')
  self.proc=PROC(lambda ctx,name:self.SDL_GL_GetProcAddress(name));init=Init(self.proc,None);api=c.create_string_buffer(b'opengl');self.render_fd=os.open('/dev/dri/renderD128',os.O_RDWR);drm=DRM(-1,0,0,None,self.render_fd);advanced=I(1);params=(Param*5)(Param(1,c.cast(api,P)),Param(2,c.cast(c.byref(init),P)),Param(16,c.cast(c.byref(drm),P)),Param(10,c.cast(c.byref(advanced),P)),Param(0,None));self.render=P()
  if self.mpv_render_context_create(c.byref(self.render),self.handle,params)<0:raise RuntimeError('mpv GL initialization failed')
  self.worker=threading.Thread(target=self.control,daemon=True);self.worker.start();self.eventbuf=(c.c_uint64*8)()
 def command(self,*args):
  if args[0] in ('loadfile','stop'):self.generation+=1
  self.commands.put((self.generation,args))
 def prop(self,name):
  p=self.mpv_get_property_string(self.handle,name.encode())
  if not p:return None
  try:return c.string_at(p).decode()
  finally:self.mpv_free(p)
 def control(self):
  last=0;generation=0;entry=None;started=None
  while self.running:
   try:
    while True:
     generation,args=self.commands.get_nowait()
     if args and args[0]=='loadfile':
      reset=(c.c_char_p*4)(b'set',b'aid',b'auto',None);self.mpv_command(self.handle,reset)
     a=(c.c_char_p*(len(args)+1))(*(str(x).encode() for x in args),None);status=self.mpv_command(self.handle,a)
     if args[0]=='loadfile':
      current=self.prop('playlist/0/id') if status>=0 else None
      entry=int(current) if current is not None else None
      started=None
      if status<0:self.events.put((generation,'end',4))
     elif args[0]=='stop':entry=started=None
   except queue.Empty:pass
   ev=self.mpv_wait_event(self.handle,.02).contents
   if ev.id==6 and ev.data:
    started=c.c_int64.from_address(ev.data).value
   elif ev.id==7 and ev.data:
    end=EndFile.from_address(ev.data)
    if entry is not None and end.entry==entry:
     if end.reason==5 and end.count>0:entry=end.insert
     elif end.reason not in (2,3):self.events.put((generation,'end',end.reason))
   elif ev.id==8 and entry is not None and started==entry:
    self.events.put((generation,'loaded',None))
   if time.monotonic()-last>.25:
    self.snapshot={'generation':generation,'moving_video':bool(self.prop('video-params/w')) and self.prop('current-tracks/video/image')!='yes',**{name:self.prop(name) for name in ('deinterlace','demuxer-cache-duration','cache','cache-pause','cache-pause-initial','container-fps','time-pos','pause','paused-for-cache','video-params/w','video-params/h','hwdec-current','audio-codec-name','aid','mute','volume','current-ao','audio-device','audio-params','audio-out-params','audio-pts','frame-drop-count','decoder-frame-drop-count','avsync','estimated-vf-fps')}};last=time.monotonic()
 def upload(self,pixels,box,size):
  x,y,right,bottom=box
  w,h=size
  # Match the console's centered 16:9 viewport on wider or taller outputs.
  scale=min(self.width/w,self.height/h)
  x0,y0=(self.width-w*scale)/2,(self.height-h*scale)/2
  l,r=(x0+x*scale)*2/self.width-1,(x0+right*scale)*2/self.width-1
  t,b=1-(y0+y*scale)*2/self.height,1-(y0+bottom*scale)*2/self.height
  self.overlay_vertices=(F*16)(l,t,0,0,l,b,0,1,r,t,1,0,r,b,1,1)
  self.glActiveTexture(0x84c0);self.glBindTexture(0xde1,self.texture)
  self.glPixelStorei(0xcf5,1)
  self.glTexImage2D(0xde1,0,0x1908,right-x,bottom-y,0,0x1908,0x1401,c.c_char_p(pixels))
 def present(self,video=True,screenshot=None,cursor=None,overlay=True,opacity=1.):
  while self.SDL_PollEvent(c.byref(self.eventbuf)):pass
  width=I();height=I();self.SDL_GL_GetDrawableSize(self.window,c.byref(width),c.byref(height))
  if width.value>0 and height.value>0 and (width.value,height.value)!=(self.width,self.height):
   self.width,self.height=width.value,height.value
   self.target=video_target(self.width,self.height,self.limit_hd)
   self.glBindTexture(0xde1,self.video_texture);self.glTexImage2D(0xde1,0,0x1908,*self.target,0,0x1908,0x1401,None)
   self.glBindFramebuffer(0x8d40,self.video_fbo);self.glClearColor(0,0,0,1);self.glClear(0x4000);self.glBindFramebuffer(0x8d40,0)
  self.glBindFramebuffer(0x8d40,0);self.glViewport(0,0,self.width,self.height);self.glDisable(0xc11);self.glDisable(0xbe2);self.glClearColor(0,0,0,1);self.glClear(0x4000)
  began=time.perf_counter()
  updated=self.mpv_render_context_update(self.render)
  if video and updated&1:
   fbo=FBO(self.video_fbo.value,*self.target,0);flip=I(0);block=I(0);params=(Param*4)(Param(3,c.cast(c.byref(fbo),P)),Param(4,c.cast(c.byref(flip),P)),Param(12,c.cast(c.byref(block),P)),Param(0,None));self.mpv_render_context_render(self.render,params);self.frames_rendered+=1
  rendered=time.perf_counter()
  self.glBindFramebuffer(0x8d40,0);self.glViewport(0,0,self.width,self.height);self.glDisable(0xc11);self.glDisable(0xb71);self.glDisable(0xb44);self.glEnable(0xbe2);self.glBlendFunc(0x302,0x303);self.glUseProgram(self.program);self.glActiveTexture(0x84c0);self.glBindTexture(0xde1,self.texture);self.glUniform1i(self.glGetUniformLocation(self.program,b'image'),0);self.glBindBuffer(0x8892,self.vbo);self.glBufferData(0x8892,c.sizeof(self.vertices),self.vertices,0x88e4);self.glEnableVertexAttribArray(0);self.glEnableVertexAttribArray(1);self.glVertexAttribPointer(0,2,0x1406,0,16,P(0));self.glVertexAttribPointer(1,2,0x1406,0,16,P(8))
  self.glUniform1f(self.opacity,1.)
  if video:
   self.glDisable(0xbe2);self.glBindTexture(0xde1,self.video_texture);self.glDrawArrays(5,0,4);self.glEnable(0xbe2)
  if overlay and opacity>0:
   self.glUniform1f(self.opacity,opacity)
   self.glBufferData(0x8892,c.sizeof(self.overlay_vertices),self.overlay_vertices,0x88e4)
   self.glBindTexture(0xde1,self.texture);self.glDrawArrays(5,0,4)
  if cursor:
   self.glUniform1f(self.opacity,1.)
   x,y=cursor;scale=min(self.width/1280,self.height/720);x=(self.width-1280*scale)/2+x*scale;y=(self.height-720*scale)/2+y*scale;l=2*x/self.width-1;r=2*(x+24*scale)/self.width-1;t=1-2*y/self.height;b=1-2*(y+30*scale)/self.height;vertices=(F*16)(l,t,0,0,l,b,0,1,r,t,1,0,r,b,1,1);self.glBufferData(0x8892,c.sizeof(vertices),vertices,0x88e4);self.glBindTexture(0xde1,self.pointer);self.glDrawArrays(5,0,4)
  self.glDisable(0xbe2);self.glBindBuffer(0x8892,0);self.glUseProgram(0)
  if screenshot:
   buf=c.create_string_buffer(self.width*self.height*4);self.glReadPixels(0,0,self.width,self.height,0x1908,0x1401,buf);Image.frombytes('RGBA',(self.width,self.height),buf.raw).transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB').save(screenshot)
  drawn=time.perf_counter();self.SDL_GL_SwapWindow(self.window);swapped=time.perf_counter();self.mpv_render_context_report_swap(self.render);self.timings={'render':round((rendered-began)*1000,1),'draw':round((drawn-rendered)*1000,1),'swap':round((swapped-drawn)*1000,1),'report':round((time.perf_counter()-swapped)*1000,1)}
 def close(self):
  self.running=False;self.worker.join(timeout=2);self.mpv_render_context_free(self.render);self.mpv_terminate_destroy(self.handle);os.close(self.render_fd);self.SDL_GL_DeleteContext(self.context);self.SDL_DestroyWindow(self.window);self.SDL_Quit()

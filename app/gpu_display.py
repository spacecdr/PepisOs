#!/usr/bin/python3
"""Small SDL2/GLES renderer on DRM/KMS; no X11/Wayland server.
All SDL calls belong to the main thread. Pillow supplies infrequent scene textures;
the pointer is a separate GPU texture, presented at the display refresh rate.
"""
import ctypes as c
import os
from PIL import Image, ImageDraw

def pointer_image(hand=False):
    im=Image.new('RGBA',(24,30),(0,0,0,0));d=ImageDraw.Draw(im)
    if hand:
        d.polygon([(7,17),(7,3),(8,1),(10,1),(12,3),(12,12),(14,10),(16,11),(18,11),(20,13),(22,15),(22,24),(18,29),(10,29),(4,21),(2,18),(3,15),(5,15)],fill='#f3e7ce',outline='#0b1113')
        d.line((12,12,12,20),fill='#9b613d');d.line((16,13,16,21),fill='#9b613d');d.line((19,15,19,21),fill='#9b613d')
    else:d.polygon([(1,1),(5,25),(11,18),(19,19)],fill='#f3e7ce',outline='#0b1113')
    return im

class Rect(c.Structure):
    _fields_=[('x',c.c_int),('y',c.c_int),('w',c.c_int),('h',c.c_int)]
class RendererInfo(c.Structure):
    _fields_=[('name',c.c_char_p),('flags',c.c_uint32),('num_texture_formats',c.c_uint32),('texture_formats',c.c_uint32*16),('max_texture_width',c.c_int),('max_texture_height',c.c_int)]
RGBA32=0x16762004
class GPUDisplay:
    def __init__(self,width,height,logical=(1280,720)):
        from display_session import apply
        if not apply():os.environ['SDL_VIDEODRIVER']='kmsdrm'
        os.environ['SDL_RENDER_DRIVER']='opengles2'
        os.environ['SDL_KMSDRM_REQUIRE_DRM_MASTER']='1'
        self.sdl=c.CDLL('libSDL2-2.0.so.0');self.window=None;self.renderer=None;self.scene=None;self.pointer=None;self.initialized=False;self.loaded=False;self.hand=None;self.logical=logical;self.width=width;self.height=height
        def bind(name,args,result):
            fn=getattr(self.sdl,name);fn.argtypes=args;fn.restype=result;setattr(self,name,fn)
        P=c.c_void_p;I=c.c_int;U=c.c_uint32
        for name,args,result in [
            ('SDL_GetError',[],c.c_char_p),('SDL_SetHint',[c.c_char_p,c.c_char_p],I),('SDL_InitSubSystem',[U],I),('SDL_QuitSubSystem',[U],None),
            ('SDL_CreateWindow',[c.c_char_p,I,I,I,I,U],P),('SDL_DestroyWindow',[P],None),('SDL_CreateRenderer',[P,I,U],P),('SDL_DestroyRenderer',[P],None),
            ('SDL_GetRendererInfo',[P,c.POINTER(RendererInfo)],I),('SDL_RenderSetLogicalSize',[P,I,I],I),('SDL_GetRendererOutputSize',[P,c.POINTER(I),c.POINTER(I)],I),
            ('SDL_CreateTexture',[P,U,I,I,I],P),('SDL_DestroyTexture',[P],None),('SDL_UpdateTexture',[P,P,P,I],I),('SDL_SetTextureBlendMode',[P,I],I),
            ('SDL_SetRenderDrawColor',[P,c.c_uint8,c.c_uint8,c.c_uint8,c.c_uint8],I),('SDL_RenderClear',[P],I),('SDL_RenderCopy',[P,P,P,c.POINTER(Rect)],I),('SDL_RenderPresent',[P],None),
            ('SDL_ShowCursor',[I],I),('SDL_PollEvent',[P],I),('SDL_RenderReadPixels',[P,P,U,P,I],I)]:bind(name,args,result)
        self.events=(c.c_uint64*8)()
        try:
            self.SDL_SetHint(b'SDL_RENDER_SCALE_QUALITY',b'1')
            self.SDL_SetHint(b'SDL_RENDER_BATCHING',b'1')
            self.check(self.SDL_InitSubSystem(0x20|0x4000),'SDL video');self.initialized=True
            self.window=self.SDL_CreateWindow(b'PepisOs',0,0,width,height,0x1001|4)
            if not self.window:raise RuntimeError(self.error('window'))
            self.renderer=self.SDL_CreateRenderer(self.window,-1,2|4)
            if not self.renderer:raise RuntimeError(self.error('accelerated renderer'))
            info=RendererInfo();self.check(self.SDL_GetRendererInfo(self.renderer,c.byref(info)),'renderer info')
            if not info.flags&2:raise RuntimeError('Hardware renderer unavailable')
            self.driver=info.name.decode();self.flags=info.flags
            gl=c.CDLL('libGLESv2.so.2');gl.glGetString.argtypes=[U];gl.glGetString.restype=c.c_char_p
            self.device=(gl.glGetString(0x1f01) or b'unknown').decode()
            # Keep the Wayland surface on a software Mesa renderer. Writing directly
            # to fb0 while the compositor owns DRM makes the console invisible.
            if os.environ.get('SDL_VIDEODRIVER')!='wayland' and any(x in self.device.lower() for x in ('llvmpipe','softpipe','software','unknown')):
                raise RuntimeError('GPU not active: '+self.device)
            self.check(self.SDL_RenderSetLogicalSize(self.renderer,*logical),'logical size')
            ow=I();oh=I();self.check(self.SDL_GetRendererOutputSize(self.renderer,c.byref(ow),c.byref(oh)),'output size');self.width=ow.value;self.height=oh.value
            self.scene=self.SDL_CreateTexture(self.renderer,RGBA32,1,*logical)
            self.pointer=self.SDL_CreateTexture(self.renderer,RGBA32,0,24,30)
            if not self.scene or not self.pointer:raise RuntimeError(self.error('textures'))
            self.SDL_SetTextureBlendMode(self.scene,0);self.SDL_SetTextureBlendMode(self.pointer,1)
            cursor=Image.new('RGBA',(24,30),(0,0,0,0));draw=ImageDraw.Draw(cursor)
            draw.polygon([(1,1),(5,25),(11,18),(19,19)],fill='#f3e7ce',outline='#0b1113')
            data=cursor.tobytes();self.check(self.SDL_UpdateTexture(self.pointer,None,c.c_char_p(data),24*4),'pointer upload')
            self.hand=self.SDL_CreateTexture(self.renderer,RGBA32,0,24,30)
            if not self.hand:raise RuntimeError(self.error('hand texture'))
            self.SDL_SetTextureBlendMode(self.hand,1);self.SDL_UpdateTexture(self.hand,None,c.c_char_p(pointer_image(True).tobytes()),24*4)
            self.SDL_ShowCursor(0);self.SDL_SetRenderDrawColor(self.renderer,16,23,25,255)
            print('GPU display:',self.driver,self.device,f'{self.width}x{self.height}',flush=True)
        except Exception:
            self.close();raise
    def error(self,action):return action+': '+(self.SDL_GetError() or b'').decode(errors='replace')
    def check(self,value,action):
        if value<0:raise RuntimeError(self.error(action))
    def upload(self,pixels):
        self.check(self.SDL_UpdateTexture(self.scene,None,c.c_char_p(pixels),self.logical[0]*4),'scene upload');self.loaded=True
    def present(self,cursor,screenshot=None,interactive=False):
        while self.SDL_PollEvent(c.byref(self.events)):pass
        self.SDL_RenderClear(self.renderer)
        self.check(self.SDL_RenderCopy(self.renderer,self.scene,None,None),'scene copy')
        rect=Rect(round(cursor[0])-(8 if interactive else 1),round(cursor[1])-1,24,30)
        self.check(self.SDL_RenderCopy(self.renderer,self.hand if interactive else self.pointer,None,c.byref(rect)),'pointer copy')
        if screenshot:
            buffer=c.create_string_buffer(self.width*self.height*4)
            self.check(self.SDL_RenderReadPixels(self.renderer,None,RGBA32,buffer,self.width*4),'screenshot')
            Image.frombytes('RGBA',(self.width,self.height),buffer.raw).convert('RGB').save(screenshot)
        self.SDL_RenderPresent(self.renderer)
    def close(self):
        if self.hand:self.SDL_DestroyTexture(self.hand);self.hand=None
        if self.pointer:self.SDL_DestroyTexture(self.pointer);self.pointer=None
        if self.scene:self.SDL_DestroyTexture(self.scene);self.scene=None
        if self.renderer:self.SDL_DestroyRenderer(self.renderer);self.renderer=None
        if self.window:self.SDL_DestroyWindow(self.window);self.window=None
        if self.initialized:self.SDL_QuitSubSystem(0x20|0x4000);self.initialized=False

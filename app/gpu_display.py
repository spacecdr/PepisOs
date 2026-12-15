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
        self.sdl=c.CDLL('libSDL2-2.0.so.0');self.window=None;self.renderer=None;self.scene=None;self.pointer=None;self.initialized=False;self.loaded=False;self.hand=None;self.news_tex=None;self.news_size=None;self.news_image=None;self.logical=logical;self.width=width;self.height=height
        def bind(name,args,result):
            fn=getattr(self.sdl,name);fn.argtypes=args;fn.restype=result;setattr(self,name,fn)
        P=c.c_void_p;I=c.c_int;U=c.c_uint32
        for name,args,result in [
            ('SDL_GetError',[],c.c_char_p),('SDL_SetHint',[c.c_char_p,c.c_char_p],I),('SDL_InitSubSystem',[U],I),('SDL_QuitSubSystem',[U],None),
            ('SDL_CreateWindow',[c.c_char_p,I,I,I,I,U],P),('SDL_DestroyWindow',[P],None),('SDL_CreateRenderer',[P,I,U],P),('SDL_DestroyRenderer',[P],None),
            ('SDL_GetRendererInfo',[P,c.POINTER(RendererInfo)],I),('SDL_RenderSetLogicalSize',[P,I,I],I),('SDL_GetRendererOutputSize',[P,c.POINTER(I),c.POINTER(I)],I),
            ('SDL_CreateTexture',[P,U,I,I,I],P),('SDL_DestroyTexture',[P],None),('SDL_UpdateTexture',[P,P,P,I],I),('SDL_SetTextureBlendMode',[P,I],I),('SDL_SetTextureAlphaMod',[P,c.c_uint8],I),
            ('SDL_SetRenderDrawColor',[P,c.c_uint8,c.c_uint8,c.c_uint8,c.c_uint8],I),('SDL_SetRenderDrawBlendMode',[P,I],I),('SDL_RenderFillRect',[P,P],I),('SDL_RenderClear',[P],I),('SDL_RenderCopy',[P,P,P,c.POINTER(Rect)],I),('SDL_RenderPresent',[P],None),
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
    def upload_region(self,pixels,x,y,width,height):
        area=Rect(x,y,width,height)
        self.check(self.SDL_UpdateTexture(self.scene,c.byref(area),c.c_char_p(pixels),width*4),'instrument pixels')

    def upload(self,pixels):
        self.check(self.SDL_UpdateTexture(self.scene,None,c.c_char_p(pixels),self.logical[0]*4),'scene upload');self.loaded=True
    def news(self,strip,saver=False):
        if strip is None:return
        # Home scrolls a viewport across a larger cached texture. Deriva
        # supplies its own, already composed strip with per-pixel transparency.
        if isinstance(strip,tuple):
            image,offset,width,alpha=strip
            source=Rect(offset,0,width,image.height)
        else:
            image=strip;width=image.width;alpha=255;source=None
        if image.size!=self.news_size:
            if self.news_tex:self.SDL_DestroyTexture(self.news_tex)
            self.news_tex=self.SDL_CreateTexture(self.renderer,RGBA32,1,*image.size)
            if not self.news_tex:raise RuntimeError(self.error('news texture'))
            self.SDL_SetTextureBlendMode(self.news_tex,1)
            self.news_size=image.size;self.news_image=None
        if self.news_image is not image:
            self.check(self.SDL_UpdateTexture(self.news_tex,None,c.c_char_p(image.tobytes()),image.width*4),'news pixels')
            self.news_image=image
        self.SDL_SetTextureAlphaMod(self.news_tex,alpha)
        dest=Rect(NewsTicker.x,NewsTicker.y,width,image.height)
        if saver:
            # Logical SDL coordinates may have letterboxing on a non-16:9 panel.
            self.check(self.SDL_RenderSetLogicalSize(self.renderer,0,0),'physical output')
            height=max(1,round(strip.height*self.height/self.logical[1]))
            dest=Rect(0,self.height-height,self.width,height)
        try:self.check(self.SDL_RenderCopy(self.renderer,self.news_tex,c.byref(source) if source is not None else None,c.byref(dest)),'news strip')
        finally:
            if saver:self.check(self.SDL_RenderSetLogicalSize(self.renderer,*self.logical),'logical size')
    def present(self,cursor,screenshot=None,interactive=False,news=None):
        while self.SDL_PollEvent(c.byref(self.events)):pass
        self.SDL_RenderClear(self.renderer)
        self.check(self.SDL_RenderCopy(self.renderer,self.scene,None,None),'scene copy')
        self.news(news)
        rect=Rect(round(cursor[0])-(8 if interactive else 1),round(cursor[1])-1,24,30)
        self.check(self.SDL_RenderCopy(self.renderer,self.hand if interactive else self.pointer,None,c.byref(rect)),'pointer copy')
        self.finish(screenshot)
    def finish(self,screenshot=None):
        alpha=getattr(self,'fade',0)
        if alpha:
            self.SDL_SetRenderDrawBlendMode(self.renderer,1)
            self.SDL_SetRenderDrawColor(self.renderer,0,0,0,alpha)
            self.SDL_RenderFillRect(self.renderer,None)
            self.SDL_SetRenderDrawColor(self.renderer,16,23,25,255)
        if screenshot:
            buffer=c.create_string_buffer(self.width*self.height*4)
            self.check(self.SDL_RenderReadPixels(self.renderer,None,RGBA32,buffer,self.width*4),'screenshot')
            Image.frombytes('RGBA',(self.width,self.height),buffer.raw).convert('RGB').save(screenshot)
        self.SDL_RenderPresent(self.renderer)
    def close(self):
        if self.news_tex:self.SDL_DestroyTexture(self.news_tex);self.news_tex=None
        if self.hand:self.SDL_DestroyTexture(self.hand);self.hand=None
        if self.pointer:self.SDL_DestroyTexture(self.pointer);self.pointer=None
        if self.scene:self.SDL_DestroyTexture(self.scene);self.scene=None
        if self.renderer:self.SDL_DestroyRenderer(self.renderer);self.renderer=None
        if self.window:self.SDL_DestroyWindow(self.window);self.window=None
        if self.initialized:self.SDL_QuitSubSystem(0x20|0x4000);self.initialized=False

# Deriva uses the existing console renderer. Each site of a staggered lattice
# carries a tapered streak whose direction follows a slowly evolving flow field.
class DriftField:
    background=(9,17,18)
    palette=((55,113,107),(108,170,151),(222,193,137),(183,112,70),(101,58,43))
    def __init__(self,width=1280,height=720):
        import math
        self.width,self.height=width,height
        # Geometry buffers are allocated for the densest grid only once.
        self.grids=[[(x+(row%2)*step/2,y) for row,y in enumerate(range(-54,height+55,step))
                     for x in range(-54,width+55,step)] for step in (18,28,42,60)]
        self.quality=None
        self.detail=0
        self.sites=self.grids[0]
        self.phase=int.from_bytes(os.urandom(2),'little')/65536*math.tau
        self.clock_enabled=True
        self.clock_level=1
        self.clock_key=None
        self.clock_image=None

    def configure(self,quality,manual=2):
        if quality==self.quality and (quality!='manual' or manual==self.manual):return
        self.manual=manual
        self.quality=quality
        self.detail=4-manual if quality=='manual' else 2
        self.sites=self.grids[self.detail]
        self.sample_time=0.
        self.sample_frames=0
        self.fast_windows=0

    def frame_budget(self,gpu):
        return 1/(30,24,20,16)[self.detail] if gpu else 1/(18,16,14,12)[self.detail]

    def observe(self,cost,gpu):
        self.sample_time+=cost
        self.sample_frames+=1
        if self.sample_frames<12:return
        ratio=self.sample_time/self.sample_frames/self.frame_budget(gpu)
        self.sample_time=0.
        self.sample_frames=0
        self.fast_windows=self.fast_windows+1 if ratio<.32 else 0
        if self.quality=='manual':
            suggested=min(3,self.detail+1) if ratio>.85 else self.detail
            self.recommendation=4-suggested
            return
        if ratio>.85 and self.detail<3:self.detail+=1
        elif self.fast_windows>=12 and self.detail>0:
            self.detail-=1
            self.fast_windows=0
        self.sites=self.grids[self.detail]
        self.recommendation=4-self.detail

    def streaks(self,t):
        from math import sin,cos
        t=t*.12+self.phase
        for x,y in self.sites:
            u=x/self.height;v=y/self.height
            a=4.2*u+1.6*v+t
            b=4.6*v-2*u-t*.71
            flow=2.3*sin(a+.84*sin(b))+1.85*cos(b+.9*cos(a))+.45*sin(6*u-3*v+t*.48)
            ca,sa=cos(flow),sin(flow)
            band=.5+.5*sin(a+.95*cos(b)+.45*sin(flow))
            length=9+42*band
            radius=.64+1.25*band
            hue=(.5+.49*sin(b*.72+1.2*sin(a*.74)+t*.13))*(len(self.palette)-1)
            i=int(hue);f=hue-i
            rgb=tuple(int((p+(q-p)*f)*(.38+.62*band)) for p,q in zip(self.palette[i],self.palette[i+1]))
            yield x,y,ca*length,sa*length,-sa*radius,ca*radius,rgb

    def clock(self,elapsed):
        import time
        if not self.clock_enabled:return None,0,0,0
        minute=time.strftime('%H:%M')
        scale=1+(self.clock_level-1)*.5
        if (minute,self.clock_level)!=self.clock_key:
            from dashboard import font
            face=font(round(68*scale),'serif')
            image=Image.new('RGBA',(round(230*scale),round(100*scale)))
            draw=ImageDraw.Draw(image)
            draw.text((round(115*scale),round(53*scale)),minute,font=face,anchor='mm',fill=(245,223,174),stroke_width=round(2*scale),stroke_fill=(25,28,25))
            self.clock_key=(minute,self.clock_level);self.clock_image=image
        # Fade out at 29 s, move while invisible and start fading back in half a second later.
        period=29.5
        cycle=elapsed%period
        opacity=max(0,min(1,cycle/4,(29-cycle)/5))
        opacity=opacity*opacity*(3-2*opacity)
        positions=((.76,.72),(.13,.21),(.68,.24),(.22,.71))
        x,y=positions[int(elapsed//period)%len(positions)]
        return self.clock_image,round((self.width-self.clock_image.width)*x),round((self.height-self.clock_image.height)*y),round(opacity*242)

    def framebuffer(self,elapsed):
        # The same field at half resolution keeps the direct fb0 fallback light.
        im=Image.new('RGB',(self.width//2,self.height//2),self.background);d=ImageDraw.Draw(im)
        for x,y,dx,dy,nx,ny,col in self.streaks(elapsed):
            for i in range(3):
                f=(i+1)/3
                shade=tuple(int(bg+(ch-bg)*f) for bg,ch in zip(self.background,col))
                d.line(((x+dx*i/3)/2,(y+dy*i/3)/2,(x+dx*f)/2,(y+dy*f)/2),fill=shade,width=1+int(i==2))
        im=im.resize((self.width,self.height),Image.Resampling.BILINEAR)
        clock,x,y,alpha=self.clock(elapsed)
        if alpha:im.paste(clock,(x,y),clock.getchannel('A').point(lambda a:a*alpha//255))
        return im

class DriftRenderer:
    """One indexed SDL geometry batch per frame, plus a cached clock texture."""
    def __init__(self,display,field):
        import struct
        self.field=field;self.display=display;self.clock_key=None;self.texture_size=None
        self.vertex=struct.Struct('=ff4Bff')
        n=len(field.grids[0]);self.buffer=c.create_string_buffer(n*4*self.vertex.size)
        self.indices=(c.c_int*(6*n))(*(j*4+k for j in range(n) for k in (0,1,2,2,1,3)))
        lib=display.sdl
        lib.SDL_RenderGeometryRaw.argtypes=[c.c_void_p,c.c_void_p,c.c_void_p,c.c_int,c.c_void_p,c.c_int,c.c_void_p,c.c_int,c.c_int,c.c_void_p,c.c_int,c.c_int]
        lib.SDL_SetRenderDrawBlendMode.argtypes=[c.c_void_p,c.c_int]
        lib.SDL_SetTextureAlphaMod.argtypes=[c.c_void_p,c.c_uint8]
        self.texture=None

    def present(self,elapsed,screenshot=None,news=None):
        d=self.display;lib=d.sdl
        while d.SDL_PollEvent(c.byref(d.events)):pass
        d.SDL_SetRenderDrawColor(d.renderer,*self.field.background,255);d.SDL_RenderClear(d.renderer)
        lib.SDL_SetRenderDrawBlendMode(d.renderer,1)
        stride=self.vertex.size;offset=0
        for x,y,dx,dy,nx,ny,col in self.field.streaks(elapsed):
            for px,py,alpha in ((x+nx*.3,y+ny*.3,0),(x-nx*.3,y-ny*.3,0),
                                (x+dx+nx,y+dy+ny,245),(x+dx-nx,y+dy-ny,245)):
                self.vertex.pack_into(self.buffer,offset,px,py,*col,alpha,0.,0.)
                offset+=stride
        address=c.addressof(self.buffer)
        d.check(lib.SDL_RenderGeometryRaw(d.renderer,None,address,stride,address+8,stride,None,0,
                                          offset//stride,self.indices,6*len(self.field.sites),4),'drift geometry')
        clock,x,y,alpha=self.field.clock(elapsed)
        if alpha:
            if self.texture_size!=clock.size:
                if self.texture:d.SDL_DestroyTexture(self.texture)
                self.texture=d.SDL_CreateTexture(d.renderer,RGBA32,0,*clock.size)
                if not self.texture:raise RuntimeError(d.error('clock texture'))
                d.SDL_SetTextureBlendMode(self.texture,1)
                self.texture_size=clock.size
            if self.clock_key!=self.field.clock_key:
                d.check(d.SDL_UpdateTexture(self.texture,None,c.c_char_p(clock.tobytes()),clock.width*4),'clock pixels')
                self.clock_key=self.field.clock_key
            lib.SDL_SetTextureAlphaMod(self.texture,alpha)
            rect=Rect(x,y,*clock.size)
            d.check(d.SDL_RenderCopy(d.renderer,self.texture,None,c.byref(rect)),'clock')
        d.news(news,True)
        d.finish(screenshot)
        d.SDL_SetRenderDrawColor(d.renderer,16,23,25,255)

    def close(self):
        if self.texture:self.display.SDL_DestroyTexture(self.texture)


class NewsTicker:
    """Only rasterize visible headlines; the scrolling layer is one footer high."""
    x,y,height=43,685,17
    right=1240
    def __init__(self):
        self.items=[];self.ends=[];self.sprites={}
        self.next_check=0;self.revision=None;self.alpha=0.;self.offset=0.;self.last=None

    def frame(self,now,enabled,saver=False,speed=42,gpu_home=False):
        width,height=(1280,38) if saver else (self.right-self.x,self.height)
        import bisect,json
        from instruments import NEWS_FILE
        from dashboard import C, FOOTER_SIZE, font
        size=20 if saver else FOOTER_SIZE
        if getattr(self,'mode',None)!=saver:
            self.mode=saver;self.revision=None;self.next_check=0
            self.items=[];self.ends=[];self.sprites.clear();self.page=None
        if enabled and now>=self.next_check:
            self.next_check=now+2
            try:
                revision=NEWS_FILE.stat().st_mtime_ns
                if revision!=self.revision:
                    items=json.loads(NEWS_FILE.read_bytes())
                    if items!=self.items:
                        self.ends=[];self.sprites.clear();self.page=None;end=0
                        for title,description in items:
                            end+=int(font(size,'bold').getlength(title)+font(size).getlength(description))+30
                            self.ends.append(end)
                        self.items=items;self.offset=0.
                    self.revision=revision
            except (OSError,ValueError):pass
        dt=min(.12,max(0,now-self.last)) if self.last is not None else 0
        self.last=now
        self.alpha=max(0.,min(1.,self.alpha+(1 if enabled and self.ends else -1)*dt*3))
        if not self.alpha or not self.ends:
            self.offset=0.
            return None
        self.offset=(self.offset+dt*speed)%self.ends[-1]
        # Match the underlying scanlines so the home footer has no visible plate.
        if getattr(self,'backdrop_mode',None)!=saver:
            self.backdrop_mode=saver
            self.backdrop=Image.new('RGBA',(width,height),(14,22,24,178) if saver else C['bg'])
            if not saver:
                draw=ImageDraw.Draw(self.backdrop)
                for line in range((-self.y)%5,self.height,5):
                    draw.line((0,line,width-1,line),fill='#121b1d')
        start=int(self.offset)
        if gpu_home:
            if self.page is not None and 0<=start-self.page_start<=512:
                return self.page,start-self.page_start,width,round(255*self.alpha)
            self.page_start=start
            strip=Image.new('RGBA',(width+512,height))
            strip.paste(self.backdrop);strip.paste(self.backdrop,(width,0))
        else:strip=self.backdrop.copy()
        idx=bisect.bisect_right(self.ends,start)
        x=(self.ends[idx-1] if idx else 0)-start
        while x<strip.width:
            length=self.ends[idx]-(self.ends[idx-1] if idx else 0)
            if idx not in self.sprites:
                if len(self.sprites)>12:self.sprites.clear()
                title,desc=self.items[idx]
                sprite=Image.new('RGBA',(length,height));draw=ImageDraw.Draw(sprite)
                y=5 if saver else 3
                draw.text((0,y),title,font=font(size,'bold'),fill='#e8c788')
                draw.text((6+round(font(size,'bold').getlength(title)),y),desc,font=font(size),fill=C['dim'])
                draw.ellipse((length-15,height//2,length-13,height//2+2),fill='#ae8450')
                self.sprites[idx]=sprite
            strip.alpha_composite(self.sprites[idx],(x,0))
            x+=length;idx=(idx+1)%len(self.items)
        if gpu_home:
            self.page=strip
            return strip,0,width,round(255*self.alpha)
        if self.alpha<1:strip.putalpha(strip.getchannel('A').point(lambda a:round(a*self.alpha)))
        return strip

"""Build Raspberry Pi first-boot images from verified 3.6 objects. No local profiles."""
import argparse, gzip, hashlib, io, json, lzma, os, re, shutil, struct, subprocess
import tarfile, zipfile
from pathlib import Path


class Firmware:
    def __init__(self,path,read_only=False):
        self.path=path
        self.read_only=read_only
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def readtext(self,name):
        return subprocess.check_output(['mtype','-i',self.path,'::'+name]).decode()
    def writetext(self,name,text):
        if self.read_only: raise ValueError(name)
        subprocess.run(['mcopy','-o','-i',self.path,'-','::'+name],input=text.encode(),check=True)
        if self.readtext(name)!=text: raise IOError(name)


PORT = Path(__file__).resolve().parent
REPO = PORT.parents[1]
DIST = REPO / 'system-release'
M = 1024**2
MANIFEST = '1369889c8c588f12e3e7d1e49fa4e137233e002428084f8689a90f02269c1b74'
SOURCES = {
    'diet.img.xz': ('5e27cfb84dd912c92f7b82b23272dfd127fc8bfacb6d381455400d9c9bcbfec6',
                    'https://dietpi.com/downloads/images/DietPi_RPi2-ARMv7-Trixie.img.xz'),
    'vosk.whl': ('4221f83287eefe5abbe54fc6f1da5774e9e3ffcbbdca1705a466b341093b072e',
                 'https://files.pythonhosted.org/packages/32/6d/728d89a4fe8d0573193eb84761b6a55e25690bac91e5bbf30308c7f80051/vosk-0.3.45-py3-none-linux_armv7l.whl'),
    'es.tar.gz': ('d1dbf70ff6222b1ff0eb274c9655cb000e776ec3b13ffc8fbd51e25b62b0b52f',
                  'https://codeload.github.com/RetroPie/EmulationStation/tar.gz/39918a6871e6d4ad7f02618e643e166a82cc70ff'),
    'scrcpy.tar.gz': ('03b72d1f71ca7783cff2995ca7cd8c67b9b75038a3cc35e443a1913e951b49dd',
                      'https://codeload.github.com/Genymobile/scrcpy/tar.gz/refs/tags/v3.3.4'),
    'scrcpy-server': ('8588238c9a5a00aa542906b6ec7e6d5541d9ffb9b5d0f6e1bc0e365e2303079e',
                      'https://github.com/Genymobile/scrcpy/releases/download/v3.3.4/scrcpy-server-v3.3.4'),
    'libretro.h': ('194b45d8d4d20b5e4ea478e6d731d09326c1d299df8d83e1df3a721b3ae6ab32',
                   'https://raw.githubusercontent.com/libretro/RetroArch/v1.21.0/libretro-common/include/libretro.h')
}

TARGETS = {
    'pi2': ('armhf', '^Raspberry Pi 2 Model B', 1087, None),
    'pi234': ('arm64', r'^Raspberry Pi (2 Model B Rev 1\.2|3 |4 )', 1216,
              'a4132df42c4758b79a388ebe2ece1dc9542f27182ad2f029e4e6362bc1d5372a'),
    'pi5': ('arm64', '^Raspberry Pi 5 ', 1216,
            '90cd6d36feebb53da82911c1f9124bff4c16a1810a755eb795003494cea872a5')
}
ARCH, MODEL, ROOT_MB, _ = TARGETS['pi2']

def select_target(target):
    global ARCH, MODEL, ROOT_MB
    ARCH, MODEL, ROOT_MB, digest = TARGETS[target]
    sources = SOURCES.copy()
    if digest:
        sources['diet.img.xz'] = (digest, 'https://dietpi.com/downloads/images/DietPi_RPi'+target[2:]+'-ARMv8-Trixie.img.xz')
        sources['vosk.whl'] = ('54efb47dd890e544e9e20f0316413acec7f8680d04ec095c6140ab4e70262704',
            'https://files.pythonhosted.org/packages/a4/23/3130a69fa0bf4f5566a52e415c18cd854bf561547bb6505666a6eb1bb625/vosk-0.3.45-py3-none-manylinux2014_aarch64.whl')
    return sources

def valid_elf(data):
    elf, machine = (2,183) if ARCH=='arm64' else (1,40)
    return (len(data)>=52 and data.startswith(b'\x7fELF') and data[4:6]==bytes((elf,1))
            and struct.unpack_from('<H',data,18)[0]==machine)

def checked(data, expected):
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('Hash errato, atteso ' + expected)
    return data

def fetch(path, digest, url, member=None):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        data = subprocess.check_output(['curl','-fsSL','--proto','=https','--retry','3',url])
        if member:
            data = zipfile.ZipFile(io.BytesIO(data)).read(member)
        path.write_bytes(checked(data,digest))
    with path.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest() != digest:
            raise ValueError('Sorgente cambiato: ' + path.name)

def included(path):
    if not path.startswith(('opt/pepisos/', 'var/lib/pepisos/retro/', 'etc/systemd/system/',
                            'etc/pepisos/', 'etc/NetworkManager/conf.d/', 'etc/asound.conf',
                            'etc/avahi/', 'usr/local/sbin/pepisos-wifi')):
        return False
    if path.startswith(('opt/pepisos/bin/', 'opt/pepisos/libretro/', 'opt/pepisos/installer',
                        'opt/pepisos/ota_worker', 'opt/pepisos/offline_update')):
        return False
    return not any(x in path for x in ('pepisos-ota','pepisos-clone','pepisos-installer',
        'pepisos-hardware-log','10-plymouth','remote_thumbnail.so','libvosk.so'))

def adapt(name, data):
    if name == 'theme.xml':
        return data.replace(b'/opt/pepisos/fonts/steamwreck/Steamwreck.otf',
                            b'/opt/pepisos/fonts/pirataone/PirataOne-Regular.ttf')
    if name == 'apps.json':
        apps = json.loads(data)
        apps.pop('installer')
        return json.dumps(apps, indent=2).encode()
    changes = {
        'instruments.py': [("'home': True, 'saver': True, 'urls':", "'home': False, 'saver': False, 'urls':")],
        'dashboard.py': [('def activate_ready(self,name):',"""def activate_ready(self,name):
        if name=='installer':
            self.notify('Raspberry Pi','Per installare scrivi la IMG su microSD')
            return"""),('Copia PepisOs e il bootloader su un disco o una partizione.', 'Raspberry Pi · Installazione da immagine su microSD.')],
        'ota_http.py': [('def post(handler,data):', """def post(handler,data):
    return handler.send(409,{'error':'Gli aggiornamenti per PC non sono compatibili con Raspberry Pi.'})""")],
        'ota_common.py': [('def schedule_process():','def schedule_process():\n    return'),
                          ('def public_snapshot():\n    info=snapshot()',"""def public_snapshot():
    info=snapshot()
    info.update(available=None,automatic=False,message='Raspberry Pi · OTA per PC disattivato')""")],
        'controller.py': [('machine=machine,',"""machine=machine or read(pathlib.Path('/proc/device-tree/model')).rstrip('\\0'),""")],
        'iptv_app.py': [('from iptv_video import Video, BUFFER_SECONDS, buffer_options',
                         'from iptv_video import BUFFER_SECONDS, buffer_options\nfrom pi_video import Video'),
                        ('if elapsed<1/60:time.sleep(1/60-elapsed)',
                         'if elapsed<1/30:time.sleep(1/30-elapsed)')],
        'iptv_video.py': [('SDL_GL_SetAttribute(17,3)','SDL_GL_SetAttribute(17,2)'),("'vaapi,vaapi-copy'","'auto-safe'"),("self.limit_hd=hwdec=='no'",'self.limit_hd=True'),
                          ('1920/width,1080/height','1280/width,720/height'),('67108864','16777216')],
        'airplay_display.py': [('--hwdec=vaapi','--hwdec=auto-safe')],
        'cast_control.py': [('tcp:127.0.0.1:5039','tcp:5039')],
        'cast_launcher.py': [('import cast_control as cast','import cast_control as cast\nimport pi_hardware as pi'),
            ("'vah264dec:300,vah265dec:300'", "('v4l2h264dec:300' if pi.H264 else '')"),
            ("'--vo=gpu','--gpu-api=opengl','--gpu-context=wayland','--hwdec=vaapi'", '*pi.android_args()'),
            ("'--max-size=1920'", "f'--max-size={pi.WIDTH}'"),('--max-fps=60','--max-fps=30')],
        'sway.conf': [('pepisos-browser|chrome','pepisos-browser|chromium|chrome')],
        'browser_launcher.py': [('--enable-features=AcceleratedVideoDecodeLinuxGL,AcceleratedVideoDecodeLinuxZeroCopyGL','--renderer-process-limit=2')],
        'setup_retro.py': [('root=X.Element(\'systemList\')',"""specs=[row for row in specs if row[0] not in ('psp','n64')]
root=X.Element('systemList')"""),("'snes9x'","'snes9x2010'"),("'mednafen_psx'","'pcsx_rearmed'"),
                           ("'stella'","'stella2014'"),("'dosbox_pure'","'dosbox_svn'")]
    }
    changes['dashboard.py'] += [
        ("if int(pathlib.Path('/sys/class/graphics/fb0/bits_per_pixel').read_text())!=32:raise RuntimeError('32-bit framebuffer required')",
         """self.fb_bits=int(pathlib.Path('/sys/class/graphics/fb0/bits_per_pixel').read_text())
            if self.fb_bits not in (16,32):raise RuntimeError('Expected RGB565 or XRGB8888')
            self.row_bytes=self.width*(self.fb_bits//8)"""),
        ("raw=im.tobytes('raw','BGRX')", """if self.fb_bits==16:
                            import numpy as np
                            rgb=np.asarray(im.convert('RGB'),dtype=np.uint16)
                            raw=(((rgb[:,:,0]>>3)<<11)|((rgb[:,:,1]>>2)<<5)|(rgb[:,:,2]>>3)).astype('<u2',copy=False).tobytes()
                        else:raw=im.tobytes('raw','BGRX')"""),
        ('self.stride==self.width*4','self.stride==self.row_bytes'),
        ('self.stride+self.width*4]=raw[y*self.width*4:(y+1)*self.width*4]', 'self.stride+self.row_bytes]=raw[y*self.row_bytes:(y+1)*self.row_bytes]')]
    if name=='cast_launcher.py':
        start=data.index(b'   # A fresh')
        end=data.index(b"  elif mode=='dlna'",start)
        data=data[:start]+"""   children.append(launch([
    '/usr/bin/uxplay','-n','PepisOs · Telegrafo','-nh','-hls',*pi.mirror_args(),
    '-as','pulsesink','-p','7100','-reset','5','-nofreeze']))
""".encode()+data[end:]
    changes['gpu_display.py']=[
        ("RENDER_SCALES = {'auto':1.0,", "from pi_hardware import auto_factor\nRENDER_SCALES = {'auto':1.0, '100%':1.0,"),
        ('factor=RENDER_SCALES.get(quality,1.0)',
         "factor=RENDER_SCALES[quality] if quality in RENDER_SCALES and quality!='auto' else auto_factor(width,height)")]
    changes['dashboard.py'] += [
        ("('auto','75%','50%','back')","('auto','100%','75%','50%','back')"),
        ("if mode=='auto':label+=' (100%)'",''),
        ("language.tr('Automatica')+' (100%)'","language.tr('Automatica')")]
    changes['portal.html']=[('Automatica (100%)</option>', 'Automatica</option><option value="100%">100%</option>')]
    changes['panel_extensions.html']=changes['portal.html']
    for old,new in changes.get(name,[]):
        if old.encode() not in data:
            raise ValueError((name,old))
        data=data.replace(old.encode(),new.encode())
    return data

def vosk_noexecstack(data):
    # The ARMv7 wheel requests an executable stack. Keep the system's NX policy.
    if not valid_elf(data):
        raise ValueError('Attesa libreria Vosk '+ARCH)
    data=bytearray(data)
    wide=ARCH=='arm64'
    start,=struct.unpack_from('<Q' if wide else '<I',data,32 if wide else 28)
    size,count=struct.unpack_from('<HH',data,54 if wide else 42)
    for offset in range(start,start+count*size,size):
        if struct.unpack_from('<I',data,offset)[0]==0x6474e551:
            data[offset+(4 if wide else 24)] &= ~1
            return bytes(data)
    raise ValueError('GNU_STACK assente')

def payload(work,es_binary=None,reused=False):
    manifest=json.loads(checked((DIST/'manifest.json').read_bytes(),MANIFEST))
    with tarfile.open(work/'pepisos-arm.tgz','w:gz',compresslevel=5) as tar:
        def add(path,data,mode=0o644):
            if path.startswith('/') or '..' in Path(path).parts:
                raise ValueError(path)
            if path.endswith('.py'):
                compile(data,path,'exec')
            if data.startswith(b'\x7fELF') and not valid_elf(data):
                raise ValueError('ELF incompatibile: '+path)
            item=tarfile.TarInfo(path)
            item.mode=mode
            item.size=len(data)
            tar.addfile(item,io.BytesIO(data))
        for path, meta in manifest['files'].items():
            if 'hash' not in meta or not included(path):
                continue
            h=meta['hash']
            data=checked(gzip.decompress((DIST/'objects'/h).read_bytes()),h)
            add(path,adapt(Path(path).name,data),meta['mode'])
        add('opt/pepisos/pi_video.py',(PORT/'pi_video.py').read_bytes())
        add('opt/pepisos/pi_hardware.py',(PORT/'pi_hardware.py').read_bytes())
        for line in (PORT/('cores64.lock' if ARCH=='arm64' else 'cores.lock')).read_text().splitlines():
            core,arch,h=line.split()
            name=core+'_libretro.so'
            target=work/'cores'/name
            fetch(target,h,f'https://buildbot.libretro.com/nightly/linux/{arch}/latest/{name}.zip',name)
            add('opt/pepisos/libretro/'+name,target.read_bytes(),0o755)
        if reused:
            vosk=(work/'libvosk.so').read_bytes()
        else:
            with zipfile.ZipFile(work/'vosk.whl') as wheel:
                vosk=wheel.read('vosk/libvosk.so')
        add('opt/pepisos/voice-runtime/libvosk.so',vosk_noexecstack(vosk),0o755)
        for src in ('es.tar.gz','scrcpy.tar.gz','scrcpy-server','libretro.h'):
            add('var/lib/pepisos/build/'+src,(work/src).read_bytes())
        add('var/lib/pepisos/build/remote_thumbnail.c',(REPO/'bootstrap/remote_thumbnail.c').read_bytes())
        if es_binary:
            if not es_binary.read_bytes().startswith(b'\x7fELF'): raise ValueError('Binario ARM atteso')
            add('var/lib/pepisos/build/emulationstation.armhf',es_binary.read_bytes(),0o755)
        for src in ('network.py','packages','compile.sh','configure.sh'):
            add('var/lib/pepisos/build/'+src,(PORT/src).read_bytes())
        add('etc/sudoers.d/pepisos-terminal',b'pepisos-display ALL=(root) NOPASSWD: /usr/bin/systemctl start --no-block pepisos-terminal.service\n',0o440)
        print('File ARM:',len(tar.getmembers()),flush=True)

def partitions(work):
    with lzma.open(work/'diet.img.xz') as raw:
        header=bytearray(raw.read(M))
        if struct.unpack_from('<II',header,454)!=(2048,262144) or struct.unpack_from('<II',header,470)!=(264192,1945600 if ARCH=='arm64' else 1740800):
            raise ValueError('MBR imprevisto')
        struct.pack_into('<I',header,474,ROOT_MB*2048)
        (work/'header').write_bytes(header)
        (work/'boot').write_bytes(raw.read(128*M))
        with (work/'root').open('wb') as out:
            shutil.copyfileobj(raw,out,M)
    firmware(work)

def firmware(work):
    with Firmware(str(work/'boot')) as fs:
        cfg=fs.readtext('/config.txt').replace('#dtoverlay=vc4-kms-v3d,noaudio','dtoverlay=vc4-kms-v3d').replace('dtparam=audio=off','dtparam=audio=on').replace('gpu_mem_1024=16','gpu_mem_1024=64')
        fs.writetext('/config.txt',cfg)
        fs.writetext('/cmdline.txt',fs.readtext('/cmdline.txt').strip()+' consoleblank=0\n')
        diet=fs.readtext('/dietpi.txt')
        for k,v in dict(GLOBAL_PASSWORD='pepisos',KEYBOARD_LAYOUT='it',TIMEZONE='Europe/Rome',
                        NET_HOSTNAME='PepisOs',NET_WIFI_ENABLED=1,NET_WIFI_COUNTRY_CODE='IT',
                        NET_ETHERNET_ENABLED=1,BOOT_WAIT_FOR_NETWORK=0,SWAPFILE_SIZE=1024,AUTOMATED=1).items():
            diet,count=re.subn('(?m)^AUTO_SETUP_'+k+'=.*$',f'AUTO_SETUP_{k}={v}',diet)
            if count!=1: raise ValueError(k)
        fs.writetext('/dietpi.txt',diet)
    subprocess.run(['fsck_msdos','-n',work/'boot'],check=True)
    subprocess.run(['e2fsck','-pf',work/'root'],check=True)
    subprocess.run(['resize2fs','-f',work/'root',f'{ROOT_MB}M'],check=True)

def login_messages(work):
    """Update only the stock hints. Never copy a personalized password to the console."""
    paths = {
        '/etc/issue.d/dietpi-banner.issue': '644',
        '/boot/dietpi/func/dietpi-banner': '755',
        '/boot/dietpi/dietpi-login': '755',
    }
    for path,mode in paths.items():
        name=Path(path).name
        old=subprocess.check_output(['debugfs','-R','cat '+path,work/'root'])
        if name=='dietpi-login':
            new=old.replace(b'with password "dietpi", respectively the one you chose via "dietpi.txt"',
                            b'with the PepisOs default password "pepisos" or your custom password')
        else:
            new=old.replace(b'Default Login:', b'PepisOs - primo accesso').replace(
                b'Password = dietpi (or custom dietpi.txt entry)',
                b'Password iniziale = pepisos (salvo personalizzazione)')
        if old==new or b'pepisos' not in new:
            raise ValueError('Messaggio di accesso non riconosciuto in '+path)
        (work/name).write_bytes(new)
        if mode=='755':
            subprocess.run(['bash','-n',work/name],check=True)
        cmds=f'rm {path}\nwrite {name} {path}\nset_inode_field {path} mode 0100{mode}\n'
        subprocess.run(['debugfs','-w','-f','-','root'],cwd=work,input=cmds.encode(),check=True)
        if subprocess.check_output(['debugfs','-R','cat '+path,work/'root'])!=new:
            raise ValueError(path)

def inject(work,reused=False):
    login_messages(work)
    with (work/'pepisos-arm.tgz').open('rb') as archive:
        digest=hashlib.file_digest(archive,'sha256').hexdigest()
    (work/'Automation_Custom_Script.sh').write_text((PORT/'install.sh').read_text().replace('@SHA256@',digest).replace('@ARCH@',ARCH).replace('@MODEL@',MODEL))
    shutil.copyfile(PORT/'pre.sh',work/'Automation_Custom_PreScript.sh')
    targets={name:'/boot/'+name for name in ('pepisos-arm.tgz','Automation_Custom_Script.sh','Automation_Custom_PreScript.sh')}
    extra={
        'firstboot.sh':'/boot/pepisos-firstboot.sh',
        'login-hints.sh':'/boot/pepisos-login-hints.sh',
        'prepare-network.sh':'/boot/pepisos-network.sh',
        'progress.sh':'/boot/pepisos-progress.sh',
        'apt-bootstrap.conf':'/boot/pepisos-apt.conf',
        'firstboot-tty.sh':'/etc/bashrc.d/00-pepisos.sh',
        'pepisos-firstboot.service':'/etc/systemd/system/pepisos-firstboot.service',
        'networking.conf':'/etc/systemd/system/networking.service.d/pepisos.conf',
    }
    for src,dst in extra.items():
        shutil.copyfile(PORT/src,work/src)
        targets[src]=dst
    units='/etc/systemd/system/'
    cmds=['rm /etc/modprobe.d/dietpi-disable_'+module+'.conf' for module in ('vcsm','rpi_codec','rpi_audio')]
    if reused: cmds=[]
    cmds.extend(['mkdir '+units+'networking.service.d','mkdir '+units+'dropbear.service.d',
                 'rm '+units+'getty.target.wants/getty@tty1.service',
                 'symlink '+units+'getty@tty1.service /dev/null',
                 'symlink '+units+'getty.target.wants/getty@tty2.service /usr/lib/systemd/system/getty@.service',
                 'symlink '+units+'multi-user.target.wants/pepisos-firstboot.service '+units+'pepisos-firstboot.service'])
    (work/'disabled.conf').write_text('[Unit]\nConditionPathExists=/var/lib/pepisos/arm-ready\n')
    targets['disabled.conf']=units+'dropbear.service.d/firstboot.conf'
    for name,dst in targets.items():
        mode='755' if name.endswith('.sh') else '600' if name.endswith('.tgz') else '644'
        cmds.extend([f'write {name} {dst}',f'set_inode_field {dst} mode 0100'+mode])
    subprocess.run(['debugfs','-w','-f','-','root'],cwd=work,input=('\n'.join(cmds)+'\n').encode(),check=True)
    for name,dst in targets.items():
        with (work/name).open('rb') as src:
            checked(subprocess.check_output(['debugfs','-R','cat '+dst,work/'root']),hashlib.file_digest(src,'sha256').hexdigest())
    for line in cmds:
        if line.startswith('symlink '):
            _,dst,link=line.split()
            info=subprocess.check_output(['debugfs','-R','stat '+dst,work/'root'])
            if link.encode() not in info: raise ValueError(dst)
    subprocess.run(['e2fsck','-fn',work/'root'],check=True)

def reuse(work,archive):
    """Reuse only verified components from the original local prototype."""
    with archive.open('rb') as src:
        if hashlib.file_digest(src,'sha256').hexdigest()!='9424a97e035abaa2b2e01fa4aeeca239576539abf45601c8283049ece1a89030':
            raise ValueError('ZIP sorgente non riconosciuto')
    with zipfile.ZipFile(archive) as z, z.open(z.namelist()[0]) as src:
        for name,count in [('header',1),('boot',128),('root',1087)]:
            with (work/name).open('wb') as out:
                for _ in range(count): out.write(src.read(M))
    subprocess.run(['debugfs','-R','dump /boot/pepisos-arm.tgz original.tgz','root'],cwd=work,check=True)
    (work/'cores').mkdir(exist_ok=True)
    with tarfile.open(work/'original.tgz') as old:
        for row in (PORT/'cores.lock').read_text().splitlines():
            name,_,h=row.split()
            name+='_libretro.so'
            (work/'cores'/name).write_bytes(checked(old.extractfile('opt/pepisos/libretro/'+name).read(),h))
        for name in ('es.tar.gz','scrcpy-server','scrcpy.tar.gz','libretro.h'):
            (work/name).write_bytes(checked(old.extractfile('var/lib/pepisos/build/'+name).read(),SOURCES[name][0]))
        (work/'libvosk.so').write_bytes(old.extractfile('opt/pepisos/voice-runtime/libvosk.so').read())
    cleanup=['rm /boot/'+name for name in ('pepisos-arm.tgz','Automation_Custom_Script.sh','Automation_Custom_PreScript.sh')]
    cleanup.extend(['rm /etc/systemd/system/dropbear.service.d/firstboot.conf','rmdir /etc/systemd/system/dropbear.service.d'])
    subprocess.run(['debugfs','-w','-f','-','root'],cwd=work,input=('\n'.join(cleanup)+'\n').encode(),check=True)

def pack(work,out):
    if sum((work/p).stat().st_size for p in ['header','boot','root'])!=(129+ROOT_MB)*M:
        raise ValueError('Dimensioni errate')
    with Firmware(str(work/'boot'),read_only=True) as fat:
        if re.search(r"^aWIFI_(?:KEY|SSID)\[\d+\]=(?!''$)",fat.readtext('/dietpi-wifi.txt'),re.M):
            raise ValueError('Wi-Fi personale')
    with zipfile.ZipFile(out,'x',zipfile.ZIP_DEFLATED,compresslevel=4) as z, z.open(out.stem+'.img','w') as dest:
        for part in ('header','boot','root'):
            with (work/part).open('rb') as pf: shutil.copyfileobj(pf,dest,M)
    with zipfile.ZipFile(out) as z:
        if z.testzip(): raise ValueError('CRC')
    with out.open('rb') as f:
        out.with_suffix('.zip.sha256').write_text(hashlib.file_digest(f,'sha256').hexdigest()+'  '+out.name+'\n')

if __name__=='__main__':
    args=argparse.ArgumentParser()
    args.add_argument('work',type=Path)
    args.add_argument('zip',type=Path)
    args.add_argument('--reuse',type=Path)
    args.add_argument('--es-binary',type=Path)
    args.add_argument('--target',choices=TARGETS,default='pi2')
    a=args.parse_args()
    sources=select_target(a.target)
    if ARCH!='armhf' and (a.reuse or a.es_binary):
        args.error('Prototype reuse and prebuilt ES require armhf')
    a.work.mkdir(parents=True,exist_ok=True)
    if a.reuse:
        reuse(a.work,a.reuse)
    else:
        for name,(h,url) in sources.items(): fetch(a.work/name,h,url)
        partitions(a.work)
    payload(a.work,a.es_binary,bool(a.reuse))
    inject(a.work,bool(a.reuse))
    pack(a.work,a.zip)

"""Offline checks for the Pi image. Run with python3 -B -m unittest here."""
from pathlib import Path
import tempfile
import unittest
from build import included, adapt, vosk_noexecstack
from network import migrate

class PortTests(unittest.TestCase):
    def test_no_pc_payload(self):
        for name in ('opt/pepisos/installer.py','opt/pepisos/ota_worker.py',
                     'opt/pepisos/libretro/game.so','opt/pepisos/voice-runtime/libvosk.so',
                     'etc/systemd/system/pepisos-ota-check.service','etc/systemd/system/pepisos-clone.service',
                     'etc/NetworkManager/system-connections/wifi','boot/grub/grub.cfg'):
            self.assertFalse(included(name),name)
        self.assertTrue(included('opt/pepisos/dashboard.py'))
        self.assertTrue(included('etc/systemd/system/pepisos-controller.service'))

    def test_voice_stack(self):
        import struct
        elf=bytearray(84)
        elf[:6]=b'\x7fELF\x01\x01'
        struct.pack_into('<H',elf,18,40)
        struct.pack_into('<I',elf,28,52)
        struct.pack_into('<HH',elf,42,32,1)
        struct.pack_into('<I',elf,52,0x6474e551)
        elf[76]=7
        fixed=vosk_noexecstack(elf)
        self.assertEqual(fixed[76],6)
        self.assertEqual(vosk_noexecstack(fixed),fixed)

    def test_video(self):
        root=Path(__file__).resolve().parents[2]
        s=adapt('iptv_video.py',(root/'app/iptv_video.py').read_bytes())
        self.assertIn(b'auto-safe',s)
        self.assertIn(b'SDL_GL_SetAttribute(17,2)',s)
        dashboard=adapt('dashboard.py',(root/'app/dashboard.py').read_bytes())
        self.assertIn(b'self.fb_bits not in (16,32)',dashboard)
        compile(dashboard,'dashboard.py','exec')
        self.assertIn(b'1280/width,720/height',s)
        self.assertNotIn(b'vaapi-copy',s)

    def test_theme_fallback(self):
        font=b'/opt/pepisos/fonts/steamwreck/Steamwreck.otf'
        xml=adapt('theme.xml',b'<fontPath>'+font+b'</fontPath>')
        self.assertNotIn(font,xml)
        self.assertIn(b'pirataone/PirataOne-Regular.ttf',xml)

    def test_direct_video(self):
        root=Path(__file__).resolve().parents[2]
        app=adapt('iptv_app.py',(root/'app/iptv_app.py').read_bytes())
        self.assertIn(b'from pi_video import Video',app)
        compile(app,'iptv_app.py','exec')
        src=Path(__file__).with_name('pi_video.py').read_text()
        compile(src,'pi_video.py','exec')
        self.assertIn('dmabuf-wayland',src)
        self.assertIn('pi.HWDEC',src)

    def test_wifi(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)
            src=d/'supplicant'
            src.write_text('network={\n ssid="Test Wifi"\n key_mgmt=WPA-PSK\n psk='+'a'*64+'\n}\n')
            dst=d/'profiles'
            target=dst/'pepisos-first.nmconnection'
            migrate(src,dst,{b'Other'})
            self.assertFalse(target.exists())
            self.assertTrue((dst/'pepisos-ap.nmconnection').is_file())
            self.assertIn('interface-name=eth0',(dst/'pepisos-ethernet.nmconnection').read_text())
            migrate(src,dst,{b'Test Wifi'})
            self.assertEqual(target.stat().st_mode & 0o777,0o600)
            initial=target.read_text()
            self.assertIn('psk='+'a'*64,initial)
            migrate(src,dst,{b'Test Wifi'})
            self.assertEqual(target.read_text(),initial)

    def test_preprovisioned_without_adapter(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)
            src=d/'supplicant'
            src.write_text('network={\n ssid="Test Wifi"\n psk='+'b'*64+'\n}\n')
            dst=d/'profiles'
            migrate(src,dst,set(),pending=True)
            profile=dst/'pepisos-first.nmconnection'
            self.assertIn('timestamp=0\n',profile.read_text())
            self.assertEqual(profile.stat().st_mode & 0o777,0o600)
            self.assertIn('autoconnect=true',profile.read_text())

class FirstBootTests(unittest.TestCase):
    def run_boot(self,stage,fail=False):
        import subprocess, os
        with tempfile.TemporaryDirectory() as td:
            base=Path(td)
            for name in ('boot/dietpi','var/lib/pepisos','run','bin'):
                (base/name).mkdir(parents=True)
            (base/'boot/dietpi/.install_stage').write_text(str(stage))
            (base/'boot/dietpi.txt').write_text('AUTO_SETUP_AUTOMATED=0\n')
            def script(name,body):
                f=base/name
                f.write_text('#!/bin/bash\nset -e\n'+body+'\n')
                f.chmod(0o755)
            script('boot/dietpi/dietpi-update','G_CHECK_NET\ntest "$1" = 1\necho 1 > "$ROOT/boot/dietpi/.install_stage"')
            script('boot/dietpi/dietpi-software','G_CHECK_NET\ngrep -qx AUTO_SETUP_AUTOMATED=1 "$ROOT/boot/dietpi.txt"\necho 2 > "$ROOT/boot/dietpi/.install_stage"')
            script('boot/pepisos-progress.sh','true')
            script('boot/pepisos-network.sh','echo network >> "$ROOT/steps"')
            script('boot/Automation_Custom_Script.sh','exit 1' if fail else 'touch "$ROOT/var/lib/pepisos/arm-ready"')
            script('bin/systemctl','echo "$@" >> "$ROOT/steps"')
            script('bin/tune2fs','echo "Filesystem features: has_journal"')
            script('bin/findmnt','echo simulated')
            script('bin/sync','true')
            script('bin/uname','echo test')
            (base/'lib/modules/test').mkdir(parents=True)
            source=Path(__file__).with_name('firstboot.sh').read_text()
            for part in ('/boot/','/run/','/lib/modules/','/var/lib/pepisos'):
                source=source.replace(part,td+part)
            import shutil
            source=source.replace('/bin/bash',shutil.which('bash'))
            env=dict(os.environ,ROOT=td,PATH=td+'/bin:'+os.environ['PATH'])
            result=subprocess.run(['bash','-c',source],env=env,capture_output=True,timeout=10)
            steps=(base/'steps').read_text().splitlines() if (base/'steps').exists() else []
            self.assertEqual(result.returncode==0,not fail,result.stdout+result.stderr)
            self.assertEqual(steps.count('network'),2-stage)
            self.assertEqual(steps.count('reboot --no-block'),0 if fail else 1)

    def test_fresh_and_resume(self):
        for stage in range(3):
            with self.subTest(stage=stage):self.run_boot(stage)

    def test_failure_does_not_reboot(self):
        self.run_boot(2,True)


class TargetTests(unittest.TestCase):
    def tearDown(self):
        import build
        build.select_target('pi2')

    def test_target_images(self):
        import build, re, struct
        for target, model in [('pi2','2 Model B Rev 1.1'),('pi234','2 Model B Rev 1.2'),
                              ('pi234','3 Model B Plus Rev 1.3'),('pi234','4 Model B Rev 1.4'),
                              ('pi5','5 Model B Rev 1.0')]:
            with self.subTest(model=model):
                sources=build.select_target(target)
                self.assertRegex('Raspberry Pi '+model,build.MODEL)
                self.assertIn('RPi'+target[2:]+'-', sources['diet.img.xz'][1])
                self.assertEqual('armhf' if target=='pi2' else 'arm64',build.ARCH)
                if target!='pi2':
                    elf=bytearray(120)
                    elf[:6]=bytes.fromhex('7f454c460201')
                    struct.pack_into('<H',elf,18,183)
                    struct.pack_into('<Q',elf,32,64)
                    struct.pack_into('<HH',elf,54,56,1)
                    struct.pack_into('<II',elf,64,0x6474e551,7)
                    self.assertEqual(vosk_noexecstack(elf)[68],6)
                    elf[4]=1
                    self.assertRaises(ValueError,vosk_noexecstack,elf)
        build.select_target('pi234')
        self.assertNotRegex('Raspberry Pi 2 Model B Rev 1.1',build.MODEL)
        self.assertNotRegex('Raspberry Pi 5 Model B Rev 1.0',build.MODEL)

    def test_decoder_matrix(self):
        import pi_hardware as p
        names={'bcm2835-codec-decode','rpivid','bcm2835-codec-encode'}
        for model in (2,3,4,5):
            self.assertEqual(p.codecs(model,names),(model<5,model>=4))
            self.assertEqual(p.codecs(model,set()),(False,False))
            self.assertEqual(p.codecs(model,{'bcm2835-codec-encode'}),(False,False))
        self.assertEqual(p.codecs(5,{'rpi-hevc-dec'}),(False,True))

    def test_render(self):
        import pi_hardware as p, build
        from unittest.mock import patch
        code=adapt('gpu_display.py',(build.REPO/'app/gpu_display.py').read_bytes())
        ns={}
        exec(code[code.index(b'from pi_hardware'):code.index(b'def scene_size')],ns)
        size=ns['render_size']
        for model in (2,3,4,5):
            w,h=p.budget(model)
            with patch.multiple(p,WIDTH=w,HEIGHT=h):
                self.assertEqual(size(3840,2160),(1280,720) if model<4 else (1920,1080))
                self.assertEqual(size(1024,576),(1024,576))
                self.assertEqual(size(1920,1080,'100%'),(1920,1080))
                self.assertEqual(size(1280,720,'75%'),(960,540))
                self.assertEqual(size(1920,1080,'50%'),(960,540))

    def test_receiver(self):
        import pi_hardware as p, build
        from unittest.mock import patch
        for hw in [True,False]:
            with patch.object(p,'H264',hw):
                self.assertEqual('-bt709' in p.mirror_args(),hw)
                self.assertIn('decodebin',p.mirror_args())
                self.assertEqual('--hwdec=v4l2m2m' in p.android_args(),hw)
        for name in ['cast_launcher.py','cast_control.py','panel_extensions.html','portal.html']:
            data=adapt(name,(build.REPO/'app'/name).read_bytes())
            if name.endswith('.py'):
                compile(data,name,'exec')
                self.assertNotIn(b'-vrtp',data)
                self.assertNotIn(b'tcp:127.0.0.1:5039',data)
            else:
                self.assertIn(b'<option value="100%">100%</option>',data)

    def test_news_defaults(self):
        import ast, build
        source=(build.REPO/'app/instruments.py').read_bytes()
        for code,expected in [(source,True),(adapt('instruments.py',source),False)]:
            tree=ast.parse(code)
            assignment=next(node for node in tree.body if isinstance(node,ast.Assign)
                            and getattr(node.targets[0],'id',None)=='DEFAULT_NEWS')
            defaults=ast.literal_eval(assignment.value)
            self.assertEqual((defaults['home'],defaults['saver']),(expected,expected))
            self.assertTrue(defaults['urls'])
            opts=next(n for n in tree.body if getattr(n,'name',None)=='news_options')
            space={}
            exec(compile(ast.Module(body=[opts],type_ignores=[]),'news','exec'),space)
            for home in (True,False):
                for saver in (True,False):
                    cfg=dict(defaults,home=home,saver=saver)
                    self.assertEqual(space['news_options'](cfg),cfg)

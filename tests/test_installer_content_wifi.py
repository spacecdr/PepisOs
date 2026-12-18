import json
from contextlib import ExitStack
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import installer
import instruments


class CopyableDataTests(unittest.TestCase):
    def test_only_committed_data(self):
        with TemporaryDirectory() as temp, ExitStack() as stack:
            root=Path(temp)
            for name in ('ROM_ROOT','IPTV_ROOT','ARTCRAFT_ROOT','REMOTE_ROOT','BROWSER_HOME','NM_PROFILES'):
                path=root/name
                path.mkdir()
                stack.enter_context(patch.object(installer,name,path))
            stack.enter_context(patch.object(instruments,'confirmed_wifi_profiles',return_value={}))
            rom=installer.ROM_ROOT/'roms'/'nes'
            rom.mkdir(parents=True)
            (installer.ROM_ROOT/'systems.json').write_text(json.dumps({'nes':{'extensions':['.nes']}}))
            (rom/'gamelist.xml').touch()
            (installer.IPTV_ROOT/'preferences.sqlite').touch()
            (installer.IPTV_ROOT/'pending-source.json').touch()
            profile=installer.BROWSER_HOME/'profile'/'Default'
            profile.mkdir(parents=True)
            self.assertEqual(installer.content_options(),{})
            (rom/'Game.NES').write_bytes(b'game')
            gen='catalogue-'+'a'*32
            (installer.IPTV_ROOT/gen).mkdir()
            (installer.IPTV_ROOT/'current').write_text(gen)
            (installer.IPTV_ROOT/gen/'playlist.m3u').write_text('#EXTM3U')
            (profile/'History').touch()
            self.assertEqual(set(installer.content_options()),{'roms','iptv','chrome'})

    def test_confirmed_infrastructure_only(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            history=root/'timestamps'
            history.write_text('[timestamps]\nexternal=22\nnever=0\nap=99\n')
            net=root/'profiles'
            net.mkdir()
            for uid,stamp,mode in [('external',0,'infrastructure'),('good',11,'infrastructure'),('never',0,'infrastructure'),('ap',99,'ap')]:
                (net/uid).write_text(f'[connection]\ntype=wifi\nuuid={uid}\ntimestamp={stamp}\n[wifi]\nmode={mode}\n')
            self.assertEqual(set(instruments.confirmed_wifi_profiles(net,history).values()),{'external','good'})

    def test_network_screen_reuses_or_forgets(self):
        from wifi_screen import WifiPanel
        panel=WifiPanel.__new__(WifiPanel)
        panel.reset()
        ui=SimpleNamespace(work=Queue(),s={'networks':[{'ssid':'known','security':'WPA2'},{'ssid':'new','security':'WPA2'}],
                                           'saved':[{'ssid':'known','uuid':'profile'}]})
        panel.choose(ui)
        self.assertEqual(ui.work.get_nowait(),('/api/connect',{'uuid':'profile'}))
        self.assertFalse(panel.form)
        panel.index=1
        panel.choose(ui)
        self.assertTrue(panel.form)
        panel.reset()
        panel.tab='saved'
        panel.choose(ui)
        panel.finish_forget(ui,False)
        self.assertTrue(ui.work.empty())
        panel.choose(ui)
        panel.finish_forget(ui,True)
        self.assertEqual(ui.work.get_nowait(),('/api/forget',{'uuid':'profile'}))

class IdentityTests(unittest.TestCase):
    def test_new_target_keeps_preferences_without_copying_identity(self):
        import subprocess
        import ota_common as ota
        with TemporaryDirectory() as tmp:
            src=Path(tmp)/'src'
            app=src/'opt/pepisos'
            app.mkdir(parents=True)
            (app/'RELEASE').write_text('3.6')
            journal=src/'var/lib/pepisos/ota'
            ota.atomic(journal/'state.json',dict(auto=True,available='3.7',manual=True))
            excluded=['etc/machine-id','var/lib/dbus/machine-id','etc/ssh/ssh_host_ed25519_key',
                      'root/.ssh/authorized_keys','home/dietpi/.ssh/id_rsa','root/pepisos-before/config.tar.gz',
                      'root/pepisos-backup/old','var/lib/pepisos/ota/release.git/HEAD',
                      'var/lib/corebook/iptv/preferences.sqlite','usr/share/pepisos/system-release/3.5/old']
            keep=['etc/pepisos/ota/allowed_signers','etc/shadow','usr/share/pepisos/system-release/3.6/objects/file']
            for name in excluded+keep+['usr/sbin/sshd']:
                p=src/name
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_text('sample')
            identities=set()
            with patch.object(ota,'DATA',journal),patch.object(ota,'APP',app):
                for selected in (False,True):
                    dest=Path(tmp)/str(selected)
                    dest.mkdir()
                    content=dict.fromkeys(installer.OPTION_LABELS,selected)
                    subprocess.run(['rsync','-a',*installer.sync_filters(content),str(src)+'/',str(dest)+'/'],check=True)
                    for name in excluded:self.assertFalse((dest/name).exists(),name)
                    for name in keep:self.assertTrue((dest/name).is_file(),name)
                    installer.new_identity(dest)
                    self.assertTrue((dest/'etc/machine-id').samefile(dest/'var/lib/dbus/machine-id'))
                    identities.add((dest/'etc/machine-id').read_text())
                    identities.add((dest/'etc/ssh/ssh_host_ed25519_key.pub').read_text())
                    self.assertEqual(ota.read(dest/'var/lib/pepisos/ota/state.json',{}),dict(auto=True))
            self.assertEqual(len(identities),4)

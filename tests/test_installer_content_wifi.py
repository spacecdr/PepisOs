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

import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import ota_common as ota


class EventUpdateTests(unittest.TestCase):
    def test_idle_deadlines(self):
        delay=lambda s,retry={},repair=0:ota.process_delay(s,retry,repair,1000,100)
        self.assertIsNone(delay({'auto':True,'available':''}))
        self.assertIsNone(delay({'available':'4','auto':False}))
        self.assertEqual(delay({'available':'4','auto':True,'deferred_until':1100}),100)
        self.assertEqual(delay({'available':'4','manual':True}),0)
        self.assertEqual(delay({'available':'4','auto':True,'deadline':1030}),0)
        self.assertEqual(delay({},dict(after=112)),12)
        self.assertEqual(delay({},dict(after=112),105),5)

    def test_disconnected_wifi_enters_fallback_with_no_matching_profile(self):
        import controller as c
        from unittest.mock import Mock
        # Step through 36 seconds offline without touching the actual radio.
        wake=Mock()
        wake.is_set.return_value=False
        ticks=[0]
        def wait(seconds):
            ticks[0]+=seconds
            if ticks[0]>36:raise StopIteration()
        wake.wait.side_effect=wait
        with patch.object(c,'network_changed',wake),patch.object(c.time,'monotonic',side_effect=lambda:ticks[0]), \
             patch.object(c.instruments,'interface',return_value=None),patch.object(c,'wifi_interface',return_value='wlan0'), \
             patch.object(c,'nm',return_value=(0,'')),patch.object(c,'profiles',return_value=[]), \
             patch.object(c,'state',{'networks':[]}),patch.object(c,'update'),patch.object(c,'scan',return_value=[]), \
             patch.object(c,'start_ap') as ap,self.assertRaises(StopIteration):
            c.network_loop()
        self.assertTrue(ap.called)

    def test_countdown_can_be_deferred_without_installing(self):
        import ota_worker as w
        import ota_http
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as name,patch.object(ota,'DATA',Path(name)):
            root=Path(name)
            (root/'RELEASE').write_text('1.0')
            ota.atomic(root/'state.json',{'available':'2.0','auto':True})
            (root/'run').mkdir()
            (root/'run/pepisos-boot-display-configured').touch()
            def sandbox_path(name):return root/name.lstrip('/')
            with patch.object(w,'APP',root),patch.object(w,'Path',side_effect=sandbox_path),patch.object(w,'reconcile_installed'),patch.object(w,'idle',return_value=True), \
                 patch.object(w,'install') as install,patch('time.time',return_value=2000):
                w.process()
                self.assertEqual(ota.snapshot()['deadline'],2060)
                ota_http.post(Mock(),{'action':'defer'})
                w.process()
                self.assertEqual(ota.snapshot()['phase'],'deferred')
                self.assertEqual(ota.process_delay(ota.snapshot(),{},0,2000,1),86400)
                install.assert_not_called()

    def test_file_replacement_wakes_sleeping_scheduler(self):
        with tempfile.TemporaryDirectory() as name:
            folder=Path(name)
            import subprocess
            # This fixture represents a fully provisioned system, with no pending boot repair.
            release=(ota.APP/'RELEASE').read_text().strip()
            ota.atomic(folder/'system-ready.json',{'release':release})
            # Run Gio in an isolated child so the permanent event loop exits with the test.
            pid=os.fork()
            if pid==0:
                try:
                    def start(*args,**kw):
                        (folder/'woke').touch()
                    with patch.object(ota,'DATA',folder),patch.object(ota,'NETWORK_RETRY',folder/'retry'),patch.object(ota,'REPAIR_RETRY',folder/'repair'),patch.object(subprocess,'run',start):
                        ota.schedule_process()
                finally:os._exit(1)
            try:
                time.sleep(.6)
                self.assertFalse((folder/'woke').exists())
                ota.atomic(folder/'state.json',{'available':'4','manual':True})
                for _ in range(50):
                    if (folder/'woke').exists():break
                    time.sleep(.05)
                self.assertTrue((folder/'woke').exists())
            finally:
                os.kill(pid,15);os.waitpid(pid,0)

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
        self.assertEqual(delay({'available':'4','manual':True,'network_pending':True},dict(after=112)),12)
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
            import subprocess,sys
            # This fixture represents a fully provisioned system, with no pending boot repair.
            release='3.6'
            (folder/'RELEASE').write_text(release)
            ota.atomic(folder/'usr/share/pepisos/system-release/3.6/manifest.json',{'release':release})
            ota.atomic(folder/'system-ready.json',{'release':release,'checks':2})
            # Run Gio in an isolated child so the permanent event loop exits with the test.
            script="""
import sys, subprocess
from pathlib import Path
sys.path.insert(0,sys.argv[2])
import ota_common as ota
folder=Path(sys.argv[1])
ota.DATA=ota.APP=folder
ota.Path=lambda path:folder/path.lstrip('/')
ota.NETWORK_RETRY=folder/'retry'
ota.REPAIR_RETRY=folder/'repair'
def start(command,**kw):
    assert command==['systemctl','start','--no-block','pepisos-ota-process.service']
    (folder/'woke').touch()
subprocess.run=start
ota.schedule_process()
"""
            child=subprocess.Popen([sys.executable,'-B','-c',script,name,str(Path(ota.__file__).parent)])
            try:
                time.sleep(.6)
                self.assertFalse((folder/'woke').exists())
                ota.atomic(folder/'state.json',{'available':'4','manual':True})
                for _ in range(50):
                    if (folder/'woke').exists():break
                    time.sleep(.05)
                self.assertTrue((folder/'woke').exists())
            finally:
                child.terminate()
                child.wait(timeout=5)

    def test_portal_listens_with_unreachable_dns_and_proxy(self):
        import controller
        import http.server
        import socket
        import threading
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(204)
                self.end_headers()
            def log_message(self,*args):pass
        with patch.object(socket,'getfqdn',side_effect=AssertionError('unexpected DNS lookup')), \
             patch.dict(os.environ,{'http_proxy':'http://127.0.0.1:1','no_proxy':'','NO_PROXY':''}), \
             controller.PortalServer(('127.0.0.1',0),Handler) as server:
            worker=threading.Thread(target=server.handle_request,daemon=True)
            worker.start()
            with ota.local_open(f'http://127.0.0.1:{server.server_port}/',timeout=2) as reply:
                self.assertEqual(reply.status,204)
            worker.join(timeout=3)
            self.assertFalse(worker.is_alive())

class MaintenanceTests(unittest.TestCase):
    def test_project_preferences_survive_repeated_migration(self):
        from instruments import migrate_preferences
        data=dict(news=dict(speed=53,saver_speed=44,urls=['example']),
                  graphics=dict(resolution=720,outputs={'DP-1':'1920x1080'},scale='auto'),
                  custom={'value':True})
        self.assertTrue(migrate_preferences(data))
        self.assertFalse(migrate_preferences(data))
        self.assertEqual(data['news'],dict(home_speed=53,saver_speed=44,urls=['example']))
        self.assertEqual(data['graphics'],dict(outputs={'DP-1':'1920x1080'},scale='auto'))
        self.assertEqual(data['custom'],{'value':True})

    def test_version_alone_does_not_pass_health_check(self):
        import ota_worker as w
        import io
        from email.message import Message
        from unittest.mock import Mock
        status={'release':'3.6','internet':False,'mode':'starting','ota':{}}
        files={'/':('text/html',b'<main id="settings-tabs">'),
               '/language.js':('application/javascript',b'/api/language'),
               '/switches.css':('text/css',b'role="switch"')}
        def serve(url,timeout):
            mime,body=files[url.removeprefix('http://127.0.0.1')]
            stream=io.BytesIO(body)
            stream.headers=Message()
            stream.headers['Content-Type']=mime
            return stream
        with patch.object(w,'local_open',side_effect=serve),patch.object(w,'get_json',return_value=status):
            w.verify_portal('3.6')
            for path,entry in list(files.items()):
                files[path]=('text/html',b'login')
                with self.assertRaises(ValueError):w.verify_portal('3.6')
                files[path]=entry
            del status['mode']
            with self.assertRaises(ValueError):w.verify_portal('3.6')

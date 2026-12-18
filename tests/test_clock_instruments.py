import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import instruments as clock
from instruments import GpuMeter


class NetworkTime(unittest.TestCase):
    def test_only_a_verified_connection_starts_one_sync(self):
        started=threading.Event()
        with tempfile.TemporaryDirectory() as work, patch.object(clock,'SYNCED',Path(work)/'synced'), patch.object(clock,'enabled',return_value=True):
            def sync(*args,**kwargs):
                clock.SYNCED.touch()
            with patch.object(clock,'run',side_effect=sync) as request:
                manager=clock.NetworkClock(lambda *args:started.set())
                threading.Thread(target=manager.worker,daemon=True).start()
                manager.observe(None)
                self.assertFalse(started.wait(.05))
                manager.observe('wifi')
                self.assertTrue(started.wait(1))
                started.clear()
                manager.observe('wifi')
                self.assertFalse(started.wait(.05))
                manager.observe(None)
                manager.observe('wifi')
                self.assertTrue(started.wait(1))
                self.assertEqual(request.call_count,2)

    def test_ntp_server_validation_and_reset(self):
        with tempfile.TemporaryDirectory() as work, patch.object(clock,'DROP_IN',Path(work)/'timesyncd.conf.d'/'90-pepisos.conf'):
            for hostname in ('clock.example.net','192.0.2.1','2001:db8::1'):
                clock.set_server(hostname)
                self.assertEqual(clock.server(),hostname)
            for invalid in ('server\nOther=1','https://server','-invalid',False):
                with self.assertRaises(ValueError):clock.set_server(invalid)
            clock.set_server('')
            self.assertFalse(clock.DROP_IN.exists())


class GraphicsLoad(unittest.TestCase):
    def test_zero_and_missing_measurements_are_distinct(self):
        with tempfile.TemporaryDirectory() as work:
            gpu=GpuMeter()
            gpu.refresh_at=float('inf')
            self.assertIsNone(gpu.sample()['percent'])
            gpu.busy=Path(work)/'counter'
            gpu.busy.write_text('0')
            self.assertEqual(gpu.sample()['percent'],0)
            gpu.busy.write_text('invalid')
            self.assertIsNone(gpu.sample()['percent'])

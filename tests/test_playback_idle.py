"""Run on PepisOs with PYTHONPATH=app python3 -m unittest discover -s tests."""
import json
import tempfile
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

import power
from dashboard import Dashboard


class PlaybackIdleTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.runtime = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(power, 'RUNTIME', self.runtime))
        stack.enter_context(patch('ota_common.GATE', self.runtime / 'maintenance.lock'))
        self.drift_active = self.runtime / 'pepisos-drift-active'
        stack.enter_context(patch('dashboard.DRIFT_ACTIVE', self.drift_active))

    def test_ten_quiet_chimes_no_duplicates_or_volume_changes(self):
        import struct
        with patch.object(power.SleepChime,'play') as audio:
            chime=power.SleepChime()
            for second in range(60,-1,-1):
                chime.tick(second)
                if chime.thread:chime.thread.join()
                chime.tick(second)
            self.assertEqual(audio.call_count,10)
            pcm=struct.unpack('<3600h',chime.samples)
            self.assertEqual((pcm[0],pcm[-1]),(0,0))
            self.assertLessEqual(max(map(abs,pcm)),650)
            self.assertGreater(max(pcm),600)
            chime.stop()

    def test_only_automatic_suspend_warns_during_last_minute(self):
        for action in ('off','ask','poweroff','suspend'):
            cfg=dict(action=action,minutes=30)
            for now in (1739,1740,1799.8,1800):
                self.assertEqual(power.warning_deadline(cfg,0,now,False),
                                 1800 if action=='suspend' and 1740<=now<1800 else None)
                self.assertIsNone(power.warning_deadline(cfg,0,now,True))
                self.assertIsNone(power.warning_deadline(cfg,now,now,False))

    def test_receiver_modes_and_channel_reconnect(self):
        state = self.runtime / 'pepisos-cast.json'
        for mode in ('airplay', 'dlna', 'android'):
            state.write_text(json.dumps({'mode': mode}))
            self.assertTrue(power.playback_protected())
        state.unlink()
        (self.runtime / 'pepisos-iptv.sock').touch()
        self.assertTrue(power.playback_protected())  # Player still starting.
        status = self.runtime / 'pepisos-iptv.json'
        status.write_text('{"playing":false}')
        self.assertFalse(power.playback_protected())
        (self.runtime / 'pepisos-iptv-playing').touch()
        self.assertTrue(power.playback_protected())  # Before first telemetry.
        status.write_text('{"playing":true,"retry_in":30}')
        self.assertTrue(power.playback_protected())

    def test_idle_deadline_starts_after_reception_ends(self):
        marker = self.runtime / 'pepisos-cast.json'
        marker.touch()
        now = [0]
        requests = []

        class Done(Exception):
            pass

        def tick(_):
            now[0] += 1
            if now[0] == 4000:
                marker.unlink()
            if now[0] > 4062:
                raise Done()

        def dispatch(action, reason, **kwargs):
            requests.append((now[0], action))

        with ExitStack() as stack:
            stack.enter_context(patch.object(power.SleepWarning,'show'))
            stack.enter_context(patch('evdev.list_devices', return_value=[]))
            stack.enter_context(patch('voice.context', return_value='home'))
            stack.enter_context(patch('time.monotonic', side_effect=lambda: now[0]))
            stack.enter_context(patch('time.sleep', side_effect=tick))
            stack.enter_context(patch('subprocess.run', return_value=Mock(returncode=1)))
            stack.enter_context(patch.object(power, 'request', side_effect=dispatch))
            with self.assertRaises(Done):
                power.IdleMonitor().run(lambda: {'action':'suspend', 'minutes':1})
        self.assertEqual(requests, [(4061, 'suspend')])

    def test_receiver_cancels_saver_and_hot_corner(self):
        board = Dashboard.__new__(Dashboard)
        board.s = {'screensaver':{'enabled':True, 'minutes':5}}
        board.saver_options = (True, 5)
        board.modal = None
        board.fade_target = None
        board.drift = object()
        board.scene_event = threading.Event()
        board.drift_renderer = None
        board.corner_since = board.last_activity = 0
        self.drift_active.touch()
        marker = self.runtime / 'pepisos-cast.json'
        marker.touch()
        with patch('voice.context', return_value='home'), patch('time.monotonic', return_value=1000):
            board.update_drift(1000)
            self.assertIs(board.fade_target, False)
            board.update_drift(1000.25)
        self.assertIsNone(board.drift)
        self.assertIsNone(board.corner_since)
        marker.unlink()
        with patch('voice.context', return_value='home'), patch('time.monotonic', return_value=1100):
            board.update_drift(1100)
        self.assertEqual(board.last_activity, 1100)
        self.assertIsNone(board.drift)

    def test_playback_starting_during_power_dispatch(self):
        with patch('instruments.record_event'), patch('threading.Timer') as timer, patch('subprocess.run') as cmd:
            power.request('suspend', 'Inattività')
            (self.runtime / 'pepisos-cast-launch').touch()
            timer.call_args.args[1]()
            cmd.assert_not_called()

class QuietWarningTests(unittest.TestCase):
    def test_temporary_mute_override_restores_channels_and_streams_on_cancel(self):
        import av_manager as av
        from contextlib import nullcontext
        streams=[dict(index=1,sink=2,mute=False),dict(index=7,sink=2,mute=True),dict(index=8,sink=4,mute=False)]
        def pulse(*args):
            if args[0]=='get-default-sink':return 0,'speaker'
            if args[0]=='-f':return 0,json.dumps(streams)
            changes.append(args)
            return 0,''
        for mute,level in [(True,0),(False,0),(True,12345),(False,24000)]:
            changes=[]
            sink=dict(index=2,name='speaker',mute=mute,volume={'left':{'value':level},'right':{'value':level}})
            with patch.object(av,'pulse',side_effect=pulse),patch.object(av,'pulse_json',return_value=[sink]),patch.object(av,'locked',return_value=nullcontext()):
                with self.assertRaises(InterruptedError):
                    with av.warning_output() as target:
                        self.assertEqual(target,'speaker')
                        raise InterruptedError()
            expected=[]
            if mute or not level:
                expected=[('set-sink-input-mute',1,1)]
                if not level:expected.append(('set-sink-volume','speaker','50%'))
                if mute:expected.extend([('set-sink-mute','speaker',0),('set-sink-mute','speaker',1)])
                if not level:expected.append(('set-sink-volume','speaker','0','0'))
                expected.append(('set-sink-input-mute',1,0))
            self.assertEqual(changes,expected)

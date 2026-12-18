import unittest
from unittest.mock import Mock, patch

from iptv_app import IPTV


class PlaybackBuffer(unittest.TestCase):
    def test_new_and_existing_devices_start_with_video_options_off(self):
        from iptv_store import migrate_video_options, video_options
        off = {'deinterlace': False, 'buffer': False}
        for old_settings in ({}, {'video': {'deinterlace': True, 'buffer': True}, 'volume': 45}):
            settings = old_settings.copy()
            self.assertEqual(video_options(settings), off)
            self.assertTrue(migrate_video_options(settings))
            self.assertEqual(settings['video'], off)
            self.assertEqual(settings.get('volume'), old_settings.get('volume'))
            for key in off:
                settings['video'] = {**off, key: True}
                self.assertFalse(migrate_video_options(settings))
                self.assertEqual(video_options(settings), {**off, key: True})

    def test_buffer_is_opt_in_and_does_not_pause_to_fill(self):
        from iptv_video import BUFFER_SECONDS, buffer_options
        for enabled in (False, True):
            options=buffer_options(enabled)
            self.assertEqual(options['cache'], 'yes' if enabled else 'no')
            self.assertEqual(options['cache-pause'], 'no')
            self.assertEqual(options['cache-pause-initial'], 'no')
        self.assertEqual(int(buffer_options(True)['cache-secs']), BUFFER_SECONDS)


class ChannelMenu(unittest.TestCase):
    def make_player(self, playing=False):
        player = IPTV.__new__(IPTV)
        player.left = [{'id':'favorites'}, {'id':'sports'}]
        player.rows = [{'id':'channel1','favorite':False}]
        player.left_index = 1
        player.current_group = 'sports'
        player.channel_index = player.channel_offset = 0
        player.total = 1
        player.playing = player.rows[0] if playing else None
        player.running = player.menu = True
        player.modal = None
        player.pane, player.zone, player.slot = 0, 'list', 0
        return player

    def test_arrow_keys_can_reach_all_actions_with_or_without_video(self):
        for playing in (False,True):
            p = self.make_player(playing)
            def follow(*directions):
                for key in directions:p.action(key)
            follow('left')
            self.assertEqual((p.zone,p.pane),('star',0))
            follow('right','right','right')
            self.assertEqual((p.zone,p.pane),('star',1))
            p.store = Mock()
            with patch.object(p,'load_channels'):
                follow('ok')
                p.store.favorite.assert_called_once_with('channel1')
            follow('down')
            self.assertEqual((p.zone,p.slot),('footer',2))
            for expected in [3,0,1,2]:
                follow('right')
                self.assertEqual(p.slot,expected)
            follow('down')
            self.assertEqual((p.zone,p.slot),('header',0))
            follow('ok')
            self.assertEqual(p.modal,'power')
            follow('back','right','right','ok')
            self.assertFalse(p.running)

    def test_empty_bouquet_and_return_to_video(self):
        p = self.make_player(True)
        p.rows=[];p.total=0
        p.action('right')
        self.assertEqual(p.zone,'footer')
        p.action('down');p.action('right');p.action('ok')
        self.assertFalse(p.menu)
        p.action('menu')
        self.assertTrue(p.menu)

    def test_first_enter_shows_details_and_second_enter_opens_channels(self):
        p=self.make_player(True)
        p.menu=False
        with patch('iptv_app.time.monotonic',return_value=10):
            p.action('ok')
            self.assertFalse(p.menu)
            self.assertEqual(p.info_until,15)
            p.action('ok')
            self.assertTrue(p.menu)
        p.action('menu')
        with patch('iptv_app.time.monotonic',return_value=20):p.action('ok')
        with patch('iptv_app.time.monotonic',return_value=26):p.action('ok')
        self.assertFalse(p.menu)
        self.assertEqual(p.info_until,31)

    def test_numeric_volume_keys_work_in_menu_and_fullscreen(self):
        from evdev import ecodes as E, InputEvent
        p = self.make_player(True)
        with patch.object(p,'action') as action:
            for menu in (False,True):
                p.menu=menu
                for code,expected in [(E.KEY_1,'volume_up'),(E.KEY_2,'volume_down'),(E.KEY_3,'mute'),
                                      (E.KEY_KP1,'volume_up'),(E.KEY_KP2,'volume_down'),(E.KEY_KP3,'mute')]:
                    for value in (1,2,0):p.event(None,InputEvent(0,0,E.EV_KEY,code,value))
                    self.assertEqual([call.args[0] for call in action.call_args_list],
                                     [expected] if expected=='mute' else [expected,expected])
                    action.reset_mock()

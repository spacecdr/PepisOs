import array
import unittest
import threading
from unittest.mock import patch

from gpu_display import DriftField
from microphone import probe_reading, signal_score
from voice import COMMANDS, Voice, command_options


class DriftMicrophoneTests(unittest.TestCase):
    def test_voice_wake_requires_prefix_and_enabled_command(self):
        voice = Voice.__new__(Voice)
        voice.lock = threading.RLock()
        voice.options = dict.fromkeys(COMMANDS, True)
        voice.aliases = {}
        with patch('language.selected', return_value='it'):
            for app in ('iptv','retro','browser','drift','cast','remote'):
                for phrase in ('esci','stop','chiudi'):
                    self.assertEqual(voice.grammar(app)['pepis '+phrase], 'exit')
                    self.assertNotIn(phrase, voice.grammar(app))
                    self.assertNotIn('pepis '+phrase, voice.grammar('home'))
                    self.assertNotIn('pepis '+phrase, voice.grammar('other'))
            for app in ('home','drift','iptv','browser','retro','cast','other'):
                for direction,verb in [('up','alza'),('down','abbassa')]:
                    for article in ('','la '):
                        phrase=verb+' '+article+'luminosità'
                        self.assertEqual(voice.grammar(app)['pepis '+phrase],'brightness_'+direction)
                        self.assertNotIn(phrase,voice.grammar(app))
                if app not in ('home','drift'):
                    self.assertNotIn('pepis airplay',voice.grammar(app))
            for phrases,action in [(('spegni','arresta'),'poweroff'),(('sospendi',),'suspend'),
                                   (('tivù','ti vi','i pi tivù','i pi ti vi'),'iptv'),
                                   (('airplay','trasmetti schermo','trasmetti lo schermo'),'cast'),
                                   (('alza luminosità',),'brightness_up'),(('abbassa luminosità',),'brightness_down'),
                                   (('retrogaming','giochiamo'),'retro'),(('esci','stop','chiudi'),'exit')]:
                app='browser' if action=='exit' else 'home'
                for phrase in phrases:self.assertEqual(voice.grammar(app)['pepis '+phrase],action)
                voice.options[action]=False
                for phrase in phrases:self.assertNotIn('pepis '+phrase,voice.grammar(app))

    def test_old_voice_switches_preserve_opt_out(self):
        for key,old in [('retro','games'),('exit','stop')]:
            for first in (False,True):
                for second in (False,True):
                    opts=command_options({key:first,old:second})
                    self.assertEqual(opts[key],first and second)
                    self.assertNotIn(old,opts)
            self.assertTrue(command_options({})[key])

    def test_clock_returns_within_one_second_in_each_position(self):
        field = DriftField()
        for i in range(8):
            start = i * 29.5
            _, x, y, alpha = field.clock(start + 24)
            self.assertGreater(alpha, 200)
            self.assertEqual(field.clock(start + 29)[3], 0)
            _, next_x, next_y, next_alpha = field.clock(start + 30)
            self.assertGreater(next_alpha, 0)
            self.assertNotEqual((next_x, next_y), (x, y))
        field.clock_enabled = False
        self.assertEqual(field.clock(4)[3], 0)

    def test_input_signal_quality(self):
        def score(amplitudes, offset=0):
            readings = []
            for amplitude in amplitudes:
                pcm = array.array('h', [offset-amplitude, offset+amplitude]*128)
                readings.append(probe_reading(pcm.tobytes()))
            return signal_score(readings)

        self.assertIsNone(score([0]*8))
        self.assertIsNone(score([0]*8, offset=12000))
        self.assertIsNone(score([32760]*8))
        self.assertIsNone(score([0]*7+[12000]))
        self.assertIsNotNone(score([12]*8))
        self.assertGreater(score([50, 900]*4), score([3000]*8))

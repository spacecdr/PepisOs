import unittest
from unittest.mock import patch

import controller
from gpu_display import render_size


class DisplayModes(unittest.TestCase):
    def setUp(self):
        self.display = {'connector':'eDP-1', 'width':1280, 'height':720,
                        'modes':['2560x1440','1280x720']}
        self.settings = {}
        context = patch.object(controller, 'settings', self.settings)
        context.start()
        self.addCleanup(context.stop)

    def test_defaults_and_legacy_render_setting(self):
        for old in ({}, {'resolution':'2160p'}):
            self.settings['graphics'] = old
            state = controller.graphics_state(self.display)
            self.assertEqual((state['resolution'],state['scale']), ('auto','auto'))

    def test_scale_is_bounded_by_current_mode(self):
        self.settings['graphics'] = {'outputs':{'eDP-1':'1280x720'}, 'scale':'75%'}
        state = controller.graphics_state(self.display)
        self.assertEqual(state['choices'], ['auto','2560x1440','1280x720'])
        self.assertEqual(state['scale_sizes'], {'auto':(1280,720),'75%':(960,540),'50%':(640,360)})
        self.assertEqual(render_size(1280,720,state['scale']), (960,540))
        self.assertEqual(state['resolution'], '1280x720')
        self.assertEqual(controller.graphics_state(dict(self.display,connector='HDMI-A-1'))['resolution'],'auto')

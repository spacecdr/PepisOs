import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from gpu_display import NewsTicker


class HomeRenderTests(unittest.TestCase):
    def test_scrolling_texture_matches_framebuffer_with_wrap_and_fade(self):
        with tempfile.TemporaryDirectory() as tmp:
            feed=Path(tmp)/'news.json'
            feed.write_text(json.dumps([['Titolo','Descrizione'],['PepisOs','Una seconda notizia']]))
            with patch('instruments.NEWS_FILE',feed):
                cpu,gpu=NewsTicker(),NewsTicker()
                last=None
                reused=False
                for n in range(90):
                    enabled=n<85
                    args=n/12,enabled,False,160
                    strip=cpu.frame(*args)
                    page=gpu.frame(*args,gpu_home=True)
                    if strip is None:
                        self.assertIsNone(page)
                        continue
                    texture,start,width,alpha=page
                    reused |= last is texture
                    last=texture
                    visible=texture.crop((start,0,start+width,strip.height))
                    visible.putalpha(alpha)
                    self.assertEqual(visible.tobytes(),strip.tobytes())
                self.assertTrue(reused)

    def test_dashboard_can_draw_offline_with_pending_or_installing_update(self):
        import dashboard
        with patch('threading.Thread.start'):
            ui=dashboard.Dashboard(framebuffer=False)
        ui.s={'internet':False,'mode':'no_wifi','ota':{'available':'4.0','manual':True,'phase':'waiting'}}
        home=ui.render()
        ui.s['ota'].update(phase='installing',stage='Componenti di sistema',progress=55)
        ui.modal='updating'
        update=ui.render()
        self.assertEqual(update.size,home.size)
        self.assertNotEqual(update.crop((240,449,1040,476)).tobytes(),
                            home.crop((240,449,1040,476)).tobytes())

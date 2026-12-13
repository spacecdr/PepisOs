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

import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from PIL import Image
import browser_http as craft
from dashboard import current_notice, draw_notice


class ArtCraftTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.library = craft.ArtCraft(self.root)
        self.library.save(enabled=True)

    def archive(self, version, files=None):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as archive:
            for name, data in (files or {'public/index.html': version}).items():
                archive.writestr(name, data)
        data = stream.getvalue()
        return dict(version=version, name='Demo', sha=hashlib.sha256(data).hexdigest(),
                    url='https://example.invalid/demo.zip'), data

    def test_auto_updates_only_installed_and_preserves_previous_site(self):
        first, data = self.archive('1.0')
        with patch.object(craft, 'craft_request', return_value=io.BytesIO(data)):
            self.library.install('demo', first, False)
        second, data = self.archive('2.0')
        catalog = {'demo': second, 'extra': second}
        for automatic in (False, False, True):
            already_reported=bool(self.library.state.get('reported'))
            self.library.save(auto=automatic)
            with patch.object(craft, 'craft_catalog', return_value=catalog), \
                 patch.object(craft.ota_common, 'GATE', self.root/'gate'), \
                 patch.object(craft, 'craft_request', return_value=io.BytesIO(data)):
                self.library.work('refresh', [])
            persisted=craft.ArtCraft(self.root)
            notice=persisted.take_notice()
            if automatic:
                self.assertEqual(notice,dict(kind='automatic',apps=['Demo 2.0']))
            elif not already_reported:
                self.assertEqual(notice,dict(kind='available',apps=['Demo 2.0']))
            else:
                self.assertIsNone(notice)
            self.assertIsNone(persisted.take_notice())
            self.library=persisted
            self.assertEqual(self.library.errors, [])
            self.assertEqual(set(self.library.state['installed']), {'demo'})
            self.assertEqual(self.library.state['installed']['demo']['version'], '2.0' if automatic else '1.0')
        self.assertEqual(self.library.state['installed']['demo']['previous_sha'], first['sha'])
        self.assertEqual((self.root/'apps'/'demo'/first['sha']/'index.html').read_text(), '1.0')
        self.assertTrue(craft.ArtCraft(self.root).links())

    def test_transfer_counts_and_legacy_size_backfill(self):
        item, data = self.archive('1.0', {'site/index.html':'hello', 'site/data.bin':'z'*700000, 'README':'skip'})
        self.library.save(catalog={'demo':item})
        self.library.progress = dict(name='Demo', index=1, count=1)
        events = []
        report = self.library.report
        def record(phase, done, total):
            report(phase, done, total)
            events.append(self.library.snapshot()['progress'])
        with patch.object(self.library, 'report', side_effect=record), patch.object(craft, 'craft_request', return_value=io.BytesIO(data)):
            self.library.install('demo', item, False)
        for phase, size in [('download',len(data)), ('install',700005)]:
            counts=[e['done'] for e in events if e['phase']==phase]
            self.assertEqual(counts, sorted(counts))
            self.assertEqual((counts[0],counts[-1]),(0,size))
        self.assertIsNone(events[0]['total'])
        for group,field in [('catalog','archive_bytes'),('installed','installed_bytes')]:
            self.library.state[group]['demo'].pop(field)
        with patch.object(craft,'archive_size',return_value=len(data)):
            self.library.fill_sizes(self.library.missing_sizes())
        row=craft.ArtCraft(self.root).snapshot()['apps'][0]
        self.assertEqual((row['archive_bytes'],row['installed_bytes']),(len(data),700005))
        self.assertFalse(self.library.missing_sizes())

    def test_bad_update_leaves_working_site(self):
        first, data = self.archive('1.0')
        with patch.object(craft, 'craft_request', return_value=io.BytesIO(data)):
            self.library.install('demo', first, False)
        bad, data = self.archive('2.0', {'index.html':'new', '../outside':'bad'})
        for payload in (b'truncated', data):
            with patch.object(craft, 'craft_request', return_value=io.BytesIO(payload)), self.assertRaises(ValueError):
                self.library.install('demo', bad, False)
            self.assertEqual(self.library.state['installed']['demo']['sha'], first['sha'])
        self.assertFalse((self.root/'outside').exists())
        self.assertFalse(list((self.root/'apps'/'demo').glob('.stage-*')))


class NoticeTests(unittest.TestCase):
    def test_long_translated_text_keeps_every_character_inside_each_page(self):
        from dashboard import notice_layout
        title='AGGIORNAMENTI DISPONIBILI PER LE APPLICAZIONI'
        value='Prima riga con accenti: è già pronta.\\n'+'X'*140+' · '+'Messaggio completo. '*80
        for size in ('small','medium','large'):
            width,margin,scale,pages=notice_layout(title,value,size,(360,200))
            self.assertGreater(len(pages),1)
            collected=[[],[]]
            for lines,height in pages:
                self.assertLessEqual(height+2*margin+4,200)
                self.assertLessEqual(width+2*margin+3,360)
                for text,face,x,y,index in lines:
                    collected[index].append(text)
                    l,t,r,b=face.getbbox(text)
                    self.assertTrue(0<=x+l<=x+r<=width)
                    self.assertTrue(0<=y+t<=y+b<=height)
            for original,rendered in zip((title,value),collected):
                self.assertEqual(''.join(original.split()),''.join(''.join(rendered).split()))

    @patch('dashboard.time.time', return_value=100)
    def test_fades_and_seven_anchors(self, clock):
        event = dict(label='Volume', text='65%', time=99)
        for age, expected in ((0,0), (.125,128), (1,255), (2.325,128), (2.7,0)):
            self.assertAlmostEqual(current_notice(dict(event,time=100-age), {})[1], expected, delta=1)
        for size in ('small','medium','large'):
            for position in ('top-left','top-center','top-right','center','bottom-left','bottom-center','bottom-right'):
                image = Image.new('RGBA',(1280,720))
                draw_notice(image, event, {'notification':dict(position=position,size=size)})
                l,t,r,b = image.getbbox()
                x,y = (l+r)//2,(t+b)//2
                self.assertEqual('left' if x<400 else 'right' if x>880 else 'center',
                                 position.split('-')[-1])
                self.assertEqual('top' if y<200 else 'bottom' if y>520 else 'center',
                                 position.split('-')[0])
                self.assertAlmostEqual(r-l,dict(small=179,medium=223,large=278)[size],delta=1)

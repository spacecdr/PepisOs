import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import installer


class CloneArtCraftTests(unittest.TestCase):
    def test_available_when_disabled_and_only_with_installed_entry_point(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            with patch.object(installer, 'ARTCRAFT_ROOT', root):
                self.assertNotIn('artcraft', installer.content_options())
                digest = 'a'*64
                state = dict(enabled=False, auto=True, installed={'demo': {'sha': digest}})
                (root/'state.json').write_text(json.dumps(state))
                self.assertNotIn('artcraft', installer.content_options())
                site = root/'apps'/'demo'/digest
                site.mkdir(parents=True)
                (site/'index.html').touch()
                self.assertIn('(1)', installer.content_options()['artcraft'])

    def test_rsync_both_selections_and_keep_preferences(self):
        with tempfile.TemporaryDirectory() as name:
            base = Path(name)
            relative = installer.ARTCRAFT_ROOT.relative_to('/')
            source = base/'source'
            library = source/relative
            digest = 'b'*64
            site = Path('apps/demo')/digest/'index.html'
            partial = Path('apps/demo/.stage-abcd/download')
            state = dict(enabled=False, auto=True, checked=123, catalog={'demo':{}},
                         reported={'demo':digest}, notices={'demo':{'kind':'automatic'}},
                         installed={'demo':dict(sha=digest,version='1.0')})
            for file in (site,partial):
                (library/file).parent.mkdir(parents=True)
                (library/file).write_text('test data')
            (library/'state.json').write_text(json.dumps(state))
            for selected in (False,True):
                content = dict.fromkeys(installer.OPTION_LABELS,True)
                content['artcraft'] = selected
                dest = base/str(selected)
                dest.mkdir()
                subprocess.run(['rsync','-a',*installer.sync_filters(content),
                                str(source)+'/',str(dest)+'/'],check=True)
                installer.clone_preferences(dest, content)
                result = dest/relative
                self.assertEqual((result/site).exists(),selected)
                self.assertFalse((result/partial).exists())
                expected = state if selected else dict(state,installed={},reported={},notices={})
                self.assertEqual(json.loads((result/'state.json').read_text()),expected)
                self.assertEqual(json.loads((library/'state.json').read_text()),state)

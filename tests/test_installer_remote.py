import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import installer


class CloneRemoteTests(unittest.TestCase):
    def test_only_offer_saved_profiles(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with patch.object(installer, 'REMOTE_ROOT', root):
                self.assertNotIn('remote', installer.content_options())
                book = root/'connections.json'
                book.write_text('{}')
                self.assertNotIn('remote', installer.content_options())
                book.write_text(json.dumps({'one': {'protocol': 'VNC'}, 'two': {'protocol': 'RDP'}}))
                self.assertIn('(2)', installer.content_options()['remote'])

    def test_clone_profile_secrets_only_when_selected(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            src = work/'source'
            relative = installer.REMOTE_ROOT.relative_to('/')
            files = ['connections.json', 'one.vnc/session-test/session.remmina',
                     'two.rdp/session-test/config/remmina/remmina.pref', 'certificates/known_hosts2']
            for name in files:
                sample = src/relative/name
                sample.parent.mkdir(parents=True, exist_ok=True)
                sample.write_text('fixture')
                sample.chmod(0o600)
            for selected in (True, False):
                dest = work/str(selected)
                dest.mkdir()
                content = dict.fromkeys(installer.OPTION_LABELS, True)
                content['remote'] = selected
                subprocess.run(['rsync', '-a', *installer.sync_filters(content),
                                str(src)+'/', str(dest)+'/'], check=True)
                for name in files:
                    copied = dest/relative/name
                    self.assertEqual(copied.exists(), selected)
                    if selected:
                        self.assertEqual(copied.stat().st_mode & 0o777, 0o600)
                        self.assertEqual(copied.read_text(), 'fixture')

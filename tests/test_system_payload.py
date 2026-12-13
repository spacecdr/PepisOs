"""Run against the signed inventory format without touching the host filesystem."""
import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from offline_update import repair_system


class SystemPayloadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root/'var/tmp').mkdir(parents=True)
        self.payload = self.root/'payload'
        (self.payload/'objects').mkdir(parents=True)
        self.entries = {}

    def add(self, name, data, **extra):
        digest = hashlib.sha256(data).hexdigest()
        (self.payload/'objects'/digest).write_bytes(gzip.compress(data))
        self.entries[name] = dict(hash=digest, mode=0o644, size=len(data), **extra)
        return self.payload/'objects'/digest

    def apply(self):
        (self.payload/'manifest.json').write_text(json.dumps(dict(format=1, release='3.1', files=self.entries)))
        return repair_system(self.root, self.payload, '3.1')

    def test_repairs_missing_service_and_leaves_existing_preferences(self):
        name='etc/systemd/system/pepisos-mdns-alias.service'
        self.add(name,b'[Unit]\n')
        link='etc/systemd/system/multi-user.target.wants/pepisos-mdns-alias.service'
        self.entries[link]={'link':'/'+name}
        self.add('etc/pepisos/touchpad.conf',b'default',default=True)
        existing=self.root/'etc/pepisos/touchpad.conf'
        existing.parent.mkdir(parents=True)
        existing.write_text('custom')
        rom=self.root/'var/lib/pepisos/retro/roms/arcade/example.zip'
        rom.parent.mkdir(parents=True);rom.write_bytes(b'game')
        self.assertEqual(self.apply(),[name,link])
        self.assertEqual((self.root/link).readlink(),Path('/'+name))
        self.assertEqual(self.apply(),[])
        self.assertEqual(existing.read_text(),'custom')
        self.assertEqual(rom.read_bytes(),b'game')

    def test_bad_object_fails_before_first_write(self):
        self.add('opt/pepisos/a',b'good')
        self.add('opt/pepisos/b',b'bad').write_bytes(gzip.compress(b'other'))
        with self.assertRaises(ValueError):self.apply()
        self.assertFalse((self.root/'opt').exists())

    def test_parent_link_must_stay_inside_destination(self):
        self.add('opt/pepisos/test',b'x')
        (self.root/'opt').symlink_to('/tmp')
        with self.assertRaises(ValueError):self.apply()

    def test_interrupted_transaction_restores_system_files_and_links(self):
        from offline_update import restore_system
        self.add('etc/example.conf',b'old')
        self.apply()
        self.add('etc/example.conf',b'updated')
        name='etc/example.link'
        self.entries[name]={'link':'/etc/example.conf'}
        (self.payload/'manifest.json').write_text(json.dumps(dict(format=1,release='3.1',files=self.entries)))
        tx=self.root/'transaction';tx.mkdir()
        repair_system(self.root,self.payload,'3.1',tx)
        self.assertTrue((self.root/name).is_symlink())
        restore_system(self.root,tx)
        self.assertFalse((self.root/name).is_symlink())
        self.assertEqual((self.root/'etc/example.conf').read_bytes(),b'old')

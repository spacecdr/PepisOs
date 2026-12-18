"""Run against the signed inventory format without touching the host filesystem."""
import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from offline_update import repair_system


class SystemPayloadTests(unittest.TestCase):
    def test_offline_systemd_links_are_relative_to_target_root(self):
        from offline_update import ensure_ota_link
        name='pepisos-ota-process.timer'
        link=self.root/'etc/systemd/system/timers.target.wants'/name
        ensure_ota_link(self.root,name)
        ensure_ota_link(self.root,name)
        link.unlink()
        link.symlink_to('/etc/systemd/system/'+name)
        ensure_ota_link(self.root,name)
        link.unlink()
        link.symlink_to('/etc/systemd/system/other.timer')
        with self.assertRaises(ValueError):ensure_ota_link(self.root,name)
        self.assertEqual(link.readlink(),Path('/etc/systemd/system/other.timer'))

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

    def test_retirement_is_targeted_reversible_and_repeatable(self):
        from offline_update import restore_system
        unit='pepisos-retired.timer'
        base=self.root/'etc/systemd/system'
        wants=base/'timers.target.wants'
        wants.mkdir(parents=True)
        (base/unit).write_text('prior')
        (wants/unit).symlink_to('../'+unit)
        custom=base/'pepisos-personal.service'
        custom.write_text('custom')
        self.add('etc/systemd/system/pepisos-new.service',b'new')
        manifest=dict(format=1,release='3.6',files=self.entries,retired_units=[unit])
        config=self.payload/'manifest.json'
        config.write_text(json.dumps(manifest))
        tx=self.root/'transaction'
        tx.mkdir()
        with self.assertRaises(ValueError):repair_system(self.root,self.payload,'3.6',verify=True)
        self.assertEqual(len(repair_system(self.root,self.payload,'3.6',tx)),3)
        self.assertFalse((base/unit).exists())
        self.assertFalse((wants/unit).is_symlink())
        self.assertEqual(custom.read_text(),'custom')
        self.assertFalse(repair_system(self.root,self.payload,'3.6',verify=True))
        restore_system(self.root,tx)
        self.assertEqual((wants/unit).read_text(),'prior')
        for invalid in ('ssh.service','../ssh.service','pepisos-new.service'):
            config.write_text(json.dumps(dict(manifest,retired_units=[invalid])))
            with self.assertRaises(ValueError):repair_system(self.root,self.payload,'3.6')
            self.assertFalse((base/'pepisos-new.service').exists())

    def test_repair_retired_files_and_verify_again_even_after_success(self):
        import ota_worker as w
        from unittest.mock import patch
        name='etc/systemd/system/pepisos-audio.service'
        self.add(name,b'[Unit]\n')
        self.add('opt/pepisos/power.py',b'power')
        gone=self.root/'opt/pepisos/retired.py'
        custom=gone.with_name('custom.py')
        gone.parent.mkdir(parents=True)
        gone.write_bytes(b'old')
        custom.write_bytes(b'modified')
        retired={str(p.relative_to(self.root)):[hashlib.sha256(b'old').hexdigest()] for p in (gone,custom)}
        manifest=dict(format=1,release='3.6',files=self.entries,retired_files=retired)
        (self.payload/'manifest.json').write_text(json.dumps(manifest))
        repair_system(self.root,self.payload,'3.6')
        self.assertFalse(gone.exists())
        self.assertEqual(custom.read_bytes(),b'modified')
        with patch('offline_update.missing_packages',return_value=[]):
            self.assertTrue(w.aligned(self.root,self.payload,'3.6'))
            (self.root/name).unlink()
            (self.root/'opt/pepisos/power.py').write_bytes(b'changed')
            self.assertFalse(w.aligned(self.root,self.payload,'3.6'))
            self.assertEqual(len(repair_system(self.root,self.payload,'3.6')),2)
            self.assertTrue(w.aligned(self.root,self.payload,'3.6'))

    def test_disabled_logind_only(self):
        from unittest.mock import patch
        from offline_update import configure_sessions
        for rel in ('etc/pam.d/common-session','usr/share/pam-configs/systemd','usr/sbin/pam-auth-update'):
            p=self.root/rel
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text('session optional pam_systemd.so\n')
        mask=self.root/'etc/systemd/system/systemd-logind.service'
        mask.parent.mkdir(parents=True)
        with patch('subprocess.run') as run:
            configure_sessions(self.root)
            run.assert_not_called()
            mask.symlink_to('/dev/null')
            configure_sessions(self.root)
            self.assertEqual(run.call_args.args[0][-2:],['--disable','systemd'])

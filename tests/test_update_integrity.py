"""Resilience checks for the OTA chain. Never use the host Git cache or system units."""
from contextlib import ExitStack
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import ota_common as common
import ota_worker as worker


class UpdateIntegrityTests(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        self.root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.data=self.root/'var/lib/pepisos/ota'
        self.app=self.root/'opt/pepisos'
        self.app.mkdir(parents=True)
        self.data.mkdir(parents=True)
        self.tx=self.data/'transaction'
        stack.enter_context(patch.object(common,'DATA',self.data))
        for key,value in dict(APP=self.app,DATA=self.data,TRANSACTION=self.tx,MARKER=self.tx/'ready.json',
                              CACHE=self.data/'release.git',GATE=self.root/'gate',
                              REPAIR_RETRY=self.root/'retry',NETWORK_RETRY=self.root/'network').items():
            stack.enter_context(patch.object(worker,key,value))

    def test_interrupted_replacement_is_reversed_at_boot(self):
        (self.app/'RELEASE').write_text('2.11')
        (self.app/'power.py').write_text('previous')
        worker.backup(self.app,self.tx,['power.py','instruments.py','RELEASE'])
        (self.app/'power.py').write_text('new')
        (self.app/'instruments.py').write_text('added')
        (self.app/'RELEASE').write_text('3.6')
        worker.main('recover')
        self.assertEqual((self.app/'power.py').read_text(),'previous')
        self.assertFalse((self.app/'instruments.py').exists())
        self.assertEqual((self.app/'RELEASE').read_text(),'2.11')
        self.assertFalse(self.tx.exists())
        self.assertEqual(common.snapshot()['phase'],'error')

    def test_orphan_git_lock_is_removed_but_live_writer_is_preserved(self):
        worker.CACHE.mkdir()
        lock=worker.CACHE/'shallow.lock'
        lock.touch()
        with patch.object(worker,'cache_in_use',return_value=True):
            with self.assertRaises(RuntimeError):worker.recover_shallow_lock(worker.CACHE)
        self.assertTrue(lock.exists())
        with patch.object(worker,'cache_in_use',return_value=False):
            worker.recover_shallow_lock(worker.CACHE)
        self.assertFalse(lock.exists())

    def test_network_loss_releases_progress_view_and_preserves_intent(self):
        with common.state() as current:current.update(available='3.6',manual=True)
        worker.progress(10,'Download')
        worker.defer_network_check()
        state=common.snapshot()
        self.assertEqual(state['phase'],'waiting')
        self.assertTrue(state['network_pending'])
        self.assertTrue(state['manual'])
        self.assertTrue(worker.NETWORK_RETRY.exists())

    def test_failed_live_check_reverts_files_and_preserves_personal_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage=Path(tmp)
            for name in worker.FILES:
                (stage/name).write_text('3.6')
                (self.app/name).write_text('3.5')
            user=self.data.parent/'settings.json'
            user.write_text('{"custom":true}')
            with common.state() as current:current.update(available='3.6',manual=True,oid='fixture')
            with ExitStack() as stack:
                for name in ('git','materialize','restart_console','idle'):
                    stack.enter_context(patch.object(worker,name,return_value=True))
                stack.enter_context(patch.object(worker,'capsule_from_tag',return_value=None))
                stack.enter_context(patch.object(worker.sp,'run'))
                stack.enter_context(patch.object(worker,'healthy',side_effect=RuntimeError('HTTP 503')))
                with self.assertRaisesRegex(RuntimeError,'HTTP 503'):
                    worker.install(common.snapshot(),stage)
            self.assertTrue(all((self.app/name).read_text()=='3.5' for name in worker.FILES))
            self.assertFalse(self.tx.exists())
            self.assertFalse((self.data/'system-ready.json').exists())
            self.assertEqual(user.read_text(),'{"custom":true}')

    def test_only_failed_network_check_is_retried_without_blocking(self):
        from unittest.mock import Mock,call
        results=[Mock(returncode=0),Mock(returncode=0),Mock(returncode=1)]
        with patch.object(worker.sp,'run',side_effect=results) as run:
            worker.retry_failed_checks()
            self.assertEqual(run.call_args_list,[
                call(['systemctl','is-failed','--quiet','pepisos-ota-network.service']),
                call(['systemctl','start','--no-block','pepisos-ota-network.service'],check=True,timeout=5),
                call(['systemctl','is-failed','--quiet','pepisos-ota-check.service'])])

    def test_strictly_forward_and_one_time_preview(self):
        import offline_update as offline
        (self.app/'RELEASE').write_text('3.6')
        self.assertFalse(worker.eligible('3.5'))
        self.assertFalse(worker.eligible('3.6'))
        self.assertTrue(worker.eligible('3.7'))
        with patch.object(worker,'git') as git,self.assertRaises(ValueError):
            worker.install({'available':'3.5'},self.root)
        git.assert_not_called()
        with patch.object(offline,'APP',self.app):
            self.assertFalse(offline.can_update(self.root,'pepisos','3.7'))
            self.assertFalse(offline.can_update(self.root,'pepisos','3.6'))
            self.assertTrue(offline.can_update(self.root,'pepisos','2.11'))
        common.atomic(self.data/'development.json','3.6')
        self.assertTrue(worker.eligible('3.6'))
        self.assertFalse(worker.eligible('3.5'))
        self.assertEqual(offline.system_capsule(self.root,'3.6').name,'3.6-dev')
        self.assertEqual(offline.system_capsule(self.root,'3.6',preview=False).name,'3.6')

    def test_loss_before_commit_restores_readiness_and_preview(self):
        (self.app/'RELEASE').write_text('3.6')
        common.atomic(self.data/'development.json','3.6')
        common.atomic(self.data/'system-ready.json',{'release':'3.6','manifest':'preview'})
        worker.backup(self.app,self.tx,['RELEASE'])
        (self.data/'development.json').unlink()
        common.atomic(self.data/'system-ready.json',{'release':'3.6','manifest':'stable'})
        worker.main('recover')
        self.assertTrue(worker.eligible('3.6'))
        self.assertEqual(common.read(self.data/'system-ready.json',{})['manifest'],'preview')

    def test_loss_after_commit_finishes_without_reverting(self):
        (self.app/'RELEASE').write_text('3.5')
        worker.backup(self.app,self.tx,['RELEASE'])
        (self.app/'RELEASE').write_text('3.6')
        with patch.object(worker,'complete_status',side_effect=InterruptedError),self.assertRaises(InterruptedError):
            worker.commit_update(None,'3.6',installing=True)
        with self.assertRaises(RuntimeError):worker.restore(self.app,self.tx)
        worker.main('recover')
        worker.main('recover')
        self.assertEqual(common.snapshot()['phase'],'installed')
        self.assertEqual((self.app/'RELEASE').read_text(),'3.6')
        self.assertFalse(self.tx.exists())

    def test_prune_known_older_only(self):
        for name in ('3.5','3.6-dev','3.6','3.7','local','3.4'):
            path=self.root/name
            (path/'objects').mkdir(parents=True)
            common.atomic(path/'manifest.json',dict(format=1,release=name.split('-')[0],files={'sample':{'hash':'aa'}}))
        (self.root/'3.4/personal').touch()
        worker.CACHE.mkdir()
        (worker.CACHE/'HEAD').touch()
        with patch.object(worker,'cache_in_use',return_value=True):worker.prune_completed(self.root/'3.6','3.6')
        self.assertTrue(worker.CACHE.exists())
        with patch.object(worker,'cache_in_use',return_value=False):worker.prune_completed(self.root/'3.6','3.6')
        self.assertFalse(worker.CACHE.exists())
        for name in ('3.6','3.7','local','3.4/personal'):self.assertTrue((self.root/name).exists())
        for name in ('3.6-dev','3.5'):self.assertFalse((self.root/name).exists())

    def test_preview_commit_ends_same_version_offer(self):
        (self.app/'RELEASE').write_text('3.6')
        common.atomic(self.data/'development.json','3.6')
        payload=self.root/'3.6'
        common.atomic(payload/'manifest.json',{})
        worker.backup(self.app,self.tx,['RELEASE'])
        with patch.object(worker,'retry_failed_checks'):
            worker.commit_update(payload,'3.6',installing=True)
        self.assertFalse(worker.eligible('3.6'))
        self.assertFalse(self.tx.exists())
        self.assertEqual(common.snapshot()['phase'],'installed')

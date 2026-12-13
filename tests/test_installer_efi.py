import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import installer


class EfiPolicyTests(unittest.TestCase):
    def test_mode_defaults_and_worker_validation(self):
        for plan,expected in [({},(True,True)),({'root':'part','efi':'esp'},(True,False)),
                              ({'root':'donor','efi':'esp','resize':True},(True,False)),
                              ({'root':'root','upgrade':['pepisos','3.4']},(False,False))]:
            self.assertEqual(installer.boot_settings(plan,None),dict(zip(('loader','fallback'),expected)))
        for plan,flags in [({},(True,False)),({},(False,False)),({'root':'x'},(True,False)),
                           ({'root':'x','efi':'esp'},(False,True)),({},(1,1))]:
            with self.assertRaises(ValueError):
                installer.boot_settings(plan,dict(zip(('loader','fallback'),flags)))

    def test_fallback_inventory(self):
        with tempfile.TemporaryDirectory() as temp:
            esp=Path(temp)
            self.assertEqual(installer.portable_contents(esp),('new',[]))
            boot=esp/'EFI'/'BOOT'
            boot.mkdir(parents=True)
            (boot.parent/'Microsoft').mkdir()
            (boot.parent/'OC').mkdir()
            hints=['Windows','OpenCore']
            self.assertEqual(installer.portable_contents(esp),('empty',hints))
            (boot/'keep.efi').touch()
            self.assertEqual(installer.portable_contents(esp),('neighbours',hints))
            (boot/'bootx64.efi').touch()
            self.assertEqual(installer.portable_contents(esp),('taken',hints))

    def test_terminal_boot_prompt_matches_esp(self):
        from unittest.mock import Mock
        import curses
        import installer as backend
        for state in ('new','empty','neighbours','taken','unknown'):
            screen=Mock()
            screen.getmaxyx.return_value=(24,80)
            screen.getch.side_effect=[9,9,10] if state!='unknown' else [9,10]
            with patch.object(curses,'curs_set'),patch.object(curses,'mousemask'),patch.object(curses,'mouseinterval'):
                settings=backend.shared_boot_controls(screen,{'root':'part','efi':'esp'},(state,[]))
            self.assertEqual(settings,{'loader':True,'fallback':state in backend.FREE_PORTABLE})

    def test_explicit_replacement_is_bound_to_inspected_loader(self):
        import curses
        from unittest.mock import Mock
        screen=Mock()
        screen.getmaxyx.return_value=(24,80)
        screen.getch.side_effect=[9,32,9,10]
        inspection=('taken',[],'a'*64)
        plan={'root':'part','efi':'esp'}
        with patch.object(curses,'curs_set'),patch.object(curses,'mousemask'),patch.object(curses,'mouseinterval'):
            boot=installer.shared_boot_controls(screen,plan,inspection)
        self.assertEqual(installer.boot_settings(plan,boot)['replace_sha256'],'a'*64)
        with patch.object(installer,'inspect_portable',return_value=inspection):
            installer.verify_portable(plan,boot)
        with patch.object(installer,'inspect_portable',return_value=('taken',[],'b'*64)):
            with self.assertRaises(ValueError):installer.verify_portable(plan,boot)

    def test_terminal_first_click_dismisses_and_toggles(self):
        from unittest.mock import Mock
        import curses
        screen=Mock()
        screen.getmaxyx.return_value=(24,80)
        screen.getch.side_effect=[curses.KEY_MOUSE,9,10]
        with patch.object(curses,'curs_set'),patch.object(curses,'mousemask'),patch.object(curses,'mouseinterval'),patch.object(curses,'getmouse',return_value=(0,2,3,0,curses.BUTTON1_CLICKED)):
            settings=installer.shared_boot_controls(screen,{'root':'part','efi':'esp'},('empty',[]))
        self.assertEqual(settings,{'loader':True,'fallback':False})
        screen.timeout.assert_any_call(-1)

    def test_reject_stale_fallback_before_disk_changes(self):
        plan={'root':'donor','efi':'esp','resize':True}
        with patch.object(installer,'inspect_portable',return_value=('taken',[])):
            with self.assertRaises(ValueError):
                installer.verify_portable(plan,{'loader':True,'fallback':True})
            installer.verify_portable(plan,{'loader':True,'fallback':False})

    def test_only_gpt_targets(self):
        rows=[{'pttype':'dos'},{'pttype':None}]
        content=dict.fromkeys(installer.OPTION_LABELS,False)
        for disk in rows:disk['children']=[]
        with patch.object(installer,'source',return_value=(set(),[],0)),patch.object(installer,'inventory',return_value=rows):
            self.assertEqual(installer.choices(content),[])
            self.assertEqual(installer.resize_choices(content),[])
            self.assertEqual(installer.update_choices(content),[])

    def test_upgrade_uses_only_configured_esp(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(installer,'available',return_value=True):
            root=Path(temp)
            (root/'etc').mkdir()
            (root/'etc/fstab').write_text('UUID=1234-abcd /boot/efi vfat defaults 0 2\n')
            part=dict(parttype=installer.ESP,fstype='vfat',path='/dev/test1',uuid='7654-ABCD',partuuid='abc')
            self.assertEqual(installer.upgrade_esp(root,[part]),{})
            matched=dict(part,path='/dev/test2',uuid='1234-ABCD',partuuid='def')
            self.assertEqual(installer.upgrade_esp(root,[part,matched]),{'efi':'/dev/test2','efi_id':'def'})

    def test_existing_firmware_entry_is_reused(self):
        listing='BootOrder: 0001,0007\nBoot0007* PepisOs HD(1,GPT,abcd)/File(\\EFI\\PepisOs-1234\\grubx64.efi)\n'
        with patch.object(installer.shutil,'which',return_value='efibootmgr'),patch.object(installer,'output',side_effect=['1','abcd']),patch.object(installer.sp,'run') as command:
            command.return_value.returncode=0
            command.return_value.stdout=listing
            self.assertTrue(installer.register_shared_loader('disk','efi','1234'))
            self.assertEqual([call.args[0] for call in command.call_args_list],[['efibootmgr','-v']])

    def test_clone_with_efi_disabled_only_writes_root(self):
        import json
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)
            request=path/'plan'
            content=dict.fromkeys(installer.OPTION_LABELS,False)
            request.write_text(json.dumps({'destination':dict(root='part',disk='disk',efi='esp'),
                                          'content':content,'boot':dict(loader=False,fallback=False)}))
            mounts=[]
            @contextmanager
            def mount(device,where,*args):
                mounts.append(device)
                yield where
            from contextlib import ExitStack, nullcontext
            with ExitStack() as stack:
                for name,value in [('PLAN',request),('STATE',path),('mounted',mount)]:
                    stack.enter_context(patch.object(installer,name,value))
                for name in ('sync_files','clone_preferences','empty_rom_folders','configure','phase','run','valid_plan','output'):
                    stack.enter_context(patch.object(installer,name))
                stack.enter_context(patch.object(installer,'quiet_apps',return_value=nullcontext()))
                with patch.object(installer,'install_loader') as loader,patch.object(installer,'register_shared_loader') as register:
                    installer.clone()
                    self.assertEqual(mounts,['part'])
                    loader.assert_not_called()
                    register.assert_not_called()

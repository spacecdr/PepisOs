import json
import unittest
from unittest.mock import patch
import installer as b


class FinalLayoutTests(unittest.TestCase):
    def layout(self,plan):
        disk='/dev/mock'
        device={'size':12*b.GIB,'children':[{'path':disk+str(i),'fstype':fs} for i,fs in enumerate(['vfat','ntfs','xfs'],1)]}
        sector=4096
        table={'label':'gpt','sectorsize':sector,'partitions':[
            {'node':disk+'1','start':256,'size':65536,'type':b.ESP},
            {'node':disk+'2','start':65792,'size':2097152,'type':b.BASIC},
            {'node':disk+'3','start':2162944,'size':262144,'type':b.LINUX}]}
        with patch.object(b,'output',side_effect=[json.dumps({'blockdevices':[device]}),json.dumps({'partitiontable':table})]):
            return b.final_layout(dict(plan,disk=disk,model='SSD'))

    def test_new_disk_has_only_efi_and_root(self):
        layout=self.layout({})
        self.assertEqual([p['role'] for p in layout['parts']],['EFI','PepisOs'])
        self.assertEqual(layout['parts'][0]['size'],512*2**20)

    def test_partition_update_and_resize(self):
        plan={'root':'/dev/mock2'}
        before=self.layout(dict(plan,upgrade=['pepisos','3']))
        for mode in ('part','resize'):
            args=dict(plan)
            if mode=='resize':args.update(resize=True,start=65792,end=2162944,sector=4096,allocate=3)
            rows=self.layout(args)['parts']
            self.assertEqual(rows[0],before['parts'][0])
            self.assertEqual(rows[-1],before['parts'][-1])
            if mode=='resize':
                self.assertEqual(rows[1]['fs'],'ntfs')
                self.assertEqual(rows[2]['size'],3*b.GIB)
                self.assertEqual(rows[1]['size']+rows[2]['size'],before['parts'][1]['size'])
                self.assertEqual(rows[1]['start']+rows[1]['size'],rows[2]['start'])
            else:self.assertEqual(rows[1]['fs'],'ext4')

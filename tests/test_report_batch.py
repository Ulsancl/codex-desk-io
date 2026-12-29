"""Report boundaries survive runtime reuse. All artifacts are synthetic and temporary."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/scripts'),str(HERE)]
import report
from test_evidence import document,fixture
from test_report import probe


class Batch(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)
        self.dest=self.base/'reports'
        self.plans=[fixture(),document('36','37'),probe()]
        for i,p in enumerate(self.plans):
            p['title']=f'Case-{i:02}-boundary'
        self.image=self.base/'detail.png'
        Image.new('RGB',(120,110),'#15616d').save(self.image)
        self.figures=[('2:desk',self.image,'도표')]

    def test_batched_outputs_independent_and_order_checked(self):
        with patch('report.subprocess.run',wraps=report.subprocess.run) as child:
            out=report.batch(self.plans,self.dest,figures=self.figures,previews=True)
        self.assertEqual(child.call_count,1)
        self.assertTrue(out['verified'])
        self.assertEqual([r['workbook']['rows'] for r in out['reports']],[5,1,8])
        self.assertEqual([r['brief']['figures'] for r in out['reports']],[0,1,0])
        with patch('report.subprocess.run',side_effect=AssertionError('verify starts no worker')):
            checked=report.batch(self.plans,self.dest,figures=self.figures,verify=True)
            self.assertEqual(out['reports'],checked['reports'])
        for i,p in enumerate(self.plans):
            item=self.dest/out['reports'][i]['folder']
            self.assertEqual((item/'sheet-3.png').is_file(),i==1)
            own=[('desk',self.image,'도표')] if i==1 else []
            self.assertTrue(report.run(p,item,figures=own,verify=True)['verified'])
            for name in (report.BOOK,report.BRIEF):
                with ZipFile(item/name) as z:
                    raw=b''.join(z.read(entry) for entry in z.namelist() if entry.endswith('.xml'))
                    for j,other in enumerate(self.plans):self.assertEqual(other['title'].encode() in raw,i==j)
        manifest=json.loads((self.dest/report.BATCH).read_bytes())
        self.assertNotIn('boundary',str(manifest))
        self.assertEqual([x['folder'] for x in manifest['reports']],['report-01','report-02','report-03'])
        with self.assertRaises(ValueError):report.batch(list(reversed(self.plans)),self.dest,verify=True)
        with self.assertRaisesRegex(ValueError,'DESTINATION_EXISTS'):report.batch(self.plans,self.dest)
        with self.assertRaisesRegex(ValueError,'BATCH_CHANGED'):report.batch(self.plans[:2],self.dest,figures=self.figures,verify=True)
        manifest['reports'][1]['receipt']='0'*64
        (self.dest/report.BATCH).write_text(json.dumps(manifest),encoding='utf8')
        with self.assertRaisesRegex(ValueError,'BATCH_CHANGED'):report.batch(self.plans,self.dest,figures=self.figures,verify=True)

    def test_bad_scope_rejected_before_worker_or_output(self):
        with patch('report._workbooks',side_effect=AssertionError('no worker')):
            for key in ['0:desk','13:desk','4:desk','../:desk','1:',':desk','1:desk/','1:desk:room','desk']:
                with self.assertRaisesRegex(ValueError,'REPORT_INDEX_REQUIRED'):
                    report.batch(self.plans,self.dest,figures=[(key,self.image,'test')])
            for plans in [[],[fixture()]*13,{},1]:
                with self.assertRaisesRegex(ValueError,'BAD_REPORT_COUNT'):report.batch(plans,self.dest)
            invalid=deepcopy(self.plans)
            invalid[2]['sources'][0]['value']['index']=500
            with self.assertRaisesRegex(ValueError,'HEADER_CHANGED'):report.batch(invalid,self.dest)
        self.assertFalse(self.dest.exists())

    def test_failed_last_verification_publishes_nothing(self):
        n=0
        def verify(*_):
            nonlocal n
            n+=1
            if n==3:raise ValueError('INVALID_LAST')
            return {}
        mock_books=[({report.BOOK:b'test'},False) for _ in self.plans]
        with patch('report._workbooks',return_value=mock_books),patch('report._summary',side_effect=verify):
            with self.assertRaisesRegex(ValueError,'INVALID_LAST'):
                report.batch(self.plans,self.dest)
        self.assertEqual(n,3)
        self.assertFalse(self.dest.exists())

    def test_publish_failure_cannot_claim_completion(self):
        original=report._save_file
        def fail(dest,created,name,payload):
            if name==report.MANIFEST and dest.name=='report-02':raise OSError('disk full')
            original(dest,created,name,payload)
        mock_books=[({report.BOOK:b'test'},False) for _ in self.plans]
        with patch('report._workbooks',return_value=mock_books),patch('report._summary',return_value={}),\
             patch('report._save_file',side_effect=fail):
            with self.assertRaises(OSError):report.batch(self.plans,self.dest)
        self.assertFalse((self.dest/report.BATCH).exists())
        self.assertFalse((self.dest/'report-02'/report.MANIFEST).exists())
        self.assertFalse((self.dest/'report-03').exists())
        with self.assertRaisesRegex(ValueError,'DESTINATION_EXISTS'):report.batch(self.plans,self.dest)


if __name__=='__main__':unittest.main()

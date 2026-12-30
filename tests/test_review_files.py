"""A moved review is offline and cannot enter the live application execution path."""
from pathlib import Path
import json
import shutil
import sys
import threading
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows/scripts'),str(ROOT/'tests')]
from local_files import encode,decode
from jarvis_mcp import Session,TOOLS
import test_document_set as sample
import review_files


class Review(unittest.TestCase):
    def setUp(self):
        demo=sample.PacketCase()
        demo.setUp()
        self.addCleanup(demo.doCleanups)
        self.example=demo
        self.copy=demo.src.parent/'another location'
        self.copy.mkdir()
        self.files={}
        for key,ext in [('excel','.xlsx'),('word','.docx'),('notepad','.txt')]:
            f=self.copy/(key+ext)
            f.write_bytes(demo.completed(key))
            self.files[key]=f
        for key,name in [('evidence','evidence.json'),('report','report.html')]:
            f=self.copy/name
            shutil.copyfile(demo.src/name,f)
            self.files[key]=f
        self.files['tables']=self.copy/'raw.json'
        self.files['tables'].write_bytes(encode(demo.pages))

    def test_no_rebinding_or_execution(self):
        before={p:p.stat().st_mtime_ns for p in self.copy.iterdir()}
        s=Session()
        req={k:str(v) for k,v in self.files.items()}
        with patch('packet.run',side_effect=AssertionError('no document operation')),\
             patch('research.run',side_effect=AssertionError('no capture')):
            report=s.call('review_files',req)
            self.assertTrue(report['verified'])
            self.assertIsNone(report['receipt_matches'])
            self.assertEqual(report['documents']['excel']['formulas']['checked'],6)
            self.assertEqual(report['source_tables'],2)
            self.assertNotIn('산책로',json.dumps(report,ensure_ascii=False))
            self.assertNotIn(self.copy.name,json.dumps(report))
            self.assertIsNone(s.win)
        self.assertEqual(before,{p:p.stat().st_mtime_ns for p in self.copy.iterdir()})
        tool=next(item for item in TOOLS if item['name']=='review_files')
        self.assertTrue(tool['annotations']['readOnlyHint'])
        self.assertFalse(tool['annotations']['openWorldHint'])

    def test_same_bytes_accepted_under_unrelated_names(self):
        token=review_files.review(self.files)['receipt']
        names={}
        for i,(role,f) in enumerate(reversed(list(self.files.items()))):
            names[role]=f.with_name('이동한 파일 '+str(i)+f.suffix)
            shutil.copyfile(f,names[role])
        result=review_files.review(names,token)
        self.assertTrue(result['verified'] and result['receipt_matches'])

    def test_subset_cannot_use_a_superset_receipt(self):
        full=review_files.review(self.files)
        files={k:v for k,v in self.files.items() if k not in ('report','tables')}
        other=review_files.review(files)
        self.assertTrue(other['verified'])
        self.assertEqual(other['source_tables'],0)
        result=review_files.review(files,full['receipt'])
        self.assertTrue(result['consistent'])
        self.assertEqual(result['reason'],'FILE_BYTES_CHANGED')
        self.assertFalse(result['verified'])

    def test_explicit_pages_recompute_the_entire_original_table_without_chrome(self):
        pages={'a':str(ROOT/'examples/study-west.json'),'b':str(ROOT/'examples/study-east.json')}
        args=dict(evidence=str(self.files['evidence']),pages=[dict(id=k,path=v) for k,v in pages.items()])
        session=Session()
        result=session.call('review_files',args)
        self.assertTrue(result['verified'])
        self.assertEqual(result['source_tables'],2)
        self.assertEqual(result['positions'],0)
        self.assertIsNone(session.win)
        partial=review_files.from_mcp(args|dict(pages=args['pages'][:1]))
        self.assertEqual(partial['reason'],'BIND_STUDY_PAGES')
        for changed in [dict(tables=str(self.files['tables'])),dict(pages=args['pages']*2),dict(pages=[]),
                        dict(pages=[dict(id='a',path='relative.json')])]:
            with self.assertRaises(ValueError):review_files.from_mcp(args|changed)

    def test_correct_text_with_new_line_endings_is_distinct_from_a_byte_match(self):
        full=review_files.review(self.files)
        f=self.files['notepad']
        f.write_bytes(f.read_bytes().replace(b'\r\n',b'\n'))
        result=review_files.review(self.files,full['receipt'])
        self.assertEqual(result['reason'],'FILE_BYTES_CHANGED')
        self.assertTrue(result['consistent'])
        self.assertFalse(result['receipt_matches'])

    def test_formula_shift_in_actual_book_is_located(self):
        f=self.files['excel']
        data=f.read_bytes()
        f.write_bytes(sample.change_zip(data,'xl/worksheets/t1.xml',b'B6-C6',b'C6-B6'))
        result=review_files.review(self.files)
        self.assertEqual((result['role'],result['position'],result['reason']),
                         ('excel','D6','STUDY_FORMULA_CHANGED'))

    def test_raw_tables_are_not_implicitly_accepted(self):
        tables=decode(self.files['tables'].read_bytes())
        tables['a']['table']['rows'][0][1]='0.99'
        self.files['tables'].write_bytes(encode(tables))
        result=review_files.review(self.files)
        self.assertEqual(result['role'],'tables')
        self.assertEqual(result['reason'],'TABLE_CHANGED')
        self.files['tables'].write_bytes(encode({'a':tables['a']}))
        self.assertEqual(review_files.review(self.files)['reason'],'BIND_STUDY_PAGES')

    def test_no_silent_omission(self):
        self.files['notepad'].write_bytes(b'')
        report=review_files.review(self.files)
        self.assertEqual((report['role'],report['reason']),('notepad','STUDY_LINES_CHANGED'))
        self.assertFalse(report['verified'])

    def test_blocked_bindings_and_cancelled_request(self):
        req={k:str(v) for k,v in self.files.items()}
        flag=threading.Event()
        flag.set()
        self.assertEqual(review_files.from_mcp(req,flag)['reason'],'REQUEST_CANCELLED')
        for bad in (dict(evidence=req['evidence']),req|dict(expected='oops'),req|dict(out='elsewhere'),
                    req|dict(word='relative.docx'),req|dict(mode='create'),req|dict(command='start')):
            with self.assertRaises(ValueError):review_files.from_mcp(bad)
        result=review_files.from_mcp(req|dict(tables=req['evidence']))
        self.assertEqual(result['reason'],'REPEATED_FILE')


if __name__=='__main__':unittest.main()

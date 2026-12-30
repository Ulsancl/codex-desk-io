"""Selected text segments are extracted before the private matching stage."""
from io import BytesIO
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

from docx import Document

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/scripts'),str(HERE)]
import search_scope as scope
import test_office_read as office


class Selected(unittest.TestCase):
    def test_compact_transport_validates_each_copy_and_exact_range(self):
        sources=[dict(id='first',lines=[1,1]),dict(id='second',lines=[2,2]),
                 dict(id='third',origin='separate',lines=[2,2])]
        plan=dict(sources=sources,terms=[dict(id='ok',text='seen')])
        files=[(item['id'],item['id']+'.txt') for item in sources]
        with patch.object(scope,'read_local',return_value=b'seen\nseen\n') as reads, \
             patch.object(scope,'_segments',wraps=scope._segments) as decoder:
            one,two,three=scope.extract(plan,files,compact=True)['sources']
            self.assertEqual((reads.call_count,decoder.call_count),(3,2))
            self.assertEqual(three,dict(id='third',origin='separate',same_file_as='first',
                                        scope='lines',selection_ref='second'))
            self.assertNotEqual(one['segments'],two['segments'])
            with patch.object(scope,'MAX_SEGMENTS',2):
                with self.assertRaisesRegex(ValueError,'REDUCE_SEARCH_SCOPE'):
                    scope.extract(plan,files,compact=True)
            with patch.object(scope,'MAX_TEXT',4):
                replicas=[dict(id='a'+str(i),lines=[1,1]) for i in range(9)]
                with self.assertRaisesRegex(ValueError,'REDUCE_SEARCH_SCOPE'):
                    scope.extract(plan|dict(sources=replicas),[(r['id'],'x.txt') for r in replicas],compact=True)
            sources[-1]['source_sha256']='0'*64
            with self.assertRaisesRegex(ValueError,'SOURCE_CHANGED'):
                scope.extract(plan,files,compact=True)
            del sources[-1]['source_sha256']
            sources[-1]['selection_ref']='first'
            with self.assertRaisesRegex(ValueError,'BAD_SCHEMA'):scope.extract(plan,files,compact=True)

    def test_changing_file_between_reads_cannot_return_cached_text(self):
        plan=dict(sources=[dict(id=t,lines=[1,1]) for t in 'ab'],terms=[dict(id='x',text='before')])
        with patch.object(scope,'read_local',side_effect=[b'before',b'after']):
            result=scope.extract(plan,[('a','a.txt'),('b','a.txt')],compact=True)['sources']
        self.assertIsNone(result[1]['same_file_as'])
        self.assertEqual(result[1]['segments'][0][1],'after')
        with self.assertRaisesRegex(ValueError,'UNSUPPORTED_TABLE_SOURCE'):
            scope.validate(plan|dict(sources=[dict(id='a',select={})]),[('a','note.txt')])

    def test_explicit_hwp_parts_and_selected_table_mapping(self):
        parts=office.hwpx()
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'내부.hwpx'
            path.write_bytes(office.pack(parts))
            tasks=[dict(id='first',parts=[1]),dict(id='second',parts=[2]),
                   dict(id='sheet',select=dict(table=1,part=1,rows=[1,3],columns=[1,3],header_rows=2))]
            req=dict(sources=tasks,terms=[dict(id='match',text='교육')])
            data=scope.extract(req,[(item['id'],path) for item in tasks])
            first,second,table=data['sources']
            self.assertEqual(second['same_file_as'],'first')
            self.assertEqual(second['segments'],[[dict(section=2,paragraph=1),'second']])
            self.assertNotIn('private',str(data))
            self.assertIn([dict(section=1,table=1,row=1,column=1),'교육'],first['segments'])
            self.assertIn([dict(row=3,column=2,source='selected_table'),'10'],table['segments'])
            self.assertNotIn('교육',str(table['segments']))

    def test_paragraphs_are_not_merged_and_other_elements_do_not_leak(self):
        d=Document()
        d.add_paragraph('private before')
        p=d.add_paragraph()
        p.add_run('테스트');p.add_run(' 문구')
        p.add_run('\n다음 행')
        d.add_table(rows=1,cols=1).cell(0,0).text='private table'
        data=BytesIO();d.save(data)
        rows=list(scope._segments(data.getvalue(),'.docx','paragraphs',[2,2]))
        self.assertEqual(rows,[('테스트 문구\n다음 행',{'paragraph':2})])

    def test_unapproved_missing_and_oversized_ranges(self):
        plan=dict(sources=[dict(id='a',lines=[1,3])],terms=[dict(id='ok',text='hello')])
        with patch('search_scope.read_local',side_effect=AssertionError('unexpected access')):
            for bad in [dict(id='a',path='another',lines=[1,2]),dict(id='b',lines=[1,2]),
                        dict(id='a',lines=[3,1]),dict(id='a',lines=[1,500000])]:
                with self.assertRaises(ValueError):scope.extract(plan|dict(sources=[bad]),[('a','p.txt')])
            with self.assertRaises(ValueError):scope.extract(plan,[('a','p.txt'),('b','other.txt')])
            for text in ('x\nk','\x00','x'*257,'\u202e'):
                with self.assertRaises(ValueError):
                    scope.extract(plan|dict(terms=[dict(id='bad',text=text)]),[('a','p.txt')])
        with patch('search_scope.read_local',return_value=b'a\nb\n'):
            with self.assertRaisesRegex(ValueError,'LINE_OUT_OF_RANGE'):scope.extract(plan,[('a','p.txt')])
        with patch('search_scope.read_local',return_value=b'a\nb\n'+b'c'*(1<<20)):
            with self.assertRaisesRegex(ValueError,'REDUCE_SEARCH_SCOPE'):scope.extract(plan,[('a','p.txt')])

    def test_unselected_invalid_bytes_cannot_appear_in_results(self):
        text=b'\xef\xbb\xbffirst\r\nsecond\r\n\xff\x00'
        self.assertEqual(list(scope._segments(text,'.txt','lines',[1,2])),
                         [('first',{'line':1}),('second',{'line':2})])
        with self.assertRaisesRegex(ValueError,'BAD_UTF8'):list(scope._segments(text,'.md','lines',[3,3]))


if __name__=='__main__':unittest.main()

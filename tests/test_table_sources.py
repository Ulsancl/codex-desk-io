"""Exact table selectors. All examples and files are generated locally."""
from copy import deepcopy
from io import BytesIO
from importlib.util import find_spec
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from docx import Document

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path[:0]=[str(ROOT/'skills/jarvis-io/scripts'),str(HERE)]
import evidence
import report
import table_source as extract
import tables
from test_evidence import fixture
from test_grid_check import mock_archive
import test_office_read as office


def local_example():
    p=fixture()
    for i,s in enumerate(p['sources']):
        for name in ('table','url','locator'):del s[name]
        s.update(select=[dict(sheet='대조',range='B8:D13'),dict(table=1,rows=[1,6],columns=[1,3])][i],
                 keys=[dict(index=0,path=['과정'])],value=dict(index=i+1,path=[f'자료 {i+1}']))
    return p


def word_table():
    d=Document()
    table=d.add_table(rows=5,cols=3)
    for row,values in zip(table.rows,[['지역','신청',''],['','접수','등록'],['서부','82','70'],
                                      ['','16','0'],['동부','19','14']]):
        for tc,text in zip(row.cells,values):tc.text=text
    table.cell(0,0).merge(table.cell(1,0))
    table.cell(0,1).merge(table.cell(0,2))
    table.cell(2,0).merge(table.cell(3,0))
    dest=BytesIO()
    d.save(dest)
    return dest.getvalue()


def xl_table():
    files=office.read_parts(mock_archive())
    xml=files['xl/worksheets/summary.xml'].decode()
    xml=xml.replace('<row r="3" >','''<row r="2"><c r="C2" t="str"><v>과정</v></c>
        <c r="D2" t="str"><v>정원</v></c><c r="E2" t="str"><v>인원</v></c>
        <c r="F2" t="str"><v>비율</v></c></row><row r="3">''')
    files['xl/worksheets/summary.xml']=xml
    return files


class Select(unittest.TestCase):
    def test_local_xlsx_precise_numeric_percent_and_missing_formula(self):
        data=office.pack(xl_table())
        plan=dict(sheet='표',range='C2:F3',percent_columns=[3])
        result=extract.inspect(data,'.xlsx',plan)
        self.assertEqual(result['table']['data'][0]['values'],['합창','0','3','1.7%'])
        self.assertEqual(result['local']['formula_count'],1)
        self.assertEqual(result['local']['first_row'],2)
        self.assertNotIn('secret',str(result))
        with self.assertRaisesRegex(ValueError,'CHECK_FORMULA_CACHE'):
            extract.inspect(data,'.xlsx',dict(sheet='표',range='C2:F4'))
        with self.assertRaisesRegex(ValueError,'SOURCE_CHANGED'):
            extract.inspect(data,'.xlsx',plan|dict(source_sha256='0'*64))

    def test_incomplete_merge_or_hidden_rows_and_columns(self):
        path='xl/worksheets/summary.xml'
        for block,message in [
            ('<cols><col min="1" max="4" hidden="1"/></cols>','HIDDEN_SELECTION'),
            ('<mergeCells><mergeCell ref="A3:C3"/></mergeCells>','PARTIAL_MERGE'),
            ('<mergeCells><mergeCell ref="C2:D2"/></mergeCells>','HIDDEN_MERGED_VALUE')]:
            doc=xl_table()
            doc[path]=doc[path].replace('</worksheet>',block+'</worksheet>')
            with self.assertRaisesRegex(ValueError,message):
                extract.inspect(office.pack(doc),'.xlsx',dict(sheet='표',range='C2:F3'))

    def test_word_hierarchical_headers_and_vertical_row_groups(self):
        src=word_table()
        select=dict(table=1,rows=[1,5],columns=[1,3],header_rows=2,row_headers=[0])
        grid=extract.inspect(src,'.docx',select)['table']
        self.assertEqual(grid['columns'],[['지역'],['신청','접수'],['신청','등록']])
        self.assertEqual(grid['data'][1]['values'],[None,'16','0'])
        self.assertEqual(grid['data'][1]['rowHeaders'],['서부'])
        self.assertEqual(len(grid['spans']),3)
        for tweak,reason in [({'rows':[2,4]},'PARTIAL_MERGE'),({'columns':[1,2]},'PARTIAL_MERGE'),
                              ({'header_rows':1},'HEADER_BODY_MERGE')]:
            with self.assertRaisesRegex(ValueError,reason):extract.inspect(src,'.docx',select|tweak)

    def test_korean_package_uses_xml_section_order(self):
        data=office.pack(office.hwpx())
        opts=dict(part=1,table=1,rows=[1,3],columns=[1,3],header_rows=2)
        result=extract.inspect(data,'.hwpx',opts)
        self.assertIn('구역 1',result['locator'])
        self.assertEqual(result['table']['data'][0]['values'],['합계','10',None])
        self.assertEqual(result['table']['columns'][0],['교육'])
        self.assertNotIn('private',str(result))
        with self.assertRaisesRegex(ValueError,'TABLE_NOT_FOUND'):extract.inspect(data,'.hwpx',opts|{'part':2})

    @unittest.skipUnless(find_spec('pptx'),'test fixture generator unavailable')
    def test_slide_columns_merge_without_chart_or_notes(self):
        office.PresentationArchive.setUpClass()
        data=office.PresentationArchive.data
        spec=dict(part=1,table=1,rows=[1,3],columns=[1,3],header_rows=2)
        result=extract.inspect(data,'.pptx',spec)
        self.assertEqual(result['table']['columns'][:2],[['단위'],['단위']])
        self.assertEqual(result['table']['data'][0]['values'],['','총합',None])
        self.assertNotIn('private',str(result))

    def test_csv_tsv_quotes_utf8_and_never_interpret_values(self):
        for sep,kind in [(',','.csv'),('\t','.tsv')]:
            data=('\ufeffunselected\nhidden|id|value\nsecret|0007|"1,400"\nprivate|103|=2+3\nskip'
                  .replace('|',sep)).encode()
            spec=dict(rows=[2,4],columns=[2,3])
            out=extract.inspect(data,kind,spec)
            self.assertEqual(out['table']['columns'],[['id'],['value']])
            self.assertEqual(out['table']['data'][0]['values'],['0007','1,400'])
            self.assertEqual(out['table']['data'][1]['values'],['103','=2+3'])
            self.assertNotIn('secret',str(out))
            with self.assertRaisesRegex(ValueError,'SHORT_SOURCE_ROW'):
                extract.inspect(data,kind,spec|dict(rows=[2,5]))

    def test_all_selections_checked_before_opening_sources(self):
        p=local_example()
        p['sources'][1]['select']['rows']=[1,999999]
        with patch('tables.read_local',side_effect=AssertionError('invalid plan must read nothing')):
            with self.assertRaisesRegex(ValueError,'TABLE_SELECTION_LIMIT'):
                tables.collect(p,[('desk','a.xlsx'),('rooms','b.docx')])
            for paths in ([('desk','a.xlsx')],[('desk','a.xlsx'),('desk','b.docx')]):
                with self.assertRaises(ValueError):tables.collect(p,paths)
            q=local_example()
            q['sources'][1]['select']['path']='other.docx'
            with self.assertRaises(ValueError):tables.collect(q,[('desk','a.xlsx'),('rooms','b.docx')])
            with self.assertRaises(ValueError):
                tables.collect(local_example(),[('desk','a.xlsx'),('rooms','b.docx'),('extra','x.tsv')])


class Integrated(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)

    def test_same_file_two_names_and_record_source_rows(self):
        x=self.root/'내부.csv';y=self.root/'copy.csv'
        data='표 제목\n이름,첫째,둘째\n둘,100,100\n하나,0,0\n'
        for p in (x,y):p.write_bytes(data.encode())
        plan=local_example()
        plan.pop('expected')
        for i,s in enumerate(plan['sources']):
            s.update(select=dict(rows=[2,4],columns=[1,3]),keys=[dict(index=0,path=['이름'])],
                     value=dict(index=i+1,path=[('첫째','둘째')[i]]))
        sources=[('desk',x),('rooms',y)]
        out=evidence.reconcile(tables.collect(plan,sources))
        self.assertEqual(out['summary']['counts']['single_origin'],2)
        self.assertEqual(out['rows'][0]['samples'][0][0]['row'],3)
        self.assertNotIn(str(self.root),str(out))
        y.write_bytes(data.replace('표 제목','다른 표 제목').encode())
        out=evidence.reconcile(tables.collect(plan,sources))
        self.assertEqual(out['summary']['counts']['agree'],2)
        plan['sources'][1]['origin']=plan['sources'][0]['origin']
        self.assertEqual(evidence.reconcile(tables.collect(plan,sources))['summary']['counts']['single_origin'],2)

    def test_word_and_workbook_roundtrip_with_no_path_or_invented_link(self):
        source=self.root/'source'
        report.run(fixture(),source)
        files=[('desk',source/report.BOOK),('rooms',source/report.BRIEF)]
        p=local_example()
        data=tables.collect(p,files)
        out=evidence.reconcile(data)
        self.assertEqual(out['summary']['counts']['agree'],3)
        self.assertEqual(out['rows'][0]['samples'][0][0]['row'],9)
        self.assertEqual(out['rows'][0]['samples'][1][0]['row'],2)
        dest=self.root/'combined'
        self.assertTrue(report.run(data,dest)['verified'])
        self.assertTrue(report.run(tables.collect(p,files),dest,verify=True)['verified'])
        for name in (report.BOOK,report.BRIEF):
            with ZipFile(dest/name) as arc:
                blob=b''.join(arc.read(n) for n in arc.namelist() if n.endswith(('.xml','.rels')))
                self.assertNotIn(str(self.root).encode(),blob)
                self.assertNotIn(b'example.org',blob)
                self.assertNotIn(b'HYPERLINK(',blob)
        another=tables.collect(p,files)
        another['sources'][0]['local']['sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'REPORT_OR_SOURCE_CHANGED'):report.run(another,dest,verify=True)

    def test_cli_outputs_structure_before_values(self):
        src=self.root/'private.csv'
        src.write_text('이름,수량\n기호,100',encoding='utf8')
        def run(extra):
            return subprocess.run([sys.executable,'-I','-B',tables.__file__,'read',src,'-',*extra],
                input=json.dumps(dict(rows=[1,2],columns=[1,2])).encode(),capture_output=True,check=True)
        info=json.loads(run([]).stdout)
        self.assertNotIn('table',info)
        self.assertNotIn('기호',str(info))
        self.assertNotIn('private',str(info))
        self.assertEqual(json.loads(run(['--values']).stdout)['table']['data'][0]['values'],['기호','100'])


if __name__=='__main__':unittest.main()

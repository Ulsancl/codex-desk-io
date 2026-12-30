"""Cross-tabs, pinned image labels, cell coordinates, masks and paired reports."""
from base64 import b64decode
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'skills/jarvis-io/scripts'),str(ROOT/'tests')]
import evidence
import matrix_source
import report
import report_model
import report_word
import tables
import test_office_read as packages
from test_grid_check import mock_archive,FIRST,NS


def sample():
    plan=evidence.load_request(ROOT/'examples/status-review.json')
    files=[('log',ROOT/'examples/status-log.csv'),('panel',ROOT/'examples/markers.png')]
    return plan,files


def fake_sheet():
    packed=packages.read_parts(mock_archive())
    lines=[]
    for y,values in enumerate([['항목','일','월'],['다','1','0'],['가','2','3']],12):
        cells=[]
        for col,val in zip('EFG',values):
            kind=' t="str"' if col=='E' or y==12 else ''
            cells.append(f'<c r="{col}{y}"{kind}><v>{val}</v></c>')
        lines.append(f'<row r="{y}">'+''.join(cells)+'</row>')
    packed[FIRST]=f'<worksheet xmlns="{NS}"><sheetData>'+''.join(lines)+'</sheetData></worksheet>'
    return packages.pack(packed)


class Matrix(unittest.TestCase):
    def setUp(self):
        self.plan,self.files=sample()
        self.selection=self.plan['sources'][0]['select']

    def result(self):
        return evidence.reconcile(tables.collect(self.plan,self.files))

    def test_reordered_channels_preserve_source_box_and_original_locations(self):
        result=self.result()
        self.assertEqual(result['summary']['keys'],36)
        self.assertEqual(result['summary']['counts']['agree'],33)
        seen=[(r['key'],r['status'],r['samples'][0][0]['box'],r['samples'][1][0]['location'])
              for r in result['rows'] if r['status']!='agree']
        self.assertEqual(seen,[(['목록 점검','문서 1'],'different',[256,166,102,53],'4행 6열'),
                               (['문구 검토','문서 3'],'different',[466,319,108,50],'5행 7열'),
                               (['최종 검토','문서 5'],'partial',[682,419,108,50],'7행 2열')])
        self.assertEqual(result['sources'][0]['local']['matrix']['header_check'],'reviewed')
        self.assertNotIn('OCR',result['sources'][0]['locator'])
        self.assertNotIn(str(ROOT),str(result))

    def test_header_probe_checks_15_boxes_and_never_falls_back_implicitly(self):
        self.selection['header_check']=dict(lang='ko',scale=2)
        signals={tuple(d['box']):d['text'] for k in ('rows','columns','legend') for d in self.selection[k]}
        calls=[]
        def read(jobs,language):
            for image,box,scale in jobs:
                self.assertEqual((language,scale),('ko',2))
                calls.append(tuple(box))
            return [[dict(text=signals[tuple(box)])] for _,box,_ in jobs]
        with patch('ocr_batch.read',side_effect=read):
            current=self.result()
        self.assertEqual(set(calls),set(signals))
        self.assertEqual(len(calls),15)
        self.assertEqual(current['sources'][0]['local']['matrix']['header_check'],'ocr')
        for mismatch in ([],[dict(text='other')],[dict(text='문서 1')]*2):
            with patch('ocr_batch.read',return_value=[mismatch]*15), self.assertRaisesRegex(ValueError,'IMAGE_HEADER_MISMATCH'):
                self.result()

    def test_scope_geometry_and_duplicate_labels_checked_before_access(self):
        bad=deepcopy(self.plan)
        def invalid():
            with patch.object(tables,'read_local',side_effect=AssertionError('read before validation')):
                with self.assertRaises(ValueError):tables.collect(bad,self.files)
        for change in [dict(header_check='auto'),dict(legend=[]),dict(columns=[]),dict(extra='path'),
                       dict(source_sha256=''),dict(masks=[[520,58,1,1]]),dict(x=[True,499,560])]:
            bad=deepcopy(self.plan)
            bad['sources'][0]['select'].update(change)
            invalid()
        for column,key,value in [('columns','text','문서 2'),('rows','box',[45,316,155,32]),
                                 ('legend','sample',[420,310,20,20]),('legend','box',[508,50,60,24])]:
            bad=deepcopy(self.plan)
            bad['sources'][0]['select'][column][0][key]=value
            invalid()
        for field,value in [('keys',[]),('layout','guess'),('value',{}),('missing',['확인'])]:
            bad=deepcopy(self.plan)
            bad['sources'][0][field]=value
            invalid()

    def test_substitution_fails_without_loading_pixels(self):
        self.selection['source_sha256']='0'*64
        with patch.object(matrix_source,'image_from_bytes',side_effect=AssertionError('stale image decoded')):
            with self.assertRaisesRegex(ValueError,'SOURCE_CHANGED'):self.result()

    def test_masked_and_blank_cells_are_not_interpreted_as_empty_or_a_status(self):
        self.selection['masks']=[[300,190,8,8]]
        with self.assertRaisesRegex(ValueError,'REVIEW_MARKER_GRID'):self.result()
        del self.selection['masks']
        with TemporaryDirectory() as temp:
            p=Path(temp)/'board.png'
            with Image.open(self.files[1][1]) as img:
                img.paste('white',(290,180,315,208))
                img.save(p)
            self.files[1]=('panel',p)
            self.selection['source_sha256']=sha256(p.read_bytes()).hexdigest()
            with self.assertRaisesRegex(ValueError,'REVIEW_MARKER_GRID'):self.result()

    def test_masks_apply_to_a_separately_requested_figure_and_cannot_be_relabelled(self):
        self.selection['masks']=[[42,30,400,87]]
        p=tables.collect(self.plan,self.files)
        for source in ('panel','log'):
            m=report_model.build(p,[(source,self.files[1][1],'확인')])
            with Image.open(BytesIO(b64decode(m['figures'][0]['png']))) as img:
                self.assertEqual(img.crop((42,30,442,117)).getbbox(),None)
        with self.assertRaisesRegex(ValueError,'FIGURE_SOURCE_CHANGED'):
            report_model.build(p,[('panel',ROOT/'examples/plot.png','다른 이미지')])
        with self.assertRaisesRegex(ValueError,'BAD_MATRIX_METADATA'):
            p['sources'][0]['local']['matrix']['x'][2]=1
            evidence.reconcile(p)

    def test_numeric_xlsx_cross_tab_address_and_paired_csv(self):
        self.plan.update(value_kind='number',dimensions=['항목','요일'],measure='신청')
        a,b=self.plan['sources']
        a['select']=dict(sheet='표',range='E12:G14')
        b['select']=dict(rows=[1,3],columns=[1,3])
        with TemporaryDirectory() as d:
            x=Path(d)/'demo.xlsx'
            x.write_bytes(fake_sheet())
            c=x.with_suffix('.csv')
            c.write_text('항목,월,일\n가,3,2\n다,0,1\n',encoding='utf8')
            self.files=[('panel',x),('log',c)]
            out=self.result()
            self.assertEqual(out['summary']['counts']['agree'],4)
            self.assertEqual(out['rows'][0]['samples'][0][0]['location'],'F13')
            self.assertEqual(out['rows'][0]['samples'][1][0]['location'],'3행 3열')
            self.assertEqual(out['rows'][1]['agreedValue'],'0')
            self.plan['value_kind']='text'
            with self.assertRaisesRegex(ValueError,'XLSX_TEXT_REQUIRED'):self.result()
            self.plan['value_kind']='number'
            for malformed in ('항목,월,월\n가,3,2\n다,0,1','항목,월,일\n가,3,2\n가,0,1',
                              'changed,월,일\n가,3,2\n다,0,1'):
                c.write_text(malformed,encoding='utf8')
                with self.assertRaises(ValueError):self.result()

    def test_saved_report_has_all_positions_and_an_exception_brief(self):
        p=tables.collect(self.plan,self.files)
        figures=[('panel',self.files[1][1],'문서별 검토 현황')]
        m=report_model.build(p,figures)
        self.assertEqual(len(m['items']),36)
        self.assertEqual(len(report_model.excerpt(m)),3)
        self.assertIn('33개',report_word.overview(m))
        self.assertEqual(m['raw'][1]['row'],'4행 6열')
        with TemporaryDirectory() as d:
            folder=Path(d)/'output'
            result=report.run(p,folder,figures=figures)
            self.assertTrue(result['recalculation_probe'])
            self.assertEqual(result['workbook']['originals'],72)
            self.assertEqual(result['workbook']['formulas'],38)
            self.assertEqual(result['brief']['rows'],3)
            self.assertTrue(report.run(p,folder,figures=figures,verify=True)['verified'])


if __name__=='__main__':unittest.main()

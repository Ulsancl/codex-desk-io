"""End-to-end checks of the public CLI using only generated local fixtures."""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image,PngImagePlugin

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path[:0]=[str(ROOT/'skills/jarvis-io/scripts'),str(HERE)]
import report
import report_check
import report_model
from test_evidence import document,fixture


def changed_member(raw,part,old,new):
    output=BytesIO()
    with ZipFile(BytesIO(raw)) as src,ZipFile(output,'w') as dst:
        for name in src.namelist():
            data=src.read(name)
            if name==part:
                assert old in data
                data=data.replace(old,new,1)
            dst.writestr(name,data)
    return output.getvalue()


def probe():
    p=document()
    items=[('1234567890123456.237','1234567890123456.238'),
           ('1234567890123456.237','1234567890123456.23700'),('0','0.00'),
           ('','0'),('0.25','0.24'),('1,301.10','1,302.12'),('=2+2','4'),('-4.5','-5')]
    p['sources'][0]['table']['rows']=[[f'{i:04}','0',a] for i,(a,b) in enumerate(items)]
    p['sources'][1]['table']['rows']=[[b,f'{i:04}'] for i,(a,b) in enumerate(items)]
    return p


class Reports(unittest.TestCase):
    def setUp(self):
        work=TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder=Path(work.name)
        self.dest=self.folder/'보고서'

    def test_exact_precision_invalid_and_literal_source_records(self):
        p=probe()
        model=report_model.build(p)
        items=model['items']
        self.assertEqual(items[0]['method'],'exact')
        self.assertEqual(items[0]['values'],['1234567890123456.237','1234567890123456.238'])
        self.assertEqual(items[1]['status'],'일치')
        self.assertEqual(items[2]['spread'],0)
        self.assertIsNone(items[3]['spread'])
        self.assertEqual(items[4]['spread'],-.01)
        self.assertEqual(items[5]['spread'],1.02)
        self.assertEqual(items[6]['status'],'표기 확인')
        self.assertEqual(items[7]['spread'],-.5)
        out=report.run(p,self.dest)
        self.assertTrue(out['verified'] and out['recalculation_probe'])
        self.assertEqual(out['brief']['rows'],8)
        workbook=(self.dest/report.BOOK).read_bytes()
        with ZipFile(BytesIO(workbook)) as archive:
            part=archive.read('xl/worksheets/sheet2.xml')
            self.assertIn(b'=2+2',part)
        self.assertTrue(report.run(p,self.dest,verify=True)['verified'])
        wrong=changed_member(workbook,'xl/worksheets/sheet1.xml',b'C6-E6',b'C6+E6')
        with self.assertRaisesRegex(ValueError,'WORKBOOK_FORMULA_MISMATCH'):
            report_check.verify_book(wrong,model)
        wrong=changed_member(workbook,'xl/worksheets/sheet2.xml',b'example.org',b'example.net')
        with self.assertRaisesRegex(ValueError,'WORKBOOK_LINK_MISMATCH'):
            report_check.verify_book(wrong,model)
        with self.assertRaisesRegex(ValueError,'DESTINATION_EXISTS'):report.run(p,self.dest)
        self.assertEqual(workbook,(self.dest/report.BOOK).read_bytes())

    def test_images_manifest_and_word_are_separately_verified(self):
        p=fixture()
        image=self.folder/'figure.png'
        desc=PngImagePlugin.PngInfo()
        desc.add_text('Author','DO NOT RETAIN')
        Image.new('RGBA',(300,130),(14,21,115,255)).save(image,pnginfo=desc)
        figures=[('desk',image,'그림 자료의 제목')]
        result=report.run(p,self.dest,figures=figures,previews=True)
        self.assertTrue(result['verified'])
        self.assertEqual(result['workbook']['sheets'],3)
        self.assertEqual(result['workbook']['figures'],1)
        self.assertEqual(result['workbook']['originals'],10)
        self.assertEqual(result['brief']['citations'],2)
        self.assertEqual(sorted(result['files']),sorted([report.BOOK,report.BRIEF,report.MANIFEST,
                                                    'sheet-1.png','sheet-2.png','sheet-3.png']))
        for name in (report.BOOK,report.BRIEF):
            with ZipFile(self.dest/name) as z:
                pics=[z.read(f) for f in z.namelist() if '/media/' in f]
                self.assertEqual(len(pics),1)
                self.assertNotIn(b'DO NOT RETAIN',pics[0])
        manifest=(self.dest/report.MANIFEST).read_text(encoding='utf8')
        for private in ['example.org','접수','미집계',str(self.folder)]:
            self.assertNotIn(private,manifest)
        self.assertTrue(report.run(p,self.dest,figures=figures,verify=True)['verified'])
        brief=(self.dest/report.BRIEF).read_bytes()
        altered=changed_member(brief,'word/document.xml','공예'.encode(),'영화'.encode())
        with self.assertRaisesRegex(ValueError,'BRIEF_TABLE_MISMATCH'):
            report_check.verify_word(altered,report_model.build(p,figures))
        altered=changed_member(brief,'word/_rels/document.xml.rels',b'example.org',b'altered.org')
        with self.assertRaisesRegex(ValueError,'UNEXPECTED_LINK'):
            report_check.verify_word(altered,report_model.build(p,figures))
        (self.dest/report.MANIFEST).write_text('{}')
        with self.assertRaisesRegex(ValueError,'REPORT_OR_SOURCE_CHANGED'):
            report.run(p,self.dest,figures=figures,verify=True)

    def test_multi_source_no_false_independent_agreement_and_missing_coverage(self):
        p=document()
        for i in range(1,5):
            src=deepcopy(p['sources'][0])
            src.update(id='src'+str(i),origin='other',url=f'https://example.org/page-{i}')
            p['sources'].append(src)
        p['sources'][1]['table']['rows'][0][0]='2'
        p['sources'][2]['table']['rows'][0][2]=''
        model=report_model.build(p)
        self.assertEqual(model['items'][0]['method'],'fixed')
        self.assertEqual(model['items'][0]['status'],'값 차이')
        self.assertEqual(len(report_model.word_table(model)[0]),3)
        short=report.build_word(model)
        self.assertEqual(report_check.verify_word(short,model)['rows'],1)
        p=document()
        p['sources'][1]['origin']=p['sources'][0]['origin']
        self.assertEqual(report_model.build(p)['items'][0]['status'],'원출처 한 곳')

    def test_correct_percent_storage_and_point_difference(self):
        p=document('3.125%','1.5%')
        p['unit']='%'
        for src in p['sources']:src['unit']='%'
        row=report_model.build(p)['items'][0]
        self.assertEqual(row['values'],[.03125,.015])
        self.assertEqual(row['display'],['3.125','1.5'])
        self.assertEqual(row['spread'],-1.625)

    def test_failure_never_publishes_a_single_file_or_reads_paths_from_web(self):
        p=fixture()
        with patch('report._workbook',side_effect=ValueError('WORKER')):
            with self.assertRaisesRegex(ValueError,'WORKER'):report.run(p,self.dest)
        self.assertFalse(self.dest.exists())
        with patch('report._workbook',side_effect=AssertionError('must stop before worker')):
            with self.assertRaisesRegex(ValueError,'FIGURE_SOURCE_REQUIRED'):
                report.run(p,self.dest,figures=[('x',self.folder/'not-there.png','a')])
            with self.assertRaisesRegex(ValueError,'LOCAL_PATH_REQUIRED'):
                report.run(p,self.dest,figures=[('desk','https://example.org/a.png','a')])
            with self.assertRaisesRegex(ValueError,'TOO_MANY_FIGURES'):
                report.run(p,self.dest,figures=[('desk','x','a')]*5)
        self.assertFalse(self.dest.exists())

    def test_cli_rejects_existing_directory_without_paths(self):
        target=self.folder/'private'
        target.mkdir()
        proc=subprocess.run([sys.executable,'-I','-B',report.__file__,'create',
                             ROOT/'examples/evidence.json',target],capture_output=True,timeout=10)
        self.assertNotEqual(proc.returncode,0)
        self.assertEqual(json.loads(proc.stderr),dict(error='DESTINATION_EXISTS'))
        self.assertEqual(list(target.iterdir()),[])


if __name__=='__main__':unittest.main()

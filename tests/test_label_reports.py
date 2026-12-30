"""Explicit text comparison in source tables, grouped publications and editable reports."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unicodedata
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'skills/jarvis-io/scripts'),str(ROOT/'tests')]
import evidence
import report
import report_check
import report_model
import report_word
import table_source
import tables
from test_evidence import document
from test_office_read import pack
from test_table_sources import xl_table


def dataset(values):
    p=document()
    p.update(measure='표기',unit='문구',value_kind='text')
    for s in p['sources']:s.update(unit='문구')
    p['sources'][0]['table']['rows']=[[f'항목 {i}',"0",a] for i,(a,b) in enumerate(values)]
    p['sources'][1]['table']['rows']=[[b,f'항목 {i}'] for i,(a,b) in enumerate(values)]
    return p


def sample():
    return (evidence.load_request(ROOT/'examples/labels.json'),
            [(i,ROOT/f'examples/labels-{i}.csv') for i in ('sign','list')])


class TextEvidence(unittest.TestCase):
    def test_numbers_do_not_switch_mode_implicitly(self):
        self.assertEqual(evidence.reconcile(document('1','001'))['rows'][0]['status'],'agree')
        for a,b in [('1','001'),('ABC','abc'),('a b','a  b'),('a','ａ'),('01/02','1/2'),
                    ('+12','12'),('10%','10'),('0','0.0')]:
            row=evidence.reconcile(dataset([(a,b)]))['rows'][0]
            self.assertEqual(row['status'],'different')
            self.assertEqual(row['sourcesWithValues'],2)
            self.assertIsNone(row['agreedValue'])
        raw=' '+unicodedata.normalize('NFD','한글')+' '
        r=evidence.reconcile(dataset([(raw,'한글')]))['rows'][0]
        self.assertEqual(r['agreedValue'],'한글')
        self.assertEqual(r['samples'][0][0]['raw'],raw)

    def test_missing_duplicates_and_sources_share_numeric_guards(self):
        p=dataset([('0',''),('대기','대기'),('가'*161,'가'*161),('확인','확인')])
        p['sources'][0]['table']['rows'].append(['항목 3','0','확인'])
        p['sources'][1]['origin']=p['sources'][0]['origin']
        m=report_model.build(p)
        self.assertEqual([r['status'] for r in m['items']],['일부 누락','원출처 한 곳','표기 확인','중복'])
        self.assertEqual(m['items'][0]['values'],['0','표기 없음'])
        self.assertTrue(all(r['method']=='fixed' and r['spread'] is None for r in m['items']))
        self.assertTrue(all(r['status']!='수치' for r in m['raw']))
        p['sources'][1]['missing']=['0']
        with self.assertRaisesRegex(ValueError,'ZERO_IS_DATA'):evidence.reconcile(p)

    def test_bounds_and_conversion_are_explicit(self):
        p=dataset([('a','b')])
        for kind in (None,'guess','string',True):
            with self.assertRaisesRegex(ValueError,'BAD_VALUE_KIND'):evidence.reconcile(p|dict(value_kind=kind))
        for extra in ({'power':0},{'conversion':'환산'},{'power':2,'conversion':'임의'}):
            q=deepcopy(p)
            q['sources'][0].update(extra)
            with self.assertRaisesRegex(ValueError,'TEXT_NO_CONVERSION'):evidence.reconcile(q)
        current,source=sample()
        current['sources'][0]['keys']=[]
        with patch.object(tables,'read_local',side_effect=AssertionError('early access')):
            with self.assertRaisesRegex(ValueError,'BAD_KEY_COLUMNS'):tables.collect(current,source)

    def test_workbook_numeric_format_is_not_a_text_identifier(self):
        b=pack(xl_table())
        opts=dict(sheet='표',range='C2:F3')
        with self.assertRaisesRegex(ValueError,'XLSX_TEXT_REQUIRED'):
            table_source.inspect(b,'.xlsx',opts,text_columns=[0,1])
        out=table_source.inspect(b,'.xlsx',opts,text_columns=[0])
        self.assertEqual(out['table']['data'][0]['values'][0],'합창')

    def test_published_example_and_source_locations(self):
        plan,source=sample()
        plan=tables.collect(plan,source)
        model=report_model.build(plan)
        self.assertEqual([r['status'] for r in model['items']],
                         ['일치','일치','값 차이','일치','값 차이','일치','일치','일부 누락'])
        self.assertEqual(model['items'][0]['note'],'표 행 2 / 9')
        self.assertEqual(model['items'][2]['values'],['001','1'])
        self.assertEqual(model['items'][7]['method'],'fixed')
        self.assertEqual(model['items'][0]['method'],'exact')
        self.assertNotIn('수치',report_word.overview(model))
        self.assertIn('문구',report_word.overview(model))
        self.assertEqual(report_check.verify_word(report_word.build_word(model),model)['rows'],8)

    def test_roundtrip_literal_text_as_data_and_recalculate_in_a_copy(self):
        p=dataset([('가나다','가나다'),('001','1'),('a  b','a b'),('A','a'),('=1+1','=1+1'),
                   ('01/03/27','01/03/27'),('0',''),('1E+24','1e+24'),(' ABC ','ABC'),('TRUE','True'),
                   ("'hello","'hello"),('+11','+11'),('@x','@x'),('-2','-2'),('⭐','⭐')])
        with TemporaryDirectory() as d:
            out=Path(d)/'pair'
            meta=report.run(p,out)
            self.assertTrue(meta['verified'] and meta['recalculation_probe'])
            self.assertTrue(report.run(p,out,verify=True)['verified'])
            data=(out/report.BOOK).read_bytes()
            with ZipFile(BytesIO(data)) as z:
                xml=z.read('xl/worksheets/sheet1.xml')
                self.assertIn(b'EXACT(',xml)
                self.assertNotIn(b'>1+1</',xml)
            p['sources'][0]['table']['rows'][0][2]='변경'
            with self.assertRaises(ValueError):report.run(p,out,verify=True)


if __name__=='__main__':unittest.main()

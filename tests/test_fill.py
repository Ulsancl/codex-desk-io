"""Personalization tests on generated templates and fictional records only."""
from copy import deepcopy
from io import BytesIO
from importlib.util import find_spec
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from docx import Document

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/scripts'),str(HERE)]
import fill
import office_edit
import test_office_read as samples
import test_docx_edit as examples


def select(index,name):return {'index':index,'path':[name]}


def setup_data():
    d=examples.source()
    d.paragraphs[0].text='{{항목}} 준비'
    d.tables[0].cell(0,2).paragraphs[0].runs[0].text='{{금액}}'
    d.tables[0].cell(0,3).text='{{일자}}'
    plan={'select':dict(rows=[1,4],columns=[1,3]),'key':select(0,'구역'),
          'fields':[{'part':1,'paragraph':1,'token':'{{항목}}','from':select(0,'구역')},
                    {'part':1,'paragraph':1,'table':1,'row':1,'column':3,'token':'{{금액}}',
                     'from':select(1,'금액'),'format':'integer','suffix':'원'},
                    {'part':1,'paragraph':1,'table':1,'row':1,'column':4,'token':'{{일자}}',
                     'from':select(2,'일자'),'format':'ko_date','if_empty':'미정'}]}
    return d,plan


class Fill(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)
        self.source=self.base/'sheet.csv'
        self.template=self.base/'sample.docx'
        self.output=self.base/'결과'
        self.doc,self.plan=setup_data()
        self.template.write_bytes(examples.saved(self.doc))
        self.source.write_text('구역,금액,일자\nA & B,0,2024-02-29\n서울,12500,2027-01-20\n북부,37,\n',encoding='utf8')

    def run_for(self,action='create'):
        return fill.run(action,self.template,self.source,self.plan,None if action=='check' else self.output)

    def test_prep_check_order_and_isolation(self):
        originals=[p.read_bytes() for p in (self.source,self.template)]
        status=self.run_for('check')
        self.assertFalse(self.output.exists())
        self.assertFalse(status['saved_copies_verified'])
        self.plan['template_sha256']=status['template_sha256']
        self.plan['select']['source_sha256']=status['source_sha256']
        self.plan['keys']=['서울','A & B']
        with patch('office_edit.prepare_part',wraps=office_edit.prepare_part) as prepare:
            out=self.run_for()
            self.assertEqual(prepare.call_count,1)
        self.assertEqual(out['count'],2)
        self.assertEqual(out['fields_per_copy'],3)
        self.assertFalse(out['layout_checked'])
        self.assertTrue(self.run_for('verify')['saved_copies_verified'])
        record=(self.output/fill.RECEIPT).read_text(encoding='utf8')
        self.assertEqual([r['row'] for r in json.loads(record)['copies']],[3,2])
        self.assertNotIn('서울',record)
        self.assertNotIn('A & B',record)
        self.assertNotIn(str(self.base),record)
        for j,(label,cost,day) in enumerate([('서울','12,500원','2027년 1월 20일'),
                                              ('A & B','0원','2024년 2월 29일')],1):
            doc=Document(self.output/f'copy-{j:03}.docx')
            self.assertEqual(doc.paragraphs[0].text,label+' 준비')
            self.assertEqual(doc.tables[0].cell(0,2).text,cost)
            self.assertEqual(doc.tables[0].cell(0,3).text,day)
            self.assertEqual(doc.sections[0].header.paragraphs[0].text,'시험 안내')
            self.assertEqual(len(doc.inline_shapes),1)
            self.assertEqual(str(doc.tables[0].cell(0,2).paragraphs[0].runs[0].font.color.rgb),'274884')
        self.assertEqual(originals,[p.read_bytes() for p in (self.source,self.template)])
        with self.assertRaisesRegex(ValueError,'DESTINATION_EXISTS'):self.run_for()

    def test_prepared_and_individual_contents_match(self):
        kind,data,digest,selection,plans=fill._source(self.template,self.source,self.plan)
        master=fill.Template(data,kind,plans[0][1],verify=False)
        for _,plan in plans:
            fast=master.render(plan)
            direct=office_edit.transform(data,kind,plan)[0]
            self.assertEqual(samples.read_parts(fast),samples.read_parts(direct))
        self.run_for()
        doc=Document(self.output/'copy-003.docx')
        self.assertEqual(doc.tables[0].cell(0,3).text,'미정')

    def test_unresolved_tokens_and_late_failures_do_not_publish(self):
        self.plan['fields'].pop()
        with self.assertRaisesRegex(ValueError,'UNASSIGNED_TEMPLATE_FIELD'):self.run_for()
        self.assertFalse(self.output.exists())
        self.doc,self.plan=setup_data()
        self.plan['fields'][2].pop('if_empty')
        with self.assertRaisesRegex(ValueError,'EMPTY_REQUIRED_FIELD'):self.run_for()
        self.assertFalse(self.output.exists())
        self.plan['fields'][2]['if_empty']='{{항목}}'
        with self.assertRaisesRegex(ValueError,'UNSAFE_FIELD_VALUE'):self.run_for()
        self.assertFalse(self.output.exists())

    def test_forbidden_paths_and_key_replays(self):
        self.plan['keys']=['서울','서울']
        with self.assertRaisesRegex(ValueError,'DUPLICATE_REQUEST_KEY'):self.run_for()
        self.plan['keys']=['other']
        with self.assertRaisesRegex(ValueError,'KEY_NOT_FOUND'):self.run_for()
        del self.plan['keys']
        self.plan['filename']='x'
        with self.assertRaisesRegex(ValueError,'BAD_SCHEMA'):self.run_for()
        del self.plan['filename']
        self.source.write_text('구역,금액,일자\n같음,9,\n같음,0,\n셋,1,\n',encoding='utf8')
        with self.assertRaisesRegex(ValueError,'DUPLICATE_SOURCE_KEY'):self.run_for()
        self.source.write_text('구역,금액,일자\n../outside,9,\n=1+2,0,\n셋,1,\n',encoding='utf8')
        self.run_for()
        self.assertFalse((self.base/'outside.docx').exists())
        self.assertEqual(Document(self.output/'copy-002.docx').paragraphs[0].text,'=1+2 준비')
        self.assertEqual({p.name for p in self.output.iterdir()},
                         {'copy-001.docx','copy-002.docx','copy-003.docx',fill.RECEIPT})

    def test_stale_sources_and_swapped_outputs_do_not_verify(self):
        self.run_for()
        first,second=self.output/'copy-001.docx',self.output/'copy-002.docx'
        one=first.read_bytes()
        first.write_bytes(second.read_bytes())
        with self.assertRaisesRegex(ValueError,'RESULT_BYTES_CHANGED'):self.run_for('verify')
        first.write_bytes(one)
        self.assertTrue(self.run_for('verify')['saved_copies_verified'])
        self.source.write_bytes(self.source.read_bytes()+b'ignored,3,\n')
        with self.assertRaisesRegex(ValueError,'COPY_SET_CHANGED'):self.run_for('verify')
        self.plan['template_sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'TEMPLATE_CHANGED'):self.run_for('check')

    def test_explicit_formatting_does_not_guess(self):
        for token in ('-0.5','123,4','00134','+12','9.0','2e3'):
            with self.assertRaisesRegex(ValueError,'INTEGER_FIELD_REQUIRED'):
                fill._format(token,dict(format='integer'))
        self.assertEqual(fill._format('00134',{}),'00134')
        self.assertEqual(fill._format('-4,210',dict(format='integer',suffix='원')),'-4,210원')
        with self.assertRaisesRegex(ValueError,'ISO_DATE_REQUIRED'):
            fill._format('2026-02-29',dict(format='ko_date'))

    def test_hwp_source_order_and_unmodified_picture(self):
        package=samples.hwpx()
        package['Contents/section0.xml']=samples.section(samples.paragraph('{{항목}}'))
        self.template=self.base/'source.hwpx'
        self.template.write_bytes(samples.pack(package))
        self.plan['fields']=self.plan['fields'][:1]
        self.plan['fields'][0]['part']=2
        self.assertEqual(self.run_for()['count'],3)
        self.assertTrue(self.run_for('verify')['saved_copies_verified'])
        parts=samples.read_parts((self.output/'copy-001.hwpx').read_bytes())
        self.assertIn(b'A &amp; B',parts['Contents/section0.xml'])
        self.assertEqual(parts['BinData/a.png'],package['BinData/a.png'])

    @unittest.skipUnless(find_spec('pptx'),'fixture generator unavailable')
    def test_pptx_uses_template_and_preserves_unrelated_parts(self):
        samples.PresentationArchive.setUpClass()
        before=samples.PresentationArchive.data
        result,_,_=office_edit.transform(before,'.pptx',
            dict(edits=[dict(part=1,paragraph=1,before='Summary 417',after='{{항목}}')]))
        self.template=self.base/'source.pptx'
        self.template.write_bytes(result)
        self.plan['fields']=self.plan['fields'][:1]
        self.assertEqual(self.run_for()['count'],3)
        self.assertTrue(self.run_for('verify')['saved_copies_verified'])
        from pptx import Presentation
        d=Presentation(self.output/'copy-003.pptx')
        self.assertEqual(d.slides[0].shapes[0].text,'북부')
        self.assertEqual(len(d.slides),2)
        self.assertEqual(d.slides[0].notes_slide.notes_text_frame.text,'private notes')


if __name__=='__main__':unittest.main()

"""Document copy tests for formatting, table addresses, fields and whitespace."""
from io import BytesIO
from pathlib import Path
import sys
import unittest
from zipfile import ZipFile

from docx import Document
from docx.shared import RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/scripts'),str(HERE)]
import office_edit
from test_office_read import pack,read_parts,png
from test_office_edit import job


def saved(doc):
    buf=BytesIO()
    doc.save(buf)
    return buf.getvalue()


def source():
    doc=Document()
    title=doc.add_heading('시험 안내',0)
    p=doc.add_paragraph()
    p.add_run('다음 ')
    p.add_run('월요일').bold=True
    p.add_run(' 10시')
    t=doc.add_table(3,4)
    t.cell(0,0).merge(t.cell(1,1))
    t.cell(0,0).text='두 줄'
    t.cell(0,2).text='담당자'
    run=t.cell(0,2).paragraphs[0].runs[0]
    run.font.color.rgb=RGBColor(0x27,0x48,0x84)
    t.cell(0,3).text='금액'
    t.cell(2,0).text='신청 수'
    doc.sections[0].header.paragraphs[0].text='시험 안내'
    doc.add_picture(png())
    return doc


def change(data,*edits):
    return office_edit.transform(data,'.docx',dict(edits=list(edits)))


class Word(unittest.TestCase):
    def test_title_cell_color_and_merged_anchor(self):
        original=saved(source())
        result,info,hashes=change(original,job('시험 안내','확인 & 검산 <예시>'),
            job('담당자','확인자',table=1,row=1,column=3),job('두 줄','제목',table=1,row=1,column=1))
        d=Document(BytesIO(result))
        self.assertEqual(d.paragraphs[0].text,'확인 & 검산 <예시>')
        self.assertEqual(d.paragraphs[0].style.name,'Title')
        self.assertEqual(d.sections[0].header.paragraphs[0].text,'시험 안내')
        self.assertEqual(d.tables[0].cell(1,1).text,'제목')
        self.assertEqual(d.tables[0].cell(0,2).text,'확인자')
        self.assertEqual(str(d.tables[0].cell(0,2).paragraphs[0].runs[0].font.color.rgb),'274884')
        self.assertEqual(len(d.inline_shapes),1)
        before,after=map(read_parts,(original,result))
        for k in before:
            if k.startswith('word/') and k!='word/document.xml':
                self.assertEqual(before[k],after[k])
        self.assertEqual(info['edits'],3)
        self.assertFalse(info['layout_checked'])

    def test_mixed_format_requires_explicit_pieces(self):
        data=saved(source())
        with self.assertRaisesRegex(ValueError,'EXPLICIT_RUNS_REQUIRED'):
            change(data,job('다음 월요일','이번 화요일',paragraph=2))
        out,*_=change(data,job('다음 월요일',['이번 ','화요일'],paragraph=2))
        p=Document(BytesIO(out)).paragraphs[1]
        self.assertEqual(p.text,'이번 화요일 10시')
        self.assertTrue(p.runs[1].bold)
        self.assertIsNone(p.runs[0].bold)

    def test_preserve_new_leading_or_trailing_space_and_xml_declaration(self):
        data=saved(source())
        out,*_=change(data,job('월요일',' 화요일 ',paragraph=2))
        with ZipFile(BytesIO(out)) as package:
            xml=package.read('word/document.xml')
        self.assertIn('xml:space="preserve"> 화요일 '.encode('utf8'),xml)
        self.assertEqual(Document(BytesIO(out)).paragraphs[1].text,'다음  화요일  10시')
        self.assertEqual(xml.partition(b'\n')[0],read_parts(data)['word/document.xml'].partition(b'\n')[0])

    def test_continuation_and_other_part_denied(self):
        data=saved(source())
        for r,c in ((1,2),(2,1),(2,2)):
            with self.assertRaisesRegex(ValueError,'CELL_ANCHOR_REQUIRED'):
                change(data,job('두 줄','다른 셀',table=1,row=r,column=c))
        with self.assertRaisesRegex(ValueError,'PART_NOT_FOUND'):change(data,job('시험','사본',part=2))
        with self.assertRaisesRegex(ValueError,'FIELD_OR_CONTROL'):
            change(data,job('시험','사본',paragraph=3))

    def test_protected_and_tracked_input_rejected(self):
        for node,reason in [('documentProtection','PROTECTED'),('writeProtection','PROTECTED'),
                            ('trackRevisions','TRACKED'),('attachedTemplate','DYNAMIC')]:
            doc=source()
            doc.settings.element.append(OxmlElement('w:'+node))
            with self.assertRaisesRegex(ValueError,reason):change(saved(doc),job('시험','새'))
        d=source()
        d.paragraphs[0].runs[0].font.hidden=True
        with self.assertRaisesRegex(ValueError,'HIDDEN_OR_TRACKED'):change(saved(d),job('시험','새'))
        d=source()
        field=OxmlElement('w:fldSimple');field.set(qn('w:instr'),'DATE')
        d.paragraphs[0]._p.append(field)
        with self.assertRaisesRegex(ValueError,'FIELD_OR_CONTROL'):change(saved(d),job('시험','새'))
        parts=read_parts(saved(source()))
        parts['word/vbaProject.bin']=b'mock'
        with self.assertRaisesRegex(ValueError,'ACTIVE'):change(pack(parts),job('시험','새'))


if __name__=='__main__':unittest.main()

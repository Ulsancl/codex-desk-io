"""Offline visual/text validation with small in-memory PDF fixtures."""
from contextlib import closing
from io import BytesIO
from pathlib import Path
import importlib.util
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows/scripts')]
from docx import Document
from docx.oxml import OxmlElement
from jarvis_mcp import Session,TOOLS
import print_compare as pc
import review_files

PDF=all(importlib.util.find_spec(name) for name in ('reportlab','pypdfium2','PIL'))


def export(lines=('Total 12','34 units'),*,line=0,box=(612,792),footer=True,form=False,secret=None,annotation=False):
    from reportlab.pdfgen.canvas import Canvas
    buf=BytesIO()
    doc=Canvas(buf,pagesize=box,encrypt=secret)
    for i,body in enumerate(lines,1):
        if body:doc.drawString(45,box[1]-100,body)
        if footer:doc.drawString(298,38,str(i) if footer is True else '9')
        if line==i:doc.rect(120,240,20,10,fill=1,stroke=0)
        if form and i==1:doc.acroForm.textfield(name='t',x=20,y=30,width=55,height=15)
        if annotation and i==1:doc.textAnnotation('Not part of the page image',Rect=(50,130,60,140))
        doc.showPage()
    doc.save()
    return buf.getvalue()


def word(texts=('Total 12','34 units'),*,footer=True):
    doc=Document()
    for text in texts:doc.add_paragraph(text)
    if footer:
        footer=doc.sections[0].footer.paragraphs[0]
        f=OxmlElement('w:instrText')
        f.text='PAGE'
        footer.add_run()._r.append(f)
        footer.add_run('1')
    f=BytesIO()
    doc.save(f)
    return f.getvalue()


def inspect(doc,pdf,ref=None):return pc.verify_study(doc,pdf,ref,lambda:None)


class Inputs(unittest.TestCase):
    def test_explicit_scope_and_bounded_quality(self):
        for options in ({},{'pages':[]},{'pages':[True]},{'pages':[1,1]},{'pages':[0]},
                        {'pages':list(range(1,18))},{'all_pages':False},{'all_pages':True,'pages':[1]},
                        {'pages':[1],'dpi':217},{'pages':[1],'dpi':True},{'pages':[2],'reply':'text'}):
            with self.subTest(options=options),self.assertRaises(ValueError):pc.selection(options)
        self.assertEqual(pc.selection({'all_pages':True}),144)
        self.assertEqual(pc.selection({'pages':[2,1],'dpi':72}),72)

    def test_absolute_known_paths_and_no_repair_commands(self):
        for data in (dict(actual='local',reference='local',pages=[1]),dict(actual='a',reference='b',capture=True),
                     dict(reference='foo',send=True)):
            with self.assertRaises(ValueError):pc.from_mcp(data)
        spec=next(t for t in TOOLS if t['name']=='compare_pdf')
        self.assertTrue(spec['annotations']['readOnlyHint'])
        self.assertFalse(spec['annotations']['openWorldHint'] or spec['annotations']['destructiveHint'])
        for extra in (dict(word_pdf='a'),dict(reference_pdf='b',word='a'),dict(word_pdf='a',reference_pdf='b')):
            with self.assertRaisesRegex(ValueError,'PAIR_WORD_PDF'):review_files.review(dict(evidence='x')|extra)

    def test_difference_counts_colored_pixels_only_once(self):
        pixels=bytes(4*5*3)
        second=bytearray(pixels)
        second[0]=1
        second[1]=3
        second[-1]=255
        self.assertEqual(pc.compare_pixels(pixels,bytes(second),(4,5)),dict(changed_pixels=2,box=[0,0,4,5]))
        self.assertEqual(pc.compare_pixels(pixels,pixels,(4,5)),dict(changed_pixels=0,box=None))
        with self.assertRaisesRegex(ValueError,'PAGE_SIZE_CHANGED'):pc.compare_pixels(pixels,b'',(4,5))

    def test_change_box_spans_skipped_strips_and_the_last_row(self):
        w,h=1024,775
        pixels=bytes(w*h*3)
        other=bytearray(pixels)
        for x,y in ((8,255),(10,256),(2,774),(18,769)):
            i=(x+y*w)*3
            other[i:i+3]=b'RGB'
        checks=[]
        result=pc.compare_pixels(pixels,bytes(other),(w,h),lambda:checks.append(True))
        self.assertEqual(len(checks),4)
        self.assertEqual(result,dict(box=[2,255,17,520],changed_pixels=4))

    def test_strip_and_whole_page_differences_agree(self):
        from PIL import Image
        for size in [(1191,1684),(144,1850),(3011,109)]:
            with Image.new('RGB',size,(255,0,3)) as a,Image.new('RGB',size,(0,0,3)) as b:
                self.assertEqual(pc.compare_pixels(a.tobytes(),b.tobytes(),size),pc.changes(a,b))


@unittest.skipUnless(PDF,'PDF components are optional')
class PDFComparison(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.a=self.root/'before.pdf'
        self.b=self.root/'after.pdf'
        self.a.write_bytes(export())
        self.b.write_bytes(export(line=2))
        self.spec=dict(reference=str(self.a),actual=str(self.b))

    def test_an_isolated_graphic_changes_even_when_text_matches(self):
        r=pc.run(self.spec|dict(all_pages=True,dpi=72))
        self.assertEqual(r['status'],'different',r)
        self.assertEqual(r['changed_pages'],[2])
        self.assertEqual(r['changed_pixels'],200)
        self.assertEqual(r['pages'][1]['box'],[120,542,20,10])
        self.assertTrue(r['pages'][1]['text_layer_equal'])
        self.assertTrue(r['whole_document'])
        self.assertNotIn('Total',str(r))
        self.assertNotIn(str(self.root),str(r))

    def test_selecting_one_page_never_claims_a_whole_document_match(self):
        result=Session().call('compare_pdf',self.spec|dict(pages=[1],timing=True))
        self.assertTrue(result['verified'])
        self.assertFalse(result['whole_document'])
        self.assertEqual([p['page'] for p in result['pages']],[1])
        self.assertIn('server_ms',result['timing'])
        self.assertFalse(result['opens_app'] or result['opens_browser'])
        subset=pc.run(self.spec|dict(pages=[2,1],dpi=144))
        self.assertEqual([r['page'] for r in subset['pages']],[2,1])
        self.assertTrue(subset['whole_document'])

    def test_interactive_and_protected_fail_without_opening_a_viewer(self):
        for blob,reasons in ((export(form=True),{'INTERACTIVE_PDF'}),
                             (export(secret='test-only'),{'PDF_OPEN_FAILED','PROTECTED_PDF'}),
                             (b'invalid',{'INVALID_PDF'})):
            self.b.write_bytes(blob)
            r=pc.run(self.spec|dict(all_pages=True))
            self.assertEqual(r['status'],'stopped')
            self.assertIn(r['reason'],reasons)

    def test_annotations_excluded_and_disclosed(self):
        self.b.write_bytes(export(annotation=True))
        r=pc.run(self.spec|dict(all_pages=True))
        self.assertTrue(r['verified'],r)
        self.assertFalse(r['annotations_rendered'])

    def test_page_mismatch_or_pixel_budget_fails_before_rendering(self):
        with patch('print_compare.read_pixels',side_effect=AssertionError('must not render')):
            self.b.write_bytes(export(lines=('just one',)))
            self.assertEqual(pc.run(self.spec|dict(all_pages=True))['reason'],'PAGE_COUNT_CHANGED')
            self.assertEqual(pc.run(self.spec|dict(pages=[2]))['reason'],'PAGE_OUT_OF_RANGE')
            self.b.write_bytes(export(box=(611,792)))
            self.assertEqual(pc.run(self.spec|dict(pages=[2]))['reason'],'PAGE_SIZE_CHANGED')
            self.b.write_bytes(self.a.read_bytes())
            with patch.object(pc,'MAX_TOTAL_PIXELS',3_000_000):
                self.assertEqual(pc.run(self.spec|dict(all_pages=True))['reason'],'REDUCE_PRINT_SCOPE')
        self.assertEqual(pc.run(self.spec|dict(all_pages=True,actual=str(self.a)))['reason'],'REPEATED_FILE')

    def test_both_scan_layers_absent(self):
        self.a.write_bytes(export(lines=('',),footer=False,line=1))
        self.b.write_bytes(self.a.read_bytes())
        r=pc.run(self.spec|dict(all_pages=True))
        self.assertTrue(r['verified'] and r['bytes_equal'] and r['pages'][0]['both_text_layers_empty'])
        with self.assertRaisesRegex(ValueError,'PDF_TEXT_UNAVAILABLE'):inspect(word(),self.a.read_bytes())

    def test_cancel_and_changed_file_while_reading(self):
        stop=threading.Event()
        stop.set()
        self.assertEqual(pc.run(self.spec|dict(pages=[1]),stop)['reason'],'REQUEST_CANCELLED')
        stop.clear()
        previous=pc.read_pixels
        def interrupt(*args):
            pixels=previous(*args)
            stop.set()
            return pixels
        with patch('print_compare.read_pixels',side_effect=interrupt):
            self.assertEqual(pc.run(self.spec|dict(pages=[1]),stop)['reason'],'REQUEST_CANCELLED')
        original=pc.compare
        def changed(*args):
            data=original(*args)
            self.b.write_bytes(b'%PDF-changed')
            return data
        with patch('print_compare.compare',side_effect=changed):
            self.assertEqual(pc.run(self.spec|dict(pages=[1]))['reason'],'REVIEW_INPUT_CHANGED')

    def test_copy_print_requires_same_numbers_and_text_and_a_footer(self):
        p=self.a.read_bytes()
        r=inspect(word(),p)
        self.assertEqual(r['numeric_runs'],2)
        self.assertTrue(r['body_matches'])
        self.assertFalse(r['spacing_checked'] or r['visual_checked'])
        for pdf,reason in [(export(lines=('Total 21','34 units')),'PDF_NUMBERS_CHANGED'),
                           (export(lines=('Title 12','34 units')),'PDF_TEXT_CHANGED'),
                           (export(lines=('Total 1','234 units')),'PDF_NUMBERS_CHANGED'),
                           (export(footer=False),'CHECK_PAGE_NUMBER'),
                           (export(footer=9),'CHECK_PAGE_NUMBER'),
                           (export(box=(620,792)),'PAGE_SIZE_CHANGED')]:
            with self.subTest(reason=reason),self.assertRaisesRegex(ValueError,reason):inspect(word(),pdf)
        with self.assertRaisesRegex(ValueError,'CHECK_PAGE_NUMBER'):inspect(word(footer=False),p)

    def test_text_only_does_not_certify_the_appearance(self):
        p=self.b.read_bytes()
        self.assertFalse(inspect(word(),p)['visual_checked'])
        with self.assertRaisesRegex(ValueError,'PRINT_REFERENCE_CHANGED'):inspect(word(),p,self.a.read_bytes())
        self.assertTrue(inspect(word(),p,export(line=2))['visual_checked'])


if __name__=='__main__':unittest.main()

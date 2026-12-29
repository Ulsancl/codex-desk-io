"""Synthetic, offline PDFs only. No existing documents or desktop tools."""
import base64
import importlib.util
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
SCRIPTS=ROOT/'skills/jarvis-io/scripts'
sys.path.insert(0,str(SCRIPTS))
import pdf_reader as reader

HAVE_PDF=all(importlib.util.find_spec(lib) for lib in ('reportlab','pypdfium2'))


def fixture():
    from reportlab.pdfgen.canvas import Canvas
    src=BytesIO()
    c=Canvas(src,pagesize=(400,300),invariant=True)
    c.setFont('Helvetica',20)
    c.drawString(30,245,'Report 417')
    c.drawString(30,140,'Review Review')
    c.drawString(30,90,'aaaa')
    c.setFillColorRGB(.1,.25,.5)
    c.rect(210,45,80,20,stroke=False,fill=True)
    c.showPage()
    c.setPageRotation(90)
    c.setFont('Helvetica',20)
    c.drawString(20,160,'Rotated')
    c.showPage()
    c.setPageRotation(0)
    c.setFillColorRGB(.5,.6,.9)
    c.rect(10,50,120,45,stroke=False,fill=True)
    c.showPage()
    c.save()
    return src.getvalue()


class Validation(unittest.TestCase):
    def test_empty_duplicate_huge_unknown_and_mixed_mask_requests(self):
        good={'page':1,'text':True}
        for plan in (
            None,{}, {'pages':[]},{'pages':[good,good]}, {'dpi':50,'pages':[good]},
            {'pages':[{'page':i+1,'text':True} for i in range(17)]},
            {'pages':[dict(good,page=True)]},{'pages':[dict(good,page=-1)]},
            {'pages':[dict(good,limit=9000)]},{'pages':[dict(good,find=['\x00'])]},
            {'pages':[dict(good,find=[]) ]},{'pages':[dict(good,unknown='hidden')]},
            {'pages':[dict(good,masks=[[1,2,4,5]],regions=[dict(id='all',preview=True)])]},
            {'pages':[dict(page=1,masks=[],find=['secret'],regions=[dict(id='all',ocr=True)])]},
            {'pages':[dict(page=1,regions=[dict(id='a',preview=True)],ocr_if_empty=True)]},
            {'pages':[dict(page=i+1,regions=[dict(id='r'+str(j),preview=True) for j in range(4)]) for i in range(4)]},
        ):
            with self.subTest(plan=plan), self.assertRaises(ValueError):reader.validate(plan)


@unittest.skipUnless(HAVE_PDF,'PDF tests need pypdfium2 and reportlab')
class Inspection(unittest.TestCase):
    def setUp(self):self.src=fixture()

    def test_info_does_not_read_a_page(self):
        import pypdfium2 as pdf
        with patch.object(pdf.PdfDocument,'__getitem__',side_effect=AssertionError('unnecessary page')):
            self.assertEqual(reader.inspect_pdf(self.src,{'info':True}),
                             {'page_count':3,'read_only':True,'has_forms':False})
        for request in ({'info':1},{'info':True,'pages':[]},{'info':False}):
            with self.assertRaises(ValueError):reader.inspect_pdf(self.src,request)

    def test_selective_order_layer_and_overlapping_match(self):
        plan={'pages':[{'page':3,'text':True,'find':['Report']},
                       {'page':1,'text':True,'limit':6,'find':['417','Review','review','aaa']}]}
        import pypdfium2 as pdf
        with patch.object(pdf.PdfPage,'render',side_effect=AssertionError('text-only request rendered')):
            result=reader.inspect_pdf(self.src,plan)
        self.assertEqual(result['page_count'],3)
        self.assertEqual([p['page'] for p in result['pages']],[3,1])
        self.assertNotIn('previews',result)
        blank,first=result['pages']
        self.assertEqual(blank['text_source'],'no_text_layer')
        self.assertEqual(blank['matches'],[{'status':'unavailable'}])
        self.assertTrue(first['truncated'])
        self.assertEqual(first['text'],'Report')
        self.assertEqual([m['status'] for m in first['matches']],['unique','multiple','missing','multiple'])
        self.assertNotIn('pixel_boxes',first['matches'][0]['hits'][0])
        self.assertTrue(first['matches'][0]['hits'][0]['pdf_rects'])

    def test_pixel_coordinates_are_in_bounds_and_contain_the_requested_text_after_rotation(self):
        plan={'dpi':144,'pages':[dict(page=idx,find=[term],regions=[dict(id='a',preview=True,max_edge=1600)])
                              for idx,term in ((2,'Rotated'),(1,'Report'))]}
        result=reader.inspect_pdf(self.src,plan)
        for i,page in enumerate(result['pages']):
            self.assertEqual(page['visual']['regions'][0]['preview']['index'],i)
            self.assertEqual(page['matches'][0]['status'],'unique')
            boxes=page['matches'][0]['hits'][0]['pixel_boxes']
            self.assertTrue(boxes)
            with Image.open(BytesIO(base64.b64decode(result['previews'][i]['png']))) as image:
                self.assertEqual(list(image.size),page['visual']['size'])
                for x,y,w,h in boxes:
                    self.assertTrue(x>=0 and y>=0 and w>0 and h>0 and x+w<=image.width and y+h<=image.height)
                    self.assertLess(image.crop((x,y,x+w,y+h)).getextrema()[0][0],64)

    def test_return_bounded_visual_only_and_global_preview_indices(self):
        plan={'dpi':72,'pages':[
            {'page':1,'regions':[dict(id='a',crop=[0,0,400,90],preview=True),
                                 dict(id='b',crop=[0,0,400,90],preview=True)]},
            {'page':2,'regions':[dict(id='c',preview=True),dict(id='d',preview=True)]},
            {'page':3,'regions':[dict(id='e',preview=True)]}
        ]}
        result=reader.inspect_pdf(self.src,plan)
        self.assertEqual(len(result['previews']),3)
        for i,row in enumerate(result['pages']):
            for r in row['visual']['regions']:self.assertEqual(r['preview']['index'],i)
        self.assertNotIn('Report',json.dumps(result['pages']))

    def test_masks_applied_before_recognition_never_touch_text_layer(self):
        import pypdfium2 as pdf
        plan={'dpi':72,'pages':[dict(page=1,masks=[[0,0,400,90]],
                    regions=[dict(id='a',crop=[0,0,400,90],preview=True,ocr=True,contrast='original')])]}
        def detect(image,*args):
            self.assertIsNone(image.getbbox())
            return []
        with patch.object(pdf.PdfPage,'get_textpage',side_effect=AssertionError('text layer read')), \
             patch('local_ocr.read',side_effect=detect):
            result=reader.inspect_pdf(self.src,plan)
        self.assertNotIn('text_source',result['pages'][0])
        self.assertIsNone(Image.open(BytesIO(base64.b64decode(result['previews'][0]['png']))).getbbox())
        plan['pages'][0]['regions'][0]['contrast']='auto'
        with patch('local_ocr.read',return_value=[]) as scan:
            image=reader.inspect_pdf(self.src,plan)['previews'][0]
        self.assertEqual(scan.call_args.args[0].getextrema(),((255,255),)*3)
        self.assertIsNone(Image.open(BytesIO(base64.b64decode(image['png']))).getbbox())

    def test_ocr_fallback_is_explicit_and_never_substitutes_for_an_unmatched_layer(self):
        plan={'dpi':80,'pages':[dict(page=1,find=['absent'],ocr_if_empty=True),
                               dict(page=3,find=['scan'],ocr_if_empty=True,text=True,limit=3)]}
        with patch('local_ocr.read',return_value=[dict(text='scan',box=[10,13,40,20])]) as scan:
            a,b=reader.inspect_pdf(self.src,plan)['pages']
        scan.assert_called_once()
        self.assertEqual(a['text_source'],'pdf_layer')
        self.assertNotIn('text',a)
        self.assertEqual(a['matches'][0]['status'],'missing')
        self.assertEqual(b['text_source'],'ocr')
        self.assertEqual(b['text'],'sca')
        self.assertEqual(b['matches'][0]['status'],'unique')
        self.assertTrue(b['truncated'])
        with patch('local_ocr.read',side_effect=ValueError('OCR_UNAVAILABLE')):
            b=reader.inspect_pdf(self.src,plan)['pages'][1]
        self.assertEqual(b['text_source'],'ocr_unavailable')
        self.assertEqual(b['matches'][0]['status'],'unavailable')

    def test_out_of_range_protected_large_and_malformed_files(self):
        plan={'pages':[dict(page=1,text=True)]}
        for data in (b'invalid',b'%PDF-1.4 invalid',b''):
            with self.assertRaises(ValueError):reader.inspect_pdf(data,plan)
        with self.assertRaisesRegex(ValueError,'PAGE_OUT_OF_RANGE'):
            reader.inspect_pdf(self.src,{'pages':[dict(page=1,text=True),dict(page=4,text=True)]})
        with patch('pypdfium2.raw.FPDF_GetSecurityHandlerRevision',return_value=4):
            with self.assertRaisesRegex(ValueError,'PROTECTED_PDF'):reader.inspect_pdf(self.src,plan)
        with patch('pypdfium2.PdfPage.get_size',return_value=(6000,6000)):
            with self.assertRaisesRegex(ValueError,'PAGE_TOO_LARGE'):
                reader.inspect_pdf(self.src,{'pages':[dict(page=1,regions=[dict(id='a',preview=True)])]})

    def test_cli_fresh_output_refuses_overwrite_and_does_not_echo_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve()
            path=root/'sample.pdf'
            path.write_bytes(self.src)
            def run(*args):
                return subprocess.run([sys.executable,'-I','-B','-X','utf8',str(SCRIPTS/'pdf_reader.py'),
                    str(path),'-',*args],input=b'{"pages":[{"page":1,"regions":[{"id":"graph","preview":true}]}]}',
                    cwd=root,capture_output=True,timeout=20)
            self.assertNotEqual(run().returncode,0)
            result=run('--out-dir','out')
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertTrue((root/'out/view-01.png').is_file())
            second=run('--out-dir','out')
            self.assertNotEqual(second.returncode,0)
            self.assertNotIn(b'sample.pdf',second.stderr)
            self.assertEqual(path.read_bytes(),self.src)


if __name__=='__main__':
    unittest.main()

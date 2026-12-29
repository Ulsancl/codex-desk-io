"""Independent PDF text boxes, rules, annotations and image-only failures."""
from contextlib import closing
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
import sys
import unittest

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/scripts'),str(HERE)]
import pdf_table as pdf
import table_source


def fixture(mode=None):
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.utils import ImageReader
    from PIL import Image,ImageDraw
    target=BytesIO()
    options={'encrypt':'test'} if mode=='protected' else {}
    c=Canvas(target,pagesize=(360,280),invariant=1,**options)
    if mode=='rotation':c.setPageRotation(90)
    c.setFont('Helvetica',14)
    c.drawString(10,266,'UNSELECTED')
    c.setStrokeColorRGB(.4,.55,.7)
    for x in (30,130,230,330):c.line(x,240,x,120)
    for y in (240,200,160,120):c.line(30,y,330,y)
    data=[['Station','Rate','Visitors'],['South','3.20%','0'],['North','1.10%','125']]
    if mode!='scan':
        for i,line in enumerate(data):
            for j,word in enumerate(line):
                x,y=39+100*j,216-i*40
                if i==j==2:
                    if mode in ('blank','image'):continue
                    if mode=='invisible':
                        h=c.beginText(x,y);h.setFont('Helvetica',14)
                        h.setTextRenderMode(3);h.textOut('private');c.drawText(h)
                        continue
                    if mode=='rotation_text':
                        c.saveState();c.translate(x,y);c.rotate(12);c.drawString(0,0,'ABC');c.restoreState()
                        continue
                c.drawString(x,y,word)
    if mode=='image':
        im=Image.new('RGB',(75,24),'white')
        ImageDraw.Draw(im).rectangle((5,5,55,21),fill='black')
        c.drawImage(ImageReader(im),240,127,75,24)
    if mode=='overlay':
        c.setFillColorRGB(1,1,1)
        c.rect(232,123,96,34,stroke=0,fill=1)
    if mode=='annotation':c.linkURL('https://example.org/',(239,130,309,148),relative=0)
    c.save()
    return target.getvalue()


class Placement(unittest.TestCase):
    def test_invalid_and_unbounded_selections(self):
        plan=dict(page=1,dpi=144,x=[60,260,460,660],y=[80,160,240,320])
        self.assertEqual(pdf.validate(plan),(1,1,3,3))
        for diff in (dict(page=0),dict(x=[1,5,11]),dict(y=[0,35,34]),dict(x=[10,False]),
                     dict(dpi=60),dict(shape=[3,3]),dict(area=[0,0,200,200]),dict(masks=[]),
                     dict(x=[0,17000])):
            with self.assertRaises(ValueError):table_source.validate('.pdf',plan|diff)
        with self.assertRaises(ValueError):pdf.validate(dict(page=1,shape=[2,2],area=[0,0,10,10]))


@unittest.skipUnless(find_spec('pypdfium2') and find_spec('reportlab'),'PDF test dependencies missing')
class PdfTables(unittest.TestCase):
    def setUp(self):
        self.manual=dict(page=1,dpi=144,x=[60,260,460,660],y=[80,160,240,320])
        self.detect=dict(page=1,dpi=144,area=[54,75,616,251],shape=[3,3])

    def test_rule_detection_and_manual_data_match(self):
        source=fixture()
        left=table_source.inspect(source,'.pdf',self.manual)
        right=table_source.inspect(source,'.pdf',self.detect)
        self.assertEqual(left['table'],right['table'])
        self.assertEqual(left['table']['columns'],[['Station'],['Rate'],['Visitors']])
        self.assertEqual(left['table']['data'][0]['values'],['South','3.20%','0'])
        self.assertEqual(left['table']['data'][1]['values'],['North','1.10%','125'])
        self.assertNotIn('UNSELECTED',str(left))
        self.assertNotIn('UNSELECTED',str(right))
        self.assertEqual(left['local']['formula_count'],0)
        self.assertEqual(left['local']['format'],'pdf')

    def test_blank_and_unreadable_cell_are_distinct(self):
        result=pdf.extract(fixture('blank'),self.manual)
        self.assertEqual(result[0][2][2],'')
        with self.assertRaisesRegex(ValueError,'CELL_WITHOUT_TEXT_LAYER'):
            pdf.extract(fixture('image'),self.manual)
        with self.assertRaisesRegex(ValueError,'NO_USABLE_TEXT_LAYER'):
            pdf.extract(fixture('scan'),self.manual)

    def test_requested_cells_cannot_cross_boundary(self):
        with self.assertRaisesRegex(ValueError,'TEXT_CROSSES_EDGE|AMBIGUOUS_PDF_TEXT'):
            pdf.extract(fixture(),self.manual|dict(x=[60,285,460,660]))
        with self.assertRaisesRegex(ValueError,'OUTSIDE_PDF_PAGE'):
            pdf.extract(fixture(),self.manual|dict(y=[80,160,240,700]))
        with self.assertRaisesRegex(ValueError,'GRID_NOT_CONFIRMED'):
            pdf.extract(fixture(),self.detect|dict(shape=[3,4]))
        with self.assertRaisesRegex(ValueError,'PAGE_OUT_OF_RANGE'):
            pdf.extract(fixture(),self.manual|dict(page=2))

    def test_invisible_overlay_protected_and_rotated_content_rejected(self):
        for version,reason in [('invisible','UNRENDERED_PDF_TEXT'),('overlay','TEXT_RENDER_MISMATCH'),
                               ('rotation','ROTATED_PAGE'),('rotation_text','ROTATED_TEXT'),
                               ('protected','PROTECTED_PDF'),('annotation','ANNOTATED_TABLE')]:
            with self.subTest(case=version):
                with self.assertRaisesRegex(ValueError,reason):pdf.extract(fixture(version),self.manual)


if __name__=='__main__':unittest.main()

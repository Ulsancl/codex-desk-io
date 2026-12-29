"""Local synthetic Office archive cases. No external documents or running apps."""
from io import BytesIO
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile,ZIP_DEFLATED

from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
S=ROOT/'skills/jarvis-io/scripts'
sys.path.insert(0,str(S))
from office_read import inspect,validate
from package_io import Grid,Package

HP='http://www.hancom.co.kr/hwpml/2011/paragraph'
HC='http://www.hancom.co.kr/hwpml/2011/core'
HS='http://www.hancom.co.kr/hwpml/2011/section'


def pack(parts):
    out=BytesIO()
    with ZipFile(out,'w',ZIP_DEFLATED) as archive:
        for name,content in parts.items():archive.writestr(name,content)
    return out.getvalue()


def read_parts(data):
    with ZipFile(BytesIO(data)) as archive:
        return {name:archive.read(name) for name in archive.namelist()}


def png():
    buf=BytesIO()
    Image.new('RGB',(70,90),'#2355be').save(buf,'PNG')
    buf.seek(0)
    return buf


def section(items):
    return f'<hs:sec xmlns:hs="{HS}" xmlns:hp="{HP}" xmlns:hc="{HC}">{items}</hs:sec>'


def paragraph(text):
    return f'<hp:p><hp:run><hp:t>{text}</hp:t></hp:run></hp:p>'


def cell(row,col,text,rs=1,cs=1):
    return (f'<hp:tc><hp:subList>{paragraph(text)}</hp:subList>'
            f'<hp:cellAddr colAddr="{col}" rowAddr="{row}"/>'
            f'<hp:cellSpan colSpan="{cs}" rowSpan="{rs}"/></hp:tc>')


def hwpx():
    cells=[cell(0,0,'교육',2,2)+cell(0,2,'수량'),cell(1,2,'10'),
           cell(2,0,'합계')+cell(2,1,'10',1,2)]
    table='<hp:tbl rowCnt="3" colCnt="3">'+''.join('<hp:tr>'+s+'</hp:tr>' for s in cells)+'</hp:tbl>'
    pic='<hp:pic><hc:img binaryItemIDRef="a"/></hp:pic>'
    body=paragraph('한글<hp:tab/>자료')+f'<hp:p><hp:run>{table}{pic}</hp:run></hp:p>'
    opf=('''<o:package xmlns:o="http://www.idpf.org/2007/opf/"><o:manifest>
      <o:item id="header" href="Contents/header.xml"/>
      <o:item id="s0" href="Contents/section0.xml"/><o:item id="s1" href="Contents/section1.xml"/>
      <o:item id="a" href="BinData/a.png"/></o:manifest>
      <o:spine><o:itemref idref="header"/><o:itemref idref="s1"/><o:itemref idref="s0"/></o:spine>
      </o:package>''')
    return {'mimetype':b'application/hwp+zip','Contents/content.hpf':opf,
            'Contents/section1.xml':section(body),'Contents/section0.xml':section(paragraph('second')),
            'BinData/a.png':png().getvalue(),'Preview/PrvText.txt':'private preview',
            'Contents/header.xml':'<header>private</header>'}


def view(spec):
    return {'parts':[dict(number=1,**spec)]}


class KoreanArchive(unittest.TestCase):
    def test_spine_order_is_independent_of_zip_order(self):
        data=pack(hwpx())
        out=inspect(data,'.hwpx',{'parts':[{'number':2,'text':[1,1]},
            {'number':1,'text':[1,2],'outline':True,'find':['한글 자료','10','교육수량','private','second']}]})
        self.assertEqual(out['count'],2)
        self.assertEqual(out['parts'][0]['text'][0]['text'],'second')
        row=out['parts'][1]
        self.assertEqual([r['text'] for r in row['text']],['한글\t자료',''])
        self.assertEqual(row['outline']['tables'],[{'rows':3,'columns':3,'merges':2}])
        self.assertEqual([q['status'] for q in row['matches']],['unique','multiple','missing','missing','missing'])
        self.assertEqual(row['matches'][1]['hits'][0],{'table':1,'row':2,'column':3,'offset':0})
        self.assertNotIn('private',json.dumps(out))

    def test_merged_anchors_are_not_repeated_or_leaked_out_of_scope(self):
        data=pack(hwpx())
        def select(rows,columns):
            return inspect(data,'.hwpx',view({'tables':[dict(index=1,rows=rows,columns=columns)]}))['parts'][0]['tables'][0]
        grid=select([1,3],[1,3])
        self.assertEqual(grid['values'],[['교육',None,'수량'],[None,None,'10'],['합계','10',None]])
        self.assertEqual(grid['merges'],[[1,1,2,2],[3,2,1,2]])
        inside=select([2,2],[2,2])
        self.assertEqual(inside['values'],[[None]])
        self.assertEqual(inside['merges'],[[1,1,2,2]])
        self.assertNotIn('교육',str(inside))

    def test_images_only_when_requested_and_explicit(self):
        parts=hwpx()
        request=dict(index=1,original=True,regions=[dict(id='swatch',points=[[2,2]])])
        data=inspect(pack(parts),'.hwpx',view({'images':[request]}))
        self.assertEqual(data['parts'][0]['images'][0]['regions'][0]['points'][0]['hex'],'#2355BE')
        with self.assertRaisesRegex(ValueError,'ORIGINAL_IMAGE_SCOPE_REQUIRED'):
            validate(view({'images':[dict(request,original=False)]}))
        del parts['BinData/a.png']
        self.assertEqual(inspect(pack(parts),'.hwpx',view({'outline':True}))['parts'][0]['outline']['images'],1)
        with self.assertRaisesRegex(ValueError,'MISSING_PACKAGE_PART'):
            inspect(pack(parts),'.hwpx',view({'images':[request]}))

    def test_origins_of_multiple_previews(self):
        parts=hwpx()
        parts['Contents/section0.xml']=parts['Contents/section1.xml']
        im={'index':1,'original':True,'regions':[dict(id='a',preview=True),dict(id='b',preview=True)]}
        out=inspect(pack(parts),'.hwpx',{'parts':[dict(number=i,images=[im]) for i in [1,2]]})
        self.assertEqual(len(out['previews']),2)
        for i,page in enumerate(out['parts']):
            self.assertEqual([a['preview']['index'] for a in page['images'][0]['regions']],[i,i])

    def test_external_reference_and_content_protection(self):
        parts=hwpx()
        parts['Contents/content.hpf']=parts['Contents/content.hpf'].replace('BinData/a.png','https://example.invalid/a.png')
        with self.assertRaises(ValueError):
            inspect(pack(parts),'.hwpx',view({'images':[dict(index=1,original=True,regions=[dict(id='p',palette=True)])]}))
        for extra in [{'mimetype':'invalid'}, {'META-INF/manifest.xml':'<manifest><encryption-data/></manifest>'},
                      {'Contents/content.hpf':'<package/>'},
                      {'Contents/section1.xml':'<!DOCTYPE x><x/>'},{'../other':'bad'},{'/rooted':'bad'},
                      {'Contents/SECTION1.xml':'duplicate'},{'script.vbs':'unexpected'}]:
            with self.subTest(extra=extra),self.assertRaises(ValueError):
                inspect(pack({**hwpx(),**extra}),'.hwpx',view({'outline':True}))

    def test_bounded_tables_and_unknown_plans(self):
        for spec in ({'parts':[]},{'parts':[{'number':1}]},{'info':1},{'info':True,'extra':True},
                     {'parts':[dict(number=1,outline=True)]*2},view({'text':[0,3]}),
                     view({'find':['\x00']}),view({'tables':[dict(index=1,rows=[1,101],columns=[1,50])]}),
                     view({'charts':[dict(index=1,series=True,points=[1,4])]})):
            with self.assertRaises(ValueError):validate(spec)
        data=pack(hwpx())
        for spec in [view({'tables':[dict(index=2,rows=[1,1],columns=[1,1])]}),
                     view({'charts':[dict(index=1,series=1,points=[1,2])]}),view({'text':[1,3]}),
                     {'parts':[dict(number=3,outline=True)]}]:
            with self.assertRaises(ValueError):inspect(data,'.hwpx',spec)
        with self.assertRaises(ValueError):inspect(data,'.hwp',{'info':True})
        with self.assertRaises(ValueError):Package(b'not zip')
        with self.assertRaises(ValueError):Grid(2,2).finish()
        with self.assertRaises(ValueError):Grid(1000,1000)
        grid=Grid(2,2)
        grid.add(1,1,2,2,'test')
        with self.assertRaisesRegex(ValueError,'OVERLAPPING'):grid.add(1,2,1,1,'x')

    def test_cli_reads_from_stdin_and_omits_unrequested_body(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder).resolve()/'샘플.hwpx'
            path.write_bytes(pack(hwpx()))
            p=subprocess.run([sys.executable,'-I','-B','-X','utf8',str(S/'office_read.py'),str(path),'-'],
                             input=b'{"info":true}',timeout=15,capture_output=True,check=True)
            self.assertEqual(json.loads(p.stdout),dict(format='hwpx',unit='section',count=2,read_only=True))
            self.assertNotIn(b'private',p.stdout+p.stderr)


@unittest.skipUnless(importlib.util.find_spec('pptx'),'python-pptx needed for generating synthetic fixture')
class PresentationArchive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pptx import Presentation
        from pptx.util import Inches
        from pptx.chart.data import CategoryChartData
        from pptx.enum.chart import XL_CHART_TYPE
        pres=Presentation()
        slide=pres.slides.add_slide(pres.slide_layouts[6])
        title=slide.shapes.add_textbox(0,0,Inches(6),Inches(1))
        title.text_frame.paragraphs[0].add_run().text='Summary'
        title.text_frame.paragraphs[0].add_run().text=' 417'
        table=slide.shapes.add_table(3,3,0,Inches(1),Inches(4),Inches(3)).table
        table.cell(0,0).merge(table.cell(1,1))
        table.cell(0,0).text='단위'
        table.cell(2,1).merge(table.cell(2,2))
        table.cell(2,1).text='총합'
        slide.shapes.add_picture(png(),Inches(5),Inches(1))
        data=CategoryChartData()
        data.categories=['봄','여름','가을']
        data.add_series('인원',(40,0,16))
        data.add_series('변화',(-2,None,6.5))
        slide.shapes.add_chart(XL_CHART_TYPE.LINE,0,Inches(4),Inches(6),Inches(3),data)
        slide.notes_slide.notes_text_frame.text='private notes'
        slide2=pres.slides.add_slide(pres.slide_layouts[6])
        slide2.shapes.add_textbox(0,0,Inches(6),Inches(1)).text='New slide'
        buf=BytesIO()
        pres.save(buf)
        cls.data=buf.getvalue()

    def test_body_table_chart_and_picture_without_notes(self):
        fields=dict(outline=True,text=[1,1],find=['417','private','총합'],
                    tables=[dict(index=1,rows=[1,3],columns=[1,3])],
                    charts=[dict(index=1,series=i,points=[1,3]) for i in (1,2)],
                    images=[dict(index=1,original=True,regions=[dict(id='p',points=[[0,0]])])])
        out=inspect(self.data,'.pptx',view(fields))
        row=out['parts'][0]
        self.assertEqual(out['count'],2)
        self.assertEqual(row['text'][0]['text'],'Summary 417')
        self.assertEqual(row['outline']['charts'],1)
        self.assertEqual(row['tables'][0]['values'][1][:2],[None,None])
        self.assertEqual(row['charts'][0]['categories'],['봄','여름','가을'])
        self.assertEqual(row['charts'][0]['values'],['40','0','16'])
        self.assertEqual(row['charts'][1]['values'],['-2',None,'6.5'])
        self.assertEqual([r['status'] for r in row['matches']],['unique','missing','unique'])
        self.assertEqual(row['images'][0]['regions'][0]['points'][0]['hex'],'#2355BE')
        self.assertNotIn('private',str(row))

    def test_slide_order_follows_relationship_ids(self):
        from xml.etree import ElementTree as e
        parts=read_parts(self.data)
        root=e.fromstring(parts['ppt/presentation.xml'])
        slides=root.find('{*}sldIdLst')
        slides[:]=list(slides)[::-1]
        parts['ppt/presentation.xml']=e.tostring(root)
        out=inspect(pack(parts),'.pptx',view({'text':[1,1]}))
        self.assertEqual(out['parts'][0]['text'][0]['text'],'New slide')

    def test_hidden_slide_unavailable_and_hidden_shape_omitted(self):
        from xml.etree import ElementTree as e
        parts=read_parts(self.data)
        path='ppt/slides/slide1.xml'
        root=e.fromstring(parts[path])
        root.set('show','0')
        parts[path]=e.tostring(root)
        with self.assertRaisesRegex(ValueError,'HIDDEN_SLIDE'):
            inspect(pack(parts),'.pptx',view({'text':[1,1]}))
        root.set('show','1')
        root.find('.//{*}sp/{*}nvSpPr/{*}cNvPr').set('hidden','1')
        parts[path]=e.tostring(root)
        row=inspect(pack(parts),'.pptx',view({'outline':True}))['parts'][0]
        self.assertEqual(row['outline']['paragraphs'],0)
        self.assertIn('HIDDEN_SHAPES_OMITTED',row['warnings'])

    def test_no_external_chart_resolution_or_cache_invention(self):
        plan=view({'charts':[dict(index=1,series=1,points=[1,3])]})
        parts=read_parts(self.data)
        rel='ppt/slides/_rels/slide1.xml.rels'
        self.assertIn(b'Target="../charts/chart1.xml"',parts[rel])
        parts[rel]=parts[rel].replace(b'Target="../charts/chart1.xml"',
            b'TargetMode="External" Target="https://example.invalid/chart1.xml"')
        with self.assertRaisesRegex(ValueError,'NOT_AN_EMBEDDED_PART'):
            inspect(pack(parts),'.pptx',plan)
        parts=read_parts(self.data)
        chart='ppt/charts/chart1.xml'
        parts[chart]=parts[chart].replace(b'numCache',b'someOther')
        with self.assertRaisesRegex(ValueError,'MISSING_CHART_CACHE'):
            inspect(pack(parts),'.pptx',plan)
        with self.assertRaises(ValueError):
            inspect(pack({**parts,'ppt/vbaProject.bin':b'x'}),'.pptx',{'info':True})


if __name__=='__main__':unittest.main()

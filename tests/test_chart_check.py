"""Synthetic workbook binding checks, including stale caches and masked chart slices."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/scripts'),str(HERE)]
import chart_check as cc
from test_read_cached import TYPES,NS,RELS,LINKS
from test_office_read import pack


def relation(key,kind,target):
    return (f'<Relationships xmlns="{cc.OPC[1:-1]}"><Relationship Id="{key}" '
            f'Type="{RELS}/{kind}" Target="{target}"/></Relationships>')


def workbook():
    return {
        TYPES:'<Types/>',
        'xl/workbook.xml':f'<workbook xmlns="{NS}" xmlns:r="{RELS}"><sheets>'
            '<sheet name="집계" r:id="rid1"/></sheets></workbook>',
        LINKS:relation('rid1','worksheet','worksheets/sheet1.xml'),
        'xl/worksheets/sheet1.xml':f'<worksheet xmlns="{NS}" xmlns:r="{RELS}"><sheetData>'
            '<row r="3"><c r="B3" t="str"><v>One</v></c><c r="C3"><v>10</v></c></row>'
            '<row r="4"><c r="B4" t="str"><v>Two</v></c><c r="C4"><f>6+14</f><v>20</v></c></row>'
            '<row r="5"><c r="B5" t="str"><v>Three</v></c><c r="C5"><v>0</v></c></row>'
            '<row r="6"><c r="Z6" t="str"><v>Not in this chart</v></c></row>'
            '</sheetData><drawing r:id="relD"/></worksheet>',
        'xl/worksheets/_rels/sheet1.xml.rels':relation('relD','drawing','../drawings/drawing1.xml'),
        'xl/drawings/drawing1.xml':f'<x:wsDr xmlns:x="{cc.D[1:-1]}" xmlns:c="{cc.C[1:-1]}" '
            f'xmlns:a="{cc.A[1:-1]}" xmlns:r="{RELS}"><x:oneCellAnchor><x:graphicFrame>'
            '<x:nvGraphicFramePr><x:cNvPr id="2"/></x:nvGraphicFramePr>'
            '<a:graphic><a:graphicData><c:chart r:id="relC"/></a:graphicData></a:graphic>'
            '</x:graphicFrame></x:oneCellAnchor></x:wsDr>',
        'xl/drawings/_rels/drawing1.xml.rels':relation('relC','chart','/xl/charts/chart1.xml'),
        'xl/charts/chart1.xml':f'<c:chartSpace xmlns:c="{cc.C[1:-1]}" xmlns:a="{cc.A[1:-1]}">'
            '<c:chart><c:plotArea><c:barChart><c:barDir val="col"/><c:ser>'
            '<c:spPr><a:solidFill><a:srgbClr val="155777"/></a:solidFill></c:spPr>'
            '<c:cat><c:strRef><c:f>집계!$B$3:$B$5</c:f><c:strCache><c:ptCount val="0"/>'
            '</c:strCache></c:strRef></c:cat><c:val><c:numRef><c:f>\'집계\'!$C$3:$C$5</c:f>'
            '<c:numCache><c:ptCount val="3"/><c:pt idx="0"><c:v>10.0</c:v></c:pt>'
            '<c:pt idx="1"><c:v>20</c:v></c:pt><c:pt idx="2"><c:v>0</c:v></c:pt>'
            '</c:numCache></c:numRef></c:val></c:ser></c:barChart></c:plotArea></c:chart></c:chartSpace>'
    }


def request():
    return dict(sheet='집계',charts=[dict(index=1,series=1,categories=dict(sheet='집계',range='B3:B5'),
                    values=dict(sheet='집계',range='C3:C5'))])


class Series(unittest.TestCase):
    def test_worksheet_ranges_are_independently_selected_and_values_are_opt_in(self):
        data=pack(workbook())
        result=cc.inspect(data,request())
        row=result['series'][0]
        self.assertTrue(result['read_only'] and row['bindings_match'])
        self.assertFalse(result['recalculated'])
        self.assertEqual(row['missing'],[])
        self.assertEqual(row['cached_formulas'],1)
        self.assertEqual(row['category_cache'],{'status':'unavailable','points':0})
        self.assertEqual(row['value_cache']['status'],'match')
        self.assertNotIn('One',str(result))
        self.assertNotIn('6+14',str(result))
        detailed=cc.inspect(data,request(),details=True)['series'][0]
        self.assertEqual(detailed['values'],['10','20','0'])
        self.assertEqual(detailed['categories'],['One','Two','Three'])
        self.assertNotIn('Not in this chart',str(detailed))

    def test_sheet_outline_does_not_read_cell_values(self):
        with patch.object(cc.BookCharts,'values',side_effect=AssertionError):
            result=cc.inspect(pack(workbook()),dict(sheet='집계',outline=True))
        self.assertEqual(result,dict(read_only=True,charts=[dict(index=1,series=['barChart'])]))

    def test_reference_change_or_external_data_stops_before_resolving_cells(self):
        for raw in ["'집계'!$C$4:$C$6","'[foreign.xlsx]집계'!$C$3:$C$5",
                    "SUM('집계'!$C$3:$C$5)","'집계'!C3:D5","'집계'!C:C"]:
            data=workbook()
            key='xl/charts/chart1.xml'
            data[key]=data[key].replace("'집계'!$C$3:$C$5",raw)
            with patch.object(cc.BookCharts,'values',side_effect=AssertionError):
                with self.assertRaises(ValueError):cc.inspect(pack(data),request())
        self.assertEqual(cc._binding("'Foo''s table'!$D$2:$F$2"),("Foo's table",(4,2,6,2)))

    def test_mismatch_and_no_zero_for_sparse_or_missing_values(self):
        doc=workbook()
        key='xl/charts/chart1.xml'
        doc[key]=doc[key].replace('<c:v>20</c:v>','<c:v>21</c:v>')
        row=cc.inspect(pack(doc),request())['series'][0]
        self.assertEqual(row['value_cache']['different'],[2])
        path='xl/worksheets/sheet1.xml'
        doc[path]=doc[path].replace('<c r="C5"><v>0</v></c>','')
        row=cc.inspect(pack(doc),request(),details=True)['series'][0]
        self.assertEqual(row['value_cache']['different'],[2,3])
        self.assertIsNone(row['values'][2]);self.assertEqual(row['missing'],[3])
        doc[path]=doc[path].replace('<v>20</v>','')
        with self.assertRaisesRegex(ValueError,'CHECK_CHART_CELL'):cc.inspect(pack(doc),request())

    def test_names_and_links_are_never_followed_or_unmasked(self):
        for key,a,b in [
            ('xl/drawings/_rels/drawing1.xml.rels','Target="','TargetMode="External" Target="'),
            ('xl/drawings/_rels/drawing1.xml.rels','/xl/charts/chart1.xml','../../other.xml'),
            ('xl/drawings/drawing1.xml','id="2"','hidden="true" id="2"'),
            ('xl/workbook.xml','name="집계"','name="집계" state="hidden"'),
            ('xl/worksheets/sheet1.xml','r="3"','r="3" hidden="1"')]:
            raw=workbook();self.assertIn(a,raw[key]);raw[key]=raw[key].replace(a,b)
            with self.assertRaises(ValueError):cc.inspect(pack(raw),request())

    def test_image_is_checked_against_workbook_values_not_user_references(self):
        data=pack(workbook())
        image=Image.new('RGB',(380,252),'white')
        image.paste('#155777',(32,120,65,221)) # 10
        image.paste('#155777',(148,120,191,221)) # also 10, expected 20
        plan=request()
        bars=[dict(id='point'+str(k),color='#155777',band=[110*k+5,110*k+98]) for k in range(3)]
        selected=dict(crop=[0,0,380,252],plot=dict(kind='bars',scale='linear',baseline=220,
            ticks=[[220,0],[20,20]],samples=bars))
        plan['charts'][0]['image']=selected
        output=cc.inspect(data,plan,image)['series'][0]['image']
        self.assertEqual(output['counts'],dict(inside_interval=1,outside_interval=1,unresolved=1))
        self.assertNotIn('points',output)
        selected['masks']=[[7,10,1,1]]
        row=cc.inspect(data,plan,image,True)['series'][0]
        masked=row['image']['points'][0]
        self.assertIsNone(row['values'][0])
        self.assertIsNone(row['categories'][0])
        self.assertEqual(row['masked'],[1])
        self.assertEqual(row['missing'],[])
        self.assertEqual(row['value_cache']['status'],'partial')
        self.assertNotIn('One',str(row))
        self.assertEqual(masked['state'],'masked')
        self.assertNotIn('value',masked)
        bars[1]['reference']=10
        with self.assertRaisesRegex(ValueError,'CHECK_CHART_POINT_ORDER'):cc.inspect(data,plan,image)
        bars[1].pop('reference')
        bars[0]['color']='#486577'
        with self.assertRaisesRegex(ValueError,'PLOT_COLOR_MISMATCH'):cc.inspect(data,plan,image)

    def test_length_count_and_limits(self):
        plan=request()
        a=plan['charts'][0]
        for spec in [a|dict(series=0),a|dict(categories=dict(sheet='집계',range='A1')),
                     a|dict(values=dict(sheet='집계',range='A1:A9000')),a|dict(index=True)]:
            with self.assertRaises(ValueError):cc.validate(dict(sheet='집계',charts=[spec]),False)
        with self.assertRaisesRegex(ValueError,'UNIQUE_SERIES_REQUIRED'):
            cc.validate(dict(sheet='집계',charts=[a,a]),False)
        with self.assertRaisesRegex(ValueError,'CHECK_IMAGE_ARGUMENT'):cc.validate(plan,True)

    def test_command_rejects_changed_references_without_file_paths(self):
        with TemporaryDirectory() as tmp:
            book=Path(tmp)/'local private.xlsx'
            book.write_bytes(pack(workbook()))
            plan=request()
            plan['charts'][0]['values']['range']='D3:D5'
            proc=subprocess.run([sys.executable,'-I','-B',cc.__file__,book,'-'],
                                input=json.dumps(plan).encode(),capture_output=True,timeout=6)
            self.assertEqual(proc.stdout,b'')
            self.assertEqual(json.loads(proc.stderr),{'error':'CHART_BINDING_CHANGED'})


if __name__=='__main__':unittest.main()

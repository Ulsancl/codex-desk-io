"""Compare generated table cells with a small synthetic, non-executable OOXML fixture."""
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/scripts'),str(HERE)]
from test_read_cached import NS,LINKS,RELS,TYPES,FIRST
import grid_check as gc


def mock_archive(*,hidden='',columns='',row='',more='',duplicate=False,masked='secret'):
    buffer=BytesIO()
    with ZipFile(buffer,'w') as z:
        z.writestr(TYPES,'<Types/>')
        z.writestr('xl/workbook.xml',f'<workbook xmlns="{NS}" xmlns:r="{RELS}"><sheets>'
                     f'<sheet name="표" r:id="rId1" {hidden}/></sheets></workbook>')
        z.writestr(LINKS,f'<Relationships xmlns="{gc.wb.P[1:-1]}"><Relationship Id="rId1" '
                   f'Type="{RELS}/worksheet" Target="worksheets/summary.xml"/></Relationships>')
        dup='<c r="D3"><v>1</v></c>' if duplicate else ''
        z.writestr(FIRST,f'<worksheet xmlns="{NS}">{columns}<sheetData><row r="3" {row}>'
                   '<c r="C3" t="str"><v>합창</v></c><c r="D3"><v>0</v></c>'
                   '<c r="E3"><f>1+2</f><v>3</v></c><c r="F3"><v>0.017</v></c>'+dup+
                   '</row><row r="4"><c r="C4" t="str"><v>'+masked+'</v></c>'
                   '<c r="E4"><f>5+5</f></c><c r="F4"><v>0.1</v></c>'
                   '<c r="G4" t="s"><v>999</v></c></row></sheetData>'+more+'</worksheet>')
    return buffer.getvalue()


class Compare(unittest.TestCase):
    def setUp(self):
        self.image=Image.new('RGB',(240,100),'white')
        for i in range(2):
            for j in range(4):
                if i==1 and j==1:continue
                self.image.paste('black',(19+j*60,12+i*50,30+j*60,35+i*50))
        self.plan={'grid':{'shape':[2,4],'x':[0,60,120,180,240],'y':[0,50,100],'method':'cells'},
                   'masks':[[0,51,1,1]],'percent_columns':[3]}

    def run_check(self,**kw):
        results=iter(['합장','0','3','1.7%','10','10'])
        def reader(*_):return [dict(text=next(results),box=[16,18,24,39])]
        return gc.check_image(self.image,mock_archive(**kw),'표','C3:F4',self.plan,details=True,reader=reader)

    def test_formula_caches_precision_and_positions(self):
        out=self.run_check()
        self.assertFalse(out['recalculated'])
        self.assertEqual(out['cached_formulas'],2)
        self.assertEqual(out['counts'],{'different':1,'match':3,'masked':1,
                                       'uniform_and_empty':1,'needs_review':2})
        self.assertEqual(out['review'],['C3','E4','F4'])
        self.assertEqual(out['cells'][0]['observed'],'합장')
        self.assertEqual(out['cells'][0]['stored'],'합창')
        self.assertEqual(out['cells'][1]['stored'],'0')
        self.assertEqual(out['cells'][2]['box'],[120,0,60,50])
        self.assertEqual(out['cells'][3]['state'],'match')
        self.assertEqual(out['cells'][6]['saved_type'],'missing_cache')
        self.assertNotIn('5+5',str(out))
        self.assertNotIn('secret',str(out))

    def test_masked_and_unselected_values_not_decoded(self):
        seen=[]
        original=gc._extract
        def record(cell,shared):
            seen.append(cell.get('r'))
            return original(cell,shared)
        with patch('grid_check._extract',side_effect=record):out=self.run_check()
        self.assertNotIn('C4',seen)
        self.assertNotIn('G4',seen)
        self.assertEqual(out['cells'][4],dict(cell='C4',box=[0,50,60,50],observed_state='masked',state='masked'))

    def test_hidden_ambiguous_or_merged_source_rejected(self):
        cases=[dict(hidden='state="hidden"'),dict(columns='<cols><col min="2" max="3" hidden="1"/></cols>'),
               dict(row='hidden="true"'),dict(more='<mergeCells><mergeCell ref="C2:C3"/></mergeCells>'),
               dict(duplicate=True)]
        for k in cases:
            with self.assertRaises(ValueError):self.run_check(**k)

    def test_numbers_are_exact_and_percent_is_explicit(self):
        self.assertTrue(gc._number_match('1,300.20',Decimal('1300.2'),False))
        self.assertTrue(gc._number_match('−2.41%',Decimal('-.0241'),True))
        self.assertTrue(gc._number_match('15.98200670012',Decimal('15.98200670012'),False))
        self.assertFalse(gc._number_match('12345678901234567',Decimal('12345678901234568'),False))
        self.assertIsNone(gc._number_match('0001',Decimal(1),False))
        self.assertIsNone(gc._number_match('40%',Decimal('.4'),False))
        self.assertIsNone(gc._number_match('40',Decimal('.4'),True))
        for raw in ('NaN','1.2.3','1e10000','Infinity',''):
            with self.assertRaises(ValueError):gc._saved_decimal(raw)

    def test_plan_stops_before_reading_image(self):
        for bad in ('A1:A2','D1:G1','A0:C2','C4:B2','A1:AAAA1','A:A','C3:F4:F5'):
            with self.assertRaises(ValueError):gc._plan('표',bad,self.plan)
        for f in ([True],[4],[2,2],None):
            with self.assertRaises(ValueError):gc._plan('표','C3:F4',dict(self.plan,percent_columns=f))
        with self.assertRaisesRegex(ValueError,'CONFLICTING_FORMAT'):
            gc._plan('표','C3:F4',dict(self.plan,grid=dict(self.plan['grid'],integer_columns=[3],header_rows=0)))

    def test_no_cells_or_text_in_default_response(self):
        out=gc.check_image(self.image,mock_archive(),'표','C3:F4',self.plan,reader=lambda *_:[])
        self.assertNotIn('cells',out)
        self.assertNotIn('합창',str(out))
        self.assertIn('E4',out['review'])


if __name__=='__main__':unittest.main()

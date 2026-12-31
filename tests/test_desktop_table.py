"""Visible Office intersections. No file reads from documents, input or live COM."""
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import sys,unittest
from PIL import Image,ImageDraw
BASE=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'windows/scripts'),str(BASE/'scripts')]
import desktop_table as tables
import visible_grid
import row_cells
from office_visible import Cell,PointReader
from jarvis_mcp import Session,TOOLS


def make():
    im=Image.new('RGB',(610,330),'white')
    art=ImageDraw.Draw(im)
    for x in [25,190,355,520]:art.line((x,20,x,290),'black',2)
    for y in [20,74,128,182,236,290]:art.line((25,y,520,y),'black',2)
    return im


def inspect(im):
    return visible_grid.grid(im,(65,37,55,19))


def spec():
    return dict(app='excel',hwnd=42,document='Table.xlsx',key_header='District',
                rows=[dict(id='west',name_is='West'),dict(id='east',name_is='East')],
                columns=[dict(id='total',name_is='Count',kind='integer'),
                         dict(id='ratio',name_is='Ratio',kind='decimal')])


class Geometry(unittest.TestCase):
    def test_detect_without_user_providing_counts_coordinates_or_spans(self):
        g=inspect(make())
        self.assertEqual((g.rows,g.cols),(5,3))
        self.assertEqual(g.cell(1,1),(191,75,356,129))
        with self.assertRaisesRegex(ValueError,'TABLE_ADDRESS_OUTSIDE'):g.cell(5,1)

    def test_merged_column_or_missing_horizontal_divider_not_read_as_a_cell(self):
        for cut in [(355,133,356,177),(203,182,340,183)]:
            im=make()
            ImageDraw.Draw(im).rectangle(cut,fill='white')
            with self.assertRaisesRegex(ValueError,'TABLE_'):inspect(im)

    def test_additional_split_not_hidden_by_tall_rows(self):
        im=make()
        ImageDraw.Draw(im).line((450,185,450,234),'black',2)
        with self.assertRaisesRegex(ValueError,'TABLE_COLUMN_BOUNDARY'):inspect(im)

    def test_moving_anchor_bounds_and_unruled_text_are_not_accepted(self):
        blank=Image.new('RGB',(610,330),'white')
        with self.assertRaises(ValueError):inspect(blank)
        for box in [(4,4,6,9),(24,27,278,33),(50,80,0,8),(584,175,32,22)]:
            with self.assertRaises(ValueError):visible_grid.grid(make(),box)

    def test_no_tokens_can_cross_a_cell_or_fall_into_a_gap(self):
        zones=[(2,5,100,42),(2,63,100,117)]
        for y in (33,46):
            fields=[dict(words=[dict(text='123',box=[21,y,60,22])])]
            with self.assertRaisesRegex(ValueError,'CROSS_CELL_TEXT'):row_cells.allocation(zones,fields)

    def test_multiple_lines_in_one_slot_are_not_joined(self):
        zones=[(2,2,140,85)]
        fields=[dict(words=[dict(text='17',box=[5,y,38,19])]) for y in (7,48)]
        self.assertEqual(row_cells.allocation(zones,fields),[None])


class Policy(unittest.TestCase):
    def test_exact_foreground_scope_only(self):
        self.assertEqual(tables.parse(spec()),dict(app='excel',document='Table.xlsx'))
        for change in [dict(app='word'),dict(app='chrome'),dict(app='notepad',document='A.txt'),
                       dict(path='book.xlsx'),dict(formula=True),dict(point=[1,2]),dict(within=[-1,4,50,60]),
                       dict(rows=[]),dict(hwnd=True),dict(preview=1),dict(lang='file:lang')]:
            with self.assertRaises(ValueError):tables.parse(spec()|change)

    def test_duplicate_identifiers_and_visually_equivalent_names_are_rejected(self):
        for item in [dict(id='west',name_is='North'),dict(id='new',name_is='W est'),
                     dict(id='new',name_is='East'),dict(id='owner',name_is='A\nB')]:
            with self.assertRaises(ValueError):tables.parse(spec()|dict(rows=spec()['rows']+[item]))
        for descriptor in (dict(id='tick',name_is='District',kind='integer'),
                           dict(id='tick',name_is='Width',kind='text'),
                           dict(id='tick',name_is='Width',kind='integer',formula=True)):
            with self.assertRaises(ValueError):tables.parse(spec()|dict(columns=[descriptor]))

    def test_cap_rows_values_and_previews(self):
        rows=[dict(id=f'c{i}',name_is=f'Place {i}') for i in range(12)]
        cols=[dict(id=f'm{i}',name_is=f'Stat {i}',kind='decimal') for i in range(4)]
        tables.parse(spec()|dict(rows=rows[:8],columns=cols))
        with self.assertRaisesRegex(ValueError,'CHECK_TABLE_SIZE'):tables.parse(spec()|dict(rows=rows,columns=cols))
        with self.assertRaisesRegex(ValueError,'CHECK_TABLE_SIZE'):tables.parse(spec()|dict(rows=rows[:4],preview=True))

    def test_never_coerce_a_number(self):
        for value in ('0','2345','98,702','9,874,002'):
            self.assertTrue(row_cells.numeric(value,'integer'))
            self.assertFalse(row_cells.numeric(value,'decimal'))
        for value in ('0.001','13.50','12,674.05'):
            self.assertTrue(row_cells.numeric(value,'decimal'))
            self.assertFalse(row_cells.numeric(value,'integer'))
        for value in ('','--','NaN','-1','1,1','1 22','12O','0,024','13,50.2','=9','1e5','01','1.' ,None,False,3.4):
            for kind in ('integer','decimal'):self.assertFalse(row_cells.numeric(value,kind))

    def test_no_other_office_method_or_array_index_allowed(self):
        r=PointReader(7)
        for op,args in [('Close',()),('Activate',()),('Item',(2,)),('RangeFromPoint',(4,))]:
            with self.assertRaisesRegex(ValueError,'BAD_TABLE_QUERY'),r._object(r.obj,op,args):
                self.fail('unexpected call')

    def test_mcp_query_is_read_only_and_discards_other_action_authority(self):
        tool=next(t for t in TOOLS if t['name']=='desktop_table')
        self.assertTrue(tool['annotations']['readOnlyHint'])
        session=Session()
        self.addCleanup(session.close)
        session.desktop_pending=1
        with self.assertRaises(ValueError):session.call('desktop_table',spec()|dict(action='edit'))
        self.assertIsNone(session.win)
        self.assertIsNone(session.desktop_pending)


class Crosscheck(unittest.TestCase):
    def setUp(self):
        self.layout=inspect(make())
        self.data=[['District','Ratio','Count'],['East','11.2','120'],['West','4.5','88'],
                   ['Other','0.99','53'],['North','17.0','104']]
        self.calls=[]
        def read(client,identity,grid,i,j):
            self.calls.append((i,j))
            return Cell(10+i,5+j,18,self.data[i][j])
        self.reader=read
        self.guard=Mock()
        self.guard.hits=0
        self.guard.area=(4,40,620,380)
        self.guard.identity.return_value=17
        self.guard.read.side_effect=read

    def test_fields_follow_names_not_request_order(self):
        origin,targets,rows,cols=tables.addresses(self.guard,None,None,self.layout,spec())
        self.assertEqual([(v['id'],n) for v,n in rows],[('west',2),('east',1)])
        self.assertEqual([(v['id'],n) for v,n in cols],[('total',2),('ratio',1)])
        self.assertTrue(all(i==0 or j==0 for i,j in self.calls))
        self.assertNotIn((3,1),targets)

    def test_duplicate_changed_missing_or_misaligned_cells(self):
        self.data[4][0]='East'
        with self.assertRaisesRegex(ValueError,'AMBIGUOUS_TABLE_LABEL'):
            tables.addresses(self.guard,None,None,self.layout,spec())
        self.data[4][0]='North'
        self.data[1][0]='E astern'
        with self.assertRaisesRegex(ValueError,'TABLE_LABEL_NOT_VISIBLE'):
            tables.addresses(self.guard,None,None,self.layout,spec())
        self.data[0][0]='Other grid'
        with self.assertRaisesRegex(ValueError,'TABLE_KEY_CHANGED'):
            tables.addresses(self.guard,None,None,self.layout,spec())
        for obj in [Cell(12,8,18,'4'),Cell(11,6,23,'4')]:
            with self.assertRaisesRegex(ValueError,'TABLE_ADDRESS_CHANGED'):
                tables.verify_address(obj,Cell(10,5,18,'origin'),1,1)

    def test_unconfirmed_label_prevents_any_numeric_property_read(self):
        with patch.object(tables,'checked_labels',return_value=set()),self.assertRaisesRegex(ValueError,'TABLE_LABEL_UNCONFIRMED'):
            tables.measure(self.guard,None,17,self.layout,None,None,spec())
        self.assertTrue(all(i==0 or j==0 for i,j in self.calls))

    def test_recalculated_cell_stops_without_returning_partial_numbers(self):
        def changing(client,identity,grid,i,j):
            if (i,j)==(2,1) and (2,1) in self.calls:return Cell(12,6,18,'2.0')
            return self.reader(client,identity,grid,i,j)
        self.guard.read.side_effect=changing
        with patch.object(tables,'checked_labels',side_effect=lambda a,b,items,c:set(items)),\
             patch.object(tables,'checked_values',return_value=[True]*4),\
             self.assertRaisesRegex(ValueError,'OFFICE_CELL_CHANGED'):
            tables.measure(self.guard,None,17,self.layout,None,None,spec())

    def test_only_supported_values_and_their_previews_are_returned(self):
        with patch.object(tables,'checked_labels',side_effect=lambda a,b,items,c:set(items)),\
             patch.object(tables,'checked_values',return_value=[True,False,True,True]):
            samples=tables.measure(self.guard,None,17,self.layout,None,None,spec())
        self.assertFalse(any(i>=3 and j for i,j in self.calls))
        output=tables.output(self.guard,self.layout,[make(),make()],samples,True)
        self.assertEqual(output['status'],'needs_review')
        self.assertEqual(output['confirmed'],3)
        self.assertEqual(output['rows']['west']['total']['display'],'88')
        self.assertNotIn('display',output['rows']['west']['ratio'])
        self.assertEqual(output['preview_ids'],['west.total','east.total','east.ratio'])
        self.assertNotIn('plan_id',output)

    def test_conflicting_readings_and_fallback_do_not_overrule_different_numbers(self):
        check=Mock()
        for press in [('12','11'),('11','12')]:
            with patch.object(row_cells,'dual',return_value=[press]),\
                 patch.object(row_cells,'variants',return_value=(['12'],['12'])) as extra:
                result=row_cells.checked_values(None,[1],['12'],['integer'],check)
                self.assertEqual(result,[False])
                extra.assert_not_called()
        with patch.object(row_cells,'dual',return_value=[('1,0','10')]),\
             patch.object(row_cells,'variants',return_value=(['10'],['11','10'])):
            self.assertEqual(row_cells.checked_values(None,[1],['10'],['integer'],check),[False])


if __name__=='__main__':unittest.main()

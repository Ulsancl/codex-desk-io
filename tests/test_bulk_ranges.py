"""Block changes never cross gaps, a checkpoint, a type boundary or protected data."""
from pathlib import Path
from types import SimpleNamespace
import ctypes as c
import os
import random
import sys
import unittest

base=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(base/'scripts'),str(base/'windows/scripts')]
from batch_records import Item
from read_cached import column,coordinates
from excel_runs import Cells,runs,Run,checked
from batch_note import line_runs,prepared,Lines
from batch_office import body_expected
from office_window import _Variant
from uia_point import V
from window_frame import api


class Runs(unittest.TestCase):
    def test_sheet_coverage_for_noncontiguous_requests(self):
        rand=random.Random(637)
        for _ in range(600):
            first=rand.randint(1,200)
            x,y=first,first
            items=[]
            for i in range(rand.randrange(1,64)):
                items.append(Item(column(x)+str(y),i if rand.randint(0,2) else 'row'))
                dx,dy=rand.choice(((1,0),(1,0),(0,1),(0,1),(3,0),(1,1)))
                x+=dx;y+=dy
            limit=rand.randint(1,32)
            blocks=list(runs(items,limit))
            self.assertEqual([i for group in blocks for i in group.items],items)
            for group in blocks:
                self.assertLessEqual(len(group.items),limit)
                self.assertTrue(group.rows>=1 and group.columns>=1)
                self.assertEqual(group.columns*group.rows,len(group.items))
                for n,item in enumerate(group.items):
                    row,col=Cells.index(group,n)
                    self.assertEqual(coordinates(item.position),(group.x+col-1,group.y+row-1))
                self.assertEqual({coordinates(i.position) for i in group.items},
                    {(group.x+a,group.y+b) for a in range(group.columns) for b in range(group.rows)})
                self.assertEqual(len({isinstance(i.value,str) for i in group.items}),1)
                if len(group.items)>1:checked(group)

    def test_cross_z_and_protect_all_unrequested_cells(self):
        items=[Item('Z7',1),Item('AA7',2),Item('AB7','3'),Item('AC8','4'),Item('AC9','5'),Item('AC11','6')]
        self.assertEqual([x.address for x in runs(items)],['Z7:AA7','AB7:AB7','AC8:AC9','AC11:AC11'])
        with self.assertRaisesRegex(ValueError,'DISCONTIGUOUS_TARGETS'):
            checked(Run((Item('A1',1),Item('D1',2)),1,1,4,1))
        for k in (0,False,33):
            with self.assertRaises(ValueError):list(runs(items,k))

    def test_complete_row_and_column_rectangles_and_no_widening(self):
        for by_column in (True,False):
            points=[(x,y) for y in range(5,8) for x in range(25,29)]
            if by_column:points.sort()
            block=[Item(column(x)+str(y),100*x+y) for x,y in points]
            result=list(runs(block))
            self.assertEqual(len(result),1)
            run=result[0]
            self.assertEqual((run.address,run.rows,run.columns,run.by_column),('Y5:AB7',3,4,by_column))
            checked(run)
            for i,(x,y) in enumerate(points):
                self.assertEqual(list(Cells.index(run,i)),[y-4,x-24])
            for cut in range(1,len(block)):
                trimmed=block[:cut]+block[cut+1:]
                pieces=list(runs(trimmed))
                self.assertEqual([i for p in pieces for i in p.items],trimmed)
                self.assertTrue(all(p.address!='Y5:AB7' for p in pieces))
            with self.assertRaises(ValueError):
                checked(Run(run.items,run.x,run.y,run.columns,run.rows,not by_column))

    def test_matrix_does_not_span_worksheets_types_or_save_limit(self):
        data=[Item(column(x)+str(y),3,'one') for y in range(1,5) for x in range(1,5)]
        self.assertEqual([len(r.items) for r in runs(data,9)],[8,8])
        for changed in (Item('B2','3','one'),Item('B2',3,'two')):
            changed_items=data[:5]+[changed]+data[6:]
            for segment in runs(changed_items):
                self.assertEqual(len({a.worksheet for a in segment.items}),1)
                self.assertEqual(len({type(a.value) for a in segment.items}),1)
                if len(segment.items)>1:checked(segment)

    def test_text_offsets_preserve_newlines_and_utf16_positions(self):
        values=['💧 물','','','끝']
        segment=Lines((Item(2,'둘째'),Item(3,'셋째')))
        self.assertEqual(prepared(values,segment,'\r'),(5,6,'둘째\r셋째'))
        self.assertEqual(prepared(values,segment,'\r\n'),(6,8,'둘째\r\n셋째'))
        with self.assertRaisesRegex(ValueError,'TARGET_NOT_EMPTY'):
            prepared(['a','b','','c'],segment,'\r')
        with self.assertRaisesRegex(ValueError,'DISCONTIGUOUS_TARGETS'):
            prepared(values,Lines((Item(2,'a'),Item(4,'b'))),'\r')

    def test_preserve_sparse_order_and_unselected_rows(self):
        items=[Item(i,'v'+str(i)) for i in (6,7,8,2,3,4,10)]
        self.assertEqual([len(group.items) for group in line_runs(items)],[3,3,1])
        self.assertIsNone(body_expected(items,3))
        ordered=[Item(2,'b'),Item(1,'a'),Item(3,'c')]
        self.assertEqual(body_expected(ordered,1),'\rb\r\r')
        self.assertEqual(body_expected(ordered,3),'a\rb\rc\r')

    @unittest.skipUnless(os.name=='nt' and c.sizeof(V)==8,'Windows x64 Automation')
    def test_real_automation_arrays_keep_shape_type_and_order(self):
        oa=c.WinDLL('oleaut32')
        client=SimpleNamespace(oa=oa,clear=api(oa,'VariantClear',c.c_long,c.POINTER(_Variant)),
                               length=api(oa,'SysStringLen',c.c_uint,V))
        cells=Cells(client)
        for by_column in (False,True):
            coords=[(x,y) for y in range(1,6) for x in range(1,4)]
            if by_column:coords.sort()
            for text in (True,False):
                seq=[Item(column(x)+str(y),str(x)+'💧'+str(y) if text else 100*y+x) for x,y in coords]
                group=next(runs(seq))
                with cells.build(group) as matrix:
                    cells.compare(matrix,group,False)
                    opposite=sorted(seq,key=lambda v:coordinates(v.position)[::-1]) if by_column else sorted(seq,key=lambda v:coordinates(v.position))
                    cells.compare(matrix,next(runs(opposite)),False)
        for row in [True,False]:
            for values in ([1,0,-2,5.33,0.9654],['00012','한글','B2','💧','Z!!']):
                items=[Item(column(i+2)+'1' if row else 'D'+str(i+2),v) for i,v in enumerate(values)]
                run=next(runs(items))
                with cells.build(run) as arr:
                    cells.compare(arr,run,False)
                    with self.assertRaises(ValueError):cells.compare(arr,run,True)
                    with self.assertRaises(ValueError):
                        cells.compare(arr,Run(run.items,run.x,run.y,run.rows,run.columns),False)


if __name__=='__main__':unittest.main()

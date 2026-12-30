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
                self.assertTrue(group.rows==1 or group.columns==1)
                self.assertEqual(group.columns*group.rows,len(group.items))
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

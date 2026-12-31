"""Pass-local Word geometry checks. No user files, Windows calls or input."""
from contextlib import contextmanager
from types import SimpleNamespace as NS
from pathlib import Path
from unittest.mock import patch
import sys,unittest
BASE=Path(__file__).resolve().parents[1]/'skills/jarvis-io/windows/scripts'
sys.path.insert(0,str(BASE))
from visible_structure import WordStructure
from office_visible import PointReader
from office_window import OfficeWindow
from uia_point import V


class Fake:
    def __init__(self):
        self.reads=[]
        self.table=NS(Uniform=False,Rows=NS(Count=15),Columns=NS(Count=4),
                      Range=NS(Start=18,End=880,Cells=NS(Count=60)))
        self.cell=NS(Row=NS(Cells=NS(Count=4)))

    @contextmanager
    def child(self,what,key):
        self.reads.append(key)
        yield getattr(what,key)

    def scalar(self,what,key):
        self.reads.append(key)
        return getattr(what,key)


class Structure(unittest.TestCase):
    def setUp(self):
        self.fake=Fake()
        self.proof=WordStructure()
        self.identity=('local document',None)

    def visit(self,i=1,j=1):
        return self.proof.observe(self.fake,self.identity,self.fake.table,self.fake.cell,i,j)

    def test_rechecks_identity_and_address_every_time_without_recounting_each_cell(self):
        for _ in range(2):
            self.proof.start()
            for i in range(1,16):
                for j in [4,1,3,2]:
                    self.assertEqual(self.visit(i,j),18)
        self.assertEqual(self.proof.full_checks,2)
        self.assertEqual(self.proof.row_checks,30)
        self.assertEqual(self.fake.reads.count('Start'),120)
        self.assertEqual(self.fake.reads.count('End'),120)
        self.assertEqual(self.fake.reads.count('Uniform'),2)
        self.assertEqual(self.fake.reads.count('Row'),30)
        self.assertNotIn('Text',self.fake.reads)

    def test_first_access_of_a_new_row_must_check_its_cell_count(self):
        self.visit()
        self.fake.cell.Row.Cells.Count=3
        with self.assertRaisesRegex(ValueError,'TABLE_GRID_UNCLEAR'):self.visit(2,4)

    def test_second_observation_pass_rechecks_every_row(self):
        self.visit(5,1)
        self.fake.cell.Row.Cells.Count=5
        self.proof.start()
        with self.assertRaisesRegex(ValueError,'TABLE_GRID_UNCLEAR'):self.visit(5,2)

    def test_different_document_or_table_start_and_end_are_not_reused(self):
        for changed in ('document','start','end'):
            self.setUp()
            self.visit()
            if changed=='document':self.identity=('different document',None)
            if changed=='start':self.fake.table.Range.Start+=1
            if changed=='end':self.fake.table.Range.End-=1
            with self.assertRaisesRegex(ValueError,'TABLE_ADDRESS_CHANGED'):self.visit()

    def test_same_total_cell_count_does_not_hide_shape_changes(self):
        self.visit()
        self.proof.start()
        self.fake.table.Rows.Count=10
        self.fake.table.Columns.Count=6
        with self.assertRaisesRegex(ValueError,'TABLE_ADDRESS_CHANGED'):self.visit()

    def test_changed_uniformity_or_incomplete_cell_count(self):
        self.visit()
        self.proof.start()
        self.fake.table.Uniform=True
        with self.assertRaisesRegex(ValueError,'TABLE_ADDRESS_CHANGED'):self.visit()
        self.fake.table.Uniform=False
        self.fake.table.Range.Cells.Count=59
        with self.assertRaisesRegex(ValueError,'TABLE_GRID_UNCLEAR'):self.visit()

    def test_position_limits_still_apply_within_a_confirmed_row(self):
        self.visit()
        for i,j in [(1,0),(1,5),(16,1),(True,1),(1,1.0)]:
            with self.assertRaisesRegex(ValueError,'TABLE_ADDRESS_CHANGED'):self.visit(i,j)

    def test_only_the_exact_pinned_window_member_is_reused(self):
        reader=PointReader(1)
        reader.obj=V(7)
        with patch.object(OfficeWindow,'_resolve_property',side_effect=[1,2,3,4]) as query:
            self.assertEqual(reader._resolve_property(reader.obj,'Hwnd'),1)
            self.assertEqual(reader._resolve_property(reader.obj,'Hwnd'),1)
            self.assertEqual(reader._resolve_property(V(7),'Hwnd'),2)
            self.assertEqual(reader._resolve_property(V(7),'Hwnd'),3)
            self.assertEqual(reader._resolve_property(reader.obj,'RangeFromPoint'),4)
            self.assertEqual(query.call_count,4)
        with patch.object(OfficeWindow,'__exit__'):
            reader.__exit__(None,None,None)
        self.assertFalse(reader.members)



class Revisions(unittest.TestCase):
    def setUp(self):
        import visible_revisions as rev
        self.clock=patch.object(rev,'perf_counter_ns',return_value=100).start()
        self.addCleanup(patch.stopall)
        self.scope=rev.TableRevisions()
        self.addCleanup(self.scope.close)
        self.client=Fake()
        self.whole=self.client.table.Range
        self.whole.StoryType=1
        self.whole.Revisions=NS(Count=0)
        self.span=NS(Revisions=NS(Count=0))
        self.sig=(('document',None),18,880)

    def start(self):
        self.scope.attach(self.client,self.client.table,self.sig)

    def read(self):
        self.scope.verify(self.client,self.sig,self.span)

    def test_clean_check_has_both_time_and_count_limits(self):
        self.start()
        for _ in range(16):self.read()
        self.assertEqual(self.scope.checks,1)
        self.read()
        self.assertEqual(self.scope.checks,2)
        self.clock.return_value+=400_000_000
        self.read()
        self.assertEqual(self.scope.checks,3)
        self.scope.finish()
        self.assertEqual(self.scope.checks,4)
        self.assertIsNone(self.scope.span)

    def test_existing_revisions_require_individual_checks(self):
        self.whole.Revisions.Count=4
        self.start()
        self.read()
        self.span.Revisions.Count=1
        with self.assertRaisesRegex(ValueError,'COMPLEX_WORD_TARGET'):self.read()
        self.assertEqual(self.scope.individual,2)

    def test_unexpected_tracking_or_wrong_span_aborts(self):
        self.start()
        self.read()
        self.whole.Revisions.Count=1
        with self.assertRaisesRegex(ValueError,'TABLE_REVISIONS_CHANGED'):self.scope.finish()
        self.assertIsNone(self.scope.span)
        self.whole.Revisions.Count=0
        self.start()
        self.whole.End+=1
        with self.assertRaisesRegex(ValueError,'TABLE_ADDRESS_CHANGED'):self.scope.finish()

    def test_refresh_detects_revisions_before_the_next_cell(self):
        self.start()
        self.clock.return_value+=900_000_000
        self.whole.Revisions.Count=1
        with self.assertRaisesRegex(ValueError,'TABLE_REVISIONS_CHANGED'):self.read()

    def test_table_bounds_identity_and_nested_cells(self):
        client=self.client
        import contextlib
        client._object=lambda *a:contextlib.nullcontext(client.table)
        client.cell.NestingLevel=1
        cells=NS(Tables=NS(Count=1),Start=18,End=25)
        structure=WordStructure()
        self.addCleanup(structure.revisions.close)
        first=self.sig[0]
        self.assertEqual(structure.cell(client,first,client.cell,cells,1,1),18)
        client.cell.NestingLevel=2
        with self.assertRaisesRegex(ValueError,'NESTED_TABLE'):
            structure.cell(client,first,client.cell,cells,1,1)
        client.cell.NestingLevel=1
        for start,end,index in [(17,23,1),(25,881,2),(19,24,1),(21,32,2)]:
            cells.Start=start
            cells.End=end
            with self.assertRaisesRegex(ValueError,'TABLE_ADDRESS_CHANGED'):
                structure.cell(client,first,client.cell,cells,1,index)
        cells.Start=25
        cells.End=32
        structure.cell(client,first,client.cell,cells,1,2)
        with self.assertRaisesRegex(ValueError,'TABLE_ADDRESS_CHANGED'):
            structure.cell(client,('other',None),client.cell,cells,1,2)


class Caret(unittest.TestCase):
    def test_cursor_must_match_one_observed_location_with_no_conflicting_signal(self):
        from desktop_table import title_cursor
        from visible_grid import Layout
        from PIL import Image
        base=Image.new('RGB',(260,150),'white')
        first=base.copy()
        first.paste('black',(26,8,27,58))
        args=first,base,Layout((0,130,260),(0,72,150)),(0,0,260,150)
        reported=(26,8,1,50)
        self.assertTrue(title_cursor(*args,(),reported))
        self.assertTrue(title_cursor(*args,reported,()))
        self.assertFalse(title_cursor(*args,(),()))
        self.assertFalse(title_cursor(*args,(27,8,1,50),reported))
        self.assertFalse(title_cursor(*args,(26,12,1,50),reported))

    def test_only_an_intact_reported_heading_column(self):
        from desktop_table import title_cursor
        from visible_grid import Layout
        from PIL import Image
        base=Image.new('RGB',(240,160),'white')
        layout=Layout((0,110,240),(0,72,160))
        def allows(rect,caret):
            changed=base.copy()
            changed.paste('black',rect)
            return title_cursor(base,changed,layout,(4,7,244,167),caret)
        self.assertTrue(allows((34,10,35,59),(38,17,1,49)))
        self.assertTrue(allows((34,10,35,59),(38,22,1,49)))
        for r,c in [((34,10,35,59),()),((34,10,35,59),(38,17,2,49)),
                    ((34,10,36,59),(38,17,1,49)),((33,10,34,59),(38,17,1,49)),
                    ((34,10,35,59),(38,17,1,48)),((34,80,35,129),(38,87,1,49)),
                    ((142,10,143,59),(146,17,1,49)),((120,87,121,136),(124,94,1,49))]:
            self.assertFalse(allows(r,c))

    def test_sparse_marks_are_not_an_insertion_bar(self):
        from desktop_table import title_cursor
        from visible_grid import Layout
        from PIL import Image
        base=Image.new('RGB',(100,140),'white')
        other=base.copy()
        other.putpixel((30,12),(0,0,0))
        other.putpixel((30,53),(0,0,0))
        self.assertFalse(title_cursor(base,other,Layout((0,70,100),(0,65,140)),(0,0,100,140),(30,12,1,42)))

if __name__=='__main__':unittest.main()

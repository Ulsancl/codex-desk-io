"""Merged-cell reconstruction: fixed cases plus seeded span tessellations."""
from pathlib import Path
from random import Random
from unittest import TestCase
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/scripts'))
from web_grid import layout,decode


def cell(text,down=1,across=1,role='td'):
    return [text,down,across,role]


class TestGrid(TestCase):
    def test_header_tree_and_body_merges(self):
        model=layout([
            [[cell('Area',2,1,'col'),cell('Measure',1,2,'colgroup')],
             [cell('Old',role='col'),cell('New',role='col')]],
            [[cell('A',0,1,'rowgroup'),cell('2'),cell('4')],[cell('3',1,2)]],
            [[cell('B',role='row'),cell(''),cell('0')]]])
        self.assertEqual(model['rows'],[['Area','Measure',None],[None,'Old','New'],
                                       ['A','2','4'],[None,'3',None],['B','','0']])
        self.assertEqual(model['header_rows'],2)
        self.assertEqual(model['column_headers'],[['Area'],['Measure','Old'],['Measure','New']])
        self.assertEqual(model['merges'],[[1,1,2,1],[1,2,1,2],[3,1,2,1],[4,2,1,2]])
        self.assertEqual(model['covered'],4)
        self.assertEqual(model['source_cells'],11)

    def test_zero_span_ends_at_own_row_group(self):
        result=layout([[[cell('a',0),cell('b')],[cell('c')]],[[cell('d'),cell('e')]]])
        self.assertEqual(result['merges'],[[1,1,2,1]])
        self.assertEqual(result['rows'][-1],['d','e'])

    def test_uncovered_gap_rejected(self):
        self.assertEqual(decode({'index':1,'groups':[[[cell('a'),cell('b')],[cell('c')]]]})['problem'],
                         'INCOMPLETE_GRID')

    def test_overlap_rejected(self):
        groups=[[[cell('a'),cell('b',2)],[cell('d',1,2)]]]
        with self.assertRaisesRegex(ValueError,'OVERLAPPING_SPANS'):layout(groups)

    def test_hidden_missing_rows_and_group_overflow(self):
        groups=[[[cell('a',2)]],[[cell('b')]]]
        with self.assertRaisesRegex(ValueError,'SPAN_CROSSES_GROUP'):layout(groups)

    def test_only_explicit_headers_are_promoted(self):
        result=layout([[[cell('Title'),cell('Caption')],[cell('X'),cell('Y')]]])
        self.assertEqual(result['column_headers'],[[],[]])
        self.assertEqual(result['header_rows'],0)

    def test_malicious_dimensions_are_refused_before_allocation(self):
        for entry in [cell('x',-1),cell('x',1,0),cell('x',True),cell('x',1,2**40),cell('x',2**40,1),
                      cell('x',1,1,'form'),cell('x'*2049),cell('x\ny')]:
            with self.subTest(value=entry[1:]),self.assertRaises(ValueError):layout([[[entry]]])
        with self.assertRaises(ValueError):layout([[[cell('a')]]*161])
        with self.assertRaises(ValueError):layout([[[cell('a',1,48)]]*81])

    def test_complete_coverage_in_one_cell(self):
        grid=layout([[[cell('only',0,3)],[],[]]])
        self.assertEqual(grid['rows'],[['only',None,None],[None,None,None],[None,None,None]])
        self.assertEqual(grid['covered'],8)

    def test_deterministic_rectangular_partitions(self):
        rng=Random(765)
        for i in range(350):
            w,h=rng.randint(1,14),rng.randint(1,15)
            cells=[[None]*w for _ in range(h)]
            tiles=[]
            def partition(x,y,width,height):
                if rng.randrange(4)==0 or width==height==1:
                    tiles.append((x,y,width,height))
                elif width>1 and (height==1 or rng.choice((True,False))):
                    cut=rng.randint(1,width-1)
                    partition(x,y,cut,height)
                    partition(x+cut,y,width-cut,height)
                else:
                    cut=rng.randint(1,height-1)
                    partition(x,y,width,cut)
                    partition(x,y+cut,width,height-cut)
            partition(0,0,w,h)
            records=[[] for _ in range(h)]
            expected=[]
            for k,(x,y,a,b) in enumerate(sorted(tiles,key=lambda v:(v[1],v[0]))):
                text=f'cell{k}'
                cells[y][x]=text
                records[y].append(cell(text,b,a))
                if a*b>1:expected.append([y+1,x+1,b,a])
            result=layout([records])
            self.assertEqual(result['rows'],cells)
            self.assertEqual(result['merges'],expected)
            self.assertEqual(result['source_cells']+result['covered'],w*h)

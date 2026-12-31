"""Word verification spans have exact, table-free, reviewed boundaries."""
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock,patch

BASE=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows/scripts')]
from batch_records import Item,Problem
from word_cells import segment
from word_grid import Locations,approved_span,ordered_checks
from word_runs import expected


class Boundaries(unittest.TestCase):
    def test_never_join_over_empty_gap_missing_slot_or_reorder(self):
        layout=((3,0,4,1),((1,1),(2,2),(1,3)))
        items=tuple(Item(p,str(p)) for p in [1,2,3,4,5,7,6,8])
        checks=list(ordered_checks(items,layout))
        self.assertEqual([[x.position for x in batch] for _,_,batch in checks],
                         [[1,2,3],[4,5],[7],[6],[8]])
        self.assertEqual([k for k,_,_ in checks],['body','body','item','item','item'])

    def test_split_row_keeps_each_approved_target_and_expected_value(self):
        layout=((2,4,3),((2,4),(2,3)))
        keys=[1,2,*[f'T1R2C{c}' for c in (1,2,3,4)],3,4,5,6,
              *[f'T2R{r}C{c}' for r in (1,2) for c in (1,2,3)],7,8,9]
        items=tuple(Item(p,str(p)) for p in keys)
        for a in range(len(items)):
            for b in range(a+1,len(items)+1):
                for empty in (False,True):
                    original=approved_span(items,layout[1],a,b,empty)
                    combined=list(ordered_checks(original,layout))
                    self.assertEqual(tuple(v for _,_,group in combined for v in group),original)
                    for kind,info,group in combined:
                        if kind=='body':
                            self.assertEqual(len({segment(layout,i.position)[0] for i in group}),1)
                            self.assertTrue(2<=len(group)<=128)
                            self.assertEqual(expected(group,False),''.join(v.value+'\r' for v in group))
                        if kind=='rows':
                            self.assertTrue(all(type(v.position) is str for v in group))
                            self.assertEqual(info[2]*info[3],len(group))
                        if kind=='item':self.assertEqual(len(group),1)

    def test_large_body_is_bounded(self):
        args=tuple(Item(n,str(n)) for n in range(1,260))
        self.assertEqual([len(v) for _,_,v in ordered_checks(args,((259,),()))],[128,128,3])


class Reader:
    def __init__(self):
        self.counts={'Paragraphs':3,'Tables':0,'Revisions':0,'ContentControls':0,'Fields':0}
        self.subcount=2
        self.reads=[]
        self.ranges=[]
        self.gap=object()

    @contextmanager
    def child(self,target,key):
        self.reads.append(key)
        yield {'Count':self.subcount if key=='Paragraphs' and not target['gap'] else self.counts[key]}

    def scalar(self,target,key):return target[key]

    @contextmanager
    def select(self,client,doc,start,end,check):
        self.ranges.append((start,end))
        yield {'Start':start,'End':end,'gap':len(self.ranges)==1}

    @contextmanager
    def at(self,client,group,n,check,boundary):
        assert boundary and n in (2,3)
        yield {'Start':11 if n==2 else 15,'End':15 if n==2 else 16}


class Reading(unittest.TestCase):
    def setUp(self):
        self.client=Reader()
        self.r=Locations.__new__(Locations)
        self.r.client=self.client
        self.r.layout=((3,1),((1,1),))
        self.r.doc=object()
        self.r.editor=SimpleNamespace(check=Mock())
        self.r.edges=Mock(return_value=(10,16))
        self.r.verify=Mock()
        self.enterContext(patch('word_runs._range',self.client.select))
        self.enterContext(patch('batch_office._at',self.client.at))
        self.field=self.enterContext(patch('word_grid.field',return_value='match'))
        self.items=(Item(1,''),Item(2,'글🌊'),Item(3,''))

    def test_mixed_unicode_whole_block(self):
        self.r.verify_body(self.items)
        self.assertEqual(self.client.ranges,[(10,16)])
        self.assertEqual(self.field.call_args.args[-1],'\r글🌊\r\r')
        self.assertEqual(set(self.client.reads),set(self.client.counts))
        self.r.verify.assert_not_called()

    def test_partial_reads_no_adjacent_text(self):
        self.r.verify_body(self.items[1:])
        self.assertEqual(self.client.ranges,[(10,16),(11,16)])
        self.assertEqual(self.field.call_count,1)
        self.assertEqual(self.field.call_args.args[-1],'글🌊\r\r')

    def test_rejected_gap_or_unrequested_intervening_paragraph(self):
        with self.assertRaisesRegex(ValueError,'BAD_WORD_RANGE'):self.r.verify_body((Item(3,''),Item(4,'')))
        with self.assertRaisesRegex(ValueError,'DISCONTIGUOUS_TARGETS'):self.r.verify_body(self.items[::2])
        self.assertFalse(self.client.ranges)

    def test_boundaries_protections_and_revision_count_checked_first(self):
        for key in self.client.counts:
            self.client.ranges.clear()
            self.client.counts[key]+=1
            with self.subTest(field=key),self.assertRaises(ValueError):self.r.verify_body(self.items)
            self.client.counts[key]-=1
        self.client.ranges.clear()
        self.client.subcount=3
        with self.assertRaisesRegex(ValueError,'PARAGRAPH_COUNT_CHANGED'):self.r.verify_body(self.items[1:])
        self.field.assert_not_called()

    def test_shifted_table_edge_stops_before_read(self):
        self.r.edges.side_effect=[(10,16),(10,17)]
        with self.assertRaisesRegex(ValueError,'WORD_RANGE_CHANGED'):self.r.verify_body(self.items)
        self.field.assert_not_called()

    def test_fallback_finds_the_exact_wrong_paragraph_but_never_writes(self):
        self.field.return_value='conflict'
        self.r.verify.side_effect=[None,Problem('LIVE_BATCH_MISMATCH',2)]
        with self.assertRaises(Problem) as caught:self.r.verify_body(self.items)
        self.assertEqual(caught.exception.position,2)
        self.assertEqual([v.args[0].position for v in self.r.verify.call_args_list],[1,2])

    def test_group_mismatch_cannot_pass_even_if_later_individual_checks_match(self):
        self.field.return_value='conflict'
        with self.assertRaisesRegex(ValueError,'WORD_RANGE_CHANGED'):self.r.verify_body(self.items)
        self.assertEqual(self.r.verify.call_count,3)


if __name__=='__main__':unittest.main()

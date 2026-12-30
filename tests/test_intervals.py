"""Explicit numeric bounds stay separate from exact center comparisons."""
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
import random
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'skills/jarvis-io/scripts'),str(ROOT/'tests')]
import evidence as ev
import report
import report_model
import report_word
from test_report import changed_member
import report_check
import tables


def dataset():
    plan=ev.load_request(ROOT/'examples/intervals.json')
    return tables.collect(plan,[(k,ROOT/f'examples/intervals-{k}.csv') for k in ('design','spec')])


def pair(raw1,raw2):
    p=dataset()
    a,b=p['sources']
    for source,name,line in [(a,'a',raw1),(b,'b',raw2)]:
        raw=source['table']['data'][0]
        raw['values']=['X',*line]
        source['table']['data']=[raw]
        source['url']='https://example.org/'+name
        source.pop('local')
        source.pop('power',None)
        source.pop('conversion',None)
        source['unit']='mm'
    return p


def single(p):return ev.reconcile(p)['rows'][0]


class Intervals(unittest.TestCase):
    def test_units_overlap_contact_and_separation_are_not_numeric_agreement(self):
        out=ev.reconcile(dataset())
        self.assertEqual(out['summary']['counts']['agree'],3)
        self.assertEqual(out['summary']['review'],3)
        self.assertEqual(out['summary']['interval_review'],2)
        self.assertEqual(out['summary']['review_either'],5)
        self.assertEqual([r['interval']['status'] for r in out['rows']],
                         ['overlap','touching','separate','overlap','unavailable','invalid'])
        a,b,c=out['rows'][:3]
        self.assertEqual(a['interval'],dict(status='overlap',lower='79',upper='82'))
        self.assertEqual(a['status'],'different')
        self.assertIsNone(a['agreedValue'])
        self.assertEqual(a['samples'][1][0]['interval']['raw']['radius'],'0.2')
        self.assertEqual(a['samples'][1][0]['interval']['lower'],'79')
        self.assertEqual(b['interval'],dict(status='touching',lower='151',upper='151'))
        self.assertEqual(c['interval'],dict(status='separate',gap='3'))

    def test_partial_or_mislabeled_ranges_and_shared_ancestry(self):
        p=pair(['1','0','1'],['1','0'])
        for mode,outcome in [('copy','shared_origin'),('label','incompatible'),('none','unavailable'),
                             ('period','incompatible'),('duplicate','invalid')]:
            q=deepcopy(p)
            secondary=q['sources'][1]
            if mode=='copy':secondary['origin']=q['sources'][0]['origin']
            elif mode=='label':secondary['interval']['label']='다른 종류'
            elif mode=='none':del secondary['interval']
            elif mode=='period':secondary['period']='다른 시기'
            else:
                data=secondary['table']['data']
                data.append(data[0]|dict(index=2))
            self.assertEqual(single(q)['interval']['status'],outcome)
        p['sources'][1]['interval']['label']='다른 종류'
        self.assertEqual(single(p)['status'],'agree')
        self.assertEqual(ev.reconcile(p)['summary']['review_either'],1)

    def test_missing_zero_and_invalid_bounds(self):
        for left,right,expected in [
            (['0','-1','0'],['0','0'],'touching'),
            (['0','1','0'],['0','0'],'invalid'),
            (['5','-1','3'],['0','0'],'invalid'),
            (['0','-1','3'],['0','-1'],'invalid'),
            (['0','0','1'],['0','1,2'],'invalid'),
            (['0','0','1'],['0',''],'unavailable'),
            (['0','0','1'],['','0'],'unavailable'),
            (['-3','-4','-1'],['-2','0.5'],'overlap')]:
            self.assertEqual(single(pair(left,right))['interval']['status'],expected)

    def test_high_precision_and_percent_endpoints(self):
        p=pair(['1234567890123456.000000000001','1234567890123456','1234567890123456.000000000002'],
               ['1234567890123456.000000000004','0.000000000001'])
        self.assertEqual(single(p)['interval'],dict(status='separate',gap='0.000000000001'))
        p=pair(['3%','2.2%','4%'],['2.1%','0.3%'])
        p['unit']='%'
        for src in p['sources']:src['unit']='%'
        self.assertEqual(single(p)['interval'],dict(status='overlap',lower='2.2',upper='2.4'))

    def test_three_way_intersection_and_randomized_results(self):
        rnd=random.Random(252)
        plan=pair(['0','0','0'],['0','0'])
        third=deepcopy(plan['sources'][1])
        third.update(id='third',origin='vol3',url='https://example.org/c')
        plan['sources'].append(third)
        for _ in range(500):
            centers=[rnd.randrange(-200,200) for i in range(3)]
            widths=[rnd.randrange(0,260) for i in range(3)]
            low=max(n-w for n,w in zip(centers,widths))
            high=min(n+w for n,w in zip(centers,widths))
            def val(n):return str(Decimal(n)/100)
            for i,src in enumerate(plan['sources']):
                n,w=centers[i],widths[i]
                src['table']['data'][0]['values']=['X',val(n),*([val(n-w),val(n+w)] if not i else [val(w)])]
            one=single(plan)['interval']
            expected='overlap' if low<high else 'touching' if low==high else 'separate'
            self.assertEqual(one['status'],expected)
            if low<=high:
                self.assertEqual(Decimal(one['lower']),Decimal(val(low)))
                self.assertEqual(Decimal(one['upper']),Decimal(val(high)))
            else:self.assertEqual(Decimal(one['gap']),Decimal(val(low-high)))

    def test_not_guessed_or_mixed_with_text(self):
        p=dataset()
        with self.assertRaisesRegex(ValueError,'NUMERIC_INTERVAL_REQUIRED'):ev.reconcile(p|dict(value_kind='text'))
        with self.assertRaisesRegex(ValueError,'INTERVAL_LABEL_REQUIRED'):
            ev.reconcile({k:v for k,v in p.items() if k!='interval_label'})
        a=p['sources'][0]
        a['interval']['lower']=a['value']
        with self.assertRaisesRegex(ValueError,'COLUMN_OVERLAP'):ev.reconcile(p)
        a['interval']['radius']=a['value']
        with self.assertRaisesRegex(ValueError,'BAD_SCHEMA'):ev.reconcile(p)

    def test_contains_original_labels_and_separate_store_validation(self):
        p=dataset()
        m=report_model.build(p)
        self.assertIn('총 5개',report_word.overview(m))
        self.assertEqual(m['raw'][0]['interval'],'78 ~ 82')
        self.assertEqual(m['raw'][1]['interval'],'± 0.2')
        with TemporaryDirectory() as d:
            out=Path(d)/'pair'
            self.assertTrue(report.run(p,out)['verified'])
            self.assertTrue(report.run(p,out,verify=True)['verified'])
            brief=(out/report.BRIEF).read_bytes()
            replaced=changed_member(brief,'word/document.xml','판정 보류 2건'.encode(),'판정 보류 0건'.encode())
            with self.assertRaisesRegex(ValueError,'BRIEF_INTERVAL_MISMATCH'):
                report_check.verify_word(replaced,m)
            p['sources'][1]['table']['data'][0]['values'][2]='0.8'
            with self.assertRaises(ValueError):report.run(p,out,verify=True)


if __name__=='__main__':unittest.main()

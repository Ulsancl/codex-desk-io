"""Independent comparisons are about distinct inputs, not just different host names."""
from copy import deepcopy
from contextlib import nullcontext
from unittest.mock import patch
import itertools
from pathlib import Path
import random
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
import test_research as fixtures
from test_study import fixture
from local_files import decode,encode
import packet_guard,review_files,source_groups as sg,study,study_report,workflow


def route():
    p=fixture('map')
    a=fixture('west')
    b=fixture('east')
    b['table']=dict(headers=[' 거리   (km) ','산책로','소요 시간 (분)'],
                    rows=[[r[1],r[0],r[2]] for r in reversed(a['table']['rows'])])
    m=p['metrics'][0]
    m['series'][1]=m['series'][0]|dict(page='b')
    p['metrics']=[m]
    return p,{'a':a,'b':b}


class Families(unittest.TestCase):
    def test_pairwise_arithmetic_is_not_a_greedy_group_count(self):
        self.assertEqual(sg.disjoint((3,1,2,4)),3)
        self.assertEqual(sg.disjoint((3,5,6)),1)
        self.assertEqual(sg.disjoint((5,6,4,8)),2)
        self.assertEqual(sg.disjoint(()),0)
        fixed=random.Random(17)
        for n in range(1,9):
            for _ in range(32):
                masks=[fixed.randrange(1,128) for _ in range(n)]
                best=max(len(row) for k in range(n+1) for row in itertools.combinations(masks,k)
                         if all(not a&b for a,b in itertools.combinations(row,2)))
                self.assertEqual(sg.disjoint(masks),best)

    def test_shared_denominator_uses_one_input_group(self):
        ids=dict(a='a',b='b',c='c',d='d')
        series=[dict(page='a',relative_to={'page':'c'}),dict(page='b',relative_to={'page':'c'})]
        self.assertEqual(sg.disjoint(sg.masks(series,ids)),1)
        series[1]['relative_to']['page']='d'
        self.assertEqual(sg.disjoint(sg.masks(series,ids)),2)

    def test_grouping_is_transitive(self):
        sources=dict(a=dict(origin='Org   A',url='https://example.org/a',sha256='1'*64),
                     b=dict(origin='ORG A',url='https://example.org/b',sha256='2'*64),
                     c=dict(origin='new origin',url='https://example.org/b',sha256='3'*64),
                     d=dict(origin='another origin',url='https://example.com/d',sha256='3'*64))
        result=sg.summarize(dict(sources=sources),stage='plan',required=2)
        self.assertEqual((result['tables'],result['declared_origins'],result['source_groups']),(4,3,1))
        self.assertEqual(result['overlap'],[[1,2,3,4]])
        self.assertFalse(result['meets_minimum'])

    def test_moved_rows_and_whole_columns_are_not_new_sources(self):
        spec,pages=route()
        data=study.analyze(spec,pages)
        saved=deepcopy(data)
        self.assertNotEqual(data['sources']['a']['sha256'],data['sources']['b']['sha256'])
        self.assertEqual(data['sources']['a']['table_group'],data['sources']['b']['table_group'])
        self.assertEqual(data['summary']['counts']['one_origin'],3)
        self.assertEqual(data['summary']['counts']['exact'],0)
        self.assertEqual(encode(data),encode(packet_guard.replay(data)))
        r=sg.summarize(data,stage='tables',required=2)
        self.assertEqual(r['reordered_or_normalized'],[[1,2]])
        self.assertFalse(r['meets_minimum'])
        self.assertEqual((r['rows_with_fewer_than_two'],r['below_minimum']),(3,3))
        self.assertNotIn('example.org',str(r))
        self.assertNotIn('노을길',str(r))
        self.assertIn('보수적으로',study_report.render(data).decode())
        self.assertEqual(saved,data)

    def test_group_marker_cannot_be_given_in_a_plan_or_changed_in_replay(self):
        spec,pages=route()
        data=study.analyze(spec,pages)
        spec['sources']['a']['table_group']='a'*64
        with self.assertRaises(ValueError):study.analyze(spec,pages)
        for value in ('b'*64,'bad',None):
            data['sources']['a']['table_group']=value
            with self.assertRaisesRegex(ValueError,'CHECK_TABLE_GROUP'):packet_guard.replay(data)

    def test_row_label_or_header_reassignment_and_repeated_rows_affect_signature(self):
        _,pages=route()
        original=pages['a']['table']
        ref=sg.signature(original)
        self.assertEqual(ref,sg.signature(pages['b']['table']))
        for change in ('header','case','new','amount'):
            t=deepcopy(original)
            if change=='header':t['headers'][1]='거리(m)'
            if change=='case':t['headers'][1]='거리 (KM)'
            if change=='new':t['rows'].append(t['rows'][0])
            if change=='amount':t['rows'][2][1]='1.2000'
            self.assertNotEqual(sg.signature(t),ref)
        data=study.analyze(fixture('map'),{'a':fixture('west'),'b':fixture('east')})
        self.assertTrue(all('table_group' not in v for v in data['sources'].values()))

    def test_basis_and_missing_data_are_local_to_each_subject(self):
        p=fixture('map')
        pages={'a':fixture('west'),'b':fixture('east')}
        r=sg.summarize(study.analyze(p,pages),stage='tables',required=2)
        self.assertTrue(r['meets_minimum'])  # Value disagreement is a separate axis.
        p['metrics'][1]['series'][1]['basis']='other definition'
        pages['a']['table']['rows'][1][1]='--'
        r=sg.summarize(study.analyze(p,pages),stage='tables',required=2)
        self.assertFalse(r['meets_minimum'])
        self.assertEqual(r['below_minimum'],4)
        self.assertEqual(r['metrics'][0]['first_gap'],2)
        self.assertEqual(r['metrics'][1]['capacity'],1)
        self.assertEqual(r['metrics'][1]['bases'],2)
        with self.assertRaisesRegex(ValueError,'INSUFFICIENT_DISTINCT_SOURCES'):sg.enforce(r)


class Scope(unittest.TestCase):
    def setUp(self):
        r=fixtures.Research()
        self.addCleanup(r.doCleanups)
        r.setUp()
        self.case=r

    def test_impossible_plan_stops_before_browser_config_or_output(self):
        r=self.case
        r.plan['minimum_sources']=3
        r.store()
        planned=r.invoke('plan')
        self.assertFalse(planned['coverage']['meets_minimum'])
        self.assertEqual(planned['coverage']['minimum_comparable'],2)
        for mode in ('collect','resume'):
            stopped=r.invoke(mode)
            self.assertEqual(stopped['reason'],'INSUFFICIENT_DISTINCT_SOURCES')
            self.assertFalse(stopped['opens_browser'] or r.out.exists())
        r.reader.assert_not_called()
        r.config_mock.assert_not_called()
        r.probe.assert_not_called()

    def test_workflow_cannot_start_apps_on_an_impossible_request(self):
        r=self.case
        r.plan.update(minimum_sources=3,prepare_documents=True)
        r.store()
        p=r.req|dict(mode='plan',apps=['word'])
        first=workflow.from_mcp(p)
        result=workflow.from_mcp(p|dict(mode='prepare',reviewed=first['reviewed']))
        self.assertFalse(result['opens_browser'] or result['opens_app'] or r.out.exists())
        self.assertEqual(result['reason'],'INSUFFICIENT_DISTINCT_SOURCES')
        r.reader.assert_not_called()

    def test_minimum_has_a_strict_numeric_contract(self):
        for value in (1,0,9,'2',True,None,2.0,{}):
            with self.subTest(value=value),self.assertRaisesRegex(ValueError,'CHECK_MINIMUM_SOURCES'):
                sg.minimum(dict(minimum_sources=value))
        self.assertIsNone(sg.minimum({}))
        self.assertEqual(sg.minimum(dict(minimum_sources=8)),8)

    def test_multi_source_fixtures_allow_differences_without_faking_agreement(self):
        r=self.case
        r.plan['minimum_sources']=2
        r.store()
        out=r.invoke('collect')
        self.assertEqual(out['status'],'verified')
        self.assertTrue(out['coverage']['meets_minimum'])
        self.assertGreater(out['summary']['review'],0)
        self.assertEqual(r.invoke('verify')['coverage'],out['coverage'])

    def test_reordered_duplicate_stops_after_capture_before_documents(self):
        r=self.case
        body,pages=route()
        r.plan['study']['metrics']=body['metrics']
        r.pages={row['url']:row for row in pages.values()}
        r.plan.update(minimum_sources=2,prepare_documents=True)
        r.store()
        self.assertTrue(r.invoke('plan')['coverage']['meets_minimum'])
        with patch('study_templates.during_capture',side_effect=lambda check:nullcontext(None)):
            result=r.invoke('collect')
        self.assertEqual(result['reason'],'INSUFFICIENT_DISTINCT_SOURCES')
        self.assertEqual(result['coverage']['source_groups'],1)
        self.assertEqual(result['completed_tables'],2)
        self.assertFalse((r.out/'study-research').exists())

    def test_offline_questions_and_review_require_the_raw_sources(self):
        r=self.case
        r.catalog()
        request=decode(r.question.read_bytes())
        r.question.write_bytes(encode(request|dict(minimum_sources=3)))
        first=r.answer()
        self.assertEqual(first['reason'],'INSUFFICIENT_DISTINCT_SOURCES')
        self.assertFalse(r.target.exists() or first['opens_browser'])
        r.question.write_bytes(encode(request|dict(minimum_sources=2)))
        result=r.answer()
        self.assertTrue(result['coverage']['meets_minimum'])
        self.assertEqual(result['coverage'],r.answer('verify-analysis')['coverage'])
        files=dict(evidence=str(r.target/'study-research/evidence.json'),report=str(r.target/'study-research/report.html'))
        with self.assertRaisesRegex(ValueError,'ORIGINAL_TABLES_REQUIRED'):
            review_files.from_mcp(files|dict(minimum_sources=2))
        self.assertEqual(review_files.from_mcp(files)['coverage']['stage'],'evidence')
        selections=[dict(id=key,path=str(r.out/f'tables-{i:02}/page-1.json')) for i,key in enumerate(('a','b'),1)]
        ok=review_files.from_mcp(files|dict(pages=selections,minimum_sources=2))
        self.assertTrue(ok['verified'])
        self.assertEqual(ok['coverage']['stage'],'tables')
        self.assertEqual(review_files.from_mcp(files|dict(pages=selections,minimum_sources=3))['reason'],
                         'INSUFFICIENT_DISTINCT_SOURCES')


if __name__=='__main__':unittest.main()

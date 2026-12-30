"""Portable research comparisons. No live web access or desktop actions."""
import copy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'skills/jarvis-io/scripts'),str(ROOT/'skills/jarvis-io/windows/scripts')]
import engine,study,study_report,study_templates
from local_files import encode


def fixture(name):
    return json.loads((ROOT/'examples'/('study-'+name+'.json')).read_bytes())


class Studies(unittest.TestCase):
    def setUp(self):
        self.pages={'a':fixture('west'),'b':fixture('east')}
        self.plan=fixture('map')

    def evaluate(self):
        return study.analyze(self.plan,self.pages)

    def test_both_orientations_preserve_raw_coordinate(self):
        data=self.evaluate()
        self.assertEqual(data['summary']['comparisons'],6)
        self.assertEqual(data['summary']['counts']['exact'],4)
        self.assertEqual(data['summary']['counts']['different'],1)
        dist=data['metrics'][0]['rows']
        self.assertEqual([r['status'] for r in dist],['exact','rounding','exact'])
        self.assertEqual(dist[0]['readings'][0]['raw'],'0.420')
        self.assertEqual(dist[0]['readings'][0]['value'],'420')
        self.assertEqual(dist[0]['readings'][1]['column'],3)
        self.assertEqual(dist[0]['readings'][1]['row'],2)
        self.assertEqual(dist[1]['spread'],'1')
        self.assertEqual(data['metrics'][1]['rows'][2]['status'],'different')

    def test_do_not_compare_different_bases(self):
        self.plan['metrics'][0]['series'][0]['basis']='다른 경로'
        result=self.evaluate()
        for row in result['metrics'][0]['rows']:
            self.assertEqual(row['status'],'different_basis')
            self.assertNotIn('spread',row)

    def test_incompatible_unit(self):
        self.plan['metrics'][0]['series'][0]['unit']='s'
        with self.assertRaisesRegex(ValueError,'INCOMPATIBLE_UNITS'):self.evaluate()

    def test_order_changes_keep_the_meaning_but_update_coordinates(self):
        before=self.evaluate()
        for page in self.pages.values():
            tab=page['table']
            tab['rows'].reverse()
            for line in [tab['headers'],*tab['rows']]:line.reverse()
        after=self.evaluate()
        self.assertEqual(before['summary'],after['summary'])
        self.assertNotEqual(before['sources']['a']['sha256'],after['sources']['a']['sha256'])
        first=after['metrics'][0]['rows'][0]['readings']
        self.assertEqual([(r['row'],r['column'],r['value']) for r in first],[(3,2,'420'),(1,2,'420')])

    def test_invalid_missing_and_unobserved_are_not_zero(self):
        a=self.pages['a']['table']['rows']
        a[0][1]='--'
        a[1][1]='1.234,56'
        a.pop()
        rows=self.evaluate()['metrics'][0]['rows']
        self.assertEqual([r['status'] for r in rows],['missing','invalid','missing'])
        self.assertTrue(all('value' not in r['readings'][0] and 'spread' not in r for r in rows))
        self.assertIn('row',rows[0]['readings'][0])
        self.assertNotIn('row',rows[2]['readings'][0])

    def test_missing_third_input_cannot_create_incompatible_difference_formula(self):
        specs=self.plan['metrics'][0]['series']
        specs[1]['basis']='다른 분모'
        specs.append(specs[0]|dict(aliases={'노을길':'사라진 행'}))
        data=self.evaluate()
        self.assertEqual(data['metrics'][0]['rows'][0]['status'],'missing')
        _,model,_=study_templates.prepare(data)
        self.assertFalse(model['groups'][0]['rows'][0]['diff'])

    def test_require_full_suffix_and_visible_rounding_label(self):
        self.assertEqual(study.numeric('1.20 hours','h','s',suffix='hours')['half_step'],'18')
        self.assertIsNone(study.numeric('1.2','h','s',suffix='hours'))
        self.assertIsNone(study.numeric('1.2 3 hours','h','s',suffix='hours'))
        self.assertTrue(study_report._number('0.00000001234567891234').startswith('≈ '))
        self.assertFalse(study_report._number('0.00000001').startswith('≈ '))

    def test_lineage_is_transitive(self):
        self.pages['c']=copy.deepcopy(self.pages['b'])
        self.pages['c']['url']='https://example.net/central'
        self.plan['sources']['c']=self.plan['sources']['a']|dict(url=self.pages['c']['url'])
        m=self.plan['metrics'][0]
        m['series'].append(m['series'][1]|dict(page='c'))
        results=self.evaluate()
        self.assertEqual(results['summary']['counts']['exact'],0)
        self.assertEqual(results['summary']['counts']['one_origin'],4)

    def test_extra_instructions_in_study_and_wrong_heading_fail_closed(self):
        self.plan['sources']['a']['heading']='Old heading'
        with self.assertRaisesRegex(ValueError,'HEADING_CHANGED'):self.evaluate()
        self.plan=fixture('map')
        self.plan['metrics'][1]['series'][1]['command']='open editor'
        with self.assertRaises(ValueError):self.evaluate()

    def test_strict_unit_parser(self):
        self.assertEqual(study.numeric('1.2 billion','km','million_km',scales=True)['value'],'1200')
        self.assertIsNone(study.numeric('1.2 billion','km','million_km'))
        self.assertEqual(study.numeric('1 mi','mi','km',suffix='mi')['value'],'1.609344')
        self.assertEqual(study.numeric('1','mi³','km³')['value'],'4.168181825440579584')
        self.assertEqual(study.numeric('−243.','d','h',absolute=True)['value'],'5832')
        self.assertEqual(study.numeric('−243.','d','h',absolute=True)['sign'],'negative')
        self.assertEqual(study.numeric('60%','%','ratio')['value'],'0.6')
        for token in ('=2+2','3,00','1e9','2.5%','2 m','++1','123456789012345678901'):
            self.assertIsNone(study.numeric(token,'km','m'))

    def test_duplicates_need_an_explicit_adjacent_anchor(self):
        first=self.pages['a']['table']['rows']
        first.append(['솔숲길','0.42','7'])
        data=self.evaluate()
        self.assertEqual(data['metrics'][0]['rows'][1]['status'],'ambiguous')
        self.plan['metrics'][0]['series'][0]['aliases']={'솔숲길':{'name':'솔숲길','after':'노을길'}}
        new=self.evaluate()
        self.assertEqual(new['metrics'][0]['rows'][1]['status'],'rounding')
        self.assertEqual(new['metrics'][0]['rows'][1]['readings'][0]['row'],2)

    def test_reused_location_is_an_error(self):
        self.plan['metrics'][1]['series'][1]['aliases']={'바람길':'솔숲길'}
        with self.assertRaisesRegex(ValueError,'SAME_CELL_REUSED'):self.evaluate()

    def test_distinct_websites_can_have_the_same_origin(self):
        self.plan['sources']['b']['origin']='West'
        self.assertEqual(self.evaluate()['summary']['counts']['one_origin'],4)

    def test_no_double_counting_identical_tables(self):
        self.pages['b']['table']=copy.deepcopy(self.pages['a']['table'])
        for m in self.plan['metrics']:
            m['series'][1]=m['series'][0]|dict(page='b')
        data=self.evaluate()
        self.assertEqual(data['summary']['counts']['one_origin'],6)
        self.assertEqual(data['summary']['counts']['exact'],0)

    def test_pinned_digests_and_headers(self):
        data=self.evaluate()
        self.plan['sources']['a']['sha256']=data['sources']['a']['sha256']
        self.pages['a']['table']['rows'][1][1]='0.92'
        with self.assertRaisesRegex(ValueError,'TABLE_CHANGED'):self.evaluate()
        self.plan=fixture('map')
        self.pages['a']['table']['headers'][1]+=' (changed)'
        with self.assertRaisesRegex(ValueError,'HEADER_CHANGED'):self.evaluate()

    def test_read_only_html_and_no_value_execution(self):
        self.plan['title']='<script>alert(1)</script>'
        self.pages['a']['table']['rows'][0][1]='<img src=x onerror=alert(1)>'
        data=self.evaluate()
        self.assertEqual(data['metrics'][0]['rows'][0]['status'],'invalid')
        page=study_report.render(data).decode()
        self.assertIn('Content-Security-Policy',page)
        self.assertIn('&lt;script&gt;',page)
        self.assertNotIn('<script>',page)
        self.assertNotIn('<img src=',page)

    def test_template_plans_are_separate_from_difference_formulas(self):
        data=self.evaluate()
        plans,model,lines=study_templates.prepare(data)
        self.assertEqual(len(plans['excel']['items']),18)
        self.assertEqual(len(plans['word']['items']),len(lines))
        self.assertGreater(len(plans['notepad']['items']),len(lines))
        self.assertFalse(any(i['cell'].startswith('D') for i in plans['excel']['items']))
        self.assertEqual(plans['excel']['items'][2]['cell'],'E6')
        doc=study_templates._word(lines,model['sources'])
        from batch_records import Plan,snapshot
        plan=Plan.parse(plans['word'])
        self.assertEqual(snapshot(plan,doc).prefix(plan),0)


class StudyOutput(unittest.TestCase):
    def setUp(self):
        d=TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name)
        self.out=self.root/'results'
        self.path=self.out/'study-routes'
        self.task=self.root/'plan.json'
        self.task.write_bytes(encode(fixture('goals')))
        self.cli=[str(self.task),'--headless','--out',str(self.out)]
        for key,value in [('west','west'),('east','east'),('mapping','map')]:
            self.cli+=['--input',key,str(ROOT/'examples'/('study-'+value+'.json'))]

    def run_it(self,resume=False):
        args=engine.parser().parse_args(self.cli+(['--resume'] if resume else []))
        return engine.run(args)

    def test_atomic_publish_and_resume(self):
        out=self.run_it()
        self.assertEqual(out['status'],'verified')
        times={f:f.stat().st_mtime_ns for f in self.path.iterdir()}
        data=self.run_it(True)
        self.assertTrue(data['goals']['routes']['reused'])
        self.assertEqual(times,{f:f.stat().st_mtime_ns for f in self.path.iterdir()})
        file=self.path/'report.html'
        file.write_text('keep my edits',encoding='utf8')
        self.assertEqual(self.run_it(True)['reason'],'STUDY_CHANGED')
        self.assertEqual(file.read_text(encoding='utf8'),'keep my edits')

    def test_interruption_before_publication_does_not_merge_partial_reports(self):
        with patch('study_report.publish',side_effect=ValueError('INTERRUPTED')):
            self.assertEqual(self.run_it()['status'],'stopped')
        self.assertFalse(self.path.exists())
        self.assertEqual(self.run_it(True)['status'],'verified')

    def test_strict_gate_has_no_report_side_effect(self):
        p=fixture('goals')
        p['goals'][-1]['require_agreement']=True
        self.task.write_bytes(encode(p))
        self.assertEqual(self.run_it()['reason'],'REVIEW_REQUIRED')
        self.assertFalse(self.path.exists())

    def test_document_preparation_requires_a_boolean(self):
        p=fixture('goals')
        p['goals'][-1]['prepare_documents']=1
        self.task.write_bytes(encode(p))
        with self.assertRaisesRegex(ValueError,'CHECK_PREPARATION'):self.run_it()
        self.assertFalse(self.out.exists())

    def test_invalid_binding_rejected_before_output_directory(self):
        p=fixture('goals')
        p['goals'][-1]['pages']={'a':'table_b','b':'table_a'}
        self.task.write_bytes(encode(p))
        with self.assertRaisesRegex(ValueError,'WRONG_PAGE'):self.run_it()
        self.assertFalse(self.out.exists())

if __name__=='__main__':unittest.main()

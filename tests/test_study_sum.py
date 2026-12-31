"""Source, arithmetic and disclosure rules for selected sums. No browser or Office calls."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'tests'),str(ROOT/'skills/jarvis-io/scripts'),str(ROOT/'skills/jarvis-io/windows/scripts')]
from test_study import fixture
from local_files import encode
import packet_guard,study,study_report,study_sum,study_templates


def section(total,use='parts'):
    return dict(total=total,parts=['A','B'],use=use)


class SelectedSums(unittest.TestCase):
    def test_published_example_both_axes_and_unit_conversion(self):
        data=study.analyze(fixture('sum'),{'a':fixture('west'),'b':fixture('east')})
        self.assertEqual(encode(packet_guard.replay(deepcopy(data))),encode(data))
        a,b=[m['rows'][0] for m in data['metrics']]
        self.assertEqual([r['value'] for r in a['readings']],['2530','2531'])
        self.assertEqual(a['status'],'rounding')
        self.assertEqual([r['value'] for r in b['readings']],['3120','3121'])
        self.assertEqual(b['status'],'different')

    def setUp(self):
        self.pages={'a':fixture('west'),'b':fixture('east')}
        self.a=self.pages['a']['table']=dict(headers=['Name','Amount'],rows=[
            ['North','3.000'],['A','1.200'],['B','1.800'],
            ['South','4.000'],['A','1.000'],['B','3.000'],['East','1'],['Total','10']])
        self.b=self.pages['b']['table']=dict(headers=['Name','Amount'],rows=[['Route','8000'],['All','10000']])
        self.plan=fixture('map')
        self.terms=[section('North'),section('South','total'),'East']
        self.left=dict(page='a',key='Name',field='Amount',unit='km',basis='distance',sum_of={'Route':self.terms})
        self.right=dict(page='b',key='Name',field='Amount',unit='m',basis='distance')
        self.metric=dict(id='mixed',title='노선 길이',unit='m',subjects=['Route'],series=[self.left,self.right])
        self.plan['metrics']=[self.metric]

    def evaluate(self):
        d=study.analyze(self.plan,self.pages)
        self.assertEqual(encode(d),encode(packet_guard.replay(deepcopy(d))))
        return d

    def row(self):
        return self.evaluate()['metrics'][0]['rows'][0]

    def test_select_parent_or_the_components_never_both(self):
        row=self.row()
        self.assertEqual(row['status'],'exact')
        sample=row['readings'][0]
        self.assertEqual(sample['value'],'8000')
        self.assertEqual(sample['contributors'],4)
        self.assertEqual(sample['half_step'],'501.5')
        self.assertEqual([x['included'] for x in sample['terms']],[False,True,True,True,False,False,True])
        self.assertEqual([x['reading']['row'] for x in sample['terms']],list(range(1,8)))
        self.assertEqual(sample['terms'][5]['reading']['preceding'],['South','A'])
        self.terms[0]['use']='total'
        self.assertEqual(self.row()['readings'][0]['contributors'],3)

    def test_shared_publisher_is_still_one_origin(self):
        self.plan['sources']['a']['origin']=self.plan['sources']['b']['origin']
        self.assertEqual(self.row()['status'],'one_origin')

    def test_missing_or_invalid_selected_value_never_becomes_zero(self):
        for raw,state in [('--','missing'),('3?','invalid'),('','missing')]:
            self.a['rows'][1][1]=raw
            r=self.row()
            self.assertEqual(r['status'],state)
            self.assertNotIn('value',r['readings'][0])
            self.assertNotIn('spread',r)

    def test_excluded_raw_value_can_be_missing_but_its_row_must_exist(self):
        self.a['rows'][4][1]='--'
        self.assertEqual(self.row()['status'],'exact')
        self.a['rows'][4][0]='Changed'
        self.assertEqual(self.row()['status'],'missing')

    def test_reordered_groups_accepted_changed_members_not_guessed(self):
        rows=self.a['rows']
        self.a['rows']=rows[3:6]+rows[:3]+rows[6:]
        self.assertEqual(self.row()['status'],'exact')
        self.a['rows'][1:3]=reversed(self.a['rows'][1:3])
        self.assertEqual(self.row()['status'],'missing')

    def test_repeated_unanchored_label_is_ambiguous(self):
        self.terms[:]=['A','East']
        self.assertEqual(self.row()['status'],'ambiguous')

    def test_duplicate_labels_anchors_and_physical_cells_rejected(self):
        for add in ['East','  North ',dict(name='A',after='North')]:
            self.terms.append(add)
            with self.assertRaisesRegex(ValueError,'DUPLICATE_SUM_MEMBER'):self.evaluate()
            self.terms.pop()
        self.terms.append(dict(name='East',after='B'))
        with self.assertRaisesRegex(ValueError,'SAME_CELL_REUSED'):self.evaluate()

    def test_transposed_sum_and_scale_words(self):
        self.left.update(axis='columns',field='Range',scale_words=True,sum_of={'Route':['East','West']})
        self.a.update(headers=['Name','West','East'],rows=[['Range','0.006 thousand','2']])
        r=self.row()
        self.assertEqual(r['status'],'exact')
        self.assertEqual([x['reading']['column'] for x in r['readings'][0]['terms']],[3,2])

    def test_add_first_then_convert_once(self):
        self.metric['unit']='mi'
        self.right['unit']='km'
        self.b['rows'][0][1]='8'
        self.assertEqual(self.row()['status'],'exact')

    def test_nonadditive_or_ambiguous_binding_rejected(self):
        self.left['aliases']={'Route':'North'}
        with self.assertRaisesRegex(ValueError,'CHECK_SUM_BINDINGS'):self.evaluate()
        del self.left['aliases']
        self.metric['absolute']=True
        with self.assertRaisesRegex(ValueError,'NONADDITIVE_UNIT'):self.evaluate()
        self.metric['absolute']=False
        self.left['unit']=self.metric['unit']=self.right['unit']='m/s'
        with self.assertRaisesRegex(ValueError,'NONADDITIVE_UNIT'):self.evaluate()

    def test_invalid_members_and_size_limits(self):
        for entries in [[],['A'],[{'total':'A','parts':['B'],'use':'total'}],
                        [section('North','both'),'East'],[section('A'),'East'],
                        [dict(total='Only',parts=['C','D'],use='parts',command='no')],['']]:
            self.terms[:]=entries
            with self.assertRaises(ValueError):self.evaluate()
        with self.assertRaisesRegex(ValueError,'REDUCE_SUM'):
            study_sum.terms([section('North')]+[str(i) for i in range(63)],'rows')

    def test_every_excluded_member_also_uses_the_lookup_budget(self):
        self.metric['subjects']=[str(i) for i in range(65)]
        group=[section('row '+str(i),'total') for i in range(21)]+['last']
        self.left['sum_of']={s:group for s in self.metric['subjects']}
        with self.assertRaisesRegex(ValueError,'REDUCE_STUDY'):
            study.validate(self.plan,{k:v['url'] for k,v in self.pages.items()})

    def test_group_rules_cannot_cross_columns_or_silently_change_the_layout(self):
        self.left['axis']='columns'
        with self.assertRaisesRegex(ValueError,'CHECK_SUM_GROUP'):self.evaluate()
        self.left['axis']='rows'
        self.a['rows']=[self.a['rows'][0],['other','0'],*self.a['rows'][1:]]
        result=self.row()
        self.assertEqual(result['status'],'missing')
        self.assertNotIn('spread',result)

    def test_possible_duplicate_across_result_buckets_never_reuses_a_cell(self):
        self.metric['subjects'].append('Parallel')
        self.left['sum_of']['Parallel']=['East','Total']
        with self.assertRaisesRegex(ValueError,'SAME_CELL_REUSED'):self.evaluate()

    def test_compared_total_in_a_separate_column_does_not_feed_its_own_ratio(self):
        self.ratio()
        self.a['headers'].append('TotalColumn')
        for row in self.a['rows']:row.append('10')
        self.left['relative_to'].update(subject='East',field='TotalColumn')
        self.assertEqual(self.row()['status'],'exact')

    def test_tampered_sum_or_missing_source_in_replay(self):
        for kind in ('count','include','value','coordinate','delete','parent','raw'):
            d=self.evaluate()
            sample=d['metrics'][0]['rows'][0]['readings'][0]
            terms=sample['terms']
            if kind=='count':sample['contributors']+=1
            if kind=='include':terms[0]['included']=True
            if kind=='value':sample['value']='8500'
            if kind=='coordinate':terms[2]['reading']['row']=8
            if kind=='delete':terms.pop()
            if kind=='parent':terms[2]['reading']['preceding'][0]='South'
            if kind=='raw':terms[1]['reading']['raw']='2.500'
            with self.subTest(type=kind),self.assertRaises(ValueError):packet_guard.replay(d)

    def ratio(self):
        self.left['relative_to']=dict(page='a',key='Name',field='Amount',unit='km',subject='Total')
        self.right['relative_to']=dict(page='b',key='Name',field='Amount',unit='m',subject='All')
        self.metric['unit']='%'

    def test_ratio_keeps_summands_and_separate_denominator(self):
        self.ratio()
        row=self.row()
        r=row['readings'][0]
        self.assertEqual((row['status'],r['value']),('exact','80'))
        self.assertEqual(r['part']['value'],'8')
        self.assertEqual(r['total']['row'],8)
        self.assertIn('합산 대상 4개',study_report.render(self.evaluate()).decode())
        self.left['relative_to']['subject']='East'
        with self.assertRaisesRegex(ValueError,'TOTAL_INCLUDED_AS_PART'):self.evaluate()

    def test_ratio_of_partial_readings_is_not_reported(self):
        self.ratio()
        self.a['rows'][3][1]='--'
        r=self.row()['readings'][0]
        self.assertEqual(r['status'],'missing')
        self.assertNotIn('value',r)
        self.assertIn('자료 없음',study_report.render(self.evaluate()).decode())

    def test_html_and_study_plans_show_the_calculation(self):
        self.a['rows'][6][0]=self.terms[-1]='<img src=x>'
        data=self.evaluate()
        html=study_report.render(data).decode()
        self.assertNotIn('<img',html)
        self.assertIn('&lt;img src=x&gt;',html)
        self.assertIn('제외 3개',html)
        self.assertIn('앞선 행 South → A',html)
        plans,model,_=study_templates.prepare(data)
        self.assertEqual(plans['excel']['items'][0]['value'],8000)
        self.assertIn('항목 합계',model['groups'][0]['labels'][0])
        self.assertIn('항목 합계',str(plans['notepad']))
        self.plan['word_layout']='tables'
        grid=study_templates.prepare(self.evaluate())[0]['word']
        self.assertTrue(any(x.get('table')==1 and x.get('value')=='8,000' for x in grid['items']))


if __name__=='__main__':unittest.main()

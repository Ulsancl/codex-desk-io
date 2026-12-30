"""Ratios, provenance, ambiguity and workbook shared-formula checks without a browser or Office."""
from decimal import Decimal
from pathlib import Path
import sys
import unittest
from xml.etree import ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'windows/scripts')]

from batch_formula import expanded,translate
from batch_records import Problem
from read_cached import X
import packet_guard,research_catalog,study,study_report,study_templates
from batch_formula import audit


class Fractions(unittest.TestCase):
    def setUp(self):
        def table(k,rows):
            url='https://example.org/'+k
            return (dict(schema=1,url=url,heading=k,figures=[],table=dict(headers=['종류','길이','표시 비율'],rows=rows)),
                    dict(url=url,title=k,origin=k,accessed='2026-12-25'))
        p,s=table('p',[['서쪽','250','25'],['동쪽','750','75']])
        q,t=table('q',[['전 구간','1.00000','100']])
        ref,u=table('r',[['동쪽','750','75%'],['서쪽','250','25.0%']])
        self.total=dict(page='q',key='종류',field='길이',unit='km',subject='전 구간')
        self.left=dict(page='p',key='종류',field='길이',unit='m',basis='전체 거리',relative_to=self.total)
        self.right=dict(page='r',key='종류',field='표시 비율',unit='%',basis='전체 거리')
        self.metric=dict(id='share',title='산책로 길이 비율',unit='%',subjects=['서쪽','동쪽'],
                         series=[self.left,self.right],rounding=True)
        self.pages=dict(p=p,q=q,r=ref)
        self.sources=dict(p=s,q=t,r=u)
        self.plan=dict(schema=1,title='산책로',sources=self.sources,metrics=[self.metric])

    def analyze(self):return study.analyze(self.plan,self.pages)

    def test_units_and_both_origins_are_verified(self):
        result=self.analyze()
        self.assertEqual(result['summary']['counts']['exact'],2)
        value=result['metrics'][0]['rows'][0]['readings'][0]
        self.assertEqual(value['value'],'25')
        self.assertEqual(value['total']['value'],'1000')
        self.assertEqual(value['total']['raw'],'1.00000')
        self.assertEqual(value['part']['column'],2)
        self.assertTrue(Decimal(value['lower'])<25<Decimal(value['upper']))
        self.assertEqual(packet_guard.replay(result),result)
        html=study_report.render(result).decode()
        self.assertIn('분모 [2] 1.00000 km',html)
        self.assertIn('분자 [1] 250 m',html)
        self.assertIn('계산에 쓴 위치',html)
        plans,model,lines=study_templates.prepare(result)
        self.assertEqual(plans['excel']['items'][0]['value'],25)
        self.assertEqual(model['groups'][0]['diff_label'],'첫째 − 둘째 (%p)')
        self.assertTrue(any(k=='Caption' for k,v in lines))

    def test_shared_total_means_the_results_are_related(self):
        self.sources['q']['origin']='r'
        self.assertEqual(self.analyze()['summary']['counts']['one_origin'],2)
        self.sources['q']['origin']='q'
        self.metric['series'][1]=self.left|dict(page='r')
        result=self.analyze()
        self.assertFalse(result['metrics'][0]['independent'])
        self.assertEqual(result['summary']['counts']['one_origin'],2)

    def test_output_unit_ratio(self):
        self.metric['unit']='ratio'
        result=self.analyze()
        self.assertEqual(result['summary']['counts']['exact'],2)
        self.assertEqual(result['metrics'][0]['rows'][0]['readings'][0]['value'],'0.25')

    def test_denominator_bounds(self):
        for raw,reason in [('0','invalid'),('-1','invalid'),('--','missing'),('1e2','invalid'),('0.005','invalid')]:
            with self.subTest(raw=raw):
                self.pages['q']['table']['rows'][0][1]=raw
                data=self.analyze()
                self.assertEqual(data['summary']['counts'][reason],2)
                self.assertEqual(packet_guard.replay(data),data)
                self.assertNotIn('value',data['metrics'][0]['rows'][0]['readings'][0])

    def test_missing_part_and_ambiguous_base(self):
        self.pages['q']['table']['rows']*=2
        self.assertEqual(self.analyze()['summary']['counts']['ambiguous'],2)
        self.pages['q']['table']['rows'].pop()
        self.pages['p']['table']['rows'].pop()
        self.assertEqual(self.analyze()['summary']['counts']['missing'],1)
        self.pages['p']['table']['rows'][0][1]='-250'
        self.assertEqual(self.analyze()['summary']['counts']['invalid'],1)

    def test_ratios_must_not_compare_different_bases(self):
        self.right['basis']='다른 구간'
        result=self.analyze()
        self.assertEqual(result['summary']['counts']['different_basis'],2)
        self.assertFalse(study_templates.prepare(result)[1]['groups'][0]['rows'][0]['diff'])

    def test_relative_to_cannot_hide_a_unit_mismatch(self):
        for unit in ('s','%','anything'):
            self.total['unit']=unit
            with self.assertRaisesRegex(ValueError,'INCOMPATIBLE_UNITS'):self.analyze()

    def test_subject_dependent_total_tampering_detected(self):
        data=self.analyze()
        data['metrics'][0]['rows'][1]['readings'][0]['total']['raw']='1.1'
        with self.assertRaisesRegex(ValueError,'EVIDENCE_CHANGED'):packet_guard.replay(data)
        data=self.analyze()
        data['metrics'][0]['rows'][0]['readings'][0]['value']='25.1'
        with self.assertRaisesRegex(ValueError,'EVIDENCE_CHANGED'):packet_guard.replay(data)

    def test_same_description_in_different_sections(self):
        self.pages['p']['table']['rows']=[
            ['구역 A','',''],['전체','',''],['부분','750','75'],
            ['구역 B','',''],['전체','',''],['부분','250','25']]
        self.left['aliases']={'서쪽':dict(name='부분',after='전체'),'동쪽':dict(name='부분',after=['구역 A','전체'])}
        self.assertEqual(self.analyze()['summary']['counts']['ambiguous'],1)
        self.left['aliases']['서쪽']['after']=['구역 B','전체']
        data=self.analyze()
        self.assertEqual(data['summary']['counts']['exact'],2)
        self.assertEqual(packet_guard.replay(data),data)
        data['metrics'][0]['rows'][0]['readings'][0]['part']['preceding'][0]='구역 A'
        with self.assertRaisesRegex(ValueError,'BAD_SOURCE_POSITION'):packet_guard.replay(data)

    def test_too_many_or_empty_adjacent_anchors(self):
        for path in [[],['구역']*7,[''],[1]]:
            self.left['aliases']={'서쪽':dict(name='부분',after=path)}
            with self.assertRaises(ValueError):self.analyze()

    def test_catalog_preserves_the_denominator_only_source(self):
        from batch_records import digest
        meta=dict(sources=self.sources)
        request=dict(schema=1,evidence=digest(research_catalog.packed(meta)),title='산책로',metrics=[self.metric])
        output=research_catalog.selected(request,meta)
        self.assertEqual(set(output['sources']),{'p','q','r'})

    def test_narrow_display_and_near_zero(self):
        self.assertEqual(study_templates.display_precision(45),0)
        self.assertEqual(study_templates.display_precision(.00000001),-1)
        self.assertEqual(study_templates.display_precision(96.54),2)


class SharedFormula(unittest.TestCase):
    def sheet(self,items):
        root=ET.Element(X+'worksheet')
        for address,formula,group,ref in items:
            cell=ET.SubElement(root,X+'c',{'r':address})
            props={'t':'shared','si':group}
            if ref:props['ref']=ref
            ET.SubElement(cell,X+'f',props).text=formula
        return root

    def test_addresses_with_fixed_and_relative_components(self):
        self.assertEqual(translate('SUM($A1:B$9) + Z2 / $D$1',1,2),'SUM($A3:C$9) + AA4 / $D$1')
        self.assertEqual(translate('-(AA7+4)*0.5',-1,-3),'-(Z4+4)*0.5')
        self.assertEqual(translate('B11-C11',0,1),'B12-C12')

    def test_invalid_addresses_and_non_arithmetic_fail_closed(self):
        for expr in ('2E3','A1B2','SHEET!A1','A1+B2*','(B2','NOW()','"B2"','[Book1]B2','A1:B2'):
            with self.assertRaises(ValueError):translate(expr,1,1)
        for address,x,y in [('XFD9',1,0),('A1',-1,0),('A1048576',0,1),('Z1',0,-1)]:
            with self.assertRaisesRegex(ValueError,'BAD_SHARED_REFERENCE'):translate(address,x,y)

    def test_expansion_handles_member_order_and_verifies_cached_numbers(self):
        doc=self.sheet([('D3',None,'2',None),('D2','B2-C2','2','D2:D3')])
        result=expanded(doc)
        self.assertEqual(result,{'D3':'B3-C3','D2':'B2-C2'})
        formulas={k:(v,'n','2') for k,v in result.items()}
        numbers=dict(B2=Decimal(3),C2=Decimal(1),B3=Decimal(7),C3=Decimal(5))
        self.assertEqual(audit(formulas,numbers,Problem)['checked'],2)
        formulas['D3']=('B3-C3','n','3')
        with self.assertRaisesRegex(Problem,'FORMULA_CACHE_MISMATCH'):audit(formulas,numbers,Problem)

    def test_range_shape_anchor_and_id_must_agree(self):
        head=('D2','B2-C2','4','D2:D3')
        follower=('D3',None,'4',None)
        for rows in [[head],[follower],[head,head],[head,('D4',None,'4',None)],
                     [head,('D3',None,'5',None)],[head,('D3','B3-C3','4',None)],
                     [head,('D3','B3-C3','4','D2:D3')],[('D2','B2-C2','4','A1:XFD1048576')],
                     [('D2','B2-C2','-1','D2:D3'),follower]]:
            with self.assertRaises(ValueError):expanded(self.sheet(rows))

if __name__=='__main__':unittest.main()

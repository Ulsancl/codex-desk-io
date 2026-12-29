"""Reconciliation tests use fictional sources. No web requests or Office process."""
from copy import deepcopy
import json
from pathlib import Path
import random
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'skills/jarvis-io/scripts'))
import evidence as ev


def fixture():
    return ev.decode((ROOT/'examples/evidence.json').read_bytes())


def results(plan):
    return {tuple(r['key']):r for r in ev.reconcile(plan)['rows']}


def document(a='0',b='0'):
    plan=fixture()
    plan.pop('expected')
    plan['sources'][0]['table']['rows']=[['새벽','0',a]]
    plan['sources'][1]['table']['rows']=[[b,'새벽']]
    return plan


class Evidence(unittest.TestCase):
    def test_public_example_distinguishes_valid_but_incomparable_measurements(self):
        plan=ev.load_request(ROOT/'examples/observation-scopes.json')
        evidence=ev.reconcile(plan)
        self.assertEqual(evidence['summary']['counts']['incompatible'],1)
        first=evidence['rows'][0]
        self.assertNotIn('partial',first['issues'])
        self.assertNotIn('different',first['issues'])
        self.assertIsNone(first['agreedValue'])
        self.assertEqual([v[0]['row'] for v in first['samples']],[86,112,None])
        self.assertEqual([s['reasons'] for s in evidence['sources']],[[],['basis'],['basis']])

    def test_edition_cutoff_not_access_or_observation_date(self):
        p=document()
        p.update(as_of='2026-04-05',basis='program count')
        for src in p['sources']:src.update(basis='program count',version_date='2026-04-05')
        self.assertEqual(ev.reconcile(p)['rows'][0]['status'],'agree')
        p['sources'][1]['version_date']='2026-04-06'
        self.assertEqual(ev.reconcile(p)['sources'][1]['reasons'],['newer_version'])
        del p['sources'][1]['version_date']
        self.assertEqual(ev.reconcile(p)['sources'][1]['reasons'],['undated'])
        del p['sources'][1]['basis']
        self.assertEqual(ev.reconcile(p)['sources'][1]['reasons'],['basis','undated'])
        p['sources'][1]['version_date']='2026-05-01'
        with self.assertRaisesRegex(ValueError,'VERSION_AFTER_ACCESS'):ev.reconcile(p)
        for value in ('2026-02-30','2025-13-01','20261229',None):
            with self.assertRaisesRegex(ValueError,'BAD_VERSION_DATE'):ev.reconcile(p|dict(as_of=value))

    def test_source_lines_are_exact_and_cannot_duplicate_or_forge_locations(self):
        p=fixture()
        for values in ([1,2,3,4,4],[True,2,3,4,5],[2],['one',2,3,4,5],None):
            p['sources'][0]['source_rows']=values
            with self.assertRaises(ValueError):ev.reconcile(p)
        p['sources'][0].update(source_rows=[1,2,3,4,5],local=dict(
            sha256='1'*64,first_row=81,format='xlsx',formula_count=0))
        with self.assertRaisesRegex(ValueError,'BAD_SOURCE_ROWS'):ev.reconcile(p)

    def test_browser_matrix_to_offline_evidence(self):
        # Feed the actual JS output across the UTF-8 boundary, without network access.
        code="""
import {makeJarvisGrid} from './skills/jarvis-io/web/scripts/public-table.mjs';
const cell=(text,rs=null,cs=null,scope=null)=>({text,rs,cs,scope,kind:scope?'TH':'TD'});
const row=(...cells)=>({cells,section:'TBODY',group:0});
const grid=makeJarvisGrid([
  row(cell('과정','2',null,'col'),cell('오전',null,'2','colgroup'),cell('오후',null,'2','colgroup')),
  row(...['신청','등록','신청','등록'].map(x=>cell(x,null,null,'col'))),
  row(cell('새벽',null,null,'row'),cell('30'),cell('20'),cell('18'),cell('0'))],2);
console.log(JSON.stringify({caption:'등록',...grid}));
"""
        data=subprocess.run(['node','--input-type=module','-'],input=code.encode('utf8'),cwd=ROOT,
                            check=True,timeout=5,capture_output=True)
        p=document()
        a=p['sources'][0]
        a.update(table=ev.decode(data.stdout),value={'index':4,'path':['오후','등록']})
        row=ev.reconcile(p)['rows'][0]
        self.assertEqual(row['agreedValue'],'0')
        self.assertEqual(row['samples'][0][0]['row'],3)
        a['value']['index']=2
        with self.assertRaisesRegex(ValueError,'HEADER_CHANGED'):ev.reconcile(p)

    def test_example_keyed_not_positional_and_missing_not_zero(self):
        out=ev.reconcile(fixture())
        self.assertEqual(out['summary']['keys'],5)
        self.assertEqual(out['summary']['review'],2)
        self.assertEqual([r['status'] for r in out['rows']],['agree','different','agree','partial','agree'])
        self.assertEqual([r['agreedValue'] for r in out['rows']],['32',None,'0',None,'29'])
        self.assertEqual(out['rows'][0]['samples'][1][0]['row'],3)
        self.assertEqual(out['rows'][3]['samples'][1][0]['raw'],'미집계')

    def test_decimal_exact_not_binary_or_rounded(self):
        for a,b,expected in [('0004','4.00','4'),('−0','+0.000','0'),
                ('123,456,789,012,345,678.00001','123456789012345678.0000100','123456789012345678.00001'),
                ('−4.553','-4.5530','-4.553')]:
            row=ev.reconcile(document(a,b))['rows'][0]
            self.assertEqual(row['status'],'agree')
            self.assertEqual(row['agreedValue'],expected)
            self.assertEqual(row['samples'][0][0]['raw'],a)
        row=ev.reconcile(document('123456789012345678.001','123456789012345678.002'))['rows'][0]
        self.assertEqual(row['status'],'different')
        self.assertIsNone(row['agreedValue'])
        for value in ['1,,2','0.5%','2,5','(.5)','3e2','=SUM(A1:A3)','@SUM(C1)','+1+2',
                      '₩500','O','-','1．0','53 000','NaN','Infinity','1,20','1,234.','1'*29]:
            self.assertEqual(ev.reconcile(document(value,'520'))['rows'][0]['status'],'invalid')
        p=document('5%','5.00')
        p['unit']='%'
        for source in p['sources']:source['unit']='%'
        self.assertEqual(ev.reconcile(p)['rows'][0]['agreedValue'],'5')

    def test_missing_duplicate_unexpected_and_unknown_keys(self):
        p=document('','')
        self.assertEqual(ev.reconcile(p)['rows'][0]['status'],'missing')
        p=document()
        p['expected']=[['일출']]
        out=ev.reconcile(p)
        self.assertEqual([x['status'] for x in out['rows']],['missing','unexpected'])
        p=document('2','2')
        p['sources'][0]['table']['rows'].append(['새벽','0','3'])
        row=ev.reconcile(p)['rows'][0]
        self.assertEqual(row['status'],'duplicate')
        self.assertIn('different',row['issues'])
        self.assertEqual(len(row['samples'][0]),2)
        self.assertIsNone(row['agreedValue'])
        for code in ['0','0.00','-0']:
            p['sources'][0]['missing']=[code]
            with self.assertRaisesRegex(ValueError,'ZERO_IS_DATA'):ev.reconcile(p)

    def test_no_independent_vote_for_same_url_syndication_or_alias_chain(self):
        p=document()
        a,b=p['sources']
        b['url']=a['url']+'#other'
        self.assertEqual(ev.reconcile(p)['rows'][0]['status'],'single_origin')
        c=deepcopy(b)
        c.update(id='third',url='https://example.com/page')
        p['sources'].append(c)
        self.assertEqual(ev.reconcile(p)['rows'][0]['origins'],1)
        d=deepcopy(c)
        d.update(id='fourth',origin='other',url='https://example.org/independent')
        p['sources'].append(d)
        self.assertEqual(ev.reconcile(p)['rows'][0]['status'],'agree')
        d['id']=b['id']
        with self.assertRaisesRegex(ValueError,'DUPLICATE_SOURCE'):ev.reconcile(p)

    def test_units_and_explicit_scale_period_and_conversion(self):
        p=document('1.049','1049')
        a=p['sources'][0]
        a['unit']='천 명'
        self.assertEqual(ev.reconcile(p)['rows'][0]['status'],'incompatible')
        a.update(power=3)
        with self.assertRaisesRegex(ValueError,'CHECK_CONVERSION'):ev.reconcile(p)
        a.update(conversion='천 명을 명으로 환산')
        self.assertEqual(ev.reconcile(p)['rows'][0]['agreedValue'],'1049')
        a['period']='2025년 봄 학기'
        self.assertEqual(ev.reconcile(p)['rows'][0]['status'],'incompatible')
        a['power']=True
        with self.assertRaisesRegex(ValueError,'BAD_POWER'):ev.reconcile(p)

    def test_csv_and_tsv_preserve_quoted_thousands_and_header_checks(self):
        p=document('12,444','12444')
        a=p['sources'][0]
        a['table']={'delimiter':',','delimited':'\ufeff과정,신청,등록\r\n새벽,99000,"12,444"\r\n'}
        self.assertEqual(ev.reconcile(p)['rows'][0]['agreedValue'],'12444')
        a['table']={'delimiter':'\t','delimited':'과정\t신청\t등록\n새벽\t50000\t12,444'}
        self.assertEqual(ev.reconcile(p)['rows'][0]['agreedValue'],'12444')
        a['value']['path']=['신청']
        with self.assertRaisesRegex(ValueError,'HEADER_CHANGED'):ev.reconcile(p)
        a['table']['delimited']='과정\t신청\t등록\n"open'
        with self.assertRaisesRegex(ValueError,'BAD_DELIMITED'):ev.reconcile(p)

    def test_hierarchical_browser_headers_distinguish_identical_leaves_and_footers(self):
        p=document('21','21')
        a=p['sources'][0]
        cells={'columns':[['과정'],['동부','등록'],['서부','등록']],
               'spans':[[0,0,2,1]],'caption':'내역',
               'data':[dict(index=2,section='TBODY',values=['새벽','9','21'],rowHeaders=['새벽']),
                       dict(index=3,section='TFOOT',values=['합계','9','21'],rowHeaders=[])]}
        a['table']=cells
        a['value']['path']=['서부','등록']
        out=ev.reconcile(p)
        self.assertEqual(out['summary']['keys'],1)
        self.assertEqual(out['sources'][0]['footerRows'],1)
        self.assertEqual(out['rows'][0]['agreedValue'],'21')
        a['value']['path']=['동부','등록']
        with self.assertRaisesRegex(ValueError,'HEADER_CHANGED'):ev.reconcile(p)

    def test_two_dimensional_keys_only_carry_trusted_row_header_context(self):
        p=document()
        p['dimensions']=['구역','과정']
        for s in p['sources']:
            s['table']={'columns':[['구역'],['과정'],['등록']],'spans':[[1,0,2,1]],
                'data':[dict(index=1,section='TBODY',values=['동','새벽','10'],rowHeaders=['동','새벽']),
                        dict(index=2,section='TBODY',values=[None,'오전','32'],rowHeaders=['동','오전'])]}
            s['keys']=[{'index':0,'path':['구역']},{'index':1,'path':['과정']}]
            s['value']={'index':2,'path':['등록']}
        self.assertEqual(results(p)['동','오전']['agreedValue'],'32')
        a=p['sources'][0]['table']
        a['data'][1]['rowHeaders']=['오전']
        with self.assertRaisesRegex(ValueError,'AMBIGUOUS_MERGED_KEY'):ev.reconcile(p)
        a['data'][1]['rowHeaders']=['동','오전']
        a['spans'].append([1,2,2,1])
        a['data'][1]['values'][2]=None
        self.assertTrue(all(r['status']=='invalid' for r in results(p).values()))
        a['spans'].pop()
        with self.assertRaisesRegex(ValueError,'MISSING_MERGE_ORIGIN'):ev.reconcile(p)

    def test_limits_invalid_metadata_and_links(self):
        for url in ['javascript:alert(1)','https://name@place.org/data','https://example.org/p?session=123',
                    'https://127.0.0.1/report','file:///abc','https://example.org/%2e%2e/x',
                    'https://host.local/','https://example.org/a%0Ab','https://x.org\\bad']:
            with self.assertRaises(ValueError):ev.link(url)
        p=document()
        for key,value in [('accessed','2025-02-29'),('url','not a url'),('id','foo bar'),
                          ('title','abc\u200e'),('keys',[]),('power','3')]:
            changed=deepcopy(p);changed['sources'][0][key]=value
            with self.assertRaises(ValueError):ev.reconcile(changed)
        for value in [None,5.6,True,{},['1']]:
            with self.assertRaises(ValueError):ev.reconcile(document(value,'1'))

    def test_random_order_differential_for_1000_keys(self):
        plan=document()
        src,dst=plan['sources']
        rng=random.Random(3157)
        a={str(n).zfill(5):str(rng.randrange(100000)) for n in range(1000)}
        b={k:v for i,(k,v) in enumerate(a.items()) if i%11}
        for i,k in enumerate(b):
            if i%7==0:b[k]=str(int(b[k])+1)
        src['table']['rows']=[[k,'0',v] for k,v in a.items()]
        dst['table']['rows']=[[v,k] for k,v in b.items()]
        rng.shuffle(src['table']['rows']);rng.shuffle(dst['table']['rows'])
        out=results(plan)
        self.assertEqual(len(out),1000)
        for k,v in a.items():
            expected='partial' if k not in b else 'different' if b[k]!=v else 'agree'
            self.assertEqual(out[k,]['status'],expected)

    def test_command_summary_and_redacted_errors(self):
        def run(data):
            return subprocess.run([sys.executable,'-I','-B',ev.__file__,'-'],input=data,capture_output=True,
                                  timeout=5,check=False)
        result=run(ev.encode(fixture()))
        self.assertEqual(json.loads(result.stdout)['review'],2)
        self.assertNotIn(b'example.org',result.stdout)
        bad=run(b'{"title":"private","title":"not printed"}')
        self.assertNotEqual(bad.returncode,0)
        self.assertEqual(json.loads(bad.stderr),{'error':'DUPLICATE_FIELDS'})
        self.assertEqual(bad.stdout,b'')


if __name__=='__main__':unittest.main()

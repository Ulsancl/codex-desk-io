"""Only supported, bounded arithmetic is independently checked."""
from decimal import Decimal
from pathlib import Path
import sys
import unittest
from zipfile import ZipFile
from io import BytesIO

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/scripts'),str(Path(__file__).parent)]
from batch_formula import audit,Formula,Unsupported
from batch_records import compare,Plan,snapshot,Problem
from test_grid_check import FIRST,NS,mock_archive


def archive(second='3',direct='0.017'):
    raw=mock_archive()
    out=BytesIO()
    with ZipFile(BytesIO(raw)) as old,ZipFile(out,'w') as new:
        for path in old.namelist():
            b=old.read(path)
            if path==FIRST:
                b=b.replace(b'<c r="G4" t="s"><v>999</v></c>',b'')
                b=b.replace(b'<v>3</v>',('<v>'+second+'</v>').encode())
                b=b.replace(b'<v>0.017</v>',('<v>'+direct+'</v>').encode())
            new.writestr(path,b)
    return out.getvalue()


class ArithmeticAudit(unittest.TestCase):
    def test_arithmetic_and_sum(self):
        values={'C3':Decimal(7),'D3':Decimal(2),'C4':'label','D4':Decimal(16)}
        cases={'C3-D3*2':3,'(C3-$D$3)*2':10,'SUM($C3:D$4)/5':5,'C3/-.5':-14,
               '2+-D3':0,'(C3+D3)/(3+0)':3}
        for formula,expected in cases.items():
            self.assertEqual(Formula(formula,values,[40]).compute(),expected)

    def test_limits_and_external_references(self):
        for expr in ['=1+2','A1%','1;2','SUM(A1:XFD9000)','INDIRECT("A2")','[other.xlsx]Sheet!B7',
                     'POWER(2,999999)','C3+D3 trailing','1+'*80+'1','2**3','SUM(A2:A1)']:
            with self.assertRaises((ValueError,ArithmeticError)):Formula(expr,{},[50]).compute()

    def test_reject_mismatched_numeric_cache(self):
        scope=Plan.parse(dict(schema=1,app='excel',sheet='표',items=[dict(cell='F3',value=.017)]))
        original=snapshot(scope,archive())
        formulas={}
        self.assertEqual(1,compare(scope,archive(),original,minimum=1,formula_report=formulas))
        self.assertEqual(formulas,dict(checked=1,unsupported=0,no_cache=1))
        with self.assertRaisesRegex(Problem,'FORMULA_CACHE_MISMATCH') as result:
            compare(scope,archive(second='123'),original,minimum=1,formula_report={})
        self.assertEqual(result.exception.position,'E3')
        with self.assertRaisesRegex(Problem,'VALUE_CONFLICT') as result:
            compare(scope,archive(second='123',direct='0.018'),original,minimum=1,formula_report={})
        self.assertEqual(result.exception.position,'F3')

    def test_unsupported_and_error_caches_are_not_passes(self):
        info=audit({'C1':('A1*B1','n','4'),'A1':('A2','n',None),
                    'B1':('AVERAGE(A2:B2)','n','5')},{'A1':None,'B1':None},Problem)
        self.assertEqual(info,dict(checked=0,unsupported=2,no_cache=1))
        with self.assertRaisesRegex(Problem,'FORMULA_ERROR'):audit({'A2':('1/0','e','#DIV/0!')},{},Problem)

    def test_recompute_nested_formulas_without_trusting_cache_or_order(self):
        expressions={'C3':('B3-A3','n','1'),'A3':('SUM(A1:A2)','n','7'),
                     'B3':('SUM(B1:B2)','n','8'),'D4':('SUM(A3:C3)','n','16')}
        nums={'A1':Decimal(3),'A2':Decimal(4),'B1':Decimal(2),'B2':Decimal(6)}
        self.assertEqual(audit(expressions,nums,Problem)['checked'],4)
        expressions['A3']=('SUM(A1:A2)','n','17')
        with self.assertRaisesRegex(Problem,'FORMULA_CACHE_MISMATCH') as exception:
            audit(expressions,nums,Problem)
        self.assertEqual(exception.exception.position,'A3')

    def test_circular_and_deep_chains_are_bounded(self):
        refs={'A1':('B1','n','1'),'B1':('A1','n','1'),'D1':('SUM(C1:D1)','n','1')}
        self.assertEqual(audit(refs,{},Problem)['unsupported'],3)
        deep={f'C{n}':(f'C{n+1}','n','0') for n in range(1,43)}
        self.assertGreater(audit(deep,{},Problem)['unsupported'],0)

    def test_first_gap_is_reported_without_values(self):
        scope=Plan.parse(dict(schema=1,app='notepad',items=[dict(line=1,value='one'),
                          dict(line=2,value='two'),dict(line=3,value='three')]))
        for raw,where in [(b'one\n\nthree',2),(b'one\nother\nthree',2),(b'one\ntwo',3)]:
            with self.assertRaises(Problem) as info:compare(scope,raw,snapshot(scope,b'\n\n'),minimum=3)
            self.assertEqual(info.exception.position,where)
            self.assertNotIn('other',str(info.exception))

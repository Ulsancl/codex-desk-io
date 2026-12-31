"""Limited local recomputation of numeric results. No workbook macros, Excel or network."""
from decimal import Decimal as D
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'skills/jarvis-io/scripts'),str(ROOT/'tests')]
from batch_formula import Formula,Unsupported,audit,audit_book,rounded,translate
from batch_records import Problem,fixed_number


class NumericFunctions(unittest.TestCase):
    def solve(self,expr,source=None,limit=512):
        return Formula(expr,source or {},[limit]).compute()

    def test_ranges_count_zero_and_ignore_blanks_text_and_booleans(self):
        values=dict(A1=D(0),A2=D(-3),A3=D(6),A4='0009',A6=False,A7=True)
        expected={'COUNT':3,'MAX':6,'MIN':-3,'AVERAGE':1,'SUM':3}
        for fn,v in expected.items():
            with self.subTest(fn=fn):self.assertEqual(self.solve(fn+'($A$1:A7)',values),v)
        self.assertEqual(self.solve('MIN(B1:C3)',dict(B3=D(42))),42)
        self.assertEqual(self.solve('MAX(B1:C3)',dict(B2=D(-1))),-1)

    def test_empty_data_is_not_an_average_of_zero(self):
        for fn in ('MIN','MAX','COUNT','SUM'):
            self.assertEqual(self.solve(fn+'(A1:B2)',dict(B1='text')),0)
        with self.assertRaises(Unsupported):self.solve('AVERAGE(A1:B2)',dict(A1='2',B2=False))
        with self.assertRaises(Unsupported):self.solve('AVERAGE(A1:B2)',dict(A1=D(2),B2=None))

    def test_mixed_elements_and_reference_precedence(self):
        values=dict(B1=D('2.5'),C1=D(2),B2=D(5),C2=D('3.5'))
        self.assertEqual(self.solve('round(average(B1:C2), 1)',values),3.3)
        self.assertEqual(self.solve('ABS(C1-B2)+4*COUNT(B1:C2)',values),19)
        self.assertEqual(self.solve('MAX(B1:C2)-MIN(B1:C2)',values),3)
        self.assertEqual(self.solve('ROUND((SUM(B1:C2)+1)/4,0)',values),4)
        self.assertEqual(self.solve('ROUND(ABS(-2.15),+1)',values),2.2)
        self.assertEqual(self.solve('ABS(-ROUND(-2.15,1))',values),2.2)
        self.assertEqual(self.solve('ROUND(ROUND(1.475,2), 1)'),1.5)

    def test_half_away_from_zero_and_fixed_scale(self):
        for x,p,y in [('2.15',1,2.2),('-2.15',1,-2.2),('2.149',1,2.1),
                      ('1.005',2,1.01),('-1.475',2,-1.48),('125',-1,130),('-125',-1,-130),
                      ('0',12,0),('1',-12,0),('999.999',2,1000)]:
            self.assertEqual(self.solve(f'ROUND({x},{p})'),y)
        for x,p in [(float('inf'),0),(float('nan'),1),(1e15,0),(1.,13),
                    (1.0049999999999997,2)]:
            with self.assertRaises(Unsupported):rounded(x,p)

    def test_unrecognized_arguments_and_invalid_operators_are_never_run(self):
        for exp in ('ROUND(1,13)','ROUND(1,-13)','ROUND(1,+ 4)','ROUND(A1,A2)','ABS(A2,3)',
                    'ROUND(1.25)','ROUND(1.25,1,2)','(A1,2)','ABS()','SUM(A1:A512,1)',
                    'ROUND(A1:A3,0)','AVERAGE(A1;B2)','MAX(A1:B2)+UNKNOWN(A1)','MAX(A1:B2),1)',
                    'COUNT(A1:A513)','MIN(B2:A1)','MIN(XFE1:XFE2)','INDIRECT(A1)','A1%','A1&"x"',
                    '2E3+ABS(A1)','ROUND(1,00000)','ROUND(-1,-1.0)','ABS(ROUND(2,0)'):
            with self.subTest(expr=exp),self.assertRaises((ValueError,ArithmeticError)):self.solve(exp)

    def test_bounded_range_effort_includes_empty_and_cached_cells(self):
        self.assertEqual(self.solve('COUNT(A1:A512)',limit=512),0)
        with self.assertRaises(Unsupported):self.solve('COUNT(A1:A512)',limit=511)
        with self.assertRaises(Unsupported):self.solve('MAX(A1:A5)+COUNT(A1:A5)',limit=9)
        with self.assertRaises(Unsupported):self.solve('ABS('*65+'1'+')'*65)

    def test_a_reused_range_is_charged_and_only_complete_results_are_kept(self):
        memo={}
        remaining=[7]
        values=dict(A1=D(0),A2='label',A3=D(6))
        self.assertEqual(Formula('COUNT(A1:A4)',values,remaining,ranges=memo).compute(),2)
        self.assertEqual(remaining,[3])
        self.assertEqual(len(memo),1)
        with self.assertRaises(Unsupported):
            Formula('MAX($A$1:$A$4)',values,remaining,ranges=memo).compute()
        self.assertEqual(Formula('AVERAGE(A1:A4)',values,[4],ranges=memo).compute(),3)
        bad={}
        with self.assertRaises(Unsupported):
            Formula('MIN(A1:A4)',dict(A1=D(2),A3=None),[4],ranges=bad).compute()
        self.assertFalse(bad)

    def test_ranges_are_never_shared_across_sheets_or_later_rechecks(self):
        left={'D1':('MIN(A1:B1)','n','3'),'E1':('MAX(A1:B1)','n','8')}
        right={'D1':('MIN(A1:B1)','n','5'),'E1':('MAX(A1:B1)','n','9')}
        values={'A1':D(8),'B1':D(3)}
        pairs=[('left',left,values),('right',right,{'A1':D(9),'B1':D(5)})]
        self.assertEqual(audit_book(pairs,Problem)['checked'],4)
        values['B1']=D(4)
        with self.assertRaisesRegex(Problem,'FORMULA_CACHE_MISMATCH') as e:audit_book(pairs,Problem)
        self.assertEqual(e.exception.position,'1!D1')

    def test_shared_rounding_boundaries_are_syntactic_and_exact(self):
        self.assertEqual(translate("ROUND(AVERAGE(A1:$B$3), 1)",2,1),'ROUND(AVERAGE(C2:$B$3), 1)')
        for exp in ['ROUND(A1,13)','ABS(A1,2)','ROUND(A1,1,2)','ROUND((A1,2))','ABS(A1']:
            with self.assertRaisesRegex(ValueError,'UNSUPPORTED_SHARED_FORMULA'):
                translate(exp,2,1)

    def test_header_with_coordinate_like_text_stays_unchanged(self):
        self.assertEqual(translate("MIN('A15 + B7'!$A$1:F2)",1,2,allow_sheets=True),
                         "MIN('A15 + B7'!$A$1:G4)")
        with self.assertRaisesRegex(ValueError,'UNSUPPORTED_SHARED_FORMULA'):
            translate("MAX('A15/B7'!$A$1:F2)",0,0,allow_sheets=True)

    def test_shared_references_shift_only_the_coordinates(self):
        for fn in ('COUNT','SUM','AVERAGE','MIN','MAX'):
            s=f"ROUND({fn}('A1, O''Brien'!$A1:C$8)+ABS(B2),-2)"
            self.assertEqual(translate(s,2,3,allow_sheets=True),
                f"ROUND({fn}('A1, O''Brien'!$A4:E$8)+ABS(D5),-2)")
        self.assertEqual(translate('ROUND((B3+C3)/2, 1)',2,7),'ROUND((D10+E10)/2, 1)')
        self.assertEqual(translate('ABS(ROUND(-1.25,1))',1,1),'ABS(ROUND(-1.25,1))')
        for expr in ('ROUND(2)','ROUND(2,B3)','ABS(1,2)','(A1,1)','A1 ROUND(A2,3)',
                     'MAX(A1:A3)MIN(B2:B4)','2E3+1','SUM(A1:B2,)','[old.xlsx]X!A1'):
            with self.assertRaises(ValueError):translate(expr,1,1,allow_sheets=True)

    def test_new_functions_can_depend_on_verified_numeric_results(self):
        data=dict(A1=D(1),A2=D(3),A4='text',A5=D(0))
        f={'B1':('AVERAGE(A1:A2)','n','2'),'B2':('MAX(A1:A5)','n','3'),
           'C1':('ROUND(AVERAGE(B1:B2),0)','n','3'),'C2':('COUNT(A1:A5)','n','3'),
           'C3':('ABS(B1-B2)','n','1'),'C4':('MIN(A1:A5)','n','0')}
        self.assertEqual(audit(f,data,Problem),dict(checked=6,unsupported=0,no_cache=0))
        for addr,(expr,kind,_) in f.items():
            with self.subTest(addr=addr),self.assertRaises(Problem) as caught:
                audit(f|{addr:(expr,kind,'808')},data,Problem)
            self.assertEqual(caught.exception.position,addr)
            self.assertEqual(str(caught.exception),'FORMULA_CACHE_MISMATCH')

    def test_only_declared_sheets_and_no_external_references(self):
        f={'A1':("ROUND(AVERAGE('표 2'!A1:B3),1)",'n','2.3'),
           'A2':("COUNT('표 2'!A1:B3)",'n','2'),'A3':("MIN('미선택'!B1:B3)",'n','1'),
           'A4':("MAX('[book.xlsx]표 2'!B1:B2)",'n','2')}
        value=audit_book([('summary',f,{}),('표 2',{},dict(A1=D(0),B1=D('4.5'),B2='9'))],Problem)
        self.assertEqual(value,dict(checked=2,unsupported=2,no_cache=0))

    def test_bad_cache_cannot_masquerade_as_a_number(self):
        for raw in ['1_2','NaN','Infinity',' 12','-Infinity','1200e-999999']:
            with self.assertRaisesRegex(Problem,'FORMULA_CACHE_MISMATCH'):
                audit({'B1':('ABS(-12)','n',raw)},{},Problem)
        self.assertEqual(audit({'B1':('ABS(-12)','n','1.2E+1')},{},Problem)['checked'],1)

    def test_circular_aggregates_stay_unverified(self):
        f={'A1':('AVERAGE(A1:B1)','n','1'),'B1':('ROUND(A1,1)','n','1')}
        self.assertEqual(audit(f,{},Problem),dict(checked=0,unsupported=2,no_cache=0))

    def test_fixed_numbers_allow_only_excel_roundtrip_spelling(self):
        for raw in ['2.2','-2.2','0.9654','0.12','-0.002','1.7','1378.25','10.22','-125']:
            canonical=D(raw)
            self.assertEqual(fixed_number(canonical),fixed_number(D(format(float(canonical),'.17g'))))
        for bad in ('2.2000000000000001','2.2000000000000003','2.2000000000000006',
                    '2.200000000000000000000000000001','2.2000000000001'):
            self.assertNotEqual(fixed_number(D('2.2')),fixed_number(D(bad)))
        self.assertNotEqual(fixed_number(D('9007199254740992')),fixed_number(D('9007199254740993')))


if __name__=='__main__':unittest.main()

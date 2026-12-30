"""Multi-sheet plans, exact location boundaries and arithmetic. No real UI."""
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows/scripts'),str(ROOT/'tests')]
from batch_records import Item,Plan,Problem,compare,snapshot
from batch_formula import audit_book,translate
from batch_store import Input
from excel_runs import checked,runs,Run
from jarvis_mcp import Session
from local_files import encode
from test_read_cached import NS,LINKS,RELS,TYPES
import read_cached as wb


def definition():
    return dict(schema=2,app='excel',checkpoint_every=3,
                sheets=[dict(name='요약',items=[dict(cell='A1',value=11),dict(cell='B1',value='01')]),
                        dict(name='두 번째',items=[dict(cell='A1',value=17),dict(cell='B1',value='02')])])


def template(count=0,*,active=0,hidden='',duplicate=False,tabs=False,more='',second='17',
             formula="'두 번째'!A1+A1",expected='28',other='미사용'):
    buf=BytesIO()
    with ZipFile(buf,'w') as z:
        z.writestr(TYPES,'<Types/>')
        z.writestr('xl/workbook.xml',f'<workbook xmlns="{NS}" xmlns:r="{RELS}">'
                   f'<bookViews><workbookView activeTab="{active}"/></bookViews><sheets>'
                   '<sheet name="요약" r:id="rId1"/><sheet name="두 번째" r:id="rId2" '+hidden+'/>'
                   '<sheet name="기타" r:id="rId3"/></sheets></workbook>')
        z.writestr(LINKS,'<Relationships xmlns="'+wb.P[1:-1]+'">'+''.join(
            f'<Relationship Id="rId{i}" Type="{RELS}/worksheet" Target="worksheets/test{1 if i==2 and duplicate else i}.xml"/>'
            for i in (1,2,3))+'</Relationships>')
        for n in (1,2,3):
            xml=f'<worksheet xmlns="{NS}">'
            if n==2 and tabs:xml+='<sheetViews><sheetView tabSelected="1"/></sheetViews>'
            xml+='<sheetData><row r="1">'
            if n==3:xml+='<c r="A1" t="str"><v>'+other+'</v></c>'
            elif n<=2:
                if count>(n-1)*2:xml+='<c r="A1"><v>'+('11' if n==1 else second)+'</v></c>'
                if count>=(n*2):xml+=f'<c r="B1" t="str"><v>0{n}</v></c>'
                if n==1:xml+=f'<c r="C1"><f>{formula}</f><v>{expected}</v></c>'
                if n==2:xml+='<c r="C1"><f>A1*2</f><v>34</v></c>'
            xml+='</row></sheetData>'
            if n==2:xml+=more
            z.writestr(f'xl/worksheets/test{n}.xml',xml+'</worksheet>')
    return buf.getvalue()


class MultiSheet(unittest.TestCase):
    def setUp(self):
        self.raw=definition()
        self.plan=Plan.parse(self.raw)
        self.base=snapshot(self.plan,template())

    def test_same_address_on_two_sheets_and_a_shared_save_boundary(self):
        self.assertEqual(self.plan.dimensions(),dict(sheet_count=2,sheet_positions=[2,2]))
        for n in range(5):
            self.assertEqual(compare(self.plan,template(n),self.base,minimum=n,maximum=n),n)
        formulas={}
        self.assertEqual(compare(self.plan,template(4),self.base,formula_report=formulas),4)
        self.assertEqual(formulas,dict(checked=2,no_cache=0,unsupported=0))

    def test_second_sheet_conflict_identifies_ordinal_without_sheet_names(self):
        with self.assertRaisesRegex(Problem,'VALUE_CONFLICT') as caught:
            compare(self.plan,template(4,second='117'),self.base,minimum=4)
        self.assertEqual(caught.exception.position,'2!A1')
        with self.assertRaisesRegex(Problem,'UNEXPECTED_SAVE_BOUNDARY') as gap:
            compare(self.plan,template(3),self.base,minimum=4)
        self.assertEqual(gap.exception.position,'2!B1')
        with self.assertRaisesRegex(Problem,'OTHER_CONTENT_CHANGED') as edit:
            compare(self.plan,template(4,formula='A1+17'),self.base)
        self.assertEqual(edit.exception.position,'1!C1')

    def test_cross_sheet_cache_is_checked(self):
        with self.assertRaisesRegex(Problem,'FORMULA_CACHE_MISMATCH') as caught:
            compare(self.plan,template(4,expected='29'),self.base,formula_report={})
        self.assertEqual(caught.exception.position,'1!C1')

    def test_never_expands_to_unapproved_sheet_values(self):
        plan=Plan.parse(self.raw)
        formula='기타!A1'
        original=snapshot(plan,template(0,formula=formula))
        summary={}
        compare(plan,template(4,formula=formula,other='outside review'),original,formula_report=summary)
        self.assertEqual(summary,dict(checked=1,no_cache=0,unsupported=1))

    def test_hidden_protected_grouped_or_aliased_sheets(self):
        for options,code in [({'hidden':'state="veryHidden"'},'CHECK_SHEET'),
                               (dict(active=1),'FIRST_SHEET_NOT_ACTIVE'),
                               (dict(duplicate=True),'AMBIGUOUS_WORKSHEET'),
                               (dict(tabs=True),'EXCEL_GROUPED_SHEETS'),
                               (dict(more='<sheetProtection sheet="1"/>'),'PROTECTED_SHEET'),
                               (dict(more='<mergeCells><mergeCell ref="A1:B1"/></mergeCells>'),'MERGED_SELECTION')]:
            with self.subTest(options=options),self.assertRaisesRegex(ValueError,code):
                snapshot(self.plan,template(**options))

    def test_reject_duplicate_scope_names_and_invalid_shapes(self):
        data=self.raw['sheets']
        for update in [dict(app='word'),dict(schema=True),dict(checkpoint_every=0),
                       dict(sheets=data[:1]),dict(sheets=data*10),dict(sheet='mixed'),
                       dict(sheets=[data[0],data[1]|dict(name='요약')]),
                       dict(sheets=[data[0],data[1]|dict(name='x/y')]),
                       dict(sheets=[data[0],data[1]|dict(items=[])]),
                       dict(sheets=[data[0],data[1]|dict(items=[dict(cell='A1',value='=1+1')])])]:
            with self.assertRaises(ValueError):Plan.parse(self.raw|update)
        with self.assertRaisesRegex(ValueError,'DUPLICATE_WORKSHEET'):
            Plan.parse(self.raw|dict(sheets=[data[0]|dict(name='ABC'),data[1]|dict(name='abc')]))

    def test_limit_shared_by_all_sheets(self):
        records=[dict(cell=f'A{n}',value=n) for n in range(1,258)]
        sections=[dict(name=str(k),items=records[:256]) for k in (1,2)]
        self.assertEqual(len(Plan.parse(self.raw|dict(sheets=sections)).items),512)
        sections[1]['items']=records
        with self.assertRaisesRegex(ValueError,'CHECK_BATCH_LENGTH'):Plan.parse(self.raw|dict(sheets=sections))

    def test_transfer_cannot_cross_a_sheet_even_with_contiguous_addresses(self):
        items=[Item('A1',1,'sheet1'),Item('A2',2,'sheet2'),Item('A3',3,'sheet2')]
        self.assertEqual([i.address for i in runs(items)],['A1:A1','A2:A3'])
        with self.assertRaisesRegex(ValueError,'DISCONTIGUOUS_TARGETS'):
            checked(Run(tuple(items),1,1,1,3))

    def test_real_mcp_dispatch_without_launch_or_content_leak(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)
            plan=folder/'spec.json'
            src=folder/'template.xlsx'
            final=folder/'result.xlsx'
            plan.write_bytes(encode(self.raw))
            src.write_bytes(template())
            final.write_bytes(template(4))
            session=Session()
            req=dict(request=str(plan),source=str(src))
            first=session.call('document_batch',dict(req,mode='plan'))
            self.assertEqual(first['sheet_positions'],[2,2])
            response=session.call('document_batch',dict(req,mode='verify',result=str(final)))
            self.assertEqual(response['formulas']['checked'],2)
            self.assertIsNone(session.win)
            self.assertNotIn('두 번째',str(response))
            self.raw['sheets'][1]['items'][1]['value']='changed'
            plan.write_bytes(encode(self.raw))
            self.assertNotEqual(Input(plan,src).signature,first['reviewed'])


class LinkedTotals(unittest.TestCase):
    def test_quoted_name_and_fixed_reference(self):
        tabs=[('summary',{'D1':("SUM('O''Brien data'!$A$1:B1)+하천!C1",'n','10')},{}),
              ("O'Brien data",{},dict(A1=Decimal(3),B1=Decimal(5))),
              ('하천',{'C1':('D1-1','n','2')},{'D1':Decimal(3)})]
        self.assertEqual(audit_book(tabs,Problem)['checked'],2)
        self.assertEqual(translate("SUM('A1 data'!$A1:B$1)+하천!E1",1,2,allow_sheets=True),
                         "SUM('A1 data'!$A3:C$1)+하천!F3")

    def test_reference_loop_and_external_links_are_unsupported(self):
        tabs=[('A',{'D1':('B!D1','n','3'),'E1':('[Other.xlsx]Sheet1!B1','n','1')},{}),
              ('B',{'D1':('A!D1','n','3'),'D2':('Missing!A1','n','3')},{})]
        self.assertEqual(audit_book(tabs,Problem),dict(checked=0,unsupported=4,no_cache=0))

if __name__=='__main__':unittest.main()

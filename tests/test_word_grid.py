"""Word table boundaries and report generation with local OOXML fixtures. No Office startup."""
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
from docx import Document
from docx.oxml import OxmlElement

BASE=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows/scripts'),str(Path(__file__).parent)]
from batch_records import Plan,Item,Problem,snapshot,compare
from jarvis_mcp import Session
from local_files import encode
from test_study import fixture
import packet_guard,study,study_templates,study_word_tables
from word_cells import parse_position,segment
from word_grid import approved_span,rows,row_text


def save(doc):
    out=BytesIO()
    doc.save(out)
    return out.getvalue()


def blank():
    f=Document()
    f.add_paragraph('')
    t=f.add_table(rows=3,cols=3)
    for i,c in enumerate(t.rows[0].cells):c.text='표제 '+str(i+1)
    f.add_paragraph('그대로')
    f.add_paragraph('')
    f.add_table(rows=2,cols=2)
    f.add_paragraph('')
    return f


def spec():
    return dict(schema=2,app='word',checkpoint_every=4,items=[
        dict(paragraph=1,value='첫째'),dict(table=1,row=2,column=1,value='구역 A'),
        dict(table=1,row=3,column=1,value='구역 B'),dict(paragraph=3,value='표 사이'),
        dict(table=2,row=2,column=1,value='0.75%'),dict(paragraph=4,value='마지막 문단')])


def fill(doc,raw,n):
    for v in raw['items'][:n]:
        if 'paragraph' in v:doc.paragraphs[v['paragraph']-1].text=v['value']
        else:doc.tables[v['table']-1].cell(v['row']-1,v['column']-1).text=v['value']


class WordTable(unittest.TestCase):
    def setUp(self):
        self.doc=blank()
        self.raw=spec()
        self.plan=Plan.parse(self.raw)
        self.before=snapshot(self.plan,save(self.doc))

    def test_body_excludes_cells_and_tables_have_independent_positions(self):
        self.assertEqual(self.plan.dimensions(),dict(table_count=2,table_cells=3,body_paragraphs=3))
        self.assertEqual(self.before.word_layout,((1,2,1),((3,3),(2,2))))
        self.assertEqual(segment(self.before.word_layout,1),(0,1,1))
        self.assertEqual(segment(self.before.word_layout,3),(1,2,2))
        self.assertEqual(segment(self.before.word_layout,4),(2,1,1))
        for n in range(7):
            fill(self.doc,self.raw,n)
            self.assertEqual(compare(self.plan,save(self.doc),self.before,minimum=n,maximum=n),n)

    def test_header_edit_detected_outside_targets(self):
        self.doc.tables[0].cell(0,1).text='외부 변경'
        with self.assertRaisesRegex(Problem,'OTHER_CONTENT_CHANGED') as caught:
            compare(self.plan,save(self.doc),self.before)
        self.assertEqual(caught.exception.position,'T1R1C2')

    def test_repeated_cells_and_invalid_addresses(self):
        other=self.raw['items']
        with self.assertRaisesRegex(ValueError,'DUPLICATE_POSITION'):Plan.parse(self.raw|dict(items=other+other[:2]))
        for k,v in [('table',True),('row',0),('column',64),('table',65),('row',501),('column',-1),('value','a\nb')]:
            with self.subTest(k=k,v=v),self.assertRaises(ValueError):
                Plan.parse(self.raw|dict(items=[other[1]|{k:v}]))
        for pos in ('T1R1C0','T1R2C64','t1r1c1','A2','T0R2C3'):
            with self.assertRaises(ValueError):parse_position(pos)

    def test_missing_value_and_out_of_order_report_true_position(self):
        self.doc.tables[0].cell(1,0).text='구역 A'
        with self.assertRaisesRegex(Problem,'NONCONTIGUOUS_SAVE') as caught:
            compare(self.plan,save(self.doc),self.before)
        self.assertEqual(caught.exception.position,1)
        fill(self.doc,self.raw,5)
        self.doc.tables[1].cell(1,0).text='wrong'
        with self.assertRaisesRegex(Problem,'VALUE_CONFLICT') as caught:
            compare(self.plan,save(self.doc),self.before)
        self.assertEqual(caught.exception.position,'T2R2C1')

    def test_reject_merge_multiple_paragraphs_nested_tables_and_absent_coordinates(self):
        for action in ('horizontal','vertical','second','nested','field'):
            doc=blank()
            t=doc.tables[0]
            c=t.cell(1,0)
            if action=='horizontal':c.merge(t.cell(1,1))
            if action=='vertical':c.merge(t.cell(2,0))
            if action=='second':c.add_paragraph('new paragraph')
            if action=='nested':c.add_table(rows=1,cols=1)
            if action=='field':c.paragraphs[0]._p.append(OxmlElement('w:fldSimple'))
            with self.subTest(action=action),self.assertRaises(ValueError):snapshot(self.plan,save(doc))
        p=Plan.parse(self.raw|dict(items=[self.raw['items'][1]|dict(table=5)]))
        with self.assertRaisesRegex(Problem,'MISSING_WORD_POSITION'):snapshot(p,save(blank()))

    def test_row_blocks_never_include_unrequested_cells(self):
        items=[Item(f'T1R{r}C{c}',f'{r}:{c}') for r in range(2,6) for c in range(1,5)]
        mix=(Item(1,'X'),*items[1:11],*items[12:])
        blocks=list(rows(mix,((5,4),)))
        self.assertEqual([i for _,batch in blocks for i in batch],list(mix))
        self.assertEqual([k for k,_ in blocks if k],[(1,3,1,4),(1,5,1,4)])
        self.assertEqual(row_text(items[:8],4,True),'\r\x07'*10)
        self.assertEqual(row_text(items[:8],4,False).count('\r\x07'),10)
        other=items[:4]+[Item('T2R1C1','another table')]
        self.assertEqual(len(list(rows(other,((5,4),(1,2))))),2)

    def test_checkpoint_inside_a_complete_row_validates_both_sides(self):
        original=tuple(Item(f'T1R2C{c}',str(c)) for c in range(1,5))
        for first,last,empty,expected in [(0,1,False,['1','','','']),(2,4,True,['1','2','','']),
                                          (1,4,False,['1','2','3','4'])]:
            actual=approved_span(original,((2,4),),first,last,empty)
            self.assertEqual([v.value for v in actual],expected)
        self.assertEqual([v.value for v in original],['1','2','3','4'])

    def test_checkpoint_never_extends_a_sparse_or_reordered_plan(self):
        group=[Item(f'T1R2C{c}',str(c)) for c in (1,3,2,4)]
        for block in (group,group[:3],group[1:]):
            self.assertEqual(approved_span(block,((3,4),),1,2,False),(block[1],))
        with self.assertRaisesRegex(ValueError,'BAD_WORD_RANGE'):
            approved_span(group,((3,4),),0,5,False)

    def test_all_checkpoint_pairs_preserve_approved_values_and_future_blanks(self):
        source=tuple(Item(f'T1R{r}C{c}',f'값 {r},{c}') for r in range(2,10) for c in range(1,6))
        for left in range(len(source)):
            for right in range(left+1,len(source)+1):
                checked=approved_span(source,((9,5),),left,right,False)
                selected=source[left//5*5:(right+4)//5*5]
                self.assertEqual([v.position for v in checked],[v.position for v in selected])
                for i,v in enumerate(checked,left//5*5):
                    self.assertEqual(v.value,source[i].value if i<right else '')

    def test_mcp_preview_and_disk_validation_only(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            template=root/'template.docx'
            request=root/'plan.json'
            result=root/'answer.docx'
            template.write_bytes(save(self.doc))
            request.write_bytes(encode(self.raw))
            fill(self.doc,self.raw,6)
            result.write_bytes(save(self.doc))
            session=Session()
            req=dict(request=str(request),source=str(template))
            info=session.call('document_batch',dict(req,mode='plan'))
            self.assertEqual((info['body_paragraphs'],info['table_cells']),(3,3))
            reply=session.call('document_batch',dict(req,mode='verify',result=str(result)))
            self.assertEqual(reply['positions'],6)
            self.assertIsNone(session.win)

    def test_packed_table_study_links_are_recomputed(self):
        request=fixture('map')|dict(word_layout='tables')
        pages={'a':fixture('west'),'b':fixture('east')}
        data=study.analyze(request,pages)
        self.assertEqual(packet_guard.replay(data),data)
        plans,model,lines=study_templates.prepare(data)
        plan=Plan.parse(plans['word'])
        self.assertTrue(plan.word_cells)
        doc=study_templates._word(lines,model['sources'],model['word_tables'])
        packet_guard.validate(model,plan,doc)
        self.assertEqual(snapshot(plan,doc).prefix(plan),0)
        filled=Document(BytesIO(doc))
        fill(filled,plans['word'],len(plan.items))
        final=save(filled)
        self.assertEqual(compare(plan,final,snapshot(plan,doc),minimum=len(plan.items)),len(plan.items))
        packet_guard.validate(model,plan,final)
        filled.tables[0].cell(0,1).text='changed'
        with self.assertRaisesRegex(Problem,'STUDY_LABELS_CHANGED') as caught:
            packet_guard.validate(model,plan,save(filled))
        self.assertEqual(caught.exception.position,'T1R1C2')

    def test_heading_cannot_become_a_data_row_and_unknown_layout_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'BAD_WORD_LAYOUT'):
            study.analyze(fixture('map')|dict(word_layout='custom'),{'a':fixture('west'),'b':fixture('east')})
        for count in range(2,9):
            blocks=list(study_word_tables.panels(count))
            self.assertTrue(all(2<=b-a<=3 for a,b in blocks))
            self.assertEqual([k for a,b in blocks for k in range(a,b)],list(range(count)))

if __name__=='__main__':unittest.main()

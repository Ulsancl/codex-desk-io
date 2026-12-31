"""Validate the local half of a signed Chrome step or image response."""
from pathlib import Path
import io,sys
from unittest import TestCase
from unittest.mock import patch
from PIL import Image

BASE=Path(__file__).resolve().parents[1]/'skills'/'jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows'/'scripts')]
import web_session,web_steps,web_vision,jarvis_mcp

TASK={'url':'https://demo.example.org/forms'}
NAME={'kind':'fill','label':'Draft','value':'Test note'}
CHECK={'kind':'check','label':'Include chart','checked':True}


def validate(*steps):
    return web_session.validate(dict(op='explore',tasks=[dict(TASK,steps=list(steps))]))


def receipt(**changes):
    one={'number':1,'kind':'fill','verified':True,'delivery':'sent','ms':120}
    return {'complete':True,'form_confirmed':1,'receipts':[one],'review':False}|changes


class MultiStep(TestCase):
    def test_discovery_and_twelve_steps(self):
        validate(*[{'kind':'expand','label':'Group '+str(n),'section':'Section A'} for n in range(12)])
        validate(NAME,CHECK,dict(kind='choose',label='Units',option='Percent'),
                 dict(kind='radio',label='Bars'),dict(kind='toggle',label='Preview',pressed=True),
                 dict(kind='select',label='Results',ref='b'*20),dict(kind='collapse',label='Help'))
        web_session.validate(dict(op='explore',tasks=[dict(TASK,catalog=True,ocr=True,images=[1])]))

    def test_invalid_fields(self):
        for step in [NAME|dict(key='TAB'),CHECK|dict(checked=1),NAME|dict(label=''),NAME|dict(value='a@b.com'),
                    NAME|dict(value='https://example.org/'),NAME|dict(value='1234-5678'),
                    NAME|dict(value='A\nB'),NAME|dict(value='here',ref='not a reference'),
                    dict(kind='toggle',label='Series',pressed=1),dict(kind='click',label='Fallback'),
                    dict(kind='submit',label='Approve'),dict(kind='script',label='x')]:
            with self.subTest(step=step),self.assertRaises(ValueError):validate(step)

    def test_one_input_tab_and_no_mixed_mode(self):
        first=dict(TASK,steps=[NAME])
        for tasks in [[first,dict(first,url='https://example.com/')],
                      [dict(first,action={'kind':'expand','label':'x'})],
                      [dict(first,steps=[NAME]*13)],[dict(first,steps=[])],
                      [dict(first,catalog='yes')],[dict(first,ocr=True)]]:
            with self.assertRaises(ValueError):web_session.validate(dict(op='explore',tasks=tasks))

    def test_catalog_never_contains_earlier_values(self):
        field={'kind':'text','section':'Example','label':'First name','empty':False}
        web_steps.catalog(dict(items=[field],truncated=False))
        for extra in [dict(value='earlier text'),dict(secret='x'),dict(via_label=True),dict(ref='z'*20)]:
            with self.assertRaises(ValueError):web_steps.catalog(dict(items=[field|extra],truncated=False))

    def test_final_sample_count_and_order_required(self):
        ok=receipt()
        web_steps.workflow(ok,[NAME],True)
        for bad in [receipt(form_confirmed=0),receipt(form_confirmed=True),receipt(complete='1'),receipt(review=True),
                    receipt(receipts=[]),receipt(receipts=ok['receipts']*2)]:
            with self.assertRaises(ValueError):web_steps.workflow(bad,[NAME],True)
        for fields in [{'kind':'expand'},{'number':2},{'delivery':'unknown'},{'ms':-2},
                       {'verified':False},{'value':'a'},{'panel':'visible'}]:
            with self.assertRaises(ValueError):
                web_steps.workflow(receipt(receipts=[ok['receipts'][0]|fields]),[NAME],True)

    def test_partial_never_claims_all_retained(self):
        outcome=receipt(complete=False,form_confirmed=0,review=True,problem='FORM_CHANGED')
        web_steps.workflow(outcome,[NAME],True)
        with self.assertRaises(ValueError):web_steps.workflow(outcome|dict(review=False),[NAME],True)
        with self.assertRaises(ValueError):web_steps.workflow(outcome|dict(form_confirmed=1),[NAME],True)

    def test_tab_receipt_does_not_conflate_state_with_paint(self):
        item=receipt()['receipts'][0]|dict(kind='select',panel='background')
        state=receipt(receipts=[item],form_confirmed=0)
        web_steps.workflow(state,[dict(kind='select',label='Results')],True)
        with self.assertRaises(ValueError):
            web_steps.workflow(state|dict(receipts=[item|dict(panel='hidden')]),[dict(kind='select')],True)

    def test_mcp_advertises_opt_in_and_prohibits_submission(self):
        protocol=next(r for r in jarvis_mcp.TOOLS if r['name']=='chrome_explore')
        schema=protocol['inputSchema']['properties']['tasks']['items']['properties']
        self.assertEqual(schema['steps']['maxItems'],12)
        self.assertNotIn('submit',schema['steps']['items']['properties']['kind']['enum'])
        self.assertFalse(jarvis_mcp.capabilities()['chrome_explore']['submit_forms'])


class ImageQuality(TestCase):
    def test_empty_canvas_is_not_confirmed(self):
        for color in [(0,0,0,0),(0,0,0,255)]:
            im=Image.new('RGBA',(50,40),color)
            b=io.BytesIO();im.save(b,format='PNG')
            self.assertFalse(web_vision.rendered(b.getvalue()))
        im.paste('yellow',(2,2,14,14))
        b=io.BytesIO();im.save(b,format='PNG')
        self.assertTrue(web_vision.rendered(b.getvalue()))

    def test_no_spurious_agreement_for_same_number_elsewhere(self):
        a={'box':[5,5,20,8],'text':'1.30'}
        for peer in [a|dict(box=[50,5,20,8]),a|dict(text='130'),a|dict(text='1,30')]:
            self.assertEqual(web_vision.reconcile([a],[peer])['agreeing_numbers'],0)
        self.assertEqual(web_vision.reconcile([a],[a])['agreeing_numbers'],1)
        self.assertEqual(web_vision.reconcile([a,a],[a])['agreeing_numbers'],0)

    def test_numeric_recovery_needs_one_matching_whole_view(self):
        first={'text':'O.71','box':[5,8,30,14]}
        other=first|dict(text='0.71')
        for value in ['0.71',None,'071']:
            with patch.object(web_vision,'_isolate',return_value=value):
                data=web_vision.refine(web_vision.reconcile([first],[other]),[other],None)
            self.assertEqual(data['agreeing_numbers'],int(value=='0.71'))
        with patch.object(web_vision,'_isolate') as isolated:
            left=first|dict(text='0.17')
            web_vision.refine(web_vision.reconcile([left],[other]),[other],None)
            isolated.assert_not_called()

    def test_explicit_size_and_nonprintable_filters(self):
        rows=[{'words':[dict(text='valid',box=[6,9,11,9]),dict(text='secret\u200b',box=[6,9,11,9])]}]
        self.assertEqual(list(web_vision.tokens(rows,3,(20,20))),[{'text':'valid','box':[2,3,4,3]}])

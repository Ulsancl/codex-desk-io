"""Scene contracts and native guard regressions. No real input or application access."""
import base64
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock,patch

from PIL import Image

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills'/'jarvis-io'/'windows'/'scripts'),str(HERE)]
import desktop_scene as scene
import jarvis_mcp
import native
import scene_field
import scene_window
from test_native import B,T,Stub

TARGET=dict(process='Widget Lab.exe',title='Example')
OPTIONS=dict(target=TARGET,scope='client')
BOUND=B._replace(target=T._replace(app='scoped_window',kind='ExampleFrame'))


def row(label='Pick',role='checkbox',state='off',index=1,**kwargs):
    return dict(dict(index=index,role=role,state=state,label=label,box=[12,30,76,20],
                     hit=88,native_handle=88,unique_in_area=True,rendered=True,enabled=True),**kwargs)


def fixture(*rows):
    w=Stub()
    w.bound=BOUND
    w.owner=lambda h:(24,'Widget Lab.exe','ExampleFrame')
    w.observation_ready=lambda:True
    w.control=Mock(delivery='not_sent')
    view=scene.View(w,BOUND,scene.parse(OPTIONS),list(rows or [row()]),[3,8,244,88],
                    native.ticket(w,BOUND,w.frame,w.activity()))
    return w,view


def choice(view,**args):
    pending,r=view.reply(None,status='observed')
    return pending,dict(ref=r['controls'][0]['ref'],**args)


class Schema(unittest.TestCase):
    def test_reject_unspecified_or_broad_target(self):
        for t in ({},{'pid':3},dict(process='app.exe'),dict(process='app.exe',hwnd=123),
                  TARGET|{'hwnd':True},TARGET|{'pid':0},TARGET|{'pid':-1},TARGET|{'path':'other'},
                  TARGET|{'process':'a/b.exe'},TARGET|{'title':' '},TARGET|{'title':'a\nb'}):
            with self.subTest(t=t),self.assertRaises(ValueError):scene.parse(OPTIONS|{'target':t})

    def test_protected_and_profiled_targets_do_not_use_unknown_route(self):
        for proc in ('CHROME.EXE','msedge.exe','winword.exe','AcroRd32.exe','excel.exe',
                     'code.exe','Consent.exe','pwsh.exe','notepad.exe','explorer.exe'):
            with self.subTest(proc=proc),self.assertRaisesRegex(ValueError,'USE_DEDICATED_TARGET'):
                scene_window.validate(TARGET|dict(process=proc))

    def test_unknown_application_requires_one_exact_visible_scope(self):
        scene.parse(OPTIONS)
        scene.parse(dict(target=dict(process='thing.exe',hwnd=1,pid=2),within=[1,2,10,20]))
        for bad in [dict(scope='all'),dict(scope=None),dict(roles=[]),dict(roles=['edit']),
                    dict(roles=['checkbox']*2),dict(preview=1),dict(ocr=1),dict(lang='ko'),
                    dict(ocr=True,lang='../'),dict(within=[10,20,30,40]),dict(roles=['window']),
                    dict(field_label='Secret'),dict(roles=['text'],field_label='a@b.c'),
                    dict(process='else.exe'),dict(action='click'),dict(grant=True)]:
            with self.subTest(change=bad),self.assertRaises(ValueError):scene.parse(OPTIONS|bad)

    def test_profiled_requires_original_scoping_and_no_extra_access(self):
        app=dict(app='word',document='Example.docx',hwnd=12)
        scene.parse(dict(target=app,scope='top',roles=['tab_item']))
        for options in [dict(target=app,scope='client'),dict(target=app,scope='top',roles=['text']),
                        dict(target=app|TARGET,scope='top'),dict(target=app,scope='top',field_label='entry'),
                        dict(target=app,within=[1,2,3,4],roles=['tab_item'])]:
            with self.assertRaises(ValueError):scene.parse(options)

    def test_unknown_pid_or_window_does_not_read_caption(self):
        w=Mock(control=None)
        w.active.return_value=21
        w.owner.return_value=(24,'Widget Lab.exe','ExampleClass')
        for bad in [dict(hwnd=19,pid=24),dict(pid=25,hwnd=21),dict(process='other.exe',pid=24,hwnd=21)]:
            with self.assertRaises(ValueError):scene_window.bind(w,dict({'process':TARGET['process']},**bad))
        w.caption.assert_not_called()

    def test_window_class_filter_before_read(self):
        w=Mock(control=None)
        w.active.return_value=21
        for name in ('Chrome_WidgetWin_1','#32770','ConsoleWindowClass','ApplicationFrameWindow'):
            w.owner.return_value=(24,'Widget Lab.exe',name)
            with self.assertRaisesRegex(ValueError,'USE_DEDICATED_TARGET'):scene_window.bind(w,TARGET)
        w.caption.assert_not_called()

    def test_area_must_stay_inside_client(self):
        self.assertEqual(scene.Capture(OPTIONS).area(BOUND),BOUND.client)
        for box in ([0,0,50,20],[11,11,999,30]):
            with self.assertRaises(ValueError):scene.Capture(dict(within=box)).area(BOUND)

    def test_mcp_schemas_are_distinct(self):
        tools={v['name']:v for v in jarvis_mcp.TOOLS}
        self.assertTrue(tools['desktop_scene']['annotations']['readOnlyHint'])
        self.assertFalse(tools['desktop_step']['annotations']['readOnlyHint'])
        fields=tools['desktop_step']['inputSchema']['properties']
        self.assertEqual(set(fields),{'ref','to','text','expect','timing'})
        self.assertNotIn('scoped_window',jarvis_mcp.capabilities()['applications'])


class Evidence(unittest.TestCase):
    def test_image_read_is_explicit_and_scoped(self):
        scene.parse(OPTIONS|dict(roles=['image'],preview=True))
        for bad in [dict(roles=['image']),dict(roles=['image'],preview=False),
                    dict(target=dict(app='calculator',hwnd=1),scope='top',roles=['image'],preview=True)]:
            with self.assertRaisesRegex(ValueError,'IMAGE_PREVIEW_REQUIRED'):scene.parse(OPTIONS|bad)

    def test_image_without_accessibility_name_is_visual_only(self):
        w,v=fixture(row(None,'image','shown',unique_in_area=False))
        cb=scene.Capture(dict(preview=True,ocr=True))
        with patch('control_ocr.compare') as ocr:
            cb.capture(w,BOUND,BOUND.client,v.rows)
        ocr.assert_not_called()
        pending,r=v.reply(cb.preview,status='observed')
        self.assertIsNone(pending)
        self.assertTrue(r['png'])
        self.assertNotIn('pixel_id',str(r))
        self.assertNotIn('ref',r['controls'][0])

    def test_changed_picture_alone_can_prompt_reassessment(self):
        old=row(None,'image','shown',unique_in_area=False,pixel_id='first')
        new=old|dict(pixel_id='second')
        self.assertTrue(scene.changes([old],[new])['images_changed'])
        self.assertTrue(scene.satisfied(dict(to='inspect'),[old],row(),[new]))
        self.assertFalse(scene.satisfied(dict(to='inspect'),[old],row(),[old]))
        self.assertFalse(scene.satisfied(dict(to='on'),[old],row(),[new]))

    def test_image_is_never_a_click_target_or_a_named_expectation(self):
        self.assertFalse(scene.reference(row('Chart','image','shown')))
        _,v=fixture(row('Next','button','enabled'))
        v.args['roles'].append('image')
        p,args=choice(v,to='reveal',expect=dict(role='image',label='Chart'))
        with self.assertRaisesRegex(ValueError,'CHECK_SCENE_EFFECT'):scene.select(args,p)

    def test_no_reference_to_non_actionable_or_ambiguous_controls(self):
        for change in [dict(unique_in_area=False),dict(enabled=False),dict(rendered=False),
                       dict(visual_text='review'),dict(visual_text='unavailable'),
                       dict(state='unknown'),dict(role='text',state='shown'),dict(role='radio',state='selected')]:
            self.assertFalse(scene.reference(row(**change)))

    def test_available_effects_only(self):
        self.assertEqual(scene.reference(row()),('on',))
        self.assertEqual(scene.reference(row(state='on')),('off',))
        self.assertEqual(scene.reference(row(role='radio',state='clear')),('selected',))
        self.assertEqual(scene.reference(row(role='tab_item',state='clear')),('selected',))
        self.assertEqual(scene.reference(row(role='button',state='enabled')),('reveal','inspect'))

    def test_inspection_is_not_a_success_claim(self):
        w,v=fixture(row(role='button',state='enabled'))
        new=scene.View(w,BOUND,{},[row('Next')],v.area,v.proof)
        with patch.object(scene,'read',return_value=(new,None)):
            _,response=scene.confirm(v,v.rows[0],dict(to='inspect'))
        self.assertEqual(response['status'],'observed')
        self.assertFalse(response['verified'])
        self.assertEqual(response['delta']['added'],[1])

    def test_position_change_is_not_a_semantic_outcome(self):
        before=[row()]
        moved=[row(box=[3,8,76,19])]
        self.assertEqual(scene.changes(before,moved)['moved'],[1])
        self.assertFalse(scene.satisfied(dict(to='inspect'),before,before[0],moved))
        self.assertFalse(scene.satisfied(dict(to='on'),before,before[0],moved))

    def test_reveal_needs_new_unique_visible_evidence(self):
        button=row(role='button',state='enabled')
        _,v=fixture(button)
        p,args=choice(v,to='reveal',expect=dict(role='button',label='Next'))
        scene.select(args,p)
        for wrong in [None,{},dict(role='box',label='Next'),dict(role='button',label='Pick')]:
            with self.assertRaises(ValueError):scene.select(args|{'expect':wrong},p)
        self.assertFalse(scene.satisfied(args,v.rows,button,[row('Next','button','enabled',unique_in_area=False)]))
        self.assertTrue(scene.satisfied(args,v.rows,button,[row('Next','button','enabled')]))

    def test_disabled_and_redacted_controls_have_no_ticket(self):
        _,v=fixture(row(enabled=False),row('Other',index=2,unique_in_area=False))
        pending,result=v.reply(None,status='observed')
        self.assertIsNone(pending)
        self.assertTrue(result['controls'][1]['ambiguous'])
        self.assertNotIn('ref',result['controls'][0])
        self.assertNotIn('ttl_ms',result)

    def test_contacts_omit_surroundings_and_internal_handles(self):
        w,v=fixture()
        w.frame=Image.new('RGB',(250,100),'red')
        w.frame.paste((0,20,190),(12,30,88,50))
        w.frame.putpixel((25,40),(0,255,0))
        cb=scene.Capture(dict(preview=True))
        cb.capture(w,BOUND,BOUND.client,v.rows)
        _,result=v.reply(cb.preview,status='observed')
        with Image.open(io.BytesIO(base64.b64decode(result['png']))) as im:
            self.assertEqual(im.getpixel((63,16)),(0,255,0))
            self.assertNotIn((255,0,0),{colour for _,colour in im.getcolors(3000)})
        self.assertFalse({'hit','native_handle','pid','hwnd','title','target'} & result['controls'][0].keys())

    def test_one_unstable_frame_is_replaced_before_release(self):
        w,v=fixture()
        end=Image.new('RGB',w.frame.size,'blue')
        cb=scene.Capture(dict(),settle=True)
        with patch('native.stable_frame',side_effect=[w.frame,end,end]) as f:
            cb.capture(w,BOUND,BOUND.client,v.rows)
        self.assertEqual(f.call_count,3)
        self.assertEqual(cb.proof['image'],native.framehash(end))

    def test_read_timing_and_refs_by_tool_lifetime(self):
        w,v=fixture()
        session=jarvis_mcp.Session(w)
        with patch.object(scene,'observe',side_effect=lambda *_:v.reply(None,status='observed')):
            first=session.call('desktop_scene',OPTIONS)
            ref=first['controls'][0]['ref']
            second=session.call('desktop_scene',OPTIONS)
            self.assertNotEqual(second['controls'][0]['ref'],ref)
            with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):
                session.call('desktop_step',dict(ref=ref,to='on'))
            session.call('desktop_scene',OPTIONS)
            session.call('health',{})
            self.assertIsNone(session.scene_pending)
        self.assertEqual(w.calls,0)


class Dispatch(unittest.TestCase):
    def test_reject_extra_effects_and_old_refs(self):
        w,v=fixture()
        p,args=choice(v,to='on')
        for bad in [dict(point=[2,3]),dict(to='off'),dict(text='hello'),dict(ref='1'*20),
                    dict(expect={}),dict(key='ENTER'),dict(to='inspect'),dict(plan_id='x')]:
            with self.assertRaises(ValueError):scene.select(args|bad,p)
        with self.assertRaises(ValueError):scene.select(args,None)
        self.assertEqual(w.calls,0)

    def test_aged_or_changed_window_never_dispatches(self):
        w,v=fixture()
        p,args=choice(v,to='on')
        for changed in [BOUND._replace(focus=56),BOUND._replace(process_start=99),BOUND._replace(dpi=72),
                        BOUND._replace(target=BOUND.target._replace(pid=89))]:
            w.bound=changed
            pending,res=scene.step(w,args,p)
            self.assertFalse(pending or res['verified'])
            self.assertEqual(res['delivery'],'not_sent')
        w.bound=BOUND
        w.clock+=45_000
        self.assertEqual(scene.step(w,args,p)[1]['reason'],'EXPIRED')
        self.assertEqual(w.calls,0)

    def test_same_coordinates_different_pixels_require_a_new_decision(self):
        w,v=fixture()
        p,args=choice(v,to='on')
        other=scene.View(w,BOUND,{},v.rows,v.area,v.proof|dict(image='another'))
        with patch.object(scene,'read',return_value=(other,None)):
            active,res=scene.step(w,args,p)
        self.assertEqual(res['status'],'needs_review')
        self.assertEqual(res['delivery'],'not_sent')
        self.assertTrue(active)
        self.assertNotEqual(res['controls'][0]['ref'],args['ref'])
        self.assertEqual(w.calls,0)

    def test_same_pixels_different_state_requires_a_new_decision(self):
        w,v=fixture()
        p,args=choice(v,to='on')
        other=scene.View(w,BOUND,{},[row(state='on')],v.area,v.proof)
        with patch.object(scene,'read',return_value=(other,None)):
            _,res=scene.step(w,args,p)
        self.assertEqual(res['status'],'needs_review')
        self.assertEqual(res['controls'][0]['to'],['off'])
        self.assertEqual(w.calls,0)

    def test_unconfirmed_result_no_action_is_repeated(self):
        for delivered in ('sent','unknown'):
            w,v=fixture()
            p,args=choice(v,to='on')
            w.control.delivery=delivered
            with patch.object(scene,'act',side_effect=ValueError('USER_ACTIVE')) as send:
                pending,res=scene.step(w,args,p)
            self.assertIsNone(pending)
            self.assertEqual(send.call_count,1)
            self.assertEqual(res['delivery'],delivered)
            self.assertEqual(res['next'],'inspect_without_replay')
            w.control.settle.assert_not_called()

    def test_only_known_preflight_interruption_can_recheck(self):
        w,v=fixture()
        p,args=choice(v,to='on')
        with patch.object(scene,'act',side_effect=[ValueError('USER_ACTIVE'),ValueError('SCENE_CHANGED')]) as a:
            _,res=scene.step(w,args,p)
        w.control.settle.assert_called_once()
        self.assertEqual(a.call_count,2)
        self.assertEqual(res['delivery'],'not_sent')

    def test_cancel_or_escape_is_final(self):
        w,v=fixture()
        p,args=choice(v,to='on')
        for reason in ('ESC_STOPPED','REQUEST_CANCELLED'):
            with patch.object(scene,'act',side_effect=ValueError(reason)) as send:
                pending,res=scene.step(w,args,p)
            self.assertIsNone(pending)
            self.assertEqual(send.call_count,1)
            self.assertEqual(res['next'],'stop')
            self.assertEqual(res['reason'],reason)

    def test_session_one_click_two_confirmations_then_new_reference(self):
        w,v=fixture()
        s=jarvis_mcp.Session(w)
        second=scene.View(w,BOUND,v.args,[row(state='on')],v.area,v.proof)
        with patch.object(scene,'observe',side_effect=lambda *_:v.reply(None,status='observed')):
            ref=s.call('desktop_scene',OPTIONS)['controls'][0]['ref']
        with patch.object(scene,'read',side_effect=[(v,None),(second,None),(second,None)]) as reads, \
             patch.object(scene,'_hit',return_value=88), \
             patch('native.apply_once',return_value=(dict(dispatched=True,guarded_click=True),None)) as click:
            r=s.call('desktop_step',dict(ref=ref,to='on',timing=True))
            self.assertTrue(r['verified'])
            self.assertEqual(reads.call_count,3)
            self.assertEqual(r['controls'][0]['to'],['off'])
            self.assertNotEqual(ref,r['controls'][0]['ref'])
            self.assertIn('review_gap_ms',r['timing'])
            with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):s.call('desktop_step',dict(ref=ref,to='on'))
            click.assert_called_once()

    def test_raw_native_scene_ticket_rejected(self):
        w,v=fixture()
        for action in (dict(op='click',point=[13,38]),dict(op='type',text='abc'),dict(op='scroll',point=[20,30],steps=1)):
            with self.assertRaisesRegex(ValueError,'GUARDED_CLICK_REQUIRED'):
                native.apply_once(w,dict(v.proof),action)
        self.assertEqual(w.calls,0)


class Entry(unittest.TestCase):
    def test_fill_needs_explicit_opt_in_label(self):
        args=scene.parse(dict(OPTIONS,roles=['text'],field_label='Project'))
        self.assertIn('field_label',args)
        for label in ('',None,'some@address','Unexpected\nname'):
            with self.assertRaises(ValueError):scene.parse(args|dict(field_label=label))

    def test_no_multiline_extra_keys_or_blank_content(self):
        _,v=fixture(row('Item','edit','empty'))
        p,args=choice(v,to='fill',text='항목 12')
        scene.select(args,p)
        for text in ['','   ','A\nB','a\t','\0','\u202e','b'*161,None]:
            with self.assertRaises(ValueError):scene.select(args|dict(text=text),p)
        for extra in [dict(to='selected'),dict(to='on'),dict(enter=True),dict(expect=True)]:
            with self.assertRaises(ValueError):scene.select(args|extra,p)

    def test_full_field_length_check_never_fetches_contents(self):
        w,v=fixture(row('Project','text','shown'))
        with patch.object(scene_field,'_basic'),patch.object(scene_field,'_message',return_value=4) as msg:
            scene_field.offer(w,BOUND,BOUND.client,v.rows,'Project')
            msg.assert_called_once_with(w,BOUND,0x000e)
        self.assertEqual(len(v.rows),1)

    def test_empty_field_must_have_a_unique_visible_label(self):
        w,v=fixture()
        for rows in [[],[row('Project','text','shown',rendered=False)],
                     [row('Project','text','shown')]*2,[row('Other','text','shown')]]:
            with patch.object(scene_field,'_message') as msg:
                scene_field.offer(w,BOUND,BOUND.client,rows,'Project')
            msg.assert_not_called()

    def test_hidden_or_readonly_or_sensitive_style_rejected(self):
        w,_=fixture()
        w.visible=w.enabled=lambda h:True
        for style in (0x20,0x800,4):
            w.style=lambda *_:style
            with self.assertRaisesRegex(ValueError,'CHECK_EMPTY_FIELD'):scene_field._basic(w,BOUND)

    def test_field_must_still_be_empty_at_final_dispatch(self):
        w,v=fixture(row('Item','edit','empty'))
        action=dict(op='type',text='Sample')
        proof=dict(v.proof,empty_field=scene_field.guard_for(v,v.rows[0]),entry_digest=native.digest(action))
        with patch.object(scene_field,'verify_empty',side_effect=ValueError('FIELD_CHANGED')) as check:
            with self.assertRaisesRegex(ValueError,'FIELD_CHANGED'):native.apply_once(w,proof,action)
            check.assert_called_once()
        self.assertEqual(w.calls,0)

    def test_different_text_or_click_incompatible_with_field_proof(self):
        w,v=fixture(row('Item','edit','empty'))
        proof=dict(v.proof,empty_field={},entry_digest=native.digest(dict(op='type',text='Sample')))
        for action in (dict(op='type',text='Another'),dict(op='click',point=[14,30])):
            with self.assertRaisesRegex(ValueError,'CHECK_EMPTY_FIELD'):native.apply_once(w,dict(proof),action)
        self.assertEqual(w.calls,0)

    def test_no_payload_in_step_result(self):
        w,v=fixture(row('Item','edit','empty'))
        p,args=choice(v,to='fill',text='Item 12')
        final=scene.View(w,BOUND,v.args,[row('Preview','button','enabled')],v.area,v.proof)
        with patch.object(scene,'read',side_effect=[(v,None),(final,None)]), \
             patch.object(scene_field,'fill',return_value=w.activity()) as write:
            _,res=scene.step(w,args,p)
        self.assertTrue(res['entry_verified'])
        self.assertNotIn(args['text'],str(res))
        write.assert_called_once()


if __name__=='__main__':unittest.main()

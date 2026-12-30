"""Optional button conditions. All windows and dispatches here are simulated."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
import controls
import freshness
import jarvis_mcp
import native_api
from test_controls import FakeClient
from test_jarvis_mcp import rpc,tool
from test_targets import Candidate


class Guard(unittest.TestCase):
    def setUp(self):
        self.w=Candidate('powerpoint')
        self.w.root=lambda node,mode:21 if node in (24,25,21) else 0
        self.w.hit=lambda p:24
        self.client=FakeClient()
        check=controls.inspect
        self.provider=patch.object(controls,'inspect',side_effect=lambda win,b,items:
                                   check(win,b,items,provider=lambda:self.client))
        self.provider.start()
        self.addCleanup(self.provider.stop)
        self.s=jarvis_mcp.Session(self.w)
        self.s.request(rpc('initialize'))
        self.s.request(rpc('notifications/initialized',i=None))
        self.addCleanup(self.s.close)
        self.spec=dict(role='button',name_is='Save',point=[30,30],box=[22,21,17,19])
        self.view=dict(self.w.plan(),hwnd=21,preview=True,prepare=True,click_guard=self.spec)
        self.action=dict(op='click',point=[30,30])

    def observe(self):
        data=self.s.call('observe',self.view)
        self.assertTrue(data['guarded_click'])
        self.assertNotIn('Save',json.dumps(self.s.pending))
        self.assertNotIn('Save',str(data))
        return data['ticket']

    def act(self,token,**change):
        values=dict(ticket=token,preview=True,timing=True,action=self.action,click_guard=self.spec)
        return self.s.call('act',values|change)

    def test_two_current_checks_and_one_foreground_click(self):
        token=self.observe()
        result=self.act(token,click_guard=dict(reversed(list(self.spec.items()))))
        self.assertTrue(result['guarded_click'])
        self.assertEqual(self.client.matches_seen,['Save','Save'])
        self.assertIn('controls',result['timing']['stages_ms'])
        self.assertTrue(result['dispatched'])
        self.assertFalse(result['verified'])
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):self.act(token)
        self.assertEqual(self.w.calls,1)

    def test_label_movement_ownership_and_role_must_match_before_ticket(self):
        for params in (dict(name_is='Cancel'),dict(role='radio'),dict(box=[22,21,18,19]),
                       dict(box=[23,22,16,18]),dict(point=[31,30])):
            with self.assertRaises(ValueError):self.s.call('observe',self.view|dict(click_guard=self.spec|params))
            self.assertIsNone(self.s.pending)
        self.client.pid=92
        with self.assertRaisesRegex(ValueError,'CONTROL_OWNER_CHANGED'):self.observe()
        self.assertEqual(self.w.calls,0)

    def test_action_cannot_omit_guard_or_change_target_once_bound(self):
        key=self.observe()
        with self.assertRaisesRegex(ValueError,'GUARDED_CLICK_REQUIRED'):
            self.s.call('act',dict(ticket=key,action=self.action,preview=True))
        for change in [dict(action=dict(op='move',point=[30,30])),
                       dict(action=dict(op='click',point=[31,30])),
                       dict(prepare_next=True),dict(click_guard=self.spec|dict(name_is='Other')),
                       dict(click_guard=self.spec|dict(box=[21,21,18,19]))]:
            with self.assertRaises(ValueError):self.act(self.observe(),**change)
            self.assertIsNone(self.s.pending)
        unbound=self.s.call('observe',{k:v for k,v in self.view.items() if k!='click_guard'})
        with self.assertRaisesRegex(ValueError,'GUARDED_CLICK_REQUIRED'):self.act(unbound['ticket'])
        self.assertEqual(self.w.calls,0)

    def test_failed_check_after_observation_never_dispatches(self):
        key=self.observe()
        self.client.role='checkbox'
        reply=self.s.request(tool('act',ticket=key,action=self.action,click_guard=self.spec,preview=True))
        message=json.loads(reply['result']['content'][0]['text'])
        self.assertEqual(message['delivery'],'not_sent')
        self.assertFalse(message['retry'])
        self.assertNotIn('Save',str(message))
        self.client.role='button'
        token=self.observe()
        self.w.hit=lambda p:25
        with self.assertRaisesRegex(ValueError,'HIT_CHANGED'):self.act(token)
        self.assertEqual(self.w.calls,0)

    def test_fresh_pixels_still_required_when_role_name_and_hit_are_unchanged(self):
        token=self.observe()
        self.client.after=lambda:self.w.frame.putpixel((24,25),(90,88,88))
        with self.assertRaisesRegex(ValueError,'SCENE_CHANGED'):self.act(token)
        self.assertEqual(self.w.calls,0)

    def test_foreground_and_name_race_during_ui_automation(self):
        key=self.observe()
        self.client.after=lambda:setattr(self.w,'active_id',99)
        with self.assertRaisesRegex(ValueError,'FOREGROUND_CHANGED'):self.act(key)
        self.assertIsNone(self.s.pending)
        self.assertEqual(self.w.calls,0)

    def test_invalid_fields_and_restricted_readers_fail_early(self):
        for change in (dict(app='sumatra',document='page.pdf'),dict(editor_only=True),dict(prepare=False),
                       dict(preview=False),dict(crop=[4,4,23,19]),dict(ocr=True),
                       dict(regions=[dict(id='one',preview=True)]),dict(controls=[])):
            with self.assertRaises(ValueError):self.s.call('observe',self.view|change)
        for k in ('hwnd','document'):
            with self.assertRaises(ValueError):self.s.call('observe',{a:b for a,b in self.view.items() if k!=a})
        for spec in (None,[],{},self.spec|dict(role='edit'),self.spec|dict(name_is=' save '),
                     self.spec|dict(point=[21,21]),self.spec|dict(box=[20,20,0,30]),
                     self.spec|dict(execute=True),self.spec|dict(name_is='secret\n')):
            with self.assertRaises(ValueError):self.s.call('observe',self.view|dict(click_guard=spec))
        self.assertEqual(self.client.entries,0)
        self.assertEqual(self.w.calls,0)

    def test_final_hit_must_match_at_delivery(self):
        p=freshness.stamp(self.w)|dict(guard_hit=24)
        with freshness.during_dispatch(self.w,p):
            freshness.last_check(24)
            with self.assertRaisesRegex(ValueError,'HIT_CHANGED'):freshness.last_check(25)
            with self.assertRaisesRegex(ValueError,'HIT_CHANGED'):freshness.last_check()
        freshness.last_check()


class PackagedCalculator(unittest.TestCase):
    def setUp(self):
        self.win=Candidate('calculator')
        self.target=self.win.bound.target
        self.parent=self.target.hwnd
        self.child=36
        self.host=(self.target.pid,'ApplicationFrameHost.exe','ApplicationFrameWindow')
        self.core=(71,'CalculatorApp.exe','Windows.UI.Core.CoreWindow')
        self.family='Microsoft.WindowsCalculator_8wekyb3d8bbwe'
        self.ident=(self.family,self.family+'!App',98)
        self.win.package_identity=lambda _pid:self.ident
        self.win.owner=lambda h:self.host if h==self.parent else self.core
        self.win.parent=lambda _:self.parent
        self.win.root=lambda h,_:self.parent
        self.win.visible=lambda h:h in (self.child,self.parent)
        self.win.hit=lambda p:self.child

    def read(self):return native_api.calculator_content(self.win,self.target,self.child)

    def test_requires_package_and_exact_host_child_role(self):
        self.assertEqual(self.read(),(36,71,98))
        for result in [('other',self.ident[1],98),(self.family,self.family+'!Other',98),
                       (self.family,self.family+'!App',0)]:
            with patch.object(self.win,'package_identity',return_value=result):
                with self.assertRaisesRegex(ValueError,'CALCULATOR_PACKAGE_REQUIRED'):self.read()
        for func,result in [('parent',50),('root',50),('visible',False),('enabled',False)]:
            with patch.object(self.win,func,return_value=result):
                with self.assertRaisesRegex(ValueError,'CONTROL_OWNER_CHANGED'):self.read()
        for child in ((self.host[0],*self.core[1:]),(81,'Other.exe',self.core[2]),
                      (81,self.core[1],'RichEdit'),(0,*self.core[1:])):
            with patch.object(self,'core',child):
                with self.assertRaisesRegex(ValueError,'CONTROL_OWNER_CHANGED'):self.read()

    def test_never_extend_to_other_apps_or_allow_detached_hits(self):
        with patch.object(self.win,'package_identity',side_effect=AssertionError('unexpected API')):
            self.assertEqual(native_api.calculator_content(self.win,self.target._replace(app='word'),self.child),())
            self.assertEqual(native_api.calculator_content(self.win,self.target._replace(kind='CalcFrame'),self.child),())
        self.win.bound=self.win.bound._replace(calculator_content=self.read(),focus=self.child)
        items=[dict(id='one',point=[30,30],role='button',name_is='Save')]
        client=FakeClient()
        def read():return controls.inspect(self.win,self.win.bound,items,provider=lambda:client)
        self.assertTrue(read()['controls'][0]['name_matches'])
        with patch.object(self.win,'hit',return_value=77):
            with self.assertRaisesRegex(ValueError,'CONTROL_OWNER_CHANGED'):read()
        client.pid=self.host[0]
        with self.assertRaisesRegex(ValueError,'CONTROL_OWNER_CHANGED'):read()
        self.assertEqual(self.win.calls,0)

    def test_app_recreation_invalidates_even_an_identical_frame(self):
        self.win.bound=self.win.bound._replace(calculator_content=self.read(),focus=self.child)
        session=jarvis_mcp.Session(self.win)
        self.addCleanup(session.close)
        view=session.call('observe',dict(app='calculator',hwnd=21,preview=True,prepare=True))
        self.win.bound=self.win.bound._replace(calculator_content=(self.child,71,99))
        with self.assertRaisesRegex(ValueError,'TARGET_CHANGED'):
            session.call('act',dict(ticket=view['ticket'],action=dict(op='click',point=[30,30]),preview=True))
        self.assertEqual(self.win.calls,0)


if __name__=='__main__':unittest.main()

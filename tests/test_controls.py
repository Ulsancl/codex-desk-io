"""Synthetic UIA, identity and scope checks. No live windows or input."""
from contextlib import contextmanager
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
from test_targets import Candidate
import controls
from uia_point import Control
import jarvis_mcp
import native


class FakeClient:
    def __init__(self):
        self.entries=0
        self.exits=0
        self.matches_seen=[]
        self.after=None
        self.role='button'
        self.pid=None
        self.error=None
        self.count=0
        self.bounds=None
        self.hwnd=0
    def __enter__(self):
        self.entries+=1
        return self
    def __exit__(self,*args):
        self.exits+=1
    @contextmanager
    def element(self,x,y):
        self.count+=1
        try:yield (x,y)
        finally:
            if self.after:self.after()
    def read(self,item,owner):
        x,y=item
        if self.error:raise ValueError(self.error)
        return Control(self.pid or owner,self.role,self.bounds or (x-8,y-9,x+9,y+10),
                       x==-70,False,self.hwnd)
    def matches(self,item,info,expected):
        self.matches_seen.append(expected)
        return expected=='Save'


class Controls(unittest.TestCase):
    def setUp(self):
        self.w=Candidate('powerpoint')
        self.hits=[]
        self.w.root=lambda node,mode:21 if node in (24,25,21) else 0
        self.w.hit=lambda p:self.hits.append((p.x,p.y)) or 24
        self.client=FakeClient()
        self.query=[dict(id='save',point=[30,30],role='button',name_is='Save'),
                    dict(id='other',point=[60,30])]
        execute=controls.inspect
        self.check=lambda items:execute(self.w,self.w.bound,items,provider=lambda:self.client)

    def test_one_client_for_batch_on_negative_origin_and_no_names(self):
        out=self.check(self.query)
        self.assertTrue(out['read_only'])
        self.assertFalse(out['captured'] or out['input_ready'])
        self.assertEqual(self.client.entries,self.client.exits)
        self.assertEqual(self.client.entries,1)
        self.assertEqual(self.client.matches_seen,['Save'])
        self.assertEqual(self.hits[0],(-70,25))
        self.assertEqual(out['controls'][0]['box'],[22,21,17,19])
        self.assertTrue(out['controls'][0]['enabled'])
        self.assertTrue(out['controls'][0]['name_matches'])
        self.assertFalse(out['controls'][1]['enabled'])
        for text in ('probe','Save','public','hwnd','pid','ticket'):self.assertNotIn(text,str(out))
        self.assertEqual(self.w.calls,0)

    def test_name_check_only_with_expected_role_and_full_bounds(self):
        for role in ('edit','document','image','tab_item','link','text','unknown','window'):
            self.client.role=role
            out=self.check(self.query)
            self.assertFalse(out['controls'][0]['role_matches'])
            self.assertIsNone(out['controls'][0]['name_matches'])
            with self.assertRaises(ValueError):self.check([self.query[0]|{'role':role}])
        self.client.role='button'
        limited=self.check([self.query[0]|dict(within=[29,29,4,4])])
        self.assertEqual(limited['controls'],[dict(id='save',status='outside_scope')])
        self.assertEqual(self.client.matches_seen,[])

    def test_reject_invisible_sensitive_moved_or_foreign_owner(self):
        for error in ('CONTROL_OFFSCREEN','CONTROL_PROTECTED','UIA_UNAVAILABLE'):
            self.client.error=error
            with self.assertRaisesRegex(ValueError,error):self.check(self.query)
        self.client.error=None
        self.client.pid=74
        with self.assertRaisesRegex(ValueError,'CONTROL_OWNER_CHANGED'):self.check(self.query)
        self.client.pid=None
        self.client.bounds=(4000,120,4200,160)
        with self.assertRaisesRegex(ValueError,'CONTROL_CHANGED'):self.check(self.query)
        self.client.bounds=None
        self.client.hwnd=99
        with self.assertRaisesRegex(ValueError,'CONTROL_CHANGED'):self.check(self.query)
        self.assertFalse(self.client.matches_seen)
        self.assertEqual(self.client.entries,self.client.exits)

    def test_occlusion_foreground_or_child_change_discards_results(self):
        self.w.hit=lambda _:900
        with self.assertRaisesRegex(ValueError,'OCCLUDED'):self.check(self.query)
        self.assertEqual(self.client.count,0)
        self.w.hit=lambda _:24
        self.client.after=lambda:setattr(self.w,'active_id',22)
        with self.assertRaisesRegex(ValueError,'FOREGROUND_CHANGED'):self.check(self.query)
        self.w.active_id=21
        self.client.after=lambda:setattr(self.w,'hit',lambda _:25)
        with self.assertRaisesRegex(ValueError,'HIT_CHANGED'):self.check(self.query)
        self.assertEqual(self.client.entries,self.client.exits)

    def test_mcp_control_observation_replaces_ticket_and_reads_no_screenshot(self):
        session=jarvis_mcp.Session(self.w)
        old=session.call('observe',dict(self.w.plan(),preview=True,prepare=True))
        self.assertIn('ticket',old)
        with patch.object(self.w,'pixels',side_effect=AssertionError('no image')), \
             patch('controls.inspect',side_effect=lambda w,b,items:self.check(items)):
            out=session.call('observe',dict(self.w.plan(),hwnd=21,controls=self.query))
            self.assertEqual(len(out['controls']),2)
        self.assertIsNone(session.pending)
        self.assertNotIn('ticket',out)
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):
            session.call('act',dict(ticket=old['ticket'],preview=True,action={'op':'click','point':[30,30]}))
        self.assertEqual(self.w.calls,0)

    def test_invalid_input_never_asks_provider(self):
        for items in ([],self.query*5,[{}],[self.query[0],self.query[0]],
                      [dict(id='1',point=[3,4])],[dict(id='q',point=[True,1])],
                      [dict(id='q',point=[10,100])],[dict(id='q',point=[1,2],within=[10,20,10,20])],
                      [dict(id='q',point=[15,16],role='button',name_is='s\n')],
                      [dict(id='q',point=[15,16],name_is='secret')],
                      [dict(id='q',point=[15,16],invoke=True)]):
            with self.assertRaises(ValueError):self.check(items)
        self.assertEqual(self.client.entries,0)
        opt=dict(self.w.plan(),hwnd=21,controls=self.query,op='view')
        native.parse(opt,False)
        for fields in (dict(prepare=True),dict(ocr=True),dict(preview=True),
                       dict(regions=[]),dict(editor_only=True),dict(masks=[]),dict(crop=[1,2,3,4])):
            with self.assertRaisesRegex(ValueError,'CONTROLS_READ_ONLY'):native.parse(opt|fields,False)
        with self.assertRaisesRegex(ValueError,'CONTROLS_READ_ONLY'):
            native.parse({k:v for k,v in opt.items() if k!='hwnd'},False)


if __name__=='__main__':unittest.main()

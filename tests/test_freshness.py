"""Time discontinuities and final-boundary checks with fake desktop and system clocks."""
from __future__ import annotations
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'tests'),str(ROOT/'skills/jarvis-io/windows/scripts'),str(ROOT/'bench')]
import continuity
import freshness
from jarvis_mcp import Session
import native
import native_api
from test_interaction import Live
from test_jarvis_mcp import rpc,tool


class Timeline(unittest.TestCase):
    def setUp(self):
        self.win=Live()
        self.s=Session(self.win)
        self.s.request(rpc('initialize'))
        self.s.request(rpc('notifications/initialized',i=None))
        self.addCleanup(self.s.close)
        self.view=dict(app='notepad',document='bench.txt',editor_only=True,preview=True,prepare=True)
        self.wall=9_000_000
        clock=patch('freshness.time.time_ns',side_effect=lambda:self.wall*1_000_000)
        clock.start()
        self.addCleanup(clock.stop)

    def token(self):
        return self.s.call('observe',self.view)['ticket']

    def act(self,token,**kw):
        request=tool('act',ticket=token,preview=True,action={'op':'type','text':'검사'},timing=True,**kw)
        return json.loads(self.s.request(request)['result']['content'][0]['text'])

    def test_exact_deadline_and_gap_do_not_extend_authorization(self):
        for ticks,wall,error in ((45000,45000,'EXPIRED'),(2,19000000,'EXPIRED'),(45001,5,'EXPIRED'),
                                 (120,4000,'CLOCK_CHANGED'),(1,-9000,'EXPIRED'),(-1,50,'EXPIRED')):
            with self.subTest(ticks=ticks,wall=wall):
                key=self.token()
                self.win.clock+=ticks
                self.wall+=wall
                out=self.act(key)
                self.assertEqual(out['error'],error)
                self.assertEqual(out['delivery'],'not_sent')
                self.assertIsNone(self.s.pending)
                self.assertEqual(self.act(key)['error'],'EXPIRED_OR_USED')
        self.assertEqual(self.win.calls,0)

    def test_clock_adjustments_do_not_grant_more_time(self):
        issued=freshness.stamp(self.win)
        self.win.clock+=880
        self.wall-=4
        self.assertEqual(freshness.remaining(self.win,issued),44120)
        self.wall+=1004
        self.assertEqual(freshness.remaining(self.win,issued),44000)
        self.assertEqual(self.act(self.token())['delivery'],'sent')

    def test_capture_starts_the_clock_before_returning_pixels(self):
        def slept():self.win.clock+=45001
        self.win.before=slept
        with self.assertRaisesRegex(ValueError,'EXPIRED'):self.token()
        self.assertIsNone(self.s.pending)
        self.assertEqual(self.win.calls,0)

    def test_old_unstamped_input_cannot_reenter(self):
        proof,_=native.observe(self.win,'notepad',self.win.bound.target.title_digest,21)
        proof.pop('wall_ms')
        with self.assertRaisesRegex(ValueError,'EXPIRED'):
            native.apply_once(self.win,proof,dict(op='type',text='검사'))
        self.assertNotIn('v',proof)
        self.assertEqual(self.win.calls,0)

    def test_native_adapter_rechecks_after_its_last_initial_validation(self):
        key=self.token()
        events=[]
        self.win.send=lambda count,*args:events.append(count) or count
        def dispatch(binding,action,activity):
            def delayed(*_):
                self.win.clock+=46_000
                self.wall+=46_000
                return binding
            with patch.object(self.win,'binding',side_effect=delayed):
                return native_api.Desktop.dispatch(self.win,binding,action,activity)
        with patch.object(self.win,'dispatch',side_effect=dispatch):
            result=self.act(key)
        self.assertEqual(events,[])
        self.assertEqual(result['delivery'],'not_sent')
        self.assertEqual(result['error'],'EXPIRED')
        self.assertEqual(self.act(self.token())['delivery'],'sent')
        freshness.last_check()

    def test_pause_after_send_refuses_handoff_and_reports_delivery(self):
        token=self.token()
        def delay():
            if self.win.calls:
                self.wall+=19000000
                self.win.clock+=19000000
        self.win.before=delay
        response=self.act(token,prepare_next=True)
        self.assertEqual(response['delivery'],'sent')
        self.assertEqual(response['handoff_stopped'],'EXPIRED')
        self.assertNotIn('ticket',response)
        self.assertIsNone(self.s.pending)
        self.assertEqual(self.act(token)['delivery'],'not_sent')
        self.assertEqual(self.win.calls,1)


class Watch(unittest.TestCase):
    def test_no_gap_when_paced(self):
        w=continuity.Continuity((1,2),5)
        for i in range(1,51):self.assertTrue(w.sample((i+1,i+2)))
        self.assertEqual(w.seconds,50)
        self.assertEqual(w.summary(),{'gaps':0,'max_gap_s':1,'checks':50,'limit_s':5})

    def test_missing_clock_or_pause_latches_until_new_run(self):
        for event in [(19021,19024),(3,20003),(19005,6),(1,4),(5,5),(4,8)]:
            w=continuity.Continuity((2,4),5)
            self.assertFalse(w.sample(event))
            self.assertFalse(w.sample((event[0]+.1,event[1]+.1)))
            self.assertEqual(w.summary()['gaps'],1)


if __name__=='__main__':unittest.main()

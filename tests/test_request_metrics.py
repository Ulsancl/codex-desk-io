"""Request timing and delivery state with simulated desktop events only."""
import json
from pathlib import Path
import sys
from time import perf_counter_ns
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
from jarvis_mcp import Session,TOOLS
import native
import native_api
from request_metrics import Metrics,phase
from test_interaction import Live
from test_jarvis_mcp import rpc,tool


class Timings(unittest.TestCase):
    def setUp(self):
        self.win=Live()
        self.s=Session(self.win)
        self.addCleanup(self.s.close)
        self.s.request(rpc('initialize'))
        self.s.request(rpc('notifications/initialized',i=None))
        self.view=dict(app='notepad',document='bench.txt',editor_only=True,preview=True,prepare=True)

    def token(self,**opts):return self.s.call('observe',self.view|opts)['ticket']

    def act(self,token,**kw):
        value=self.s.request(tool('act',ticket=token,preview=True,action={'op':'type','text':'측정'},**kw))
        return json.loads(value['result']['content'][0]['text'])

    def test_monotonic_costs_and_exclusive_phase_totals(self):
        with patch('request_metrics.perf_counter_ns',side_effect=[129,134,140,145,150,155]):
            with Metrics(True,120) as m:
                m.reviewed(10)
                phase('capture')
                phase('settle')
                phase('capture')
                phase('analyze')
        self.assertEqual(m.result['queue_ms'],0)
        self.assertEqual(m.stages,dict(setup=5,capture=11,settle=5,analyze=5))
        with patch('request_metrics.perf_counter_ns',side_effect=[9000000,10000000,13000000]):
            with Metrics(True,8500000) as m:
                m.reviewed(3200000)
                phase('dispatch')
        self.assertEqual(m.result,dict(queue_ms=.5,server_ms=4,review_gap_ms=5.3,
                                     stages_ms=dict(setup=1,dispatch=3)))

    def test_times_are_opt_in_and_do_not_change_evidence(self):
        for spec in TOOLS:
            self.assertEqual('timing' in spec['inputSchema']['properties'],spec['name']!='health')
        a=self.s.call('observe',self.view)
        self.assertNotIn('timing',a)
        self.assertNotIn('timing',self.act(a['ticket']))
        args=self.view|dict(timing=True,hwnd=21,wait_for_target_ms=500)
        req=tool('observe',**args)
        result=self.s.request(req,received_ns=perf_counter_ns()-2500000)['result']
        self.assertEqual(req['params']['arguments'],args)
        status=json.loads(result['content'][0]['text'])
        t=status['timing']
        self.assertNotIn('review_gap_ms',t)
        self.assertGreaterEqual(t['queue_ms'],2.5)
        self.assertTrue({'target','capture','wait_target','analyze','finalize'}<=set(t['stages_ms']))
        self.assertAlmostEqual(t['server_ms'],sum(t['stages_ms'].values()),delta=.006)
        self.assertEqual(result['content'][1]['type'],'image')
        self.assertNotIn('document',json.dumps(t))
        self.assertNotIn(status['ticket'],json.dumps(t))

    def test_gap_bound_to_used_token_and_new_handoff(self):
        old=self.token()
        self.s.call('health',{})
        self.win.intervention=(32,2,5)
        after=self.act(old,prepare_next=True,timing=True)
        self.assertEqual(after['delivery'],'sent')
        stages=after['timing']['stages_ms']
        self.assertTrue({'preflight','settle','dispatch','verify','analyze'}<=set(stages))
        self.assertGreaterEqual(after['timing']['review_gap_ms'],0)
        self.assertNotIn('approval_ms',after['timing'])
        self.assertNotIn('측정',str(after['timing']))
        new=after['ticket']
        after=self.act(new,timing=True,prepare_next=False)
        self.assertEqual(after['delivery'],'sent')
        self.assertIn('review_gap_ms',after['timing'])
        expired=self.act(new,timing=True)
        self.assertEqual(expired['delivery'],'not_sent')
        self.assertNotIn('review_gap_ms',expired['timing'])
        self.assertEqual(self.win.calls,2)

    def test_invalid_and_expired_do_not_copy_prior_delivery_or_enable_input(self):
        key=self.token()
        out=self.act(key,timing='yes')
        self.assertEqual(out['error'],'INVALID_TIMING')
        self.assertNotIn('timing',out)
        self.assertIsNone(self.s.pending)
        self.assertEqual(self.act(key)['error'],'EXPIRED_OR_USED')
        key=self.token(timing=True)
        self.win.clock+=45001
        out=self.act(key,timing=True)
        self.assertEqual(out['error'],'EXPIRED')
        self.assertEqual(out['delivery'],'not_sent')
        self.assertNotIn('dispatch',out['timing']['stages_ms'])
        self.assertIn('review_gap_ms',out['timing'])
        self.assertEqual(self.win.calls,0)

    def test_mid_operation_error_is_unknown_and_no_repeat(self):
        key=self.token()
        with patch.object(self.win,'dispatch',side_effect=RuntimeError('DELIVERY_UNKNOWN')) as call:
            failure=self.act(key,timing=True)
            self.assertEqual(failure['delivery'],'unknown')
            self.assertEqual(failure['status'],'check_result')
            self.assertFalse(failure['retry'])
            self.assertEqual(self.act(key)['delivery'],'not_sent')
            call.assert_called_once()

    def test_native_boundary_before_and_after_the_last_check(self):
        for prepared in (False,True):
            with self.subTest(prepared=prepared):
                key=self.token()
                def send(b,action,activity):
                    self.win.send=lambda *args:1
                    with patch.object(self.win,'binding',return_value=b if prepared else None):
                        return native_api.Desktop.dispatch(self.win,b,action,activity)
                with patch.object(self.win,'dispatch',side_effect=send):
                    failure=self.act(key,timing=True)
                    self.assertEqual(failure['delivery'],'unknown' if prepared else 'not_sent')
                    self.assertFalse(failure['retry'])

    def test_after_delivery_observation_error_never_becomes_a_success(self):
        key=self.token()
        with patch.object(native,'details',side_effect=ValueError('IMAGE_TOO_LARGE')):
            failure=self.act(key,timing=True,prepare_next=True)
        self.assertEqual(failure['delivery'],'sent')
        self.assertIn('analyze',failure['timing']['stages_ms'])
        self.assertFalse(failure['retry'])
        self.assertIsNone(self.s.pending)
        self.assertEqual(self.win.calls,1)

    def test_timing_toggle_respects_same_read_only_comparison(self):
        plan=dict(app='notepad',document='bench.txt',hwnd=21,compare='start',
                  regions=[{'id':'sample','crop':[2,2,80,42],'preview':True}])
        a=self.s.call('observe',plan)
        b=self.s.call('observe',plan|dict(compare=a['frame_id'],timing=True))
        self.assertEqual(b['comparison'],'unchanged')
        self.assertNotIn('review_gap_ms',b['timing'])
        self.assertNotIn('ticket',b)
        self.assertIsNone(self.s.pending)


if __name__=='__main__':unittest.main()

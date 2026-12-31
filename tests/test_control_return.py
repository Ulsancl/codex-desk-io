"""Interruption tests for the pure observation / delivery state machine. No desktop."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_desktop_control import Surface,control,view,selector
import desktop_control as runner
from control_return import ReturnGate


class Interrupt(Surface):
    def __init__(self):
        super().__init__()
        self.return_wait_ms=2000
        self.waits=[]
        self.signal=None
        self.during_wait=None
        self.before_send=None
        self.after_send=None
        self.loss_reason='FOREGROUND_CHANGED'
        self.hold=.12
        self.snapshots=[]

    def wait_for_return(self,seconds):
        self.waits.append(seconds)
        self.time+=self.hold
        if self.during_wait:self.during_wait()

    def read(self,*,full=False):
        self.snapshots.append(full)
        if self.signal:
            self.signal=False
            raise ValueError(self.loss_reason)
        return super().read(full=full)

    def prepare(self,op,screen):
        self.delivery='not_sent'
        return super().prepare(op,screen)

    def dispatch(self,key):
        if self.before_send:
            fn=self.before_send
            self.before_send=None
            fn(key)
        value=super().dispatch(key)
        if self.after_send:
            fn=self.after_send
            self.after_send=None
            fn(key)
        return value


def fail(_):raise ValueError('FOREGROUND_CHANGED')


class ControlReturn(unittest.TestCase):
    def test_one_pause_budget_even_in_capture(self):
        import native
        w=Mock()
        w.active.return_value=12
        w.activity.side_effect=ValueError('USER_ACTIVE')
        with self.assertRaisesRegex(ValueError,'USER_ACTIVE'):
            native.observe(w,'word',hwnd=12,wait_for_input=False)
        w.control.settle.assert_not_called()

    def test_native_layer_does_not_retry_a_semantic_proof(self):
        import native
        for failure in ('user','window','race'):
            w=Mock()
            sample=dict(control_state='off',activity=[1,2,3],hwnd=12,app='word')
            command=dict(op='click',point=[11,12])
            with patch.object(native,'_preflight') as prep,patch.object(native,'dispatch_reviewed') as send:
                prep.return_value=(Mock(),None)
                if failure=='race':
                    send.side_effect=native.InputRace('USER_ACTIVE')
                else:
                    prep.side_effect=ValueError('USER_ACTIVE' if failure=='user' else 'FOREGROUND_CHANGED')
                with self.assertRaisesRegex(ValueError,'USER_ACTIVE|FOREGROUND_CHANGED') as caught:
                    native._act(w,sample,command,90,None,None)
                self.assertIs(type(caught.exception),ValueError)
                self.assertEqual(send.call_count,int(failure=='race'))
                self.assertEqual(prep.call_count,1)
                w.control.settle.assert_not_called()


    def test_wait_for_focus_only_after_return_of_the_original_window(self):
        d=Interrupt()
        d.before_send=fail
        def pending():
            d.loss_reason='FOCUS_UNKNOWN'
            d.signal=True
        d.during_wait=pending
        result=d.run()
        self.assertTrue(result['verified'])
        self.assertEqual(result['interruptions'][0]['focus_checks'],1)
        self.assertEqual(d.clicks,['a','b','summary'])
        d=Interrupt()
        d.loss_reason='FOCUS_UNKNOWN'
        d.signal=True
        self.assertEqual(d.run()['reason'],'FOCUS_UNKNOWN')
        self.assertFalse(d.clicks or d.waits)

    def test_repeated_focus_gaps_exhaust_the_budget_without_input(self):
        for ms in (150,2000):
            d=Interrupt()
            d.return_wait_ms=ms
            d.before_send=fail
            def gap():
                d.read=Mock(side_effect=ValueError('FOCUS_UNKNOWN'))
            d.during_wait=gap
            result=d.run()
            self.assertEqual(result['reason'],'FOCUS_UNKNOWN')
            self.assertLessEqual(result['return_ms'],ms)
            self.assertLessEqual(d.read.call_count,11)
            self.assertFalse(d.clicks or result['interruptions'][0]['restored'])

    def test_recovered_click_stops_if_the_focus_target_changed(self):
        d=Interrupt()
        d.after_send=lambda _:setattr(d,'signal',True)
        def gap():
            d.read=Mock(side_effect=[ValueError('FOCUS_UNKNOWN'),ValueError('TARGET_CHANGED')])
        d.during_wait=gap
        result=d.run()
        self.assertEqual(result['reason'],'TARGET_CHANGED')
        self.assertEqual(result['confirmed'],0)
        self.assertTrue(result['needs_recheck'])
        self.assertEqual(d.clicks,['a'])

    def test_pause_before_dispatch_rechecks_state_and_replans(self):
        d=Interrupt()
        d.before_send=fail
        d.during_wait=lambda:d.screen.update(a=control('on'),b=control('off',180))
        r=d.run()
        self.assertTrue(r['verified'])
        self.assertEqual(d.clicks,['b','summary'])
        self.assertEqual(d.refreshes[1][0],180)
        self.assertEqual(r['replans'],1)
        self.assertEqual(r['return_ms'],120.)
        self.assertEqual(r['interruptions'][0]['stage'],'before')
        self.assertTrue(r['interruptions'][0]['restored'])

    def test_initial_loss_has_no_authority_to_dispatch_earlier_steps(self):
        d=Interrupt()
        d.signal=True
        d.during_wait=lambda:d.screen.update(view('on','on'))
        r=d.run()
        self.assertTrue(r['verified'])
        self.assertEqual([row['stage'] for row in r['interruptions']],['start'])
        self.assertEqual(d.clicks,['summary'])

    def test_preparation_interruption_never_consumes_a_click(self):
        d=Interrupt()
        d.before=lambda:fail('')
        r=d.run()
        self.assertTrue(r['verified'])
        self.assertEqual(r['confirmed'],r['clicks'])
        self.assertEqual(d.clicks,['a','b','summary'])

    def test_after_click_only_the_result_is_observed(self):
        d=Interrupt()
        d.after_send=lambda _:setattr(d,'signal',True)
        r=d.run()
        self.assertTrue(r['verified'])
        self.assertEqual(r['interruptions'][0]['stage'],'after')
        self.assertEqual(d.clicks,['a','b','summary'])
        self.assertTrue(d.snapshots[2])

    def test_missing_effect_stops_without_second_dispatch(self):
        d=Interrupt()
        d.after_send=lambda _:setattr(d,'signal',True)
        d.during_wait=lambda:d.screen.update(a=control('off'))
        r=d.run()
        self.assertEqual((r['status'],r['reason']),('stopped','EFFECT_UNCONFIRMED'))
        self.assertEqual(d.clicks,['a'])
        self.assertTrue(r['needs_recheck'])

    def test_previous_effect_sample_is_not_counted_after_interruption(self):
        d=Interrupt()
        raw=d.read
        observed=[]
        def alternate(*,full=False):
            if len(d.clicks)==1:
                observed.append(full)
                if len(observed)==2:raise ValueError('GUI_BUSY')
            return raw(full=full)
        d.read=alternate
        self.assertTrue(d.run()['verified'])
        self.assertEqual(observed[:4],[False,False,True,False])

    def test_no_wait_after_uncertain_or_sent_exception(self):
        for value in ('sent','unknown'):
            d=Interrupt()
            def uncertain(k):
                d.clicks.append(k)
                d.delivery=value
                fail(k)
            d.dispatch=uncertain
            r=d.run()
            self.assertEqual(r['reason'],'FOREGROUND_CHANGED')
            self.assertTrue(r['needs_recheck'])
            self.assertFalse(d.waits)
            self.assertEqual(d.clicks,['a'])

    def test_all_terminal_conditions_stop_without_wait_or_action(self):
        for code in ('REQUEST_CANCELLED','ESC_STOPPED','ACCESS_DENIED','PROTECTED_FIELD','SHEET_CHANGED',
                     'HIT_CHANGED','CONTROL_PROTECTED','AMBIGUOUS_CONTROL','SCAN_STALE','TARGET_CHANGED',
                     'MODAL_OR_OWNED_WINDOW','OCCLUDED','EXPIRED','CONTROL_OWNER_CHANGED'):
            d=Interrupt()
            d.signal=True
            d.loss_reason=code
            r=d.run()
            self.assertEqual(r['reason'],code)
            self.assertFalse(d.waits or d.clicks)

    def test_no_wait_when_disabled(self):
        d=Interrupt()
        d.return_wait_ms=0
        d.before_send=fail
        r=d.run()
        self.assertEqual(r['reason'],'FOREGROUND_CHANGED')
        self.assertFalse(d.waits or d.clicks or r['interruptions'])

    def test_timeout_and_cancel_during_wait_are_final(self):
        for error in ('REQUEST_CANCELLED','TARGET_CHANGED','ESC_STOPPED','TARGET_NOT_FOREGROUND'):
            d=Interrupt()
            d.before_send=fail
            d.during_wait=Mock(side_effect=ValueError(error))
            r=d.run()
            self.assertEqual(r['reason'],error)
            self.assertFalse(r['interruptions'][0]['restored'])
            self.assertFalse(d.clicks)

    def test_timeout_does_not_extend_confirmation(self):
        d=Interrupt()
        d.before_send=fail
        d.hold=2.1
        r=d.run()
        self.assertEqual(r['reason'],'TARGET_NOT_FOREGROUND')
        self.assertFalse(d.clicks)

    def test_multiple_interruptions_have_a_bounded_total(self):
        d=Interrupt()
        d.return_wait_ms=3000
        d.hold=3.0
        gate=ReturnGate(d,lambda:d.time,20.)
        for _ in range(2):gate.restore(ValueError('USER_ACTIVE'),'after')
        with self.assertRaisesRegex(ValueError,'RETURN_BUDGET_USED'):
            gate.restore(ValueError('USER_ACTIVE'),'before')
        self.assertEqual(d.waits,[3.,3.])
        d=Interrupt()
        gate=ReturnGate(d,lambda:d.time,20.)
        for _ in range(3):gate.restore(ValueError('GUI_BUSY'),'before')
        with self.assertRaisesRegex(ValueError,'RETURN_BUDGET_USED'):
            gate.restore(ValueError('FOREGROUND_CHANGED'),'after')

    def test_changed_or_unavailable_control_after_return_cannot_trigger_input(self):
        d=Interrupt()
        d.signal=True
        d.during_wait=lambda:d.screen.clear()
        r=d.run()
        self.assertEqual(r['reason'],'NO_VERIFIED_ROUTE')
        self.assertFalse(d.clicks)

    def test_policy_is_bounded_in_the_reviewed_plan(self):
        request=dict(app='word',hwnd=10,document='sample.docx',selectors=[selector('checkbox')])
        for ms in (0,300,3000):runner.parse(request|dict(return_wait_ms=ms))
        for ms in (None,True,-1,3001,1.5,'500'):
            with self.assertRaisesRegex(ValueError,'CHECK_RETURN_WAIT'):runner.parse(request|dict(return_wait_ms=ms))


if __name__=='__main__':unittest.main()

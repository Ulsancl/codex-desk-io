"""In-memory delivery and foreground model. No desktop processes, windows or keyboard hooks."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
import sys
import unittest
BASE=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows/scripts')]
from office_pause import Delivery,Recovery,dispatch
from local_files import require


class Pause(unittest.TestCase):
    def setUp(self):
        self.h=33
        self.pid=90
        self.active=self.h
        self.now=0.
        self.pause=None
        self.title='selected.docx - Word'
        self.applied=[]
        self.intents=[]
        self.acks=[]
        self.deliveries=[]
        self.saves=0
        self.saved=0
        self.fail=''
        self.row=1
        self.reason='FOREGROUND_CHANGED'
        self.unit=1
        self.in_group=False
        self.clear=True
        w=Mock(spec=['active','visible_root','caption','owner','enabled','root','observation_ready','activity'])
        w.active.side_effect=lambda:self.active
        w.caption.side_effect=lambda h:self.title
        w.owner.return_value=(self.pid,'WINWORD.EXE','OpusApp')
        w.enabled.return_value=True
        w.root.return_value=self.h
        w.observation_ready.return_value=True
        w.activity.return_value=(12,30,40)
        self.state=dict(stage='active',attempted=0,committed=0,sha=sha256(b'original').hexdigest())
        self.store=NS(work=Path('selected.docx'),state=self.state,count=6,inputs=Mock(),record=Mock(),
                      root_ok=Mock(),work_bytes=Mock(return_value=b'original'),clock=Mock(),focus_review={})
        self.c=NS(pin=dict(hwnd=self.h,pid=self.pid,started=100,focus=38),
                  progress=NS(stage='word/batch_write'),proc=object(),owner=NS(exit_code=Mock(return_value=None)),
                  path=self.store.work,store=self.store,plan=NS(app='word',items=tuple(range(6))),
                  opened_title=sha256(self.title.encode()).hexdigest(),handoff=None,win=w,
                  check=Mock(),binding=Mock())
        self.client=NS(scalar=lambda obj,key:self.saved==len(self.applied))
        self.inspected_tables={1,2}
        self.w=w
        self.recovery=Recovery(self.c,self,now=lambda:self.now,delay=self.delay)
        self.live_calls=[]

    def delay(self,d):
        self.now+=d
        if self.pause:self.pause()
        elif self.now>=.1:self.active=self.h

    def interrupt(self,phase):
        if phase==self.fail:
            self.fail=''
            self.active=77
            raise ValueError(self.reason)

    @contextmanager
    def document(self):
        self.assertFalse(self.in_group)
        yield object(),None

    def verify(self,start,end,empty=False):
        self.assertFalse(self.in_group)
        self.live_calls.append((start,end,empty))
        require(self.applied==list(range(len(self.applied))) and
                (len(self.applied)<=start if empty else len(self.applied)>=end),'LIVE_BATCH_MISMATCH')

    def groups(self,start,end):
        for k in range(start,end,self.unit):
            group=tuple(range(k,min(k+self.unit,end)))
            yield k,None if len(group)==1 else NS(items=group)

    @contextmanager
    def writing(self,start,end):
        self.assertFalse(self.in_group)
        self.interrupt('opening')
        self.in_group=True
        try:
            yield self.write
            self.interrupt('leaving')
        finally:self.in_group=False

    def write(self,item,run=None):
        self.assertTrue(self.in_group)
        if item==self.row:self.interrupt('before')
        if item==self.row and self.fail=='formatted':
            with dispatch('NumberFormat'):pass
            self.interrupt('formatted')
        with dispatch('Value2' if self.c.plan.app=='excel' else 'Text' if run else 'InsertBefore'):
            self.deliveries.append(item)
            if item==self.row:self.interrupt('inside')
            self.applied.extend([item] if run is None else list(run.items))
        if item==self.row:self.interrupt('after')

    def intent(self,item,run,offset):
        self.intents.append(offset)
        self.state.update(stage='writing',attempted=offset)
        if item==self.row:self.interrupt('record')

    def acknowledge(self,offset,size):
        self.assertEqual(offset,len(self.applied))
        self.acks.append(offset)
        self.interrupt('witness')

    def apply(self):
        self.recovery.interval(0,6,self.intent,self.acknowledge)

    def save(self):
        self.interrupt('before-save')
        with dispatch('Save'):
            self.saves+=1
            self.interrupt('during-save')
            self.saved=len(self.applied)
            self.store.work_bytes.return_value=b'saved'
        self.interrupt('after-save')

    def confirm_saved(self):
        self.assertEqual(self.saved,6)

    def test_no_change_does_not_wait(self):
        self.apply()
        self.assertEqual(self.applied,list(range(6)))
        self.assertEqual(self.now,0)
        self.assertFalse(self.live_calls or self.store.focus_review)
        self.w.active.assert_not_called()

    def test_every_preflight_and_return_keeps_one_delivery_per_item(self):
        for app in ('excel','word'):
            for length in (1,2,3):
                for row in range(0,6,length):
                    for where in ('before','after'):
                        with self.subTest(app=app,group=length,position=row,where=where):
                            self.setUp()
                            self.c.plan.app=app
                            self.unit=length
                            self.row=row
                            self.fail=where
                            self.apply()
                            through=row if where=='before' else row+length
                            self.assertEqual(self.live_calls,[(0,through,False),(through,6,True)])
                            self.assertEqual(self.deliveries,list(range(0,6,length)))
                            self.assertEqual(self.acks,self.intents)
                            self.assertEqual(len(self.intents),6//length)
                            self.assertEqual(self.applied,list(range(6)))
                            self.assertEqual(self.c.progress.stage,'batch_write')
                            self.assertFalse(self.inspected_tables)
                            kind='written_before_return' if where=='after' else 'write_preflight'
                            self.assertEqual(self.store.focus_review,dict(checks=1,restored=1,**{kind:1}))

    def test_group_open_and_final_read_do_not_repeat_an_edit(self):
        for phase in ('opening','leaving'):
            self.setUp()
            self.fail=phase
            self.apply()
            self.assertEqual(self.applied,list(range(6)))
            self.assertEqual(self.acks,self.intents)
            self.assertEqual(self.deliveries,list(range(6)))
            self.assertEqual(self.store.focus_review,dict(checks=1,restored=1))

    def test_never_repeat_an_uncertain_write_or_a_partial_format_change(self):
        for step in ('inside','formatted'):
            self.setUp()
            self.fail=step
            with self.assertRaisesRegex(ValueError,'OFFICE_DELIVERY_UNCERTAIN'):self.apply()
            self.assertEqual(self.intents,[1,2])
            self.assertEqual(self.applied,[0])
            self.assertEqual(self.deliveries.count(1),int(step=='inside'))
            self.assertEqual(self.now,0)

    def test_record_and_acknowledgement_callbacks_are_never_replayed(self):
        for step in ('record','witness'):
            self.setUp()
            self.fail=step
            with self.assertRaisesRegex(ValueError,'FOREGROUND_CHANGED'):self.apply()
            self.assertEqual(self.deliveries,[0])
            self.assertEqual(self.now,0)

    def test_save_preflight_and_post_save_reread_both_dispatch_once(self):
        for when in ('before-save','after-save'):
            self.setUp()
            self.apply()
            self.state['stage']='saving'
            self.fail=when
            self.recovery.save(6)
            self.assertEqual(self.saves,1)
            self.assertEqual(self.saved,6)
            kind='saved_before_return' if when=='after-save' else 'save_preflight'
            self.assertEqual(self.store.focus_review[kind],1)

    def test_ambiguous_save_is_terminal(self):
        self.apply()
        self.state['stage']='saving'
        self.fail='during-save'
        with self.assertRaisesRegex(ValueError,'OFFICE_DELIVERY_UNCERTAIN'):self.recovery.save(6)
        self.assertEqual(self.saves,1)
        self.assertFalse(self.live_calls)

    def test_post_save_disagreement_never_sends_save_again(self):
        self.apply()
        self.state['stage']='saving'
        self.fail='after-save'
        def changed():
            self.active=self.h
            self.saved=0
        self.pause=changed
        with self.assertRaisesRegex(ValueError,'OFFICE_SAVE_STATE_CHANGED'):self.recovery.save(6)
        self.assertEqual(self.saves,1)

    def test_unknown_dispatch_path_is_not_acknowledged(self):
        self.write=lambda item,run=None:None
        with self.assertRaisesRegex(ValueError,'OFFICE_DELIVERY_UNCERTAIN'):self.apply()
        self.assertFalse(self.acks or self.deliveries)
        self.save=lambda:None
        with self.assertRaisesRegex(ValueError,'OFFICE_DELIVERY_UNCERTAIN'):self.recovery.save(0)

    def test_progress_budget_includes_the_live_read(self):
        self.fail='before'
        original=self.verify
        def slow(*args,**kwargs):
            original(*args,**kwargs)
            self.now+=3
        self.verify=slow
        with self.assertRaisesRegex(ValueError,'OFFICE_FOCUS_TIMEOUT'):self.apply()
        self.assertEqual(self.deliveries,[0])
        self.assertFalse(self.store.focus_review.get('restored'))

    def test_held_foreground_is_bounded_and_never_activated(self):
        self.fail='before'
        self.pause=lambda:None
        with self.assertRaisesRegex(ValueError,'OFFICE_FOCUS_TIMEOUT'):self.apply()
        self.assertEqual(self.deliveries,[0])
        self.assertLess(self.now,4.04)
        self.assertFalse(self.live_calls)
        self.assertEqual(self.store.focus_review,dict(checks=1))

    def test_conflicting_change_never_overwritten(self):
        self.fail='before'
        def change():
            self.active=self.h
            self.applied.append(99)
        self.pause=change
        with self.assertRaisesRegex(ValueError,'LIVE_BATCH_MISMATCH'):self.apply()
        self.assertEqual(self.deliveries,[0])
        self.assertEqual(self.applied,[0,99])

    def test_even_matching_unissued_user_edit_does_not_approve_transfer(self):
        self.fail='before'
        def change():
            self.active=self.h
            self.applied.append(1)
        self.pause=change
        with self.assertRaisesRegex(ValueError,'LIVE_BATCH_MISMATCH'):self.apply()
        self.assertEqual(self.deliveries,[0])

    def test_changed_checkpoint_or_application_state_stops(self):
        for why in ('document','record','disk','exit','handoff','process','focus','modal','saved'):
            with self.subTest(why=why):
                self.setUp()
                self.fail='after'
                def change():
                    self.active=self.h
                    if why=='document':self.title='different'
                    elif why=='record':self.store.record.check.side_effect=ValueError('PROGRESS_CHANGED')
                    elif why=='disk':self.store.work_bytes.return_value=b'other'
                    elif why=='exit':self.c.owner.exit_code.return_value=1
                    elif why=='handoff':self.c.handoff={}
                    elif why=='process':self.c.proc=object()
                    elif why=='focus':self.c.pin['focus']=202
                    elif why=='modal':self.w.enabled.return_value=False
                    elif why=='saved':self.saved=len(self.applied)
                self.pause=change
                with self.assertRaises(ValueError):self.apply()
                self.assertEqual(self.deliveries,[0,1])
                self.assertEqual(self.acks,[1])

    def test_new_user_input_requires_fresh_confirmation(self):
        self.fail='before'
        self.w.activity.side_effect=['start','changed','idle','idle']
        self.apply()
        self.assertEqual(len(self.live_calls),4)
        self.assertEqual(self.deliveries,list(range(6)))
        self.assertEqual(self.store.focus_review['restored'],1)

    def test_inactive_and_user_held_states_do_not_send(self):
        self.fail='before'
        self.w.observation_ready.return_value=False
        with self.assertRaisesRegex(ValueError,'OFFICE_FOCUS_TIMEOUT'):self.apply()
        self.assertFalse(self.live_calls)
        self.assertEqual(self.deliveries,[0])

    def test_cancel_while_away(self):
        self.fail='after'
        self.pause=lambda:setattr(self.c.check,'side_effect',ValueError('ESC_STOPPED'))
        with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):self.apply()
        self.assertLess(self.now,.04)
        self.assertEqual(self.deliveries,[0,1])

    def test_rejections_are_not_pauses(self):
        for reason in ('ACCESS_DENIED','PROTECTED_FIELD','TARGET_CHANGED','USER_CANCELLED',
                       'ESC_STOPPED','REQUEST_CANCELLED','TIMEOUT','OTHER_OPERATOR','WORKING_FILE_CHANGED'):
            self.setUp()
            self.reason=reason
            self.fail='before'
            with self.assertRaisesRegex(ValueError,reason):self.apply()
            self.assertFalse(self.live_calls or self.now or self.store.focus_review)

    def test_read_can_retry_only_once_and_only_on_matched_prefix(self):
        command=Mock(side_effect=[ValueError('GUI_BUSY'),'ready'])
        self.assertEqual(self.recovery.read(command,0,'prepare'),'ready')
        self.assertEqual(command.call_count,2)
        command=Mock(side_effect=ValueError('GUI_BUSY'))
        with self.assertRaisesRegex(ValueError,'GUI_BUSY'):self.recovery.read(command,0,'prepare')
        self.assertEqual(command.call_count,2)

    def test_request_has_a_finite_budget_across_multiple_interruptions(self):
        for _ in range(3):
            self.recovery.restore(ValueError('GUI_BUSY'),0,'prepare')
        with self.assertRaisesRegex(ValueError,'OFFICE_FOCUS_TIMEOUT'):
            self.recovery.restore(ValueError('GUI_BUSY'),0,'prepare')
        self.assertEqual(self.store.focus_review,dict(checks=3,restored=3))


class Dispatch(unittest.TestCase):
    def test_no_command_receipt_reuse_or_double_dispatch(self):
        with Delivery('write') as ticket:
            with dispatch('Item'):pass
            self.assertFalse(ticket.sent())
            with dispatch('NumberFormat'):pass
            with dispatch('Value2'):pass
            self.assertTrue(ticket.sent())
            with self.assertRaisesRegex(ValueError,'OFFICE_DELIVERY_UNCERTAIN'):
                with dispatch('Value2'):pass
        with self.assertRaisesRegex(ValueError,'NESTED_OFFICE_COMMAND'):
            with ticket:pass

    def test_nested_scope_and_wrong_command_refused(self):
        with Delivery('write'):
            with self.assertRaisesRegex(ValueError,'NESTED_OFFICE_COMMAND'):
                with Delivery('write'):pass
            with self.assertRaisesRegex(ValueError,'OFFICE_DELIVERY_UNCERTAIN'):
                with dispatch('Save'):pass
        with Delivery('save'):
            with dispatch('Save'):pass


if __name__=='__main__':unittest.main()

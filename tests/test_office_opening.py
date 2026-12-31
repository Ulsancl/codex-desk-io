"""Foreground changes are observations only. No Office process, input or live window."""
from hashlib import sha256
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch
BASE=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows/scripts')]
import office_opening as target


class Opening(unittest.TestCase):
    def setUp(self):
        self.win=w=Mock()
        self.state={'stage':'opening','attempted':0,'committed':0}
        self.title='test.docx - Word'
        self.other=71
        self.hwnd=54
        self.pid=19
        self.fg=self.hwnd
        self.id=(self.pid,'WINWORD.EXE','OpusApp')
        self.t=0
        self.stalls=0
        path=Path('test.docx')
        self.store=NS(state=self.state,work=path,root_ok=Mock(),inputs=Mock(),record=Mock(),clock=Mock())
        self.proc=NS(pid=self.pid,hwnd=self.hwnd,since=200,poll=Mock(return_value=None))
        self.ctx=NS(win=w,proc=self.proc,plan=NS(app='word',ext='.docx'),store=self.store,check=Mock(),
                    path=path,spec=dict(app='word',document=path.name),initial=b'private',handoff=None,
                    owner=None,pin=None,progress=NS(stage='batch_open'))
        w.active.side_effect=lambda:self.fg
        w.owner.side_effect=lambda _:self.id
        w.caption.side_effect=lambda _:self.title
        w.enabled.return_value=True
        w.root.return_value=self.hwnd
        w.observation_ready.return_value=True
        self.result=NS(target=NS(pid=self.pid),process_start=200,focus_class='_wwg')
        self.binding=self.enterContext(patch('native.exact_binding',return_value=self.result))
        self.disk=self.enterContext(patch('office_opening.read_local',return_value=self.ctx.initial))
        self.focus=self.enterContext(patch('document_focus.focus'))
        self.action=self.enterContext(patch('document_focus.request_focus'))
        self.during=None

    def pause(self,d):
        self.t+=d
        self.stalls+=1
        if self.during:self.during()

    def acquire(self):
        return target.acquire(self.ctx,self.hwnd,now=lambda:self.t,pause=self.pause)

    def test_ready_office_has_no_delay_or_activation(self):
        self.assertIs(self.acquire(),self.result)
        self.assertEqual(self.stalls,0)
        self.binding.assert_called_once_with(self.win,self.hwnd,'word',sha256(self.title.encode()).hexdigest())
        self.focus.assert_not_called()
        self.store.clock.mark.assert_not_called()

    def test_busy_then_ready_same_editor_with_no_second_request(self):
        self.fg=self.other
        self.win.observation_ready.side_effect=lambda:self.t>=.1
        def activate(*a,**kw):
            self.fg=self.hwnd
            raise ValueError('USER_ACTIVE')
        self.focus.side_effect=activate
        self.binding.side_effect=[ValueError('GUI_BUSY'),ValueError('FOCUS_UNKNOWN'),self.result]
        self.assertIs(self.acquire(),self.result)
        self.focus.assert_called_once()
        self.assertEqual([x.args[0] for x in self.store.clock.mark.call_args_list],['await_foreground','open_editor'])
        self.assertEqual(self.ctx.progress.stage,'batch_open')
        self.assertGreaterEqual(self.stalls,5)
        self.assertTrue(self.store.record.check.called)

    def test_foreground_moved_after_launch_does_not_activate_from_another_app(self):
        self.fg=self.other
        self.win.observation_ready.side_effect=lambda:self.stalls>0
        def move():self.fg=78 if self.stalls<5 else self.hwnd
        self.during=move
        self.assertIs(self.acquire(),self.result)
        self.focus.assert_not_called()
        self.assertEqual(self.stalls,5)

    def test_timeout_does_not_activate_twice_or_invent_a_binding(self):
        self.fg=self.other
        self.focus.side_effect=ValueError('FOREGROUND_CHANGED')
        with self.assertRaisesRegex(ValueError,'TARGET_NOT_FOREGROUND'):self.acquire()
        self.focus.assert_called_once()
        self.assertLess(self.t,4.04)
        self.binding.assert_not_called()

    def test_cannot_jump_to_later_owner_or_title(self):
        for what in ('identity','caption'):
            with self.subTest(what=what):
                self.id=(self.pid,'winword.exe','OpusApp')
                self.title='test.docx - Word'
                self.win.observation_ready.return_value=False
                def change():
                    if what=='identity':self.id=(22,'winword.exe','OpusApp')
                    else:self.title='other.docx - Word'
                self.during=change
                with self.assertRaisesRegex(ValueError,'TARGET_CHANGED'):self.acquire()
        self.focus.assert_not_called()
        self.binding.assert_not_called()

    def test_held_input_is_never_authority(self):
        self.win.observation_ready.return_value=False
        self.fg=self.other
        with self.assertRaisesRegex(ValueError,'USER_ACTIVE'):self.acquire()
        self.assertLess(self.t,4.04)
        self.focus.assert_not_called()
        self.binding.assert_not_called()

    def test_cancel_and_denial_are_terminal(self):
        self.fg=self.other
        for code in ('ESC_STOPPED','REQUEST_CANCELLED','ACCESS_DENIED','TARGET_CHANGED',
                     'UIA_UNAVAILABLE','MODAL_OR_OWNED_WINDOW','PROTECTED_FIELD'):
            with self.subTest(reason=code):
                self.focus.side_effect=ValueError(code)
                with self.assertRaisesRegex(ValueError,code):self.acquire()
        self.assertEqual(self.stalls,0)
        self.binding.assert_not_called()

    def test_cancel_while_waiting(self):
        self.win.observation_ready.return_value=False
        self.during=lambda:setattr(self.ctx.check,'side_effect',ValueError('ESC_STOPPED'))
        with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):self.acquire()
        self.assertEqual(self.stalls,1)
        self.binding.assert_not_called()

    def test_guarded_provider_rechecks_immediately_before_focus(self):
        self.fg=self.other
        def provider(w,spec,*,provider):
            provider(w,spec['hwnd'],self.pid,lambda:None)
        def simulate(w,h,pid,check):
            check()
            self.title='changed.docx - Word'
            check()
        self.focus.side_effect=provider
        self.action.side_effect=simulate
        with self.assertRaisesRegex(ValueError,'TARGET_CHANGED'):self.acquire()
        self.action.assert_called_once()
        self.binding.assert_not_called()

    def test_no_activation_after_changed_file_or_during_edit(self):
        self.fg=self.other
        self.disk.return_value=b'foreign'
        with self.assertRaisesRegex(ValueError,'WORKING_FILE_CHANGED'):self.acquire()
        for stage in ('writing','saving','active','committed','complete'):
            self.state['stage']=stage
            with self.assertRaisesRegex(ValueError,'NEW_WINDOW_REQUIRED'):self.acquire()
        self.state['stage']='opening'
        self.ctx.handoff={'proof':'x'}
        with self.assertRaisesRegex(ValueError,'NEW_WINDOW_REQUIRED'):self.acquire()
        self.focus.assert_not_called()

    def test_must_be_the_newly_owned_word_window(self):
        self.fg=self.other
        self.proc.hwnd=99
        with self.assertRaisesRegex(ValueError,'WORD_NOT_ISOLATED'):self.acquire()
        self.proc.hwnd=self.hwnd
        self.proc.pid=10
        with self.assertRaisesRegex(ValueError,'OFFICE_NOT_ISOLATED'):self.acquire()
        self.proc.pid=self.pid
        self.win.enabled.return_value=False
        with self.assertRaisesRegex(ValueError,'MODAL_OR_OWNED_WINDOW'):self.acquire()
        self.focus.assert_not_called()

    def test_excel_process_lifetime_and_real_edit_surface(self):
        self.ctx.plan=NS(app='excel',ext='.xlsx')
        self.ctx.path=self.store.work=Path('scoped.xlsx')
        self.ctx.spec=dict(app='excel',document='scoped.xlsx')
        self.title='scoped.xlsx - Excel'
        self.id=(self.pid,'EXCEL.EXE','XLMAIN')
        self.binding.side_effect=[NS(target=NS(pid=self.pid),focus_class='excel6'),
                                  NS(target=NS(pid=self.pid),focus_class='excel7')]
        self.assertEqual(self.acquire().focus_class,'excel7')
        self.assertEqual(self.stalls,1)
        self.proc.poll.return_value=2
        with self.assertRaisesRegex(ValueError,'APP_EXITED'):self.acquire()
        self.focus.assert_not_called()

    def test_foreground_switch_during_observation_only_rechecks_same_window(self):
        def inspect(*a):
            if self.stalls==0:self.fg=99
            return self.result
        self.binding.side_effect=inspect
        def restore():
            if self.stalls==3:self.fg=self.hwnd
        self.during=restore
        self.assertIs(self.acquire(),self.result)
        self.assertEqual((self.stalls,self.binding.call_count),(3,2))
        self.focus.assert_not_called()

    def test_busy_then_changed_file_prevents_binding(self):
        self.win.observation_ready.side_effect=lambda:self.stalls>0
        self.disk.return_value=b'changed'
        with self.assertRaisesRegex(ValueError,'WORKING_FILE_CHANGED'):self.acquire()
        self.focus.assert_not_called()


if __name__=='__main__':unittest.main()

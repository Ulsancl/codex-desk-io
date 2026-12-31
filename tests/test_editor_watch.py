"""Editor handoff protocol and stale-record tests. No process or window access."""
from pathlib import Path
import os
from tempfile import TemporaryDirectory
import sys
import time
import unittest
from unittest.mock import Mock,patch
from types import SimpleNamespace

BASE=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows/scripts')]
import batch,editor_watch
from batch_records import digest
from batch_store import Input,Store
from batch_window import Window
from jarvis_mcp import Session
from local_files import encode
from run_state import Progress
from local_files import AMBIGUOUS_EA,local_ea


class EditorHandoff(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.plan=root/'plan.json'
        self.doc=root/'private.txt'
        self.doc.write_bytes(b'\r\n\r\n')
        self.plan.write_bytes(encode(dict(schema=1,app='notepad',checkpoint_every=2,
                items=[dict(line=1,value='하나'),dict(line=2,value='둘'),dict(line=3,value='셋')])))
        self.input=Input(self.plan,self.doc)
        folder=root/'working'
        folder.mkdir()
        self.out=root/'new'
        self.s=Store(folder,self.input,resume=False)
        self.s.begin()
        self.s.write('writing',attempted=2,writes=2)
        self.t=dict(generation=1,committed=0,attempted=2,stage='writing',
                    signature=self.input.signature,record=digest(self.s.record.previous),
                    pin=dict(hwnd=1,pid=2,started=3,focus=4),time=time.perf_counter_ns(),
                    started=time.perf_counter_ns()-10000000,activity=7)
        self.spec=dict(mode='plan',request=str(self.plan),source=str(self.doc),out=str(self.out),
                       close_copy=True,recover_editor_once=True)

    def test_plan_is_explicit_and_has_no_write_or_window(self):
        s=Session()
        reply=s.call('document_batch',self.spec)
        self.assertTrue(reply['recover_editor_once'])
        self.assertNotEqual(reply['reviewed'],self.input.signature)
        self.assertFalse(self.out.exists())
        self.assertIsNone(s.win)
        wrong=dict(self.spec,mode='create',reviewed=reply['reviewed'])
        for change in (dict(close_copy=False),dict(recover_app=2),dict(recover_editor_once=False),
                       dict(out=str(self.out.with_name('different')))):
            with self.assertRaisesRegex(ValueError,'BATCH_INPUT_CHANGED'):
                s.call('document_batch',wrong|change)
        self.assertFalse(self.out.exists())

    def test_no_manual_live_handle_or_resuming_watcher(self):
        for change in (dict(recover_editor_once=1),dict(pin={'hwnd':1}),dict(result='any'),
                       dict(mode='resume',reviewed='a'*64),dict(mode='verify')):
            with self.assertRaises(ValueError):batch.from_mcp(self.spec|change)

    def test_fresh_scope_and_record_match(self):
        self.assertEqual(editor_watch.verify_attempt(self.s,self.t),self.input.raw)
        self.assertNotIn(b'focus',self.s.record.previous)
        self.assertNotIn(b'pid',self.s.record.previous)
        self.assertNotIn(b'activity',self.s.record.previous)

    def test_late_save_intent_never_recovered(self):
        self.s.acknowledged(2)
        self.s.write('saving')
        with self.assertRaisesRegex(ValueError,'NO_SAFE_EDITOR_POINT'):
            editor_watch.verify_attempt(self.s,self.t)
        with self.assertRaisesRegex(ValueError,'NO_SAFE_EDITOR_POINT'):
            editor_watch.validate(self.t|dict(stage='saving'),self.input)

    def saved(self):
        self.s.acknowledged(2)
        self.s.write('saving')
        raw='하나\r\n둘\r\n'.encode()
        self.s.work.write_bytes(raw)
        claims=[]
        recorder=editor_watch.observer(lambda request,_:claims.append(request['point']))
        ctx=SimpleNamespace(pin=self.t['pin'],check=lambda:None,win=SimpleNamespace(activity=lambda:(7,2,3)))
        self.s.editor_started=self.t['started']
        recorder.saved(self.s,ctx,digest(raw))
        ticket=claims[0]
        self.assertEqual(ticket['stage'],'verified_save')
        return raw,ticket

    def test_verified_bytes_bridge_exactly_one_record_change(self):
        raw,ticket=self.saved()
        previous=self.s.record.previous
        self.assertEqual(editor_watch.verify_attempt(self.s,ticket),raw)
        self.assertEqual(previous,self.s.record.previous)
        self.s.advance(raw,2)
        self.assertEqual(digest(self.s.record.previous),ticket['next_record'])
        self.assertEqual(editor_watch.verify_attempt(self.s,ticket),raw)
        with self.assertRaisesRegex(ValueError,'INVALID_CHECKPOINT'):
            self.s.write('committed',writes=3)
        # A plausible record with a different digest must still invalidate the ticket.
        self.s.write('committed',opening_rechecks=1)
        with self.assertRaisesRegex(ValueError,'NO_VERIFIED_SAVE'):editor_watch.verify_attempt(self.s,ticket)

    def test_saved_handoff_does_not_send_save_or_insert_again(self):
        raw,ticket=self.saved()
        ctx=SimpleNamespace(initial=raw,check_handoff=Mock(),handoff=ticket)
        editor=Mock(spec=['confirm_saved'])
        args=SimpleNamespace(events=False)
        pending=Store(self.s.root,self.input,resume=True)
        batch.confirm_saved_editor(args,pending,ctx,editor,ticket,Progress(3))
        self.assertIsNone(ctx.handoff)
        self.assertEqual(editor.confirm_saved.call_count,2)
        self.assertEqual(pending.state['saves'],1)
        self.assertEqual(pending.state['writes'],2)
        self.assertEqual(pending.state['retained'],0)
        self.assertEqual(pending.state['recovered_save'],2)
        self.assertEqual(pending.last(),raw)
        with self.assertRaisesRegex(ValueError,'NO_SAFE_EDITOR_POINT'):editor_watch.verify_attempt(pending,ticket)

    def test_committed_race_does_not_duplicate_checkpoint(self):
        raw,ticket=self.saved()
        self.s.advance(raw,2)
        ctx=SimpleNamespace(initial=raw,check_handoff=Mock(),handoff=ticket)
        with patch.object(self.s,'advance',side_effect=AssertionError('twice')):
            batch.confirm_saved_editor(SimpleNamespace(events=False),self.s,ctx,Mock(spec=['confirm_saved']),
                                      ticket,Progress(3))
        self.assertEqual(self.s.state['saves'],1)
        self.assertEqual(self.s.state['recovered_save'],2)

    def test_verified_save_requires_file_record_and_expected_commit(self):
        raw,ticket=self.saved()
        for change in (dict(saved='1'*64),dict(next_record='2'*64),dict(record='4'*64),
                       dict(saved=True),dict(stage='writing'),dict(attempted=1),dict(committed=2)):
            with self.subTest(change=change),self.assertRaises(ValueError):
                editor_watch.verify_attempt(self.s,ticket|change)
        self.s.work.write_bytes(self.input.raw)
        with self.assertRaisesRegex(ValueError,'WORKING_FILE_CHANGED'):
            editor_watch.verify_attempt(self.s,ticket)
        self.s.work.write_bytes(raw)
        self.s.checkpoint(2).write_bytes(b'partial')
        with self.assertRaisesRegex(ValueError,'CHECKPOINT_CHANGED'):
            editor_watch.verify_attempt(self.s,ticket)
        self.assertEqual(self.s.checkpoint(2).read_bytes(),b'partial')

    def test_saved_handoff_rejects_new_user_input_or_dirty_editor(self):
        raw,ticket=self.saved()
        for why in ('UNSAVED_WORK_COPY','EDITOR_INTERACTION_CHANGED','ESC_STOPPED','TARGET_CHANGED'):
            ctx=SimpleNamespace(initial=raw,check_handoff=Mock(),handoff=ticket)
            editor=Mock(spec=['confirm_saved'])
            if why=='UNSAVED_WORK_COPY':editor.confirm_saved.side_effect=ValueError(why)
            else:ctx.check_handoff.side_effect=ValueError(why)
            with self.assertRaisesRegex(ValueError,why):
                batch.confirm_saved_editor(SimpleNamespace(events=False),self.s,ctx,editor,ticket,Progress(3))
            self.assertEqual(self.s.state['stage'],'saving')
            self.assertFalse(self.s.checkpoint(2).exists())

    def test_verified_save_no_ticket_without_confirmed_prefix(self):
        with self.assertRaisesRegex(ValueError,'INVALID_CHECKPOINT'):self.s.write('saving')
        with self.assertRaisesRegex(ValueError,'NO_VERIFIED_SAVE'):
            self.s.expected_commit(digest(b'new'))
        self.assertEqual(self.s.state['committed'],0)

    def test_saved_handoff_rechecks_disk_even_if_hash_pair_is_consistent(self):
        raw,ticket=self.saved()
        bad='하나\r\n\r\n'.encode()
        self.s.work.write_bytes(bad)
        adjusted=ticket|dict(saved=digest(bad),next_record=self.s.expected_commit(digest(bad)))
        with self.assertRaises(ValueError):editor_watch.verify_attempt(self.s,adjusted)
        self.assertNotEqual(bad,raw)
        self.assertFalse(self.s.checkpoint(2).exists())

    def test_raw_save_cannot_be_used_from_public_tool(self):
        _,ticket=self.saved()
        for extra in (dict(saved=ticket['saved']),dict(live_point=ticket),dict(stage='verified_save')):
            with self.assertRaisesRegex(ValueError,'CHECK_BATCH_FIELDS'):
                batch.from_mcp(self.spec|extra)

    def test_public_tools_cannot_choose_or_rebind_a_test_executable(self):
        for args in (dict(notepad_copy=str(self.out)),dict(program=str(self.out)),dict(launcher='external')):
            with self.assertRaisesRegex(ValueError,'CHECK_BATCH_FIELDS'):
                batch.from_mcp(self.spec|args)
            with self.assertRaises(ValueError):
                Session().call('document_set',dict(mode='plan',apps=['notepad'],
                               source=str(self.s.root),out=str(self.out),**args))

    def test_isolated_copy_is_bound_to_the_reviewed_directory(self):
        cfg=batch.parse(['plan',str(self.plan),str(self.doc),'--out',str(self.out),
                         '--recover-editor-once','--close-copy'])
        plain=editor_watch.settings(cfg,self.input)
        cfg.notepad_copy='relative'
        with self.assertRaisesRegex(ValueError,'NOTEPAD_TEST_FOLDER_REQUIRED'):
            editor_watch.settings(cfg,self.input)
        cfg.notepad_copy=str(self.s.root)
        with patch('batch_window.classic_test_path',return_value=self.s.root/'notepad.exe'):
            key=editor_watch.settings(cfg,self.input)
        self.assertNotEqual(key,plain)
        cfg.mode='create'
        cfg.reviewed=key
        with patch('batch_window.classic_test_path',return_value=self.out/'notepad.exe'):
            with self.assertRaisesRegex(ValueError,'BATCH_INPUT_CHANGED'):
                editor_watch.settings(cfg,self.input)

    def test_isolated_copy_handoff_requires_the_owned_binary_pid_and_editor(self):
        exe=self.s.root/'notepad.exe'
        owner=SimpleNamespace(pid=22,program=lambda:exe)
        binding=SimpleNamespace(target=SimpleNamespace(hwnd=1),focus_class='edit')
        context=SimpleNamespace(notepad_copy=str(exe.parent),owner=owner,pin=dict(pid=22),
                    proc=None,plan=self.input.plan,binding=lambda:binding,
                    win=SimpleNamespace(owner=lambda h:(22,'notepad.exe','Notepad')))
        with patch('batch_window.classic_test_path',return_value=exe):
            self.assertIs(Window.confirm_classic(context),binding)
            for how in ('pid','program','editor','class','process'):
                with self.subTest(how=how):
                    backup=(owner.pid,owner.program,binding.focus_class,context.win.owner,context.proc)
                    if how=='pid':owner.pid=23
                    if how=='program':owner.program=lambda:self.out/'notepad.exe'
                    if how=='editor':binding.focus_class='richeditd2dpt'
                    if how=='class':context.win.owner=lambda h:(22,'notepad.exe','Other')
                    if how=='process':context.proc=SimpleNamespace(pid=22,poll=lambda:0)
                    with self.assertRaisesRegex(ValueError,'NOTEPAD_NOT_ISOLATED'):Window.confirm_classic(context)
                    owner.pid,owner.program,binding.focus_class,context.win.owner,context.proc=backup

    def test_notepad_file_confirmation_checks_text_and_the_dirty_marker(self):
        from batch_note import Adapter
        target=SimpleNamespace(target=SimpleNamespace(hwnd=1))
        ctx=SimpleNamespace(binding=lambda:target,path=Path('copy.txt'),
                            win=SimpleNamespace(caption=lambda h:'copy.txt - Notepad'))
        adapter=SimpleNamespace(ctx=ctx,check=Mock())
        Adapter.confirm_saved(adapter)
        self.assertEqual(adapter.check.call_count,1)
        ctx.win.caption=lambda h:'*copy.txt - Notepad'
        with self.assertRaisesRegex(ValueError,'UNSAVED_WORK_COPY'):Adapter.confirm_saved(adapter)

    def opening(self):
        bound=SimpleNamespace(target=SimpleNamespace(pid=22),process_start=30,focus=4)
        win=SimpleNamespace(owner=lambda h:(22,'excel.exe','XLMAIN'),active=lambda:11)
        ctx=SimpleNamespace(store=SimpleNamespace(state={'stage':'opening'},opening_rechecks=0),
            owner=SimpleNamespace(exit_code=lambda:None),win=win,check=lambda:None,proc=object(),
            pin=dict(hwnd=11,pid=22,started=30,focus=4),path=Path('job.xlsx'),
            plan=SimpleNamespace(app='excel'),handoff=None)
        names=self.enterContext(patch('batch_window.native.named_target',return_value=(11,'same')))
        read=self.enterContext(patch('batch_window.native.exact_binding'))
        delay=self.enterContext(patch('batch_window.time.sleep'))
        return ctx,names,read,delay,bound

    def test_opening_rechecks_only_pinned_busy_window(self):
        ctx,_,read,delay,bound=self.opening()
        read.side_effect=[ValueError('GUI_BUSY'),ValueError('FOCUS_UNKNOWN'),bound]
        self.assertIs(Window.binding(ctx),bound)
        self.assertEqual(ctx.store.opening_rechecks,2)
        self.assertEqual(delay.call_count,2)
        self.assertEqual(read.call_count,3)

    def test_opening_cannot_move_to_another_document_or_another_app(self):
        ctx,names,read,delay,_=self.opening()
        read.side_effect=ValueError('GUI_BUSY')
        names.side_effect=[(11,'same'),(11,'different')]
        with self.assertRaisesRegex(ValueError,'TARGET_CHANGED'):Window.binding(ctx)
        self.assertEqual(read.call_count,1)
        names.side_effect=None
        ctx.win.active=lambda:12
        with self.assertRaisesRegex(ValueError,'TARGET_CHANGED'):Window.binding(ctx)
        self.assertEqual(delay.call_count,1)

    def test_busy_during_write_or_handoff_cannot_retry(self):
        ctx,_,read,delay,_=self.opening()
        read.side_effect=ValueError('GUI_BUSY')
        for phase in ('ready','writing','active','saving','committed'):
            ctx.store.state['stage']=phase
            with self.assertRaisesRegex(ValueError,'GUI_BUSY'):Window.binding(ctx)
        ctx.store.state['stage']='opening'
        ctx.handoff=self.t
        with self.assertRaisesRegex(ValueError,'GUI_BUSY'):Window.binding(ctx)
        self.assertFalse(delay.called)

    def test_busy_is_bounded_and_denial_or_escape_is_immediate(self):
        ctx,_,read,delay,_=self.opening()
        for code in ('ACCESS_DENIED','ESC_STOPPED','TARGET_CHANGED','MODAL_OR_OWNED_WINDOW'):
            read.side_effect=ValueError(code)
            with self.assertRaisesRegex(ValueError,code):Window.binding(ctx)
        self.assertFalse(delay.called)
        read.side_effect=ValueError('GUI_BUSY')
        with self.assertRaisesRegex(ValueError,'GUI_BUSY'):Window.binding(ctx)
        self.assertEqual(delay.call_count,10)
        self.assertLess(sum(x.args[0] for x in delay.call_args_list),1.2)
        delay.reset_mock()
        with self.assertRaisesRegex(ValueError,'GUI_BUSY'):Window.binding(ctx)
        self.assertFalse(delay.called)
        ctx.check=Mock(side_effect=[None,ValueError('ESC_STOPPED')])
        with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):Window.binding(ctx)
        self.assertFalse(delay.called)

    def test_different_generation_checkpoint_and_file(self):
        for bad in (dict(generation=2),dict(stage='committed'),dict(signature='0'*64),
                    dict(record='1'*64),dict(attempted=3),dict(attempted=True)):
            with self.assertRaises(ValueError):editor_watch.verify_attempt(self.s,self.t|bad)
        self.s.work.write_bytes(b'edited')
        with self.assertRaisesRegex(ValueError,'WORKING_FILE_CHANGED'):
            editor_watch.verify_attempt(self.s,self.t)

    def test_age_and_handle_shape(self):
        for pin in (self.t['pin']|dict(hwnd=False),{'pid':2},self.t['pin']|dict(pid=0),self.t['pin']|dict(extra='x')):
            with self.assertRaisesRegex(ValueError,'BAD_LIVE_BINDING'):
                editor_watch.validate(self.t|dict(pin=pin),self.input)
        with patch.object(editor_watch.time,'perf_counter_ns',return_value=self.t['time']+5_000_000_001):
            with self.assertRaisesRegex(ValueError,'LIVE_BINDING_EXPIRED'):
                editor_watch.verify_attempt(self.s,self.t)

    def test_intervening_input_requires_review_only_on_handoff(self):
        context=SimpleNamespace(handoff=self.t,binding=lambda:True,win=SimpleNamespace(activity=lambda:(8,0,0)))
        with self.assertRaisesRegex(ValueError,'EDITOR_INTERACTION_CHANGED'):Window.check_handoff(context)
        context.win.activity=lambda:(7,0,0)
        Window.check_handoff(context)
        context.binding=lambda:(_ for _ in ()).throw(ValueError('FOREGROUND_CHANGED'))
        with self.assertRaisesRegex(ValueError,'FOREGROUND_CHANGED'):Window.check_handoff(context)

    def test_recovery_once_only(self):
        self.s.write('writing',editor_handoffs=1)
        with self.assertRaisesRegex(ValueError,'NO_SAFE_EDITOR_POINT'):
            editor_watch.verify_attempt(self.s,self.t|dict(record=digest(self.s.record.previous)))

    def test_unconfirmed_save_is_not_counted_as_retained(self):
        self.s.write('writing',handoff_attempts=1)
        self.assertNotIn('retained',self.s.state)
        with self.assertRaisesRegex(ValueError,'NO_SAFE_EDITOR_POINT'):
            editor_watch.verify_attempt(self.s,self.t|dict(record=digest(self.s.record.previous)))

    def test_interrupted_before_input_or_cancelled_is_not_a_restart(self):
        progress=Progress(3)
        with self.assertRaisesRegex(ValueError,'NO_SAFE_EDITOR_POINT'):
            editor_watch.rescue(None,self.input,progress,None)
        progress.cancel()
        with self.assertRaisesRegex(ValueError,'CANCELLED'):
            editor_watch.rescue(None,self.input,progress,self.t)

    @unittest.skipUnless(os.name=='nt','Windows file attributes')
    def test_ambiguous_attribute_requires_positive_local_file_evidence(self):
        info=self.doc.lstat()
        attrs=dict(st_mode=info.st_mode,st_ino=info.st_ino,st_dev=info.st_dev,st_nlink=1,
                   st_file_attributes=info.st_file_attributes|AMBIGUOUS_EA,
                   st_reparse_tag=0,st_size=info.st_size)
        if not local_ea(self.doc,SimpleNamespace(**attrs)):self.skipTest('No plain local file on a fixed drive')
        for change in [dict(st_nlink=2),dict(st_reparse_tag=1),dict(st_size=100),dict(st_ino=0)]:
            self.assertFalse(local_ea(self.doc,SimpleNamespace(**(attrs|change))))
        for bit in (0x200,0x400,0x1000,0x400000):
            self.assertFalse(local_ea(self.doc,SimpleNamespace(**(attrs|dict(st_file_attributes=attrs['st_file_attributes']|bit)))))

if __name__=='__main__':unittest.main()

"""No OS input, hooks, windows or OCR. Exercise the real operator with a simulated desktop."""
import sys
import io
import json
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills'/'jarvis-io'/'windows'/'scripts'),str(HERE)]
from test_jarvis_mcp import Doc,rpc,tool
from jarvis_mcp import Session,serve
from interaction import Interaction
from native_api import InputRace
import native


class Indicator:
    available=True
    def __init__(self):self.states=[]
    def hide(self):self.states.append('hidden')
    def show(self,hwnd,box,phase,point=None):self.states.append(phase)
    def close(self):self.states.append('closed')


class Live(Doc):
    def __init__(self):
        super().__init__()
        self.esc=False
        self.paint=Indicator()
        self.control=Interaction(self,self.paint)
    def get_key(self,vk):
        assert vk==0x1b
        return 0x8000 if self.esc else 0


class Continuation(unittest.TestCase):
    def setUp(self):
        self.win=Live()
        self.s=Session(self.win)
        self.addCleanup(self.s.close)
        self.s.request(rpc('initialize'))
        self.s.request(rpc('notifications/initialized',i=None))
        self.view=dict(app='notepad',document='bench.txt',editor_only=True,preview=True,prepare=True)
    def token(self,**opts):
        return self.s.call('observe',{**self.view,**opts})['ticket']
    def action(self,key):
        return dict(ticket=key,preview=True,action={'op':'type','text':'검증'})
    def act(self,key):
        return self.s.call('act',self.action(key))
    def test_ordinary_keys_and_pointer_can_continue_with_fresh_unchanged_view(self):
        for activity in [(32,4,9),(33,170,35)]:
            self.assertContinues(activity)
    def assertContinues(self,activity):
        key=self.token()
        self.win.intervention=activity
        count=self.win.calls
        result=self.act(key)
        self.assertTrue(result['dispatched'])
        self.assertEqual(result['rechecks'],1)
        self.assertEqual(self.win.calls,count+1)
        self.assertIn('wait',self.win.paint.states)
        self.assertIn('done',self.win.paint.states)
    def test_pointer_race_reobserves_before_matching_once(self):
        key=self.token()
        def move():
            self.win.before=None
            self.win.intervention=(99,70,70)
        self.win.before=move
        self.assertEqual(self.act(key)['rechecks'],1)
        self.assertEqual(self.win.calls,1)
    def test_busy_capture_does_not_cancel_task(self):
        def move():
            self.win.before=None
            self.win.intervention=(54,39,20)
        self.win.before=move
        first=self.s.call('observe',self.view)
        self.assertEqual(first['rechecks'],1)
        self.assertTrue(self.act(first['ticket'])['dispatched'])
    def test_read_only_does_not_copy_pixels_to_hash_or_issue_action(self):
        with patch.object(native,'framehash',side_effect=AssertionError('read-only digest')):
            result=self.s.call('observe',{**self.view,'prepare':False})
        self.assertIn('png',result)
        self.assertNotIn('ticket',result)
        self.assertEqual(self.win.calls,0)
    def test_foreground_return_requires_new_exact_frame(self):
        key=self.token()
        self.win.intervention=(57,34,20)
        handles=iter((444,444,21))
        with patch.object(self.win,'active',side_effect=lambda:next(handles,21)):
            self.assertTrue(self.act(key)['dispatched'])
        self.assertEqual(self.win.calls,1)
    def test_user_edit_and_caret_move_are_never_overwritten(self):
        key=self.token()
        self.win.intervention=(57,34,20)
        self.win.frame.putpixel((42,31),(250,250,250))
        with self.assertRaisesRegex(ValueError,'SCENE_CHANGED'):self.act(key)
        key=self.token()
        self.win.intervention=(62,129,35)
        self.win.scope[1][0]+=2
        with self.assertRaisesRegex(ValueError,'CARET_CHANGED'):self.act(key)
        self.assertEqual(self.win.calls,0)
    def word_token(self):
        self.win.label='bench.docx - Word'
        import hashlib
        tgt=self.win.bound.target._replace(app='word',title_digest=hashlib.sha256(self.win.label.encode()).hexdigest())
        self.win.bound=self.win.bound._replace(target=tgt,focus_class='_wwg')
        token=self.token(app='word',document='bench.docx')
        self.win.intervention=(66,5,14)
        return token
    def test_transient_word_caret_can_return_after_a_modifier_release(self):
        key=self.word_token()
        read=self.win.editor
        def first(b):
            scope=read(b)
            scope[1]=[]
            self.win.editor=read
            return scope
        self.win.editor=first
        self.assertTrue(self.act(key)['dispatched'])
        self.assertEqual(self.win.calls,1)
    def test_word_different_insertion_point_still_blocks_after_wait(self):
        key=self.word_token()
        self.win.scope[1][0]+=3
        with self.assertRaisesRegex(ValueError,'CARET_CHANGED'):self.act(key)
        self.assertEqual(self.win.calls,0)
    def test_word_escape_while_caret_is_unavailable(self):
        key=self.word_token()
        def changed(b):
            self.win.esc=True
            return [self.win.scope[0],[]]
        self.win.editor=changed
        with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):self.act(key)
        self.assertEqual(self.win.calls,0)
    def test_escape_during_capture_latched_and_explicit_resume_must_observe(self):
        key=self.token()
        self.win.before=lambda:setattr(self.win,'esc',True)
        with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):self.act(key)
        self.win.esc=False
        self.win.before=None
        with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):self.token()
        self.assertIsNone(self.s.pending)
        self.assertIn('stop',self.win.paint.states)
        self.assertEqual(self.win.calls,0)
        fresh=self.token(resume_after_escape=True)
        self.assertNotEqual(fresh,key)
        self.assertTrue(self.act(fresh)['dispatched'])
        self.assertEqual(self.win.calls,1)
    def test_short_escape_while_reviewing_invalidates_after_key_release(self):
        key=self.token()
        self.win.esc=True
        self.assertTrue(self.win.control.stopped.wait(1))
        self.win.esc=False
        failed=self.s.request(tool('act',**self.action(key)))['result']
        self.assertTrue(failed['isError'])
        self.assertIn('ESC_STOPPED',failed['content'][0]['text'])
        self.assertEqual(self.win.calls,0)
    def test_escape_during_settle_exits_without_queued_input(self):
        key=self.token()
        self.win.intervention=(52,10,5)
        def pending():
            self.win.esc=True
            return False
        self.win.observation_ready=pending
        with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):self.act(key)
        self.assertEqual(self.win.calls,0)
    def test_no_replay_when_escape_observed_after_send(self):
        key=self.token()
        send=self.win.dispatch
        def interrupt(*args):
            n=send(*args)
            self.win.esc=True
            return n
        self.win.dispatch=interrupt
        outcome=self.s.request(tool('act',**self.action(key)))['result']
        self.assertTrue(outcome['isError'])
        message=json.loads(outcome['content'][0]['text'])
        self.assertEqual(message['error'],'ESC_STOPPED')
        self.assertEqual(message['delivery'],'sent')
        self.assertEqual(self.win.calls,1)
        with self.assertRaises(ValueError):self.act(key)
        self.assertEqual(self.win.calls,1)
    def test_changed_document_requests_review_without_cancelling_the_job(self):
        key=self.token()
        self.win.frame.putpixel((60,45),(92,15,4))
        result=self.s.request(tool('act',**self.action(key)))['result']
        self.assertFalse(result['isError'])
        status=json.loads(result['content'][0]['text'])
        self.assertEqual(status['status'],'needs_review')
        self.assertEqual(status['delivery'],'not_sent')
        self.assertFalse(status['dispatched'])
        self.assertFalse(self.win.control.stopped.is_set())
        self.assertEqual(self.win.calls,0)
        self.assertTrue(self.act(self.token())['dispatched'])
        self.assertEqual(self.win.calls,1)
    def test_only_pre_send_races_are_repeatable(self):
        key=self.token()
        send=self.win.dispatch
        def race(*args):
            self.win.dispatch=send
            raise InputRace('USER_ACTIVE')
        self.win.dispatch=race
        self.assertEqual(self.act(key)['rechecks'],1)
        self.assertEqual(self.win.calls,1)
        key=self.token()
        with patch.object(self.win,'dispatch',side_effect=RuntimeError('DELIVERY_UNKNOWN')) as unknown:
            with self.assertRaises(RuntimeError):self.act(key)
        unknown.assert_called_once()
        with self.assertRaises(ValueError):self.act(key)
    def test_timeout_while_other_window_is_active_never_reads_it(self):
        key=self.token()
        with patch.object(self.win,'active',return_value=72),patch.object(self.win,'pixels') as pixels, \
             patch.object(native.time,'monotonic',side_effect=[1,8,9,10,11,12]):
            with self.assertRaisesRegex(ValueError,'TARGET_NOT_FOREGROUND'):self.act(key)
            pixels.assert_not_called()
        self.assertEqual(self.win.calls,0)
    def test_cancel_notification_during_wait_stops_before_send(self):
        key=self.token()
        self.win.intervention=(45,75,25)
        entered=threading.Event()
        done=threading.Event()
        def not_ready():
            entered.set()
            return False
        self.win.observation_ready=not_ready
        def lines():
            yield tool('act',**self.action(key))
            self.assertTrue(entered.wait(2))
            yield rpc('notifications/cancelled',{'requestId':1},i=None)
            self.assertTrue(done.wait(2))
        messages=iter(lines())
        class Reader:
            def readline(self,size):
                msg=next(messages,None)
                return (json.dumps(msg)+'\n').encode() if msg else b''
        class Writer(io.BytesIO):
            def flush(self):done.set()
        writer=Writer()
        with patch('jarvis_mcp.Session',return_value=self.s):
            serve(Reader(),writer)
        out=json.loads(writer.getvalue())['result']
        self.assertTrue(out['isError'])
        self.assertIn('REQUEST_CANCELLED',out['content'][0]['text'])
        self.assertEqual(self.win.calls,0)
        self.assertIsNone(self.s.pending)

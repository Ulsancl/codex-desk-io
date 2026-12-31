"""Synthetic guard and stdio tests. Never access the user's actual desktop."""
import base64
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from PIL import Image

HERE=Path(__file__).resolve().parent
S=HERE.parent/'skills'/'jarvis-io'/'windows'/'scripts'
sys.path[:0]=[str(S),str(HERE)]
import jarvis_mcp
import native
from native_api import Desktop
from test_native import Stub,B


def rpc(method,args=None,i=1):
    rq={'jsonrpc':'2.0','method':method,'params':args or {}}
    if i is not None:rq['id']=i
    return rq


def tool(name,**args):
    return rpc('tools/call',{'name':name,'arguments':args})


class Protocol(unittest.TestCase):
    def test_readiness_stops_on_escape_and_waits_for_button_release_and_quiet(self):
        win=Desktop.__new__(Desktop)
        held=set()
        win.get_key=lambda vk:0x8000 if vk in held else 0
        recent=[900]
        def last(pointer):
            pointer._obj.tick=recent[0]
            return True
        win.last=last
        win.tick64=lambda:1000
        self.assertFalse(win.observation_ready())
        recent[0]=750
        self.assertTrue(win.observation_ready())
        held.add(1)
        self.assertFalse(win.observation_ready())
        held.add(0x1B)
        with self.assertRaisesRegex(ValueError,'USER_ACTIVE'):
            win.observation_ready()
        held.clear()
        recent[0]=1001
        self.assertFalse(win.observation_ready())
        win.last=lambda _:False
        with self.assertRaisesRegex(ValueError,'INPUT_STATE_UNKNOWN'):
            win.observation_ready()
    def test_stdio_real_process_without_desktop(self):
        requests=[rpc('initialize',{'protocolVersion':'2025-06-18'}),
                  rpc('notifications/initialized',i=None),rpc('tools/list',i=2),
                  tool('health'),rpc('ping',i=3)]
        result=subprocess.run([sys.executable,'-I','-B',str(S/'jarvis_mcp.py'),'--stdio'],
            input=b''.join((json.dumps(x)+'\n').encode() for x in requests),
            capture_output=True,timeout=16,check=True)
        out=[json.loads(line)['result'] for line in result.stdout.splitlines()]
        self.assertEqual(len(out),4)
        self.assertEqual(out[0]['protocolVersion'],'2025-06-18')
        self.assertEqual([item['name'] for item in out[1]['tools']],['health','chrome_tables','research_set','study_workflow','compare_pdf','review_files','plan_goals','document_progress','document_batch','document_set','run_goals','locate','observe','act','desktop_plan','desktop_run','desktop_scan','desktop_progress','desktop_seek','desktop_table','desktop_target','desktop_acquire','desktop_scene','desktop_step','chrome_pages','chrome_access','chrome_explore','chrome_login'])
        by_name={t['name']:t['annotations']['readOnlyHint'] for t in out[1]['tools']}
        self.assertFalse(by_name['act'])
        self.assertFalse(by_name['desktop_run'])
        self.assertTrue(by_name['desktop_plan'])
        self.assertTrue(by_name['desktop_scan'])
        self.assertFalse(json.loads(out[2]['content'][0]['text'])['window_access'])
        self.assertEqual(out[3],{})
    def test_uninitialized_and_unknown(self):
        s=jarvis_mcp.Session()
        self.assertIn('error',s.request(tool('observe')))
        self.assertIsNone(s.win)
        s.request(rpc('initialize'))
        self.assertIn('error',s.request(rpc('tools/list')))
        s.request(rpc('notifications/initialized',i=None))
        self.assertIn('error',s.request(rpc('unknown')))
        self.assertTrue(s.request(tool('shell'))['result']['isError'])
        self.assertIsNone(s.win)
    def test_invalid_json_duplicate_keys_and_no_echo(self):
        msg=b'{"id":1,"secret":"private","id":2}\n'
        buf=io.BytesIO()
        jarvis_mcp.serve(io.BytesIO(msg),buf)
        self.assertNotIn(b'private',buf.getvalue())
        self.assertEqual(json.loads(buf.getvalue())['error']['code'],-32700)


class Doc(Stub):
    def __init__(self):
        super().__init__()
        self.label='bench.txt - 메모장'
        self.bound=B._replace(target=B.target._replace(title_digest=hashlib.sha256(self.label.encode()).hexdigest()))
        self.scope=[[7,10,246,95],[9,30,1,17]]
    def editor(self,b):
        return [v[:] for v in self.scope]
    def caption(self,h):
        return self.label
    def valid(self,h):
        return h==self.bound.target.hwnd
    def observation_ready(self):
        return True


class Operations(unittest.TestCase):
    def setUp(self):
        self.w=Doc()
        self.s=jarvis_mcp.Session(self.w)
        self.s.request(rpc('initialize'))
        self.s.request(rpc('notifications/initialized',i=None))
        self.view=dict(app='notepad',document='bench.txt',preview=True,prepare=True,editor_only=True)
        self.action=dict(op='type',text='직접 입력')
    def view_token(self):
        return self.s.call('observe',self.view)['ticket']
    def act(self,ticket,action=None,**args):
        return self.s.call('act',dict(ticket=ticket,action=action or self.action,preview=True,**args))
    def test_named_targets(self):
        for caption in ('bench.docx  -  호환성 모드 - Word','bench.docx - Word',
                        'bench.docx [Compatibility Mode] - Microsoft Word'):
            self.assertTrue(native.document_title('word','bench.docx',caption))
        self.assertTrue(native.document_title('notepad','bench.txt','*bench.txt - 메모장'))
        for title in ('bench.txt2 - 메모장','1bench.txt - 메모장','bench.txt - other','bench.txt - 메모장 (2)'):
            self.assertFalse(native.document_title('notepad','bench.txt',title))
        for name in ('/bad.txt','..\\bad.txt','XX.exe','','foo:bar.txt','bad.txt\n'):
            with self.assertRaises(ValueError):native.document_name('notepad',name)
    def test_return_only_editor_pixels(self):
        out=self.s.request(tool('observe',**self.view))['result']['content']
        self.assertNotIn('png',json.loads(out[0]['text']))
        self.assertNotIn('bench.txt',out[0]['text'])
        with Image.open(io.BytesIO(base64.b64decode(out[1]['data']))) as img:
            self.assertEqual(img.size,(239,85))
    def test_reviewed_result_handoff_is_single_use(self):
        ticket=self.view_token()
        out=self.act(ticket,prepare_next=True)
        self.assertTrue(out['changed'])
        self.assertFalse(out['verified'])
        next_ticket=out['ticket']
        self.assertNotEqual(ticket,next_ticket)
        self.assertEqual(self.w.calls,1)
        out=self.act(next_ticket,{'op':'save','document':'bench.txt'})
        self.assertEqual(out['status'],'SAVE_SENT_CHECK_FILE')
        self.assertFalse(out['verified'])
        with self.assertRaises(ValueError):self.act(next_ticket)
        self.assertEqual(self.w.calls,2)
    def test_ticket_not_shared_or_replayed(self):
        token=self.view_token()
        second=jarvis_mcp.Session(self.w)
        with self.assertRaises(ValueError):second.call('act',{'ticket':token,'action':self.action,'preview':True})
        self.s.request(rpc('notifications/cancelled',i=None))
        with self.assertRaises(ValueError):self.act(token)
        old=self.view_token()
        self.view_token()
        with self.assertRaises(ValueError):self.act(old)
        self.assertEqual(self.w.calls,0)
    def test_no_mouse_on_partial_frame(self):
        with self.assertRaisesRegex(ValueError,'EDITOR_ONLY'):
            self.act(self.view_token(),{'op':'click','point':[80,60]})
        self.assertEqual(self.w.calls,0)
    def test_wait_only_checks_handles_until_the_requested_window_is_in_front(self):
        handle=self.w.bound.target.hwnd
        handles=iter([98,77,handle])
        with patch.object(self.w,'active',side_effect=lambda:next(handles,handle)), \
             patch.object(self.w,'caption',wraps=self.w.caption) as caption, \
             patch.object(native.time,'sleep') as sleep:
            out=self.s.call('observe',{**self.view,'hwnd':handle,'wait_for_target_ms':2000})
        self.assertIn('waited_ms',out)
        self.assertIn('ticket',out)
        self.assertEqual(sleep.call_count,2)
        caption.assert_called_once_with(handle)
        self.assertEqual(self.w.calls,0)
    def test_foreground_timeout_reads_no_unrelated_title_or_pixels(self):
        old=self.view_token()
        with patch.object(self.w,'active',return_value=57), \
             patch.object(self.w,'caption') as caption,patch.object(self.w,'pixels') as pixels:
            with self.assertRaisesRegex(ValueError,'TARGET_NOT_FOREGROUND'):
                self.s.call('observe',{**self.view,'hwnd':21,'wait_for_target_ms':2})
            with self.assertRaisesRegex(ValueError,'TARGET_GONE'):
                self.s.call('observe',{**self.view,'hwnd':98,'wait_for_target_ms':50})
            caption.assert_not_called()
            pixels.assert_not_called()
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):self.act(old)
        self.assertEqual(self.w.calls,0)
    def test_wait_for_pointer_release_only_before_a_new_observation(self):
        args={**self.view,'hwnd':21,'wait_for_target_ms':2000,'prepare':False}
        with patch.object(self.w,'observation_ready',side_effect=[False,False,True]), \
             patch.object(native.time,'sleep') as delay:
            result=self.s.call('observe',args)
            self.assertEqual(delay.call_count,2)
            self.assertNotIn('ticket',result)
        with patch.object(self.w,'observation_ready',return_value=False), \
             patch.object(self.w,'active',side_effect=[21,22]),patch.object(self.w,'pixels') as pixels:
            with self.assertRaisesRegex(ValueError,'FOREGROUND_CHANGED'):self.s.call('observe',args)
            pixels.assert_not_called()
        with patch.object(self.w,'observation_ready',return_value=False):
            with self.assertRaisesRegex(ValueError,'USER_ACTIVE'):
                self.s.call('observe',{**args,'wait_for_target_ms':3})
        self.assertEqual(self.w.calls,0)
    def test_can_only_wait_for_a_named_document_and_a_known_window(self):
        for args in ({'wait_for_target_ms':100},*({'hwnd':21,'wait_for_target_ms':v} for v in (0,-1,True,4001,2.3))):
            with self.assertRaisesRegex(ValueError,'WAIT_REQUIRES_EXACT_TARGET'):
                self.s.call('observe',{**self.view,**args})
        with self.assertRaisesRegex(ValueError,'UNEXPECTED_FIELDS'):
            self.act(self.view_token(),wait_for_target_ms=500)
        with self.assertRaisesRegex(ValueError,'CHECK_SAVED_FILE_FIRST'):
            self.act(self.view_token(),{'op':'save','document':'bench.txt'},prepare_next=True)
        self.assertEqual(self.w.calls,0)
    def test_wrong_document_or_untyped_action(self):
        for action in ({'op':'save','document':'other.txt'},{'op':'save','document':'bench.xlsx'},
                       {'op':'save','document':'bench.txt','keys':'anything'},
                       {'op':'commit_cell','document':'bench.txt'},{'op':'send'}):
            with self.assertRaises(ValueError):self.act(self.view_token(),action)
        self.assertEqual(self.w.calls,0)
    def test_commit_only_while_editing_and_save_only_after_commit(self):
        editing=B._replace(target=B.target._replace(app='excel'),focus_class='excel6')
        sheet=editing._replace(focus_class='excel7')
        commit={'op':'commit_cell','document':'bench.xlsx'}
        save={'op':'save','document':'bench.xlsx'}
        native.check_action(editing,commit)
        native.check_action(sheet,save)
        with self.assertRaisesRegex(ValueError,'UNVERIFIED_CELL'):
            native.check_action(sheet,commit)
        with self.assertRaisesRegex(ValueError,'UNVERIFIED_EDIT_FIELD'):
            native.check_action(editing,save)
        for value in ('  =3+4','+1','-2','@SUM(A1)'):
            with self.assertRaisesRegex(ValueError,'FORMULA_BLOCKED'):
                native.check_action(sheet,{'op':'type','text':value})
    def test_invalid_actions_and_expiry_never_dispatch(self):
        token=self.view_token()
        bad=self.s.request(tool('act',ticket=token,action={'op':'save'},preview=True))
        self.assertTrue(bad['result']['isError'])
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):self.act(token)
        token=self.view_token()
        now=self.w.tick64()
        with patch.object(self.w,'tick64',return_value=now+native.TTL_MS+1):
            with self.assertRaisesRegex(ValueError,'EXPIRED'):self.act(token)
        self.assertEqual(self.w.calls,0)
    def test_bad_document_or_changed_title_stops_before_delivery(self):
        token=self.view_token()
        self.w.label='another.txt - 메모장'
        with self.assertRaisesRegex(ValueError,'CHECK_DOCUMENT_TITLE'):
            self.act(token,{'op':'save','document':'bench.txt'})
        self.assertEqual(self.w.calls,0)
    def test_no_handoff_after_unknown_outcome(self):
        token=self.view_token()
        with patch.object(self.w,'dispatch',side_effect=RuntimeError('DELIVERY_UNKNOWN')):
            result=self.s.request(tool('act',ticket=token,action=self.action,preview=True,prepare_next=True))
        self.assertTrue(result['result']['isError'])
        self.assertFalse(json.loads(result['result']['content'][0]['text'])['retry'])
        self.assertIsNone(self.s.pending)
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):self.act(token)
    def test_target_revalidated_after_handoff(self):
        token=self.act(self.view_token(),prepare_next=True)['ticket']
        self.w.frame.putpixel((40,40),(50,50,50))
        with self.assertRaisesRegex(ValueError,'SCENE_CHANGED'):self.act(token)
        self.assertEqual(self.w.calls,1)
    def test_editor_pixel_and_caret_guard(self):
        token=self.view_token()
        self.w.frame.putpixel((5,2),(255,255,255))
        self.w.frame.putpixel((9,30),(255,255,255))
        self.assertTrue(self.act(token)['dispatched'])
        for point in ((9,29),(10,30),(8,35),(9,47)):
            t=self.view_token()
            self.w.frame.putpixel(point,(0,0,0))
            with self.assertRaisesRegex(ValueError,'SCENE_CHANGED'):self.act(t)
        t=self.view_token()
        self.w.scope[1][0]+=1
        with self.assertRaisesRegex(ValueError,'CARET_CHANGED'):self.act(t)
        self.assertEqual(self.w.calls,1)
    def test_word_caret_is_exact_column_and_height(self):
        b=B._replace(target=B.target._replace(app='word'))
        source=self.w.scope
        for v,ok in (([9,31,1,17],True),([9,32,1,17],False),([8,30,1,17],False),([9,31,2,17],False),([],False)):
            self.assertEqual(native.same_editor(b,source,[source[0],v]),ok)
    def test_sensitive_scope_requires_full_name(self):
        for extra in ({'preview':False},{'crop':[2,2,10,10]},{'editor_only':'yes'},{'unknown':True}):
            with self.assertRaises(ValueError):self.s.call('observe',{**self.view,**extra})
        self.assertEqual(self.w.calls,0)


if __name__=='__main__':unittest.main()

from unittest import TestCase
from pathlib import Path
import sys
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/windows/scripts'),str(Path(__file__).resolve().parent)]
from test_targets import Candidate
import document_focus


class Focus(TestCase):
    def setUp(self):
        self.win=Candidate('word')
        self.win.active_id=100
        self.opts=self.win.plan()|dict(hwnd=21)
        self.calls=0

    def activate(self,win,handle,pid,check):
        check()
        self.calls+=1
        win.active_id=handle

    def test_confirm_single_document_without_capture(self):
        for app in ('word','excel','notepad'):
            win=Candidate(app)
            win.active_id=311
            args=win.plan()|dict(hwnd=21)
            result=document_focus.focus(win,args,provider=self.activate)
            self.assertTrue(result['foreground'])
            self.assertFalse(result['input_ready'] or result['already_active'])
            again=document_focus.focus(win,args,provider=self.activate)
            self.assertTrue(again['already_active'])
            self.assertEqual(win.calls,0)
        self.assertEqual(self.calls,3)

    def test_refuses_invalid_or_ambiguous_binding(self):
        for extra in [dict(app='paint'),dict(document='x.docx'),dict(hwnd=True),
                      dict(hwnd=142),dict(prepare=True),dict(op='act')]:
            with self.assertRaises(ValueError):
                document_focus.focus(self.win,self.opts|extra,provider=self.activate)
        self.win.available.append(24)
        with self.assertRaises(ValueError):
            document_focus.focus(self.win,self.opts,provider=self.activate)
        self.assertEqual(self.calls,0)

    def test_input_or_target_switch_stops(self):
        for key in ('active_id','label','intervention'):
            win=Candidate('word')
            win.active_id=200
            def provider(w,h,pid,check):
                setattr(w,key,{'active_id':55,'label':'changed','intervention':(1,2,3)}[key])
                check()
                self.fail('should have stopped')
            with self.assertRaises(ValueError):
                document_focus.focus(win,self.opts,provider=provider)
        self.win.observation_ready=lambda:False
        with self.assertRaisesRegex(ValueError,'USER_ACTIVE'):
            document_focus.focus(self.win,self.opts,provider=self.activate)

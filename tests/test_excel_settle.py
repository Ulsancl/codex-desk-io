"""An Excel selection may animate after the Tab event. No real windows or input."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
from jarvis_mcp import Session
import native
from test_targets import Candidate


class AnimatedGrid(Candidate):
    def __init__(self):
        super().__init__('excel')
        self.bound=self.bound._replace(focus_class='excel6')
        self.frames=0
        self.motion=[23,28,32,32,32,32,32]
        self.change=None
        self.grid=True

    def dispatch(self,b,action,activity):
        self.calls+=1
        if action['op']=='commit_cell' and self.grid:
            self.bound=self.bound._replace(focus_class='excel7')
        return 2

    def pixels(self,b):
        if self.calls:
            self.frames+=1
            index=min(len(self.motion)-1,self.frames-1)
            self.frame=Image.new('RGB',(250,100),'white')
            self.frame.paste((9,190,8),(self.motion[index],20,self.motion[index]+2,89))
            if self.change:self.change(self.frames)
        return self.frame


class Handoff(unittest.TestCase):
    def setUp(self):
        self.w=AnimatedGrid()
        self.s=Session(self.w)
        self.addCleanup(self.s.close)
        self.view=self.w.plan()|dict(hwnd=21,preview=True,editor_only=True,prepare=True)
        self.commit=dict(op='commit_cell',document='probe.xlsx')
        self.save=dict(op='save',document='probe.xlsx')
        self.value=100
        self.clock=patch.object(native.time,'perf_counter',side_effect=lambda:self.value)
        self.sleep=patch.object(native.time,'sleep',side_effect=self.advance)
        for ctx in (self.clock,self.sleep):
            ctx.start()
            self.addCleanup(ctx.stop)

    def advance(self,delta):self.value+=delta

    def token(self,**kw):return self.s.call('observe',self.view|kw)['ticket']

    def act(self,key,action,**kw):
        return self.s.call('act',dict(ticket=key,preview=True,action=action)|kw)

    def pending_save(self):return self.act(self.token(),self.commit,prepare_save=True)

    def test_only_last_identical_frame_can_produce_a_save_offer(self):
        data=self.pending_save()
        self.assertTrue(data['settled'])
        self.assertGreaterEqual(data['grid_frames'],6)
        self.assertEqual(data['next_action'],'save')
        self.assertEqual(self.w.calls,1)
        self.assertNotIn('probe.xlsx',str(self.s.pending))
        saved=self.act(data['ticket'],self.save)
        self.assertEqual(saved['status'],'SAVE_SENT_CHECK_FILE')
        self.assertEqual(self.w.calls,2)
        self.assertFalse(saved['verified'])
        self.assertNotIn('ticket',saved)

    def test_save_only_cannot_be_repurposed(self):
        key=self.pending_save()['ticket']
        with self.assertRaisesRegex(ValueError,'SAVE_ONLY_TICKET'):
            self.act(key,dict(op='type',text='other'))
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):self.act(key,self.save)
        self.assertEqual(self.w.calls,1)

    def test_wrong_document_does_not_save(self):
        key=self.pending_save()['ticket']
        with self.assertRaisesRegex(ValueError,'SAVE_ONLY_TICKET'):
            self.act(key,self.save|dict(document='other.xlsx'))
        self.assertEqual(self.w.calls,1)

    def test_no_matching_pair_and_no_repeated_tab(self):
        self.w.motion=list(range(25,90))
        result=self.pending_save()
        self.assertFalse(result['settled'])
        self.assertEqual(result['handoff_stopped'],'GRID_NOT_SETTLED')
        self.assertNotIn('ticket',result)
        self.assertEqual(self.w.calls,1)
        self.assertIsNone(self.s.pending)

    def test_in_edit_mode_without_a_grid(self):
        self.w.grid=False
        result=self.pending_save()
        self.assertEqual(result['status'],'CHECK_TRANSITION')
        self.assertFalse(result['settled'])
        self.assertNotIn('ticket',result)
        self.assertEqual(self.w.calls,1)

    def test_manual_activity_after_delivery_is_not_a_save_request(self):
        def change(frame):
            if frame==3:self.w.intervention=(876,28,9)
        self.w.change=change
        result=self.pending_save()
        self.assertEqual(result['delivery'],'sent')
        self.assertEqual(result['handoff_stopped'],'USER_ACTIVE')
        self.assertFalse(result['settled'])
        self.assertNotIn('ticket',result)
        self.assertEqual(self.w.calls,1)

    def test_original_result_is_immediate_without_handoff(self):
        result=self.act(self.token(),self.commit)
        self.assertEqual(self.w.frames,1)
        self.assertEqual(self.w.calls,1)
        self.assertNotIn('ticket',result)

    def test_no_mixed_or_invalid_requests(self):
        for change in [dict(prepare_next=True),dict(prepare_save=1),dict(prepare_save='yes'),
                       dict(preview=False),dict(action=dict(op='type',text='unsuitable'))]:
            with self.assertRaises(ValueError):
                self.s.call('act',dict(ticket=self.token(),preview=True,action=self.commit,prepare_save=True)|change)
        key=self.token(editor_only=False)
        with self.assertRaisesRegex(ValueError,'SAVE_HANDOFF_SCOPE'):self.act(key,self.commit,prepare_save=True)
        self.assertEqual(self.w.calls,0)


if __name__=='__main__':unittest.main()

"""Synthetic blink/no-blink scenes. No Windows or keyboard access."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
import caret_read
from jarvis_mcp import Session
import native
from test_jarvis_mcp import Doc


class Clock:
    def __init__(self):self.value=0
    def now(self):return self.value
    def advance(self,sec):self.value+=sec


class Selection(unittest.TestCase):
    def setUp(self):
        self.plan=dict(wait_for_caret_ms=300,regions=[dict(id='sample',crop=[2,3,185,76],preview=True)])
        self.scope=[[16,18,227,107],[96,72,1,1]]
        self.clear=Image.new('RGB',(250,120),'white')
        self.clear.paste('#334455',(114,54,122,68))
        self.on=self.clear.copy()
        self.on.paste('black',(96,47,100,72))
        self.clock=Clock()

    def select(self,first,second,check=lambda:None):
        return caret_read.select(first,self.plan,self.scope,lambda:second,check,
                                 clock=self.clock.now,pause=self.clock.advance)

    def test_visible_caret_returns_one_unmodified_natural_frame(self):
        before=self.on.tobytes()
        result,meta=self.select(self.on,self.clear)
        self.assertIs(result,self.clear)
        self.assertEqual(meta['status'],'clear_phase')
        self.assertEqual(meta['frames'],2)
        self.assertEqual(self.on.tobytes(),before)
        quick,meta=self.select(self.clear,self.on)
        self.assertIs(quick,self.clear)
        self.assertEqual(meta['frames'],1)
        self.assertEqual(meta['status'],'no_stem')

    def test_dark_editor_and_tall_caret(self):
        self.scope[1]=[96,47,2,25]
        on=Image.new('RGB',self.on.size,'#191919')
        off=on.copy()
        on.paste('white',(96,47,98,72))
        pic,state=self.select(on,off)
        self.assertIs(pic,off)
        self.assertEqual(state['status'],'clear_phase')

    def test_missing_caret_outside_or_masked_never_triggers_another_capture(self):
        for scope in ([],[0,0,1,20],[43,100,1,9],[90,65,8,22],[160,155,1,8]):
            self.scope[1]=scope
            frame,meta=self.select(self.on,None)
            self.assertIs(frame,self.on)
            self.assertEqual(meta['status'],'not_evaluated')
        self.scope[1]=[96,72,1,1]
        self.plan['masks']=[[80,29,1,2]]
        frame,meta=self.select(self.on,None)
        self.assertIs(frame,self.on)
        self.assertEqual(meta['status'],'not_evaluated')

    def test_another_change_in_scope_refuses_the_pair_outside_or_masked_does_not(self):
        changed=self.clear.copy()
        changed.putpixel((100,83),(1,2,3))
        with self.assertRaisesRegex(ValueError,'SCENE_CHANGED'):self.select(self.on,changed)
        self.plan['masks']=[[83,65,4,2]]
        changed.putpixel((230,119),(4,5,6))
        result,state=self.select(self.on,changed)
        self.assertIs(result,changed)
        self.assertEqual(state['status'],'clear_phase')
        changed.putpixel((90,40),(82,91,10))
        with self.assertRaisesRegex(ValueError,'SCENE_CHANGED'):self.select(self.on,changed)

    def test_bounded_wait_and_escape(self):
        image,state=self.select(self.on,self.on)
        self.assertIs(image,self.on)
        self.assertEqual(state['status'],'persistent')
        self.assertLessEqual(state['ms'],300)
        ticks=[]
        def abort():
            ticks.append(1)
            if len(ticks)==3:raise ValueError('ESC_STOPPED')
        with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):self.select(self.on,self.clear,abort)
        self.assertEqual(len(ticks),3)

    def test_read_only_enforced_and_rechecked_for_a_real_session_interface(self):
        win=Doc()
        opt=dict(app='notepad',hwnd=21,document='bench.txt',editor_only=True,
                 regions=self.plan['regions'],wait_for_caret_ms=320)
        native.parse(dict(opt,op='view'),False)
        for change in (dict(editor_only=False),dict(wait_for_caret_ms=1201),dict(wait_for_caret_ms=True),
                       dict(prepare=True),dict(app='excel',document='bench.xlsx')):
            with self.assertRaises(ValueError):native.parse(dict(opt,op='view')|change,False)
        with self.assertRaises(ValueError):native.parse(dict(op='view',app='notepad',document='bench.txt',
                         editor_only=True,preview=True,prepare=True,wait_for_caret_ms=400,hwnd=21),False)
        win.scope=[[7,10,246,95],[96,47,2,25]]
        s=Session(win)
        with patch.object(win,'pixels',side_effect=[self.on.crop((0,0,250,100)),self.clear.crop((0,0,250,100))]):
            out=s.call('observe',opt)
        self.assertEqual(out['caret_read']['status'],'clear_phase')
        self.assertNotIn('ticket',out)
        self.assertIsNone(s.pending)
        self.assertEqual(win.calls,0)
        self.assertNotIn('editor_caret',out)
        win.frame=self.on.crop((0,0,250,100))
        original=win.editor
        scope=original(win.bound)
        with patch.object(win,'editor',side_effect=[scope,scope,[scope[0],[120,47,2,25]]]):
            with self.assertRaisesRegex(ValueError,'CARET_CHANGED'):s.call('observe',opt)
        self.assertEqual(win.calls,0)

    def test_word_editor_only_returns_fresh_selected_preview_without_input(self):
        from test_targets import Candidate
        win=Candidate('word')
        win.bound=win.bound._replace(focus_class='_wwg')
        win.scope=[[7,10,246,95],[96,47,2,25]]
        session=Session(win)
        request=dict(win.plan(),hwnd=21,preview=True,editor_only=True,wait_for_caret_ms=300)
        with patch.object(win,'pixels',side_effect=[self.on.crop((0,0,250,100)),self.clear.crop((0,0,250,100))]):
            actual=session.call('observe',request)
        self.assertEqual(actual['caret_read']['status'],'clear_phase')
        self.assertNotIn('ticket',actual)
        self.assertIsNone(session.pending)
        self.assertEqual(win.calls,0)


if __name__=='__main__':unittest.main()

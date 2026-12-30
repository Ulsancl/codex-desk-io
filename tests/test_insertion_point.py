"""No UI. Use a synthetic caret, exact document, finite clocks and a delayed paint."""
from contextlib import contextmanager
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
import caret_guard as guard
import native
from jarvis_mcp import Session
from test_targets import Candidate


WORD=dict(document='probe.docx',folder='C:/sample')
NOTE=dict(document='probe.txt')


class Reader:
    def __init__(self):
        self.obj='Window'
        self.fields=dict(Hwnd=21,FullName='C:\\sample\\probe.docx',ReadOnly=False,
                         ProtectionType=-1,TrackRevisions=False,Overtype=False,StoryType=1,Type=1,
                         Start=0,End=0,Count=0)
        self.used=[]
    def __enter__(self):return self
    def __exit__(self,*_):pass
    @contextmanager
    def child(self,root,name):
        self.used.append(name)
        yield name
    def scalar(self,root,name):
        self.used.append(name)
        return self.fields[name]


def surface(app='word'):
    w=Candidate(app)
    w.bound=w.bound._replace(focus_class='_wwg' if app=='word' else 'edit')
    w.root=lambda h,m:21 if h in (21,88) else 0
    w.visible=lambda h:h in (21,88)
    w.style=lambda *args:0
    return w


class Coordinates(unittest.TestCase):
    def test_word_header_cannot_issue_a_typing_ticket(self):
        w=surface()
        reader=Reader()
        reader.fields['StoryType']=7
        s=Session(w)
        self.addCleanup(s.close)
        original=guard.verify
        with patch('caret_guard.verify',side_effect=lambda win,b,o:original(win,b,o,provider=lambda ctrl:reader)):
            with self.assertRaisesRegex(ValueError,'MAIN_TEXT_REQUIRED'):
                s.call('observe',w.plan()|dict(hwnd=21,preview=True,prepare=True,
                                               editor_only=True,caret_guard=WORD))
        self.assertEqual(w.calls,0)
        self.assertIsNone(s.pending)

    def test_no_unknown_parameters_or_nonliteral_locations(self):
        self.assertEqual(guard.validate(WORD),('word','C:\\sample\\probe.docx'))
        self.assertEqual(guard.validate(NOTE),('notepad','probe.txt'))
        for opts in [WORD|dict(offset=True),WORD|dict(offset=-1),WORD|dict(offset=0x7fffffff),
                     NOTE|dict(folder='C:/sample'),dict(document='probe.docx'),dict(document='x.docm'),
                     dict(document='x.txt',read_text=True),NOTE|dict(offset=1.5)]:
            with self.assertRaises(ValueError):guard.validate(opts)
        with self.assertRaisesRegex(ValueError,'BAD_CARET_OFFSET'):guard.validate(NOTE,known=True)
        for args in [(1,2),(-1,0),(False,False),(0xffffffff,0xffffffff)]:
            with self.assertRaises(ValueError):guard._single(*args)

    def test_word_reads_no_text_and_rejects_all_ambiguous_selections(self):
        w=surface()
        r=Reader()
        def read():return guard.verify(w,w.bound,WORD,provider=lambda _:r)
        self.assertEqual(read(),0)
        self.assertNotIn('Text',r.used)
        self.assertTrue(set(r.used)<=guard.WordWindow.properties)
        for item in ('Value2','Text','TypeText','Select','Activate','Save','Open'):
            self.assertNotIn(item,guard.WordWindow.properties)
        for props in [dict(FullName='C:\\other\\probe.docx'),dict(Hwnd=63),dict(ReadOnly=True),
                      dict(ProtectionType=2),dict(TrackRevisions=True),dict(Overtype=True),
                      dict(StoryType=4),dict(Type=2),dict(End=9),dict(Count=1)]:
            with self.subTest(props=props),patch.dict(r.fields,props):
                with self.assertRaises(ValueError):read()

    def test_editor_offset_must_match_twice_and_must_be_selected(self):
        w=surface('notepad')
        for seq in [(3,6),(4,4)]:
            stream=iter(seq)
            with self.assertRaisesRegex(ValueError,'CARET_POSITION_CHANGED'):
                guard.verify(w,w.bound,NOTE|dict(offset=3),reader=lambda h:next(stream))
        self.assertEqual(guard.verify(w,w.bound,NOTE,reader=lambda h:5),5)
        for style in (0x20,0x800):
            w.style=lambda *a:style
            with self.assertRaisesRegex(ValueError,'PROTECTED_FIELD'):
                guard.verify(w,w.bound,NOTE,reader=lambda h:self.fail('protected'))

    def test_foreground_or_process_loss_stops_before_top_level_read(self):
        w=surface()
        w.active_id=28
        with self.assertRaisesRegex(ValueError,'CARET_EDITOR_REQUIRED'):
            guard.verify(w,w.bound,WORD,provider=lambda _:self.fail('not in front'))
        w.active_id=21
        w.owner=lambda h:(65,'winword.exe','_wwg')
        with self.assertRaisesRegex(ValueError,'CARET_EDITOR_REQUIRED'):
            guard.verify(w,w.bound,WORD,provider=lambda _:self.fail('process changed'))

    def test_modern_notepad_requires_focused_visible_single_rectangle_and_same_offset(self):
        w=surface('notepad')
        w.bound=w.bound._replace(focus_class='richeditd2dpt')
        w.scope[1]=[]
        with patch.object(guard,'Automation'),patch.object(guard,'notepad_offset',return_value=0), \
             patch.object(guard,'_active_range',return_value=(-90,25,1,20)) as rect:
            self.assertEqual(native._editor(w,w.bound,False)[1],[])
            rect.assert_not_called()
            self.assertEqual(native._editor(w,w.bound,True)[1],[10,30,1,20])
            rect.assert_called_once()
            for box in ((-94,25,1,20),(-90,25,50,20),(-90,25,1,0),(-90,80,1,30)):
                rect.return_value=box
                with self.assertRaisesRegex(ValueError,'VISIBLE_INSERTION_POINT_REQUIRED'):
                    native._editor(w,w.bound,True)
            rect.return_value=(-90,25,1,20)
            with patch.object(guard,'notepad_offset',side_effect=[4,5]):
                with self.assertRaisesRegex(ValueError,'CARET_POSITION_CHANGED'):
                    native._editor(w,w.bound,True)

    def test_inactive_or_protected_document_never_requests_a_text_range(self):
        w=surface('notepad')
        w.scope[1]=[]
        w.bound=w.bound._replace(focus_class='richeditd2dpt')
        with patch.object(guard,'_active_range',side_effect=AssertionError('out of scope')):
            w.style=lambda *_:32
            with self.assertRaisesRegex(ValueError,'CARET_EDITOR_REQUIRED'):native._editor(w,w.bound,True)
            w.style=lambda *_:0
            w.active_id=66
            with self.assertRaisesRegex(ValueError,'CARET_EDITOR_REQUIRED'):native._editor(w,w.bound,True)


class Insertion(unittest.TestCase):
    def setUp(self):
        self.w=surface()
        self.s=Session(self.w)
        self.addCleanup(self.s.close)
        self.view=self.w.plan()|dict(hwnd=21,editor_only=True,preview=True,prepare=True,caret_guard=WORD)
        self.request=dict(preview=True,action=dict(op='type',text='문자🙂'),caret_guard=WORD|dict(offset=0))
        self.tick=1
        self.frames=0
        self.movements=[19,26,29,29,29,29,29]
        self.position=0
        self.reached=4
        def verify(w,b,params):
            current=self.reached if w.calls else self.position
            if current!=params.get('offset',current):raise ValueError('CARET_POSITION_CHANGED')
            return current
        def after():
            if self.w.calls:
                step=self.movements[min(len(self.movements)-1,self.frames)]
                self.w.frame=Image.new('RGB',(250,100),'black')
                self.w.frame.paste('white',(12,17,step,25))
                self.w.scope[1][0]=32
                self.frames+=1
        self.w.before=after
        def advance(dt):self.tick+=dt
        for p in [patch('caret_guard.verify',side_effect=verify),
                  patch.object(native.time,'sleep',side_effect=advance),
                  patch.object(native.time,'perf_counter',side_effect=lambda:self.tick)]:
            p.start()
            self.addCleanup(p.stop)

    def observe(self):return self.s.call('observe',self.view)
    def send(self,key,**kw):return self.s.call('act',self.request|dict(ticket=key,timing=True)|kw)

    def test_reviewed_finish_has_scope_and_does_not_save_automatically(self):
        first=self.send(self.observe()['ticket'],prepare_finish=True)
        self.assertEqual(first['next_action'],'save')
        self.assertTrue(first['settled'] and first['offset_reached'] and first['png'])
        self.assertEqual(self.w.calls,1)
        with self.assertRaisesRegex(ValueError,'FINISH_ONLY_TICKET'):
            self.s.call('act',dict(ticket=first['ticket'],preview=True,
                                   action=dict(op='save',document='other.docx')))
        self.assertEqual(self.w.calls,1)

    def test_finish_rejects_changed_offset_and_mixed_modes(self):
        with self.assertRaises(ValueError):self.send(self.observe()['ticket'],prepare_finish=True,prepare_next=True)
        self.reached=2
        result=self.send(self.observe()['ticket'],prepare_finish=True)
        self.assertFalse(result.get('settled',False))
        self.assertNotIn('ticket',result)

    def test_save_only_waits_for_exact_reviewed_frame_without_retyping(self):
        reply=self.send(self.observe()['ticket'],prepare_finish=True)
        good=self.w.frame.copy()
        count=[0]
        def later():
            count[0]+=1
            self.w.frame=good.copy()
            if count[0]<=5:self.w.frame.putpixel((10,15),(5,6,7))
        self.w.before=later
        out=self.s.call('act',dict(ticket=reply['ticket'],action=dict(op='save',document=self.w.name),
                                    preview=True))
        self.assertEqual(out['status'],'SAVE_SENT_CHECK_FILE')
        self.assertEqual(self.w.calls,2)
        self.assertGreater(count[0],5)

    def test_finish_cannot_save_after_edit_elsewhere(self):
        reply=self.send(self.observe()['ticket'],prepare_finish=True)
        self.w.before=None
        self.w.frame.putpixel((16,41),(229,120,110))
        with self.assertRaisesRegex(ValueError,'SCENE_CHANGED'):
            self.s.call('act',dict(ticket=reply['ticket'],action=dict(op='save',document=self.w.name),
                                    preview=True))
        self.assertEqual(self.w.calls,1)

    def test_final_character_must_be_drawn_before_confirming_a_stable_result(self):
        start=self.observe()
        self.assertEqual(start['offset'],0)
        self.assertNotIn('sample',str(self.s.pending))
        result=self.send(start['ticket'])
        self.assertTrue(result['guarded_caret'] and result['settled'] and result['offset_reached'])
        self.assertGreaterEqual(result['caret_frames'],6)
        self.assertFalse(result['verified'])
        self.assertEqual(result['delivery'],'sent')
        self.assertNotIn('ticket',result)
        self.assertEqual(self.w.calls,1)

    def test_short_input_appearance_never_triggers_replay(self):
        self.reached=3
        result=self.send(self.observe()['ticket'])
        self.assertFalse(result['settled'] or result['offset_reached'])
        self.assertEqual(result['status'],'CHECK_TRANSITION')
        self.assertEqual(self.w.calls,1)
        self.assertIsNone(self.s.pending)

    def test_changed_caret_even_if_pixels_are_identical_requires_a_new_review(self):
        first=self.observe()
        self.position=3
        with self.assertRaisesRegex(ValueError,'CARET_POSITION_CHANGED'):self.send(first['ticket'])
        self.assertEqual(self.w.calls,0)
        self.assertIsNone(self.s.pending)

    def test_action_cannot_change_document_scope_or_issue_another_action(self):
        for change in (dict(caret_guard=WORD),dict(caret_guard=WORD|dict(offset=1)),
                       dict(caret_guard=WORD|dict(folder='C:/other',offset=0)),
                       dict(action=dict(op='save',document='probe.docx')),dict(prepare_next=True)):
            with self.assertRaises(ValueError):self.send(self.observe()['ticket'],**change)
        with self.assertRaisesRegex(ValueError,'GUARDED_CARET_REQUIRED'):
            self.s.call('act',dict(ticket=self.observe()['ticket'],preview=True,action=self.request['action']))
        self.assertEqual(self.w.calls,0)

    def test_visible_single_caret_and_scope_are_required(self):
        for change in (dict(editor_only=False),dict(ocr=True),dict(app='notepad'),
                       dict(crop=[2,1,5,6]),dict(preview=False),dict(click_guard={})):
            with self.assertRaises(ValueError):self.s.call('observe',self.view|change)
        self.w.scope[1]=[]
        with self.assertRaisesRegex(ValueError,'VISIBLE_INSERTION_POINT_REQUIRED'):self.observe()
        self.assertIsNone(self.s.pending)


if __name__=='__main__':unittest.main()

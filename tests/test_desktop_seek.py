"""No real windows, network, or physical inputs. Check the scope, word matching and one-way wheel states."""
from types import SimpleNamespace as NS
from pathlib import Path
from unittest.mock import Mock,patch
import sys,unittest
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_desktop_control import runner,Session,TOOLS
import desktop_seek as seek
import viewport_words as words


def request():
    return dict(app='word',document='Fixture.docx',hwnd=5,text='clear sky',direction='down')


def placements(shift=0):
    return {'a':(1,20-shift,100,18),'b':(3,80-shift,96,21),'c':(15,300-shift,80,19)}


def scene(n,*,found=False):
    return seek.Scene(str(n),placements(n*12),(3,4,80,15) if found else None)


class Viewer:
    def __init__(self,*frames):
        self.delivery='not_sent'
        self.direction='down'
        self.maximum=4
        self.area=(12,15,840,620)
        self.samples=0
        self.ocr_ms=0
        self.calls=0
        self.time=0.
        self.views=iter(frames)

    def read(self,*,full=False):
        self.samples+=1
        obj=next(self.views)
        if isinstance(obj,Exception):raise obj
        return obj

    def scroll(self,prior):
        self.delivery='sent'
        self.calls+=1

    def pause(self,delay):self.time+=delay

    def run(self):
        return seek.execute(self,'0',now=lambda:self.time,pause=self.pause)


class SearchTest(unittest.TestCase):
    def test_checked_sequential_motion_stops_at_target(self):
        v=Viewer(scene(0),scene(1),scene(2,found=True),scene(3))
        result=v.run()
        self.assertTrue(result['verified'])
        self.assertEqual(result['box'],[15,19,80,15])
        self.assertEqual(v.calls,2)
        self.assertEqual(result['sent'],result['confirmed'])
        self.assertEqual(result['scrolls'][0]['anchors'],3)
        self.assertNotIn('png',result)

    def test_target_already_visible_never_grants_input(self):
        v=Viewer(scene(0,found=True))
        self.assertTrue(v.run()['verified'])
        self.assertFalse(v.calls)
        v=Viewer(scene(0,found=True))
        with patch.object(seek,'select_binding'),patch.object(seek,'Viewer',return_value=v):
            pending,r=seek.plan(None,request())
        self.assertIsNone(pending)
        self.assertTrue(r['already_met'] and r['read_only'] and r['verified'])
        self.assertNotIn('plan_id',r)

    def test_starting_snapshot_cannot_move_during_review(self):
        v=Viewer(scene(1))
        self.assertEqual(v.run()['reason'],'VIEW_CHANGED')
        self.assertFalse(v.calls)

    def test_no_anchors_no_scroll(self):
        v=Viewer(seek.Scene('0',{}))
        self.assertEqual(v.run()['reason'],'INSUFFICIENT_TEXT_ANCHORS')
        self.assertFalse(v.calls)

    def test_a_dispatched_wheel_is_not_repeated_after_focus_recovers(self):
        v=Viewer(scene(0),ValueError('FOREGROUND_CHANGED'),scene(1,found=True))
        v.return_wait_ms=2000
        v.wait_for_return=lambda _:v.pause(.13)
        r=v.run()
        self.assertTrue(r['verified'])
        self.assertEqual(r['return_ms'],130.)
        self.assertEqual(r['interruptions'][0]['stage'],'after')
        self.assertEqual(v.calls,1)

    def test_user_activity_before_delivery_must_not_adopt_a_different_view(self):
        for state in (0,1):
            v=Viewer(scene(0),scene(state),scene(1,found=True))
            v.return_wait_ms=2000
            v.wait_for_return=lambda _:v.pause(.1)
            raw=v.scroll
            def changed(_):
                v.scroll=raw
                raise ValueError('USER_ACTIVE')
            v.scroll=changed
            result=v.run()
            self.assertEqual(result['verified'],not state)
            self.assertEqual(v.calls,int(not state))
            if state:self.assertEqual(result['reason'],'VIEW_CHANGED')
        for number in (True,-1,3001,1.2):
            with self.assertRaisesRegex(ValueError,'CHECK_RETURN_WAIT'):
                seek.parse(request()|dict(return_wait_ms=number))

    def test_repeated_view_or_no_motion_cannot_consume_extra_inputs(self):
        v=Viewer(scene(0),scene(0),scene(0),scene(0))
        result=v.run()
        self.assertEqual((result['reason'],v.calls),('NO_VISIBLE_PROGRESS',1))
        self.assertTrue(result['needs_recheck'])
        v=Viewer(scene(0),scene(1),scene(0))
        self.assertEqual((v.run()['reason'],v.calls),('REPEATED_VIEW',2))

    def test_ambiguous_or_reverse_movement_cannot_confirm_a_visible_match(self):
        v=Viewer(scene(0),scene(-1,found=True))
        self.assertEqual(v.run()['reason'],'CONFLICTING_MOVEMENT')
        v=Viewer(scene(0),seek.Scene('1',{'a':(1,12,100,18)},(1,2,45,20)))
        self.assertEqual(v.run()['reason'],'SCROLL_UNCONFIRMED')
        self.assertEqual(v.calls,1)

    def test_transient_redraw_is_read_again_without_repeating_the_wheel(self):
        v=Viewer(scene(0),ValueError('VIEW_MOVING'),scene(0),scene(1,found=True))
        self.assertTrue(v.run()['verified'])
        self.assertEqual(v.calls,1)

    def test_limits_and_cancel_respected(self):
        v=Viewer(scene(0),scene(1),scene(2))
        v.maximum=2
        self.assertEqual(v.run()['reason'],'SCROLL_LIMIT')
        self.assertEqual(v.calls,2)
        for reason in ('ESC_STOPPED','REQUEST_CANCELLED','TARGET_CHANGED','HIT_CHANGED','USER_ACTIVE','ACCESS_DENIED'):
            v=Viewer(scene(0),ValueError(reason))
            r=v.run()
            self.assertEqual((r['reason'],r['sent'],r['confirmed']),(reason,1,0))
            self.assertTrue(r['needs_recheck'])

    def test_unknown_delivery_never_retries(self):
        for delivery in ('sent','unknown'):
            v=Viewer(scene(0))
            def failed(_):
                v.delivery=delivery
                v.calls+=1
                raise ValueError('SCENE_CHANGED')
            v.scroll=failed
            result=v.run()
            self.assertEqual(result['reason'],'SCENE_CHANGED')
            self.assertTrue(result['needs_recheck'])
            self.assertEqual(v.calls,1)

    def test_preflight_refresh_requires_same_document_pixels_and_user_activity(self):
        for fresh in (scene(0),scene(1),seek.Scene('0',placements(),activity=1)):
            v=Viewer(scene(0),fresh,scene(1,found=True))
            old=v.scroll
            def not_sent(_):
                v.scroll=old
                v.delivery='not_sent'
                raise ValueError('SCENE_CHANGED')
            v.scroll=not_sent
            output=v.run()
            self.assertEqual(output['preflight_refreshes'],1)
            self.assertEqual(output['verified'],fresh==scene(0))
            self.assertEqual(v.calls,int(output['verified']))

    def test_scope_does_not_accept_arbitrary_points_commands_or_programs(self):
        seek.parse(request()|dict(within=[0,4,340,240],max_scrolls=8,lang='ko'))
        for item in (dict(app='chrome'),dict(app='excel'),dict(app='notepad',document='note.txt'),
                     dict(point=[30,40]),dict(action='click'),dict(steps=2),dict(direction='both'),
                     dict(text='x'),dict(text=''),dict(text='hello\nworld'),dict(max_scrolls=9),dict(max_scrolls=True),
                     dict(max_scrolls=0),dict(within=[5,8,2,3]),dict(preview=1),dict(lang='user/data')):
            with self.assertRaises(ValueError):seek.parse(request()|item)

    def test_mcp_read_only_and_run_override_rejected(self):
        spec={row['name']:row for row in TOOLS}
        self.assertTrue(spec['desktop_seek']['annotations']['readOnlyHint'])
        self.assertFalse(spec['desktop_run']['annotations']['readOnlyHint'])
        service=Session()
        self.addCleanup(service.close)
        with self.assertRaises(ValueError):service.call('desktop_seek',request()|dict(app='chrome'))
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):
            service.call('desktop_run',{'plan_id':'0'*32,'direction':'up'})


class Matching(unittest.TestCase):
    def test_columns_on_one_line_are_not_independent_motion_anchors(self):
        start={'a':(3,28,130,25),'b':(250,29,140,25)}
        finish={'a':(3,12,130,25),'b':(250,13,140,25)}
        self.assertEqual(words.row_count(start.values()),1)
        self.assertIsNone(words.movement(start,finish,'down',500))

    def test_tight_label_never_adds_neighboring_words_or_crosses_edges(self):
        box=(10,20,80,36)
        self.assertEqual(words.padded(box,(150,100),[]),(6,16,88,44))
        self.assertEqual(words.padded(box,(150,100),[[words.Span('X',(92,20,20,30))]]),box)
        self.assertEqual(words.padded((0,5,30,10),(40,40),[]),(0,5,30,10))

    def test_word_blink_replanning_needs_observed_motion_same_text_and_fresh_activity(self):
        v=Viewer()
        v.binding=NS(target=NS(app='word'))
        v.area=(40,340,220,540)
        v.origin_caret=[90,464,1,64]
        v.caret_replans=0
        old=scene(0)
        old.frame=Image.new('RGB',(180,200),'black')
        recent=scene(0)
        recent.digest='new'
        recent.frame=old.frame.copy()
        recent.frame.paste('white',(50,0,51,24))
        past=[dict(verified=True,shift_px=156)]
        self.assertTrue(seek.same_observation(v,old,recent,past))
        self.assertEqual(v.caret_replans,1)
        self.assertFalse(seek.same_observation(v,old,recent,[]))
        self.assertFalse(seek.same_observation(v,old,recent,[dict(verified=True,shift_px=20)]))
        self.assertFalse(seek.same_observation(v,old,recent,[dict(verified=False,shift_px=156)]))
        recent.activity=1
        self.assertFalse(seek.same_observation(v,old,recent,past))
        recent.activity=None
        recent.rows=placements(10)
        self.assertFalse(seek.same_observation(v,old,recent,past))
        recent.rows=placements()
        recent.frame.paste('white',(51,0,52,24))
        self.assertFalse(seek.same_observation(v,old,recent,past))

    def test_larger_wheel_needs_more_visible_markers(self):
        v=Viewer(scene(0))
        v.wheel=2
        self.assertEqual(v.run()['reason'],'INSUFFICIENT_TEXT_ANCHORS')
        self.assertFalse(v.calls)
        for steps in (0,3,-1,True,2.5):
            with self.assertRaisesRegex(ValueError,'CHECK_WHEEL_SIZE'):seek.parse(request()|dict(wheel_steps=steps))

    def test_exact_words_no_substrings_or_joining_columns(self):
        def word(t,x,y=10):return dict(text=t,box=[x,y,35,18])
        def same(*items):return words.groups([dict(words=list(items))],700,120)
        row=same(word('하늘',20),word('해양',60),word('관측소',100))
        self.assertEqual(words.locate(row,'해양 관측소'),(60,10,75,18))
        self.assertEqual(words.locate(row,'하늘해양관측소'),(20,10,115,18))
        self.assertIsNone(words.locate(row,'해양 관측'))
        self.assertIsNone(words.locate(row,'해양 과측소'))
        self.assertIsNone(words.locate(same(word('오월',20),word('항구',263)),'오월 항구'))
        self.assertIsNone(words.locate(same(word('오월',20),word('항구',60,58)),'오월 항구'))
        with self.assertRaisesRegex(ValueError,'AMBIGUOUS_TEXT'):words.locate(row*2,'해양 관측소')

    def test_unreliable_boxes_are_not_used(self):
        with self.assertRaisesRegex(ValueError,'BAD_OCR_REGION'):
            words.groups([dict(words=[dict(text='id',box=[20,2,0,1])])],100,60)
        with self.assertRaisesRegex(ValueError,'DENSE_DOCUMENT_VIEW'):words.groups([dict(words=[])]*2049,20,20)
        for mismatch in [None,(21,90,30,20),(21,10,130,20)]:
            with self.assertRaisesRegex(ValueError,'TEXT_NEEDS_REVIEW'):words.agree((20,10,30,20),mismatch)
        self.assertIsNotNone(words.agree((20,10,30,20),(21,10,31,19)))

    def test_repeated_headers_and_static_cells_do_not_count_as_movement(self):
        repeated=[[words.Span('Header',(4,i*20,20,18))] for i in range(2)]
        self.assertEqual(words.markers(repeated),{})
        start=placements()
        new=placements(40)
        new['c']=start['c']
        self.assertEqual(words.movement(start,new,'down',450),{'anchors':2,'shift_px':40.0})
        self.assertEqual(words.movement(new,start,'up',450)['anchors'],2)
        self.assertIsNone(words.movement(start,start,'down',450))
        self.assertIsNone(words.movement(start,placements(445),'down',450))
        new['c']=(15,368,80,19)
        with self.assertRaisesRegex(ValueError,'CONFLICTING_MOVEMENT'):words.movement(start,new,'down',450)

    def test_conflicting_recognition_is_inconclusive(self):
        picture=Image.new('RGB',(200,70),'white')
        exact=[[words.Span('서울',(11,12,30,16))]]
        other=[[words.Span('서을',(11,12,30,16))]]
        with patch.object(seek,'decode_pair',return_value=(exact,other)),self.assertRaisesRegex(ValueError,'TEXT_NEEDS_REVIEW'):
            seek.analyze(picture,picture,'서울','ko')

    def test_only_anchor_fingerprints_leave_matching(self):
        picture=Image.new('RGB',(220,80),'white')
        raw=[[words.Span('samplelabel',(40,10,86,18))]]
        with patch.object(seek,'decode_pair',return_value=(raw,raw)):
            anchors,answer=seek.analyze(picture,picture,'other','ko')
        self.assertEqual(len(anchors),1)
        self.assertTrue(all(type(k) is bytes and len(k)==32 for k in anchors))
        self.assertIsNone(answer)


class Gate(unittest.TestCase):
    def setUp(self):
        self.win=w=Mock()
        w.control=None
        self.b=NS(target=NS(hwnd=5,pid=8,app='word',bounds=(0,0,1000,850)),client=(10,20,990,810),
                  dpi=96,focus=7,focus_class='_wwg',calculator_content=())
        w.editor.return_value=[[30,210,960,770],[]]
        w.hit.return_value=7
        w.root.return_value=5
        w.owner.return_value=(8,'winword.exe','_WwG')
        w.visible.return_value=w.enabled.return_value=True
        self.motion=dict(op='scroll',point=[452,462],steps=-1)
        self.scope=w.editor(self.b)
        self.proof={'guard_hit':7,'viewport_guard':runner.native.digest([7,self.scope,self.motion])}

    def test_editor_only_and_fresh_hit(self):
        self.assertEqual(seek.viewport(self.win,self.b,None),((48,228,942,752),[]))
        self.assertEqual(seek.viewport(self.win,self.b,[50,240,120,180])[0],(50,240,170,420))
        with self.assertRaisesRegex(ValueError,'OUTSIDE_EDITOR'):seek.viewport(self.win,self.b,[60,205,120,180])
        self.win.hit.return_value=8
        with self.assertRaisesRegex(ValueError,'CHECK_SCROLL_SURFACE'):seek.viewport(self.win,self.b,None)
        self.win.hit.return_value=7
        self.win.owner.return_value=(5,'other','_WwG')
        with self.assertRaisesRegex(ValueError,'CHECK_SCROLL_SURFACE'):seek.viewport(self.win,self.b,None)

    def test_no_formula_editing_fields(self):
        self.b.target.app='excel'
        self.b.focus_class='excel6'
        with self.assertRaisesRegex(ValueError,'OFFICE_EDITOR_REQUIRED'):seek.viewport(self.win,self.b,None)
        self.b.focus_class='excel7'
        self.assertTrue(seek.viewport(self.win,self.b,None))

    def test_direction_distance_target_and_other_inputs_are_bound(self):
        seek.verify_wheel(self.win,self.b,self.scope,self.proof,self.motion)
        for change in (dict(point=[454,466]),dict(steps=2),dict(steps=1),dict(op='click'),dict(steps=True)):
            with self.assertRaisesRegex(ValueError,'CHECK_SCROLL_SURFACE'):
                seek.verify_wheel(self.win,self.b,self.scope,self.proof,self.motion|change)
        with self.assertRaisesRegex(ValueError,'CHECK_SCROLL_SURFACE'):
            seek.verify_wheel(self.win,self.b,[[31,210,960,770],[]],self.proof,self.motion)

    def test_preparation_requires_an_editor_and_forbids_handoff(self):
        for change in [dict(editor=None),dict(guard_hit=0),dict(app='notepad')]:
            proof=self.proof|dict(v=1,app='word',editor=self.scope)|change
            with self.assertRaisesRegex(ValueError,'CHECK_SCROLL_SURFACE'):
                runner.native.apply_once(self.win,proof,self.motion)
        with self.assertRaisesRegex(ValueError,'CHECK_SCROLL_SURFACE'):
            runner.native.apply_once(self.win,self.proof|dict(v=1,editor=self.scope,app='word'),self.motion,
                                     handoff=lambda _:None)
        self.win.dispatch.assert_not_called()


if __name__=='__main__':unittest.main()

"""Exercise the actual event builder and controller without sending OS input."""
from pathlib import Path
import hashlib
import json
import random
import sys
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
from test_targets import Candidate
from native_api import Desktop
import drag
import native
import jarvis_mcp

AREA=[5,10,220,74]
LINE=[[20,20],[90,20],[90,70],[210,50]]


class Surface(Candidate):
    drag_events=Desktop.drag_events
    dispatch=Desktop.dispatch

    def __init__(self,app='paint'):
        super().__init__(app)
        self.batches=[]
        self.responses=[]
        self.hits=0
        self.change=(20,20)
        self.block=None
        self.limit=(-500,-400,1500,600)
        self.metrics={23:0,76:-500,77:-400,78:2000,79:1000}
        self.metric=self.metrics.get

    def hit(self,p):
        self.hits+=1
        if self.block and self.block(p):return 91
        return 21

    def clip(self,p):
        rect=p._obj
        rect.left,rect.top,rect.right,rect.bottom=self.limit
        return True

    def send(self,n,data,size):
        batch=[(e.payload.mouse.flags,e.payload.mouse.dx,e.payload.mouse.dy) for e in data]
        self.batches.append(batch)
        self.assertion=(len(data)==n and all(e.kind==0 for e in data))
        if self.responses:return self.responses.pop(0)
        self.frame.putpixel(self.change,(255,40,17))
        _,dx,dy=batch[-2]
        self.intervention=(32,dx*2000//65536-500,dy*1000//65536-400)
        return n

    def prepare(self):
        return dict(self.plan(),hwnd=21,prepare=True,preview=True,drag_area=AREA.copy())
    def action(self):
        return dict(op='drag',document=self.name,path=[p[:] for p in LINE])


class Drags(unittest.TestCase):
    def test_integer_centerline_and_vertices_in_all_directions(self):
        rng=random.Random(1602)
        for _ in range(500):
            a,b,c=([rng.randrange(201),rng.randrange(171)] for _ in range(3))
            if a==b or b==c:continue
            path=[a,b,c]
            line=list(drag.pixels(path))
            self.assertEqual(len(line),1+drag.validate(path))
            self.assertEqual(line[0],(*a,True))
            self.assertEqual(line[-1],(*c,True))
            self.assertIn((*b,True),line)
            for (x,y,_),(u,v,_) in zip(line,line[1:]):
                self.assertEqual(max(abs(x-u),abs(y-v)),1)
            moves=[(x,y) for x,y,emit in line if emit]
            for (x,y),(u,v) in zip(moves,moves[1:]):
                self.assertLessEqual(max(abs(x-u),abs(y-v)),drag.STRIDE)

    def test_limits_and_strict_shapes(self):
        for path in ([],None,[[1,1]],[[1,1],[1,1]],[(1,1),[2,2]],[[1,1],[2,False]],
                     [[0,0],[1.5,2]],[[0,-1],[1,2]],[[0,0],[2049,0]],[[0,0],[65536,0]],
                     [[0,0],[1000,0],[1000,1050]],[[n,2] for n in range(97)]):
            with self.assertRaises(ValueError):drag.validate(path)
        self.assertEqual(drag.validate([[0,0],[2048,0]]),2048)
        for area in ([0,0,10,0],[0,0,-1,2],[0,0,True,2],[0,0,2],None,[65534,0,4,5]):
            with self.assertRaises(ValueError):drag.rectangle(area)
        for point in ([225,30],[100,84],[4,44],[7,9]):
            with self.assertRaisesRegex(ValueError,'OUTSIDE_DRAG_AREA'):
                drag.validate([[6,10],point,[15,33]],AREA)

    def test_scope_requires_explicit_named_full_preview(self):
        win=Surface()
        plan=win.prepare()|dict(op='view')
        native.parse(plan,False)
        for key in ('hwnd','document','prepare','preview'):
            with self.assertRaises(ValueError):native.parse({k:v for k,v in plan.items() if k!=key},False)
        for extra in [dict(crop=AREA),dict(ocr=True),dict(editor_only=False),dict(app='acrobat'),
                      dict(app='calculator'),dict(app='lo_draw'),dict(app='hwp'),dict(app='sumatra')]:
            with self.assertRaises(ValueError):native.parse(plan|extra,False)
        attempt=dict(op='act',preview=True,ticket='ticket',action=win.action())
        native.parse(attempt,True)
        for extra in [dict(preview=False),dict(crop=AREA),dict(ocr=True),dict(action=win.action()|dict(button='right')),
                      dict(action=win.action()|dict(steps=3))]:
            with self.assertRaises(ValueError):native.parse(attempt|extra,True)
        with self.assertRaisesRegex(ValueError,'OUTSIDE_CLIENT'):
            native.view_plan(win,plan|dict(drag_area=[0,0,200,60]))

    def test_mcp_round_trip_uses_exact_path_and_balanced_batch(self):
        w=Surface()
        s=jarvis_mcp.Session(w)
        info=s.call('health',{})
        self.assertFalse(info['built_in_computer_use'])
        self.assertEqual(set(info['drag']['apps']),{'paint','notepad','word','excel','powerpoint'})
        view=s.call('observe',w.prepare())
        self.assertEqual(view['drag_area'],AREA)
        self.assertNotIn(w.name,json.dumps(s.pending[1]))
        args=dict(preview=True,action=w.action(),ticket=view['ticket'])
        out=s.call('act',args)
        self.assertTrue(w.assertion)
        self.assertTrue(out['drag_area_changed'] and out['pointer_at_target'] and out['settled'])
        self.assertTrue(out['release_sent'] and out['dispatched'])
        self.assertEqual(out['status'],'CHECK_DRAG_RESULT')
        self.assertFalse(out['verified'])
        self.assertEqual(out['delivery'],'sent')
        self.assertNotIn('ticket',out)
        self.assertEqual(len(w.batches),1)
        batch=w.batches[0]
        self.assertEqual([f for f,x,y in batch if f!=0xE001],[2,4])
        self.assertEqual((batch[1][0],batch[-1][0]),(2,4))
        self.assertEqual([(dx*2000//65536-500,dy*1000//65536-400) for f,dx,dy in batch if f==0xE001],
                         [(x-100,y-5) for x,y,emit in drag.pixels(LINE) if emit])
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):s.call('act',args)
        self.assertEqual(len(w.batches),1)

    def test_ticket_is_scoped_to_one_document_one_gesture(self):
        for mode in ('normal','outside','different','click','handoff','changed','stale'):
            w=Surface()
            s=jarvis_mcp.Session(w)
            view=w.prepare()
            action=w.action()
            if mode=='normal':view.pop('drag_area')
            if mode=='outside':action['path'][1]=[226,42]
            if mode=='different':action['document']='other.png'
            if mode=='click':action=dict(op='click',point=[11,24])
            key=s.call('observe',view)['ticket']
            if mode=='stale':w.clock+=45001
            if mode=='changed':w.frame.putpixel((91,15),(200,50,1))
            with self.subTest(mode=mode),self.assertRaises(ValueError):
                s.call('act',dict(ticket=key,action=action,preview=True,prepare_next=mode=='handoff'))
            self.assertEqual(w.batches,[])

    def test_same_area_paint_offer_requires_individual_review_and_real_change(self):
        w=Surface()
        s=jarvis_mcp.Session(w)
        first=s.call('observe',w.prepare())
        reply=s.call('act',dict(ticket=first['ticket'],preview=True,action=w.action(),prepare_drag=True))
        self.assertEqual(len(w.batches),1)
        self.assertTrue(reply.get('png'))
        self.assertEqual(reply['drag_area'],AREA)
        self.assertEqual(reply['next_action'],'drag')
        self.assertNotEqual(reply['ticket'],first['ticket'])
        w.change=(45,60)
        done=s.call('act',dict(ticket=reply['ticket'],preview=True,action=w.action()))
        self.assertEqual(done['status'],'CHECK_DRAG_RESULT')
        self.assertEqual(len(w.batches),2)
        self.assertNotIn('ticket',done)

    def test_handed_off_paint_ticket_cannot_click_leave_area_or_follow_a_changed_scene(self):
        for cause in ('click','outside','scene'):
            w=Surface()
            s=jarvis_mcp.Session(w)
            first=s.call('observe',w.prepare())
            key=s.call('act',dict(ticket=first['ticket'],preview=True,action=w.action(),prepare_drag=True))['ticket']
            a=w.action()
            if cause=='click':a=dict(op='click',point=[14,27])
            if cause=='outside':a['path'][-1]=[232,64]
            if cause=='scene':w.frame.putpixel((1,2),(1,0,2))
            with self.assertRaises(ValueError):s.call('act',dict(ticket=key,preview=True,action=a))
            self.assertEqual(len(w.batches),1)
            self.assertIsNone(s.pending)

    def test_drag_offer_unavailable_elsewhere_or_on_unsettled_result(self):
        for app in ('word','notepad','excel','powerpoint'):
            w=Surface(app)
            s=jarvis_mcp.Session(w)
            key=s.call('observe',w.prepare())['ticket']
            with self.assertRaisesRegex(ValueError,'PAINT_DRAG_ONLY'):
                s.call('act',dict(ticket=key,preview=True,action=w.action(),prepare_drag=True))
            self.assertFalse(w.batches)
        w=Surface()
        p,_=native.view_plan(w,w.prepare())
        offers=[]
        result,_=native.apply_once(w,p,w.action(),timeout=0,drag_offer=offers.append)
        self.assertEqual(offers,[])
        self.assertFalse(result['settled'])

    def test_untitled_paint_requires_verified_window(self):
        for caption in ('제목 없음','Untitled'):
            w=Surface()
            w.name=caption
            w.label=caption+' - 그림판'
            w.bound=w.bound._replace(target=w.bound.target._replace(
                title_digest=hashlib.sha256(w.label.encode()).hexdigest()))
            session=jarvis_mcp.Session(w)
            self.assertEqual(session.call('locate',w.plan())['hwnd'],21)
            with self.assertRaisesRegex(ValueError,'EXACT_WINDOW'):
                session.call('observe',dict(w.plan(),preview=True))
            self.assertIn('ticket',session.call('observe',w.prepare()))
            self.assertFalse(native.document_title('paint',caption,'other '+w.label))
            with self.assertRaises(ValueError):native.document_name('notepad',caption)

    def test_paint_marker_is_allowed_only_after_dispatch_on_exact_title(self):
        for label in ['*probe.png - Paint','*another.png - Paint','probe.png - Other']:
            w=Surface()
            p,_=native.view_plan(w,w.prepare())
            original=w.send
            def mark(*args):
                sent=original(*args)
                w.label=label
                w.bound=w.bound._replace(target=w.bound.target._replace(
                    title_digest=hashlib.sha256(label.encode()).hexdigest()))
                return sent
            w.send=mark
            outcome,image=native.apply_once(w,p,w.action(),timeout=160)
            self.assertEqual(len(w.batches),1)
            if label=='*probe.png - Paint':
                self.assertEqual(outcome['status'],'CHECK_DRAG_RESULT')
                self.assertIsNotNone(image)
            else:
                self.assertEqual(outcome['status'],'CHECK_TARGET_AGAIN')
                self.assertIsNone(image)
        w=Surface()
        p,_=native.view_plan(w,w.prepare())
        w.label='*'+w.label
        with self.assertRaisesRegex(ValueError,'TARGET_CHANGED'):native.apply_once(w,p,w.action())
        self.assertFalse(w.batches)

    def test_toolbar_only_change_cannot_confirm_stroke(self):
        w=Surface()
        w.change=(1,1)
        p,_=native.view_plan(w,w.prepare())
        result,_=native.apply_once(w,p,w.action(),timeout=0)
        self.assertEqual(result['status'],'DRAG_UNCONFIRMED')
        self.assertTrue(result['changed'])
        self.assertFalse(result['drag_area_changed'])
        self.assertEqual(len(w.batches),1)

    def test_obstruction_on_unsent_pixel_and_second_pass(self):
        for second in (False,True):
            w=Surface()
            scan=drag.validate(LINE)+1
            w.block=lambda p:p.x==-79 and p.y==15 and (not second or w.hits>scan)
            with self.assertRaisesRegex(ValueError,'DRAG_SURFACE_CHANGED'):
                w.dispatch(w.bound,w.action(),w.activity())
            self.assertFalse(w.batches)

    def test_reject_clipping_swap_focus_activity_and_cancel(self):
        for cause in ('clip','swap','focus','active','escape','geometry'):
            w=Surface()
            baseline=w.activity()
            if cause=='clip':w.limit=(-500,-400,30,600)
            if cause=='swap':w.metrics[23]=1
            if cause=='active':w.intervention=(32,10,10)
            if cause=='focus':w.active_id=22
            def monitor(_):
                if cause=='escape' and w.hits>=50:raise ValueError('ESC_STOPPED')
                if cause=='geometry' and w.hits>=240:w.metrics[78]=2400
            with self.subTest(cause=cause),patch('native_api.check',side_effect=monitor),self.assertRaises(ValueError):
                w.dispatch(w.bound,w.action(),baseline)
            self.assertFalse(w.batches)

    def test_partial_delivery_sends_only_a_release_when_down_was_inserted(self):
        for sent,release in [(0,1),(1,1),(2,1),(4,1),(2,0)]:
            w=Surface()
            w.responses=[sent,release]
            message=('DELIVERY_UNKNOWN' if sent<2 else
                     'DRAG_PARTIAL_RELEASE_SENT' if release else 'DRAG_RELEASE_UNCONFIRMED')
            with self.assertRaisesRegex(RuntimeError,message):w.dispatch(w.bound,w.action(),w.activity())
            self.assertEqual(len(w.batches),1+int(sent>=2))
            if sent>=2:self.assertEqual(w.batches[1],[(4,0,0)])


if __name__=='__main__':unittest.main()

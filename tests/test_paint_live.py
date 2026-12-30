"""New strokes, flat fills and tool guards. No OS input and no stored drawing."""
from pathlib import Path
import copy
import random
import sys
import unittest

from PIL import Image
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
from test_paint_repeat import Paper
import native
import paint_live as live

BLACK=(0,0,0)
BLUE=(22,165,248)
WHITE=(255,255,255)


class Board(Paper):
    def __init__(self):
        super().__init__()
        self.frame.putpixel((100,12),BLACK)
        self.frame.putpixel((170,12),BLUE)
        self.mode='brush'
        self.command=None
        self.lag=False
        self.corrupt=None

    def config(self):
        return dict(hwnd=21,document=self.name,size=list(self.frame.size),canvas=[45,20,170,60],units=[170,60],
                    tools=dict(primary=[100,12],brush=[65,12],bucket=[80,12],park=[228,46]),
                    colors=dict(blue=[170,12]),widths=dict(medium=[18,55]),
                    commands=[['width','medium'],['line',26,11,100,11,100,45,26,45,26,11],
                              ['color','blue'],['bucket'],['pour',60,20,25,10,101,46],['brush'],
                              ['curve',8,31,11,12,17,14],['dot',153,40],['park']])

    def pixels(self,b):
        return super().pixels(b).copy()

    def dispatch(self,b,action,baseline):
        assert self.locked
        self.command=action
        return super().dispatch(b,action,baseline)

    def on_input(self,w,point):
        def apply():
            f=self.frame
            px=tuple(point)
            ink=f.getpixel((100,12))
            if self.command['op']=='drag':
                for pos in live._ink_path(self.command['path']):f.putpixel(pos,ink)
            elif px==(80,12) or px==(65,12):
                self.mode='bucket' if px==(80,12) else 'brush'
                f.putpixel(px,BLACK)
            elif px==(170,12):f.putpixel((100,12),BLUE)
            elif px==(18,55):f.putpixel(px,BLUE)
            elif px==(228,46):pass
            elif self.mode=='bucket':f.paste(ink,(72,32,145,65))
            else:f.putpixel(px,ink)
            if self.corrupt:self.corrupt(f)
        if not self.lag:apply()
        else:
            ticks=[]
            def callback():
                ticks.append(1)
                if len(ticks)==2:
                    self.before=None
                    apply()
            self.before=callback


class LivePaint(unittest.TestCase):
    def setUp(self):
        self.w=Board()
        self.w.change=self.w.on_input
        self.plan=self.w.config()

    def test_new_image_without_reference_delayed_updates_and_single_use(self):
        self.w.lag=True
        k,_=live.prepare(self.w,self.plan)
        result={}
        out=live.execute(self.w,k,self.plan,result)
        self.assertEqual((result['completed'],result['drags'],result['dots'],result['pours']),(9,2,1,1))
        self.assertEqual(result['centerline_samples'],result['centerline_exact'])
        self.assertEqual(result['filled_pixels'],73*33)
        self.assertEqual(out.getpixel((102,56)),BLUE)
        self.assertEqual(len(self.w.sent),9)
        with self.assertRaisesRegex(ValueError,'INVALID_TICKET'):live.execute(self.w,k,self.plan,{})
        self.assertEqual(len(self.w.sent),9)

    def test_spans_match_full_independent_graph_traversal(self):
        rng=random.Random(159)
        for _ in range(200):
            w,h=31,23
            f=Image.new('RGB',(w+7,h+9),'white')
            clear={(x,y) for y in range(h) for x in range(w) if rng.random()<.75}
            start=(rng.randrange(w),rng.randrange(h))
            clear.add(start)
            for x,y in clear:f.putpixel((x+5,y+4),BLACK)
            want=set()
            todo=[start]
            while todo:
                x,y=todo.pop()
                if (x,y) not in clear or (x,y) in want:continue
                want.add((x,y))
                todo.extend(((x-1,y),(x+1,y),(x,y-1),(x,y+1)))
            spans=live.component(f,(5,4,w+5,h+4),(start[0]+5,start[1]+4),(5,4,w+5,h+4),lambda:None)
            got={(i%w,i//w) for a,b in spans for i in range(a,b)}
            self.assertEqual(want,got)
            self.assertEqual(sum(b-a for a,b in spans),len(got))

    def test_leaky_border_stops_before_bucket_click(self):
        self.plan['commands'][1]=['line',26,11,100,11,100,45,26,45,26,13]
        k,_=live.prepare(self.w,self.plan)
        stats={}
        with self.assertRaisesRegex(ValueError,'FILL_WOULD_ESCAPE'):live.execute(self.w,k,self.plan,stats)
        self.assertEqual(len(self.w.sent),4)
        self.assertFalse(stats['verified'])

    def test_curve_anchor_order_and_endpoints(self):
        pts=[[70,31],[80,52],[122,48],[150,60]]
        for close in (True,False):
            out=live.smooth(pts,close)
            self.assertEqual(out[0],pts[0])
            self.assertEqual(out[-1],pts[0 if close else -1])
            self.assertEqual([p for p in out if p in pts],pts+([pts[0]] if close else []))

    def test_validation_rejects_unknown_commands_and_off_sheet_targets(self):
        for command in (['type','secret'],['click',4,5],['color','red'],['width','unknown'],
                        ['curve',-1,2,4,6,1,1],['dot',True,2],['pour',39,26,10,20,80,50],
                        ['line',8,22,8,22],['loop',1,2,3,4],['line',20,20,172,52]):
            with self.assertRaises(ValueError):live.compile_plan(self.plan|dict(commands=[command,['park']]))
        for update in [dict(hwnd=0),dict(document='notes.png'),dict(colors=dict(blue=[60,51])),
                       dict(widths=dict(medium=[248,15])),dict(controls=[]),dict(start_rgb='x'),
                       dict(commands=self.plan['commands'][:-1]),dict(current_canvas='previous')]:
            with self.assertRaises(ValueError):live.compile_plan(self.plan|update)

    def test_foreground_pixel_and_plan_mismatch_cannot_send_input(self):
        for item in ('app','pixel','plan','used','generic','expiry','user'):
            with self.subTest(item=item):
                w=Board()
                p=w.config()
                k,_=live.prepare(w,p)
                if item=='app':w.active_id=23
                if item=='pixel':w.frame.putpixel((36,31),BLACK)
                if item=='plan':p['commands'][1][1]+=2
                if item=='used':del k['v']
                if item=='expiry':w.clock+=46000
                if item=='user':w.intervention=(900,1,5)
                with self.assertRaises(ValueError):
                    if item=='generic':native.apply_once(w,k,dict(op='click',point=[80,25]))
                    else:live.execute(w,k,p,{})
                self.assertFalse(w.sent)

    def test_artifacts_and_stale_hover_cannot_pass(self):
        p=self.plan|dict(commands=[['line',68,24,81,26,114,33],['park']])
        for item in ('outside','gap','missing','escape','foreground'):
            w=Board()
            w.change=w.on_input
            k,_=live.prepare(w,p)
            def mutate(f):
                if item=='outside':f.putpixel((46,40),BLACK)
                if item=='gap':f.putpixel((113,44),WHITE)
                if item=='missing':f.paste(WHITE,(46,33,190,74))
                if item=='foreground':w.active_id=0
                if item=='escape':raise ValueError('ESC_STOPPED')
            w.corrupt=mutate
            with self.subTest(item=item),self.assertRaises(ValueError):
                live.execute(w,k,p,{},timeout=.1)
            self.assertEqual(w.sent,['drag'])

    def test_unreviewed_nonblank_paper_and_bad_continuation(self):
        self.w.frame.putpixel((150,44),BLACK)
        with self.assertRaisesRegex(ValueError,'WHITE_CANVAS_REQUIRED'):live.prepare(self.w,self.plan)
        with self.assertRaisesRegex(ValueError,'CHECK_CANVAS'):
            live.prepare(self.w,self.plan|dict(current_canvas='0'*64))
        current=live.canvas_digest(self.w.frame,self.plan)
        key,_=live.prepare(self.w,self.plan|dict(current_canvas=current))
        self.assertIn('paint_live',key)

    def test_only_if_all_fill_pixels_are_confirmed(self):
        def corrupt(image):
            if len(self.w.sent)==5:image.putpixel((110,61),WHITE)
        self.w.corrupt=corrupt
        k,_=live.prepare(self.w,self.plan)
        with self.assertRaisesRegex(ValueError,'INCOMPLETE_FILL'):live.execute(self.w,k,self.plan,{})
        self.assertEqual(len(self.w.sent),5)

    def test_last_grid_cell_covers_canvas_boundary_at_fractional_zoom(self):
        for units in ([85,40],[115,47],[170,60]):
            u,v=units
            cmds=[['bucket'],['pour',21,20,0,0,u-1,v-1],['park']]
            plan=self.plan|dict(commands=cmds,units=units)
            self.assertEqual(live.compile_plan(plan)[1][2],(45,20,215,80))

    def test_width_knob_with_unchanged_center(self):
        rail=Image.new('RGB',(44,80),'gray')
        rail.paste(BLUE,(20,3,24,79))
        knob=rail.copy()
        knob.paste(BLUE,(11,31,32,50))
        self.assertTrue(live._width_changed(rail,knob,(22,39)))
        self.assertFalse(live._width_changed(rail,knob,(22,61)))
        self.assertFalse(live._width_changed(knob,knob,(22,39)))

    def test_hover_does_not_count_as_persistent_mark(self):
        p=self.plan|dict(commands=[['dot',77,33],['park']])
        def mutate(f):
            if len(self.w.sent)==2:f.putpixel((122,53),WHITE)
        self.w.corrupt=mutate
        k,_=live.prepare(self.w,p)
        with self.assertRaisesRegex(ValueError,'TIP_NOT_PERSISTENT'):
            live.execute(self.w,k,p,{})
        self.assertEqual(self.w.sent,['click','move'])

    def test_brush_shadow_needs_exact_confirmation_without_resending(self):
        for persistent in (False,True):
            w=Board()
            w.change=w.on_input
            p=w.config()|dict(commands=[['line',18,27,124,27],['park']])
            def shadow(f):
                f.putpixel((150,47),(0,1,0) if persistent or len(w.sent)==1 else BLACK)
            w.corrupt=shadow
            k,_=live.prepare(w,p)
            stats={}
            if persistent:
                with self.assertRaisesRegex(ValueError,'CHECK_DRAWING_RESULT'):
                    live.execute(w,k,p,stats,timeout=.45)
            else:
                live.execute(w,k,p,stats)
                self.assertEqual(stats['centerline_exact'],107)
            self.assertEqual(w.sent.count('drag'),1)
            self.assertEqual(stats['cursor_lifts'],1)
            self.assertEqual(stats['verified'],not persistent)

    def test_drop_shadow_from_last_sample_can_clear_before_width_change(self):
        p=self.plan|dict(commands=[['dot',77,33],['width','medium'],['park']])
        def mutate(f):
            if len(self.w.sent)==1:f.putpixel((123,54),BLACK)
            if len(self.w.sent)==2:f.putpixel((123,54),WHITE)
        self.w.corrupt=mutate
        k,_=live.prepare(self.w,p)
        stats={}
        live.execute(self.w,k,p,stats)
        self.assertEqual(stats['tip_checks'],1)


if __name__=='__main__':unittest.main()

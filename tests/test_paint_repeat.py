"""Approved frame-to-frame Paint sequences. No desktop, window discovery or OS input."""
import copy
import hashlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
import paint_repeat as rp
import paint_reference as refs
from test_targets import Candidate
import native


class Paper(Candidate):
    def __init__(self):
        super().__init__('paint')
        self.name='Untitled'
        self.label=self.name+' - Paint'
        self.bound=self.bound._replace(target=self.bound.target._replace(
            title_digest=hashlib.sha256(self.label.encode()).hexdigest()))
        self.frame=Image.new('RGB',(250,100),'white')
        self.frame.putpixel((11,11),(0,0,0))
        self.change=None
        self.sent=[]

    def dispatch(self,b,action,baseline):
        assert self.locked
        pt=action['path'][-1] if action['op']=='drag' else action['point']
        self.intervention=(self.clock,pt[0]-100,pt[1]-5)
        self.sent.append(action['op'])
        if self.change:
            self.change(self,pt)
        else:
            self.frame.putpixel(tuple(pt),(2,3,4))
        return 5

    def plan2(self):
        frame=self.frame.copy()
        work=[5,10,240,80]
        plan={'hwnd':21,'document':self.name,'size':list(frame.size),'workspace':work,
              'canvas':[45,20,170,60],'start_rgb':rp.signature(frame,work),'controls':[[13,35]],'steps':[]}
        for act in [dict(op='click',point=[13,35]),dict(op='drag',document=self.name,path=[[55,22],[126,63]]),
                    dict(op='click',point=[120,70]),dict(op='move',point=[230,40])]:
            pt=act['path'][-1] if act['op']=='drag' else act['point']
            frame.putpixel(tuple(pt),(2,3,4))
            plan['steps'].append(dict(action=act,rgb=rp.signature(frame,work)))
        return plan


class Paint(unittest.TestCase):
    def setUp(self):
        self.w=Paper()
        self.plan=self.w.plan2()

    def test_match_whole_sequence_no_replay(self):
        p,_=rp.prepare(self.w,self.plan)
        self.assertNotIn('steps',p)
        stats={}
        last=rp.repeat(self.w,p,self.plan,stats)
        self.assertEqual(self.w.sent,['click','drag','click','move'])
        self.assertEqual((stats['completed'],stats['drags'],stats['captures']),(4,1,4))
        self.assertEqual(rp.signature(last,self.plan['workspace']),self.plan['steps'][-1]['rgb'])
        self.assertTrue(stats['verified'])
        with self.assertRaisesRegex(ValueError,'INVALID_TICKET'):rp.repeat(self.w,p,self.plan,{})
        self.assertEqual(len(self.w.sent),4)

    def test_all_invalid_inputs_stopped_before_capture(self):
        for action in (dict(op='click',point=[15,35]),dict(op='type',text='abc'),
                       dict(op='scroll',point=[128,32],steps=1),dict(op='move',point=[20,50]),
                       dict(op='drag',document=self.w.name,path=[[20,26],[71,60]]),
                       dict(op='drag',document='x.png',path=[[46,26],[71,60]])):
            other=copy.deepcopy(self.plan)
            other['steps'][0]['action']=action
            with self.assertRaises(ValueError):rp.prepare(self.w,other)
        for update in (dict(size=[1,1]),dict(hwnd=True),dict(document='old.png'),dict(start_rgb=''),
                       dict(controls=[[20,18],[20,18]]),dict(controls=[[119,49]]),dict(steps=[]),
                       dict(steps=self.plan['steps']*33),dict(workspace=[0,0,150,50])):
            with self.assertRaises(ValueError):rp.prepare(self.w,self.plan|update)
        self.assertEqual(self.w.reads,0)

    def test_ticket_is_bound_to_all_steps_and_cannot_be_used_elsewhere(self):
        p,_=rp.prepare(self.w,self.plan)
        with self.assertRaisesRegex(ValueError,'PAINT_REPEAT_ONLY'):
            native.apply_once(self.w,p.copy(),dict(op='click',point=[48,44]))
        self.plan['steps'][3]['rgb']='f'*64
        with self.assertRaisesRegex(ValueError,'PAINT_PLAN_CHANGED'):rp.repeat(self.w,p,self.plan,{})
        self.assertEqual(self.w.sent,[])

    def test_first_and_intermediate_pixel_change_stops(self):
        self.w.frame.putpixel((120,53),(254,255,255))
        with self.assertRaisesRegex(ValueError,'WHITE_CANVAS_REQUIRED'):rp.prepare(self.w,self.plan)
        self.w.frame.putpixel((120,53),(255,255,255))
        self.w.frame.putpixel((11,11),(0,1,0))
        with self.assertRaisesRegex(ValueError,'INITIAL_WORKSPACE_MISMATCH'):rp.prepare(self.w,self.plan)
        self.w.frame.putpixel((11,11),(0,0,0))
        p,_=rp.prepare(self.w,self.plan)
        self.w.change=lambda w,pt:w.frame.putpixel(tuple(pt),(2,3,5))
        failed={}
        with self.assertRaisesRegex(ValueError,'CHECK_PAINT_RESULT'):
            rp.repeat(self.w,p,self.plan,failed,timeout=0)
        self.assertEqual((failed['attempted'],failed['completed']),(1,0))
        self.assertFalse(failed['verified'])
        self.assertEqual(self.w.sent,['click'])

    def test_change_outside_comparison_is_still_in_full_preflight(self):
        p,_=rp.prepare(self.w,self.plan)
        self.w.frame.putpixel((0,0),(33,99,44))
        with self.assertRaisesRegex(ValueError,'SCENE_CHANGED'):rp.repeat(self.w,p,self.plan,{})
        self.assertFalse(self.w.sent)

    def test_after_send_user_input_focus_change_expiry_and_escape(self):
        for case in ('other_hwnd','cursor','expired','escape','dpi','renamed','partial'):
            w=Paper()
            p,_=rp.prepare(w,self.plan)
            def change(w,point):
                w.frame.putpixel(tuple(point),(2,3,4))
                if case=='other_hwnd':w.active_id=991
                if case=='cursor':w.intervention=(1,6,13)
                if case=='expired':w.clock+=45001
                if case=='dpi':w.bound=w.bound._replace(dpi=96)
                if case=='renamed':w.label='another.png - Paint'
                if case=='partial':raise RuntimeError('DRAG_PARTIAL_RELEASE_SENT')
            w.change=change
            original=native.check
            def check(win):
                if case=='escape' and win.sent:raise ValueError('ESC_STOPPED')
                original(win)
            with self.subTest(case=case),patch('native.check',side_effect=check),self.assertRaises((ValueError,RuntimeError)):
                rp.repeat(w,p,self.plan,{},timeout=0)
            self.assertEqual(w.sent,['click'])

    def test_deferred_rendering_waits_without_dispatching_twice(self):
        p,_=rp.prepare(self.w,self.plan)
        def change(w,point):
            calls=[]
            def deferred():
                calls.append(True)
                if len(calls)==2:
                    w.frame.putpixel(tuple(point),(2,3,4))
                    w.before=None
            w.before=deferred
        self.w.change=change
        stats={}
        rp.repeat(self.w,p,self.plan,stats)
        self.assertEqual((stats['captures'],len(self.w.sent)),(8,4))

    def test_control_samples_keep_canvas_exact_and_only_tolerate_one_level(self):
        w,p=self.w,self.plan
        frames=[w.frame.copy()]
        for step in p['steps']:
            act=step['action']
            f=frames[-1].copy()
            f.putpixel(tuple(act.get('point') or act['path'][-1]),(2,3,4))
            frames.append(f)
        box=[8,21,28,36]
        p['panels']=refs.samples(p,[box],frames)
        self.assertEqual(len(p['panels'][0]['tiles']),2)
        panels=refs.unpack(p)
        work,area=rp.validate(p)
        def match():
            return refs.matches(w.frame,work,p['start_rgb'],panels,0)
        self.assertTrue(match())
        w.frame.putpixel((22,32),(254,255,255))
        self.assertTrue(match())
        w.frame.putpixel((51,41),(254,255,255))
        self.assertFalse(match())
        w.frame.putpixel((51,41),(255,255,255))
        w.frame.putpixel((22,32),(253,255,255))
        self.assertFalse(match())
        w.frame.putpixel((22,32),(254,255,255))
        key,_=rp.prepare(w,p)
        w.frame.putpixel((22,32),(255,255,255))
        with self.assertRaisesRegex(ValueError,'SCENE_CHANGED'):
            rp.repeat(w,key,p,{})
        self.assertEqual(w.sent,[])

    def test_no_masking_art_or_invalid_compressed_templates(self):
        p=self.plan
        g=refs.samples(p,[[8,21,28,36]],[self.w.frame]*5)[0]
        for patching in (dict(box=[8,20,38,36]),dict(box=[125,60,35,20]),dict(box=[0,0,1,1]),
                         dict(index=[0]),dict(index=[1]*5),dict(index=[False]*5),dict(tiles=['!!']),
                         dict(tiles=['AA==']),dict(box=[5,21,3,6])):
            with self.assertRaises(ValueError):refs.unpack(p|dict(panels=[g|patching]))
        with self.assertRaises(ValueError):refs.unpack(p|dict(panels=[g,g]))

    def test_translucent_slider_only_and_exact_one_pixel_art(self):
        img=Image.new('RGB',(500,500),(45,45,45))
        p=dict(canvas=[130,50,330,410],workspace=[0,0,500,500],steps=[],size=[500,500])
        p['panels']=refs.samples(p,[[22,70,64,360],[205,5,220,32]],[img])
        groups=refs.unpack(p)
        h=rp.signature(img,p['workspace'])
        for x,y,value,expected in [(50,280,48,True),(50,280,49,False),(161,80,46,False),
                                   (300,25,47,False),(300,25,46,True)]:
            altered=img.copy()
            altered.putpixel((x,y),(45,45,value))
            self.assertEqual(refs.matches(altered,(0,0,500,500),h,groups,0),expected)
            self.assertEqual(altered.getpixel((x,y)),(45,45,value))
        img.putpixel((45,221),(234,233,232))
        h=rp.signature(img,p['workspace'])
        p['panels']=refs.samples(p,[[22,70,64,360]],[img])
        altered=img.copy()
        altered.putpixel((45,221),(234,235,232))
        self.assertFalse(refs.matches(altered,(0,0,500,500),h,refs.unpack(p),0))

    def test_control_change_right_before_input_still_rejected(self):
        w,p=self.w,self.plan
        def known_frames():
            f=w.frame.copy()
            yield f
            for s in p['steps']:
                a=s['action']
                f=f.copy()
                f.putpixel(tuple(a.get('point') or a['path'][-1]),(2,3,4))
                yield f
        p['panels']=refs.samples(p,[[8,21,28,36]],known_frames())
        proof,_=rp.prepare(w,p)
        w.frame.putpixel((16,34),(255,255,254))
        with self.assertRaisesRegex(ValueError,'SCENE_CHANGED'):rp.repeat(w,proof,p,{})
        self.assertFalse(w.sent)

    def test_compile_exact_frames_and_control_deltas(self):
        p=self.plan
        frames=[self.w.frame.copy()]
        for step in p['steps']:
            f=frames[-1].copy()
            a=step['action']
            f.putpixel(tuple(a.get('point') or a['path'][-1]),(2,3,4))
            frames.append(f)
        args=dict(document=p['document'],hwnd=p['hwnd'],canvas=p['canvas'],workspace=p['workspace'],
                  controls=p['controls'],actions=[s['action'] for s in p['steps']],panels=[[8,21,28,36]])
        plan=rp.from_reviewed_frames(**args,frames=iter(frames))
        self.assertEqual(plan['steps'],p['steps'])
        self.assertEqual(len(plan['panels'][0]['tiles']),2)
        key,_=rp.prepare(self.w,plan)
        stats={}
        result=rp.repeat(self.w,key,plan,stats)
        self.assertEqual(result.tobytes(),frames[-1].tobytes())
        for bad in (frames[:-1],frames*2,[]):
            with self.assertRaises(ValueError):rp.from_reviewed_frames(**args,frames=iter(bad))
        with self.assertRaisesRegex(ValueError,'BAD_CONTROL_PANEL'):
            rp.from_reviewed_frames(**(args|dict(panels=[[0,0,65536,65536]])),frames=iter(frames))

    def test_resume_requires_exact_checkpoint_and_does_not_replay_prefix(self):
        p=self.plan|dict(checkpoint=2)
        with self.assertRaisesRegex(ValueError,'INITIAL_WORKSPACE_MISMATCH'):rp.prepare(self.w,p)
        self.w.frame.putpixel((13,35),(2,3,4))
        self.w.frame.putpixel((126,63),(2,3,4))
        proof,_=rp.prepare(self.w,p)
        stats={}
        rp.repeat(self.w,proof,p,stats)
        self.assertEqual(self.w.sent,['click','move'])
        self.assertEqual((stats['checkpoint'],stats['completed']),(2,4))
        for k in (True,-1,4):
            with self.assertRaisesRegex(ValueError,'BAD_CHECKPOINT'):rp.validate(p|dict(checkpoint=k))

    def test_final_status_lag_only_rechecks_the_result(self):
        for position in ((1,1),(99,33)):
            w=Paper()
            proof,_=rp.prepare(w,self.plan)
            count=[]
            def delay():
                if len(w.sent)==4:
                    count.append(1)
                    if len(count)==2:w.frame.putpixel(position,(29,31,33))
            w.before=delay
            if position==(1,1):
                rp.repeat(w,proof,self.plan,{})
                self.assertGreaterEqual(len(count),3)
            else:
                with self.assertRaisesRegex(ValueError,'FINAL_SCENE_CHANGED'):rp.repeat(w,proof,self.plan,{})
            self.assertEqual(len(w.sent),4)


if __name__=='__main__':unittest.main()

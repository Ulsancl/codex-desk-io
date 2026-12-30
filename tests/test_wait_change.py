"""Clock-controlled visual transitions and an end-to-end fake desktop request."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
from jarvis_mcp import Session
from region_delta import Comparison
from test_jarvis_mcp import Doc
from test_interaction import Live


class Wait(unittest.TestCase):
    def setUp(self):
        self.image=Image.new('RGB',(520,280),'white')
        self.options=dict(regions=[dict(id='status',preview=True,crop=[10,6,480,260])],masks=[[21,24,6,7]])
        self.plan=dict(app='notepad',document='bench.txt',hwnd=21,**self.options)
        self.handler=Comparison('start',self.plan,None,False,change_preview=True)
        initial=self.handler.analyze(self.image,self.options,'named',500,lambda:None)
        self.previous=self.handler.finish(501,initial)
        self.engine=Comparison(initial['frame_id'],self.plan,self.previous,False,change_preview=True)
        self.clock=0
        self.refreshes=0

    def play(self,values,timeout=600,hook=lambda:None):
        def change(v):
            frame=self.image.copy()
            if v=='masked':frame.putpixel((22,25),(3,4,6))
            elif v=='outside':frame.putpixel((0,0),(9,7,8))
            else:frame.putpixel((37,25),(v,255,255))
            return frame
        def refresh():
            self.refreshes+=1
            v=values[min(self.refreshes,len(values)-1)]
            return change(v),'named',501+int(self.clock*1000)
        def pause(t):self.clock+=t
        return self.engine.wait(change(values[0]),self.options,'named',501,hook,refresh,timeout,
                                clock=lambda:self.clock,pause=pause)

    def test_retain_only_settled_result_and_skip_all_intermediate_analysis(self):
        import visual
        with patch.object(visual,'analyze',wraps=visual.analyze) as analyze:
            result=self.play([255,75,92,255,2,3,3,3])
        self.assertEqual(analyze.call_count,1)
        self.assertEqual(result['change_wait']['status'],'settled')
        self.assertEqual(result['comparison'],'changed')
        self.assertGreaterEqual(self.refreshes,6)
        self.assertEqual(result['changed_regions'],['status'])
        self.assertEqual(result['regions'][0]['change_preview']['scope'],'detail')
        renewed=self.engine.finish(501+int(self.clock*1000),result)
        self.assertNotEqual(renewed.token,self.previous.token)

    def test_masks_and_unselected_changes_cannot_trigger_a_return(self):
        with patch('visual.analyze',side_effect=AssertionError('nothing to render')):
            result=self.play(['outside','masked','masked','outside'],timeout=400)
        self.assertEqual(result['change_wait']['status'],'timeout')
        self.assertEqual(result['regions'],[])
        self.assertEqual(result['ocr_calls'],0)
        self.assertNotIn('previews',result)

    def test_transient_is_not_a_confirmed_result(self):
        out=self.play([255,81,255],timeout=230)
        self.assertEqual(out['change_wait']['status'],'transient')
        self.assertEqual(out['changed_regions'],[])
        self.assertNotIn('previews',out)

    def test_unstable_images_return_neither_pixels_nor_a_reusable_key(self):
        out=self.play(list(range(40)),timeout=2500)
        self.assertEqual(out['comparison'],'unstable')
        self.assertLessEqual(out['change_wait']['samples'],24)
        self.assertEqual(out['regions'],[])
        self.assertNotIn('previews',out)
        self.assertIsNone(self.engine.finish(2000,out))

    def test_cancel_between_polls(self):
        def interrupt():
            if self.clock>=.02:raise ValueError('REQUEST_CANCELLED')
        with self.assertRaisesRegex(ValueError,'REQUEST_CANCELLED'):self.play([255,10],hook=interrupt)
        self.assertEqual(self.refreshes,0)
        self.assertIsNone(self.engine.new)

    def test_only_matching_named_scopes_may_wait(self):
        w=Doc()
        w.frame=self.image
        w.bound=w.bound._replace(target=w.bound.target._replace(bounds=(0,0,*self.image.size)))
        s=Session(w)
        self.addCleanup(s.close)
        for extra in (dict(compare='start'),dict(wait_for_caret_ms=120),dict(wait_for_target_ms=400)):
            a=s.call('observe',self.plan|dict(compare='start'))
            with self.assertRaisesRegex(ValueError,'CHANGE_WAIT_SCOPE'):
                s.call('observe',self.plan|dict(compare=a['frame_id'],wait_for_change_ms=200)|extra)
        for n in (5,119,2501,None,False,'200'):
            with self.assertRaisesRegex(ValueError,'CHANGE_WAIT_SCOPE'):s.call('observe',self.plan|dict(wait_for_change_ms=n))
        a=s.call('observe',self.plan|dict(compare='start'))
        with self.assertRaisesRegex(ValueError,'COMPARISON_SCOPE_CHANGED'):
            s.call('observe',self.plan|dict(compare=a['frame_id'],wait_for_change_ms=120,masks=[]))
        self.assertIsNone(s.pending)
        self.assertEqual(w.calls,0)

    def test_expired_or_replaced_target_is_rejected_before_first_capture(self):
        for what in ('tick','wall','process'):
            w=Doc()
            s=Session(w)
            w.frame=self.image
            w.bound=w.bound._replace(target=w.bound.target._replace(bounds=(0,0,*self.image.size)))
            a=s.call('observe',self.plan|dict(compare='start'))
            if what=='process':w.bound=w.bound._replace(process_start=98888)
            elif what=='tick':w.clock+=45000
            else:s.baseline=s.baseline._replace(wall_ms=0)
            with patch.object(w,'pixels',side_effect=AssertionError('no pixels from a new target')):
                with self.assertRaisesRegex(ValueError,'COMPARISON_'):
                    s.call('observe',self.plan|dict(compare=a['frame_id'],wait_for_change_ms=150))
            self.assertIsNone(s.baseline)
            s.close()

    def test_editor_revalidation_and_effective_cancellation(self):
        w=Live()
        s=Session(w)
        self.addCleanup(s.close)
        plan=dict(app='notepad',document='bench.txt',hwnd=21,editor_only=True,
                  regions=[dict(id='label',preview=True,crop=[10,12,85,30])])
        a=s.call('observe',plan|dict(compare='start'))
        seen=[]
        def step():
            seen.append(True)
            if len(seen)==2:w.frame.putpixel((24,26),(2,3,4))
        w.before=step
        b=s.call('observe',plan|dict(compare=a['frame_id'],wait_for_change_ms=450,timing=True))
        self.assertEqual(b['change_wait']['status'],'settled')
        self.assertEqual(b['changed_regions'],['label'])
        self.assertIn('change_wait',b['timing']['stages_ms'])
        self.assertTrue(b['editor_only'])
        self.assertNotIn('ticket',b)
        w.before=lambda:setattr(w,'esc',True)
        with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):
            s.call('observe',plan|dict(compare=b['frame_id'],wait_for_change_ms=500))
        self.assertIsNone(s.baseline)
        self.assertEqual(w.calls,0)


if __name__=='__main__':unittest.main()

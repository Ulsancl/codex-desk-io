"""Intermediate image evidence is optional, scoped, stable and transient."""
import base64
from io import BytesIO
from pathlib import Path
import sys,unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_control_via import request,Tabs,visible
from test_desktop_control import runner,selector,control,rule,Session
from PIL import Image
import control_images as images


def proposal(*,extra=False):
    req=request(extra=extra)
    req['via'][0]['preview_controls']=['insert','home']
    return req


def picture(mark=True):
    im=Image.new('RGB',(320,100),(16,21,29))
    if mark:
        for i in (20,80,140):im.paste((255,255,255),(i+4,7,i+14,11))
    return im


class Evidence(unittest.TestCase):
    def setUp(self):
        d=self.d=Tabs()
        d.target,d.model=runner.parse(proposal())
        d.targets=d.model.targets
        d.read_only_end=False
        d.win.activity=Mock(return_value=(10,20,30))
        d.current=Mock(return_value=NS(client=(0,0,320,100),target=NS(bounds=(0,0,320,100))))
        self.frame=patch.object(images.native,'stable_frame',return_value=picture()).start()
        self.fresh=patch.object(images.semantic_controls,'refresh',side_effect=lambda w,b,s,expected:expected).start()
        patch.object(images.time,'sleep').start()
        self.addCleanup(patch.stopall)

    def test_only_named_requested_controls_and_cropped_pixels(self):
        value=self.d.execute()
        self.assertTrue(value['verified'])
        self.assertEqual(value['preview_ids'],['visit_insert.insert','visit_insert.home'])
        for name,item in zip(value['preview_ids'],value['previews']):
            self.assertEqual(name,item['id'])
            with Image.open(BytesIO(base64.b64decode(item['png'],validate=True))) as im:
                self.assertEqual(im.size,(28,12))
                self.assertEqual(im.format,'PNG')
        self.assertEqual(self.frame.call_count,2)
        self.assertTrue(all(c.args[2]==(20,5,108,17) for c in self.frame.call_args_list))
        self.assertEqual(self.d.clicks,['insert','home'])

    def test_absent_option_reads_no_images(self):
        self.d.model=runner.parse(request())[1]
        result=self.d.execute()
        self.assertTrue(result['verified'])
        self.assertNotIn('previews',result)
        self.frame.assert_not_called()

    def test_proposal_lists_images_without_reading_future_pixels(self):
        d=self.d
        with patch.object(runner,'bind',return_value=d):
            grant,summary=runner.plan(d.win,proposal())
        self.assertTrue(grant)
        self.assertNotIn('previews',summary)
        self.assertEqual(summary['requested_previews'],['visit_insert.insert','visit_insert.home'])
        self.frame.assert_not_called()

    def test_wrong_shape_unrelated_or_text_controls_are_rejected(self):
        for bad in [None,True,[],['insert','insert'],['not_declared'],[[]],['home','insert','review','fourth']]:
            req=proposal()
            req['via'][0]['preview_controls']=bad
            with self.assertRaisesRegex(ValueError,'CHECK_INTERMEDIATE_PREVIEW'):runner.parse(req)
        req=proposal()
        req['via'][0]['goal'].pop('insert')
        with self.assertRaisesRegex(ValueError,'CHECK_INTERMEDIATE_PREVIEW'):runner.parse(req)
        req=proposal()
        req['selectors'].append(selector('doc','text'))
        req['via'][0]['goal']['doc']='shown'
        req['via'][0]['preview_controls']=['doc']
        with self.assertRaisesRegex(ValueError,'CHECK_INTERMEDIATE_PREVIEW'):runner.parse(req)

    def test_total_crop_limit_is_applied_before_observation(self):
        req=proposal()
        req['via']=[dict(id='a',goal={'insert':'selected','home':'clear','review':'clear'}),
                    dict(id='b',goal={'insert':'clear','home':'clear','review':'selected'}),
                    dict(id='c',goal={'insert':'selected','home':'clear','review':'selected'})]
        for item in req['via']:item['preview_controls']=['home','insert','review']
        with self.assertRaisesRegex(ValueError,'CHECK_INTERMEDIATE_PREVIEW'):runner.parse(req)
        self.frame.assert_not_called()

    def test_no_confirmation_from_a_blank_or_animated_control(self):
        self.frame.return_value=picture(False)
        result=self.d.execute()
        self.assertEqual(result['reason'],'UNRENDERED_TARGET')
        self.assertEqual(self.d.clicks,['insert'])
        self.assertNotIn('previews',result)
        self.frame.side_effect=[picture(False),picture(),picture(False),picture()]
        with self.assertRaisesRegex(ValueError,'INTERMEDIATE_IMAGE_CHANGED'):
            images.capture(self.d,visible('insert'),'visit',['insert'])

    def test_wait_for_two_equal_crops_and_ignore_unrelated_pixels(self):
        other=picture()
        other.paste((250,221,10),(218,68,227,72))
        self.frame.side_effect=[picture(False),picture(),other]
        result=self.d.execute()
        self.assertTrue(result['verified'])
        self.assertEqual(self.frame.call_count,3)

    def test_activity_or_ownership_change_after_capture_discards_images(self):
        self.d.win.activity.side_effect=[(10,20,30),(10,20,30),(12,20,30)]
        result=self.d.execute()
        self.assertEqual(result['reason'],'USER_ACTIVE')
        self.assertEqual(self.d.clicks,['insert'])
        self.assertNotIn('previews',result)
        self.d.win.activity.side_effect=None
        self.d.current.side_effect=[self.d.current.return_value,NS()]
        with self.assertRaisesRegex(ValueError,'TARGET_CHANGED'):
            images.capture(self.d,visible('insert'),'visit',['insert'])

    def test_if_semantics_change_the_next_action_is_not_dispatched(self):
        self.fresh.side_effect=None
        self.fresh.return_value=None
        result=self.d.execute()
        self.assertEqual(result['reason'],'INTERMEDIATE_CONTROL_CHANGED')
        self.assertEqual(self.d.clicks,['insert'])
        self.assertNotIn('previews',result)

    def test_outside_bounds_or_missing_member_fails_before_capture(self):
        scene=visible('insert')
        scene['insert']['box']=[315,4,28,12]
        with self.assertRaisesRegex(ValueError,'CONTROL_PREVIEW_TOO_LARGE'):
            images.capture(self.d,scene,'visit',['insert'])
        del scene['insert']
        with self.assertRaisesRegex(ValueError,'INTERMEDIATE_CONTROL_CHANGED'):
            images.capture(self.d,scene,'visit',['insert'])
        self.frame.assert_not_called()

    def test_aggregate_encoding_limit_stops_before_more_input(self):
        with patch.object(images,'LIMIT',24):
            result=self.d.execute()
        self.assertEqual(result['reason'],'IMAGE_TOO_LARGE')
        self.assertEqual(self.d.clicks,['insert'])
        self.assertNotIn('previews',result)

    def test_failure_after_image_collection_never_releases_partial_images(self):
        initial=self.d.dispatch
        def send(key):
            if key=='home':raise ValueError('FOREGROUND_CHANGED')
            return initial(key)
        self.d.return_wait_ms=0
        self.d.dispatch=send
        result=self.d.execute()
        self.assertTrue(self.frame.called)
        self.assertEqual(result['reason'],'FOREGROUND_CHANGED')
        self.assertNotIn('previews',result)
        self.assertNotIn('preview_ids',result)


if __name__=='__main__':unittest.main()

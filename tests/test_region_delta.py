"""Exercise read-only comparisons without real windows, image retention or input."""
from __future__ import annotations

import json
from pathlib import Path
import random
import sys
import unittest
from unittest.mock import patch

from PIL import Image

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
from jarvis_mcp import Session
from region_delta import TTL,Comparison
from test_jarvis_mcp import Doc,rpc,tool
import native
import visual


class Delta(unittest.TestCase):
    def setUp(self):
        self.w=Doc()
        self.w.frame=Image.new('RGB',(250,100),'white')
        self.w.frame.putpixel((2,3),(4,5,6))
        self.s=Session(self.w)
        self.plan={'app':'notepad','document':'bench.txt','hwnd':21,'compare':'start',
                   'regions':[{'id':'left','crop':[0,1,90,79],'preview':True},
                              {'id':'right','crop':[90,2,128,94],'preview':True,'palette':True}],
                   'masks':[[70,10,30,8]]}

    def observe(self,**opts):
        out=self.s.call('observe',dict(self.plan,**opts))
        self.assertNotIn('ticket',out)
        self.assertTrue(out['read_only'])
        self.assertIsNone(self.s.pending)
        return out

    def test_match_recaptures_and_no_pixel_or_text_retention(self):
        first=self.observe()
        self.assertEqual(first['comparison'],'initial')
        self.assertEqual(first['frame_ttl_ms'],TTL)
        self.assertNotIn('bench',repr(self.s.baseline))
        self.assertLess(len(repr(self.s.baseline)),950)
        self.assertTrue(all(isinstance(data,bytes) and len(data)==32 for data in self.s.baseline.pixels))
        with patch.object(self.w,'pixels',wraps=self.w.pixels) as capture:
            with patch('visual._preview',side_effect=AssertionError('unchanged')):
                out=self.observe(compare=first['frame_id'])
        self.assertEqual(capture.call_count,1)
        self.assertNotEqual(first['frame_id'],out['frame_id'])
        self.assertEqual(out['regions'],[])
        self.assertEqual(out['changed_regions'],[])
        self.assertEqual(out['comparison'],'unchanged')
        self.assertNotIn('previews',out)
        with self.assertRaisesRegex(ValueError,'COMPARISON_EXPIRED_OR_USED'):
            self.observe(compare=first['frame_id'])
        self.assertIsNone(self.s.baseline)

    def test_masked_outside_overlapping_duplicate_and_one_pixel_change(self):
        self.plan['regions'].append(dict(self.plan['regions'][0],id='duplicate'))
        self.plan['regions'].append(dict(id='overlap',crop=[30,0,120,60],preview=True))
        out=self.observe()
        for point,ids in [((249,95),[]),((99,17),[]),((79,12),[]),
                          ((47,6),['left','duplicate','overlap']),((217,95),['right']),
                          ((90,11),[]),((90,18),['right','overlap'])]:
            self.w.frame.putpixel(point,(255,255,254))
            out=self.observe(compare=out['frame_id'])
            self.assertEqual(out['changed_regions'],ids)
            self.assertEqual([r['id'] for r in out['regions']],ids)
            self.assertEqual(len(out.get('previews',[])),len(set(ids)-{'duplicate'}))
            self.assertEqual(out['comparison'],'changed' if ids else 'unchanged')

    def test_ocr_is_skipped_only_for_exact_reusable_data(self):
        self.plan['regions']=[{'id':'words','crop':[0,0,80,70],'ocr':True,'scale':1},
                              {'id':'other','crop':[100,5,60,70],'ocr':True,'scale':1}]
        with patch('visual.local_ocr.read',return_value=[{'text':'local secret','box':[0,0,5,10]}]) as reader:
            out=self.observe()
            self.assertEqual(reader.call_count,2)
            self.assertNotIn('local secret',repr(self.s.baseline))
            out=self.observe(compare=out['frame_id'])
            self.assertEqual(out['ocr_calls'],0)
            self.assertEqual(reader.call_count,2)
            self.w.frame.putpixel((130,40),(10,11,12))
            out=self.observe(compare=out['frame_id'])
            self.assertEqual(out['changed_regions'],['other'])
            self.assertEqual(out['ocr_calls'],1)
            self.assertEqual(reader.call_count,3)
            self.assertEqual(out['regions'][0]['ocr']['lines'][0]['box'],[100,5,5,10])
        self.w.frame.putpixel((1,20),(20,30,40))
        with patch('visual.local_ocr.read',side_effect=RuntimeError('sensitive path')):
            out=self.observe(compare=out['frame_id'])
            self.assertEqual(out['comparison_stopped'],'OCR_UNAVAILABLE')
            self.assertNotIn('frame_id',out)
            self.assertIsNone(self.s.baseline)
            self.assertNotIn('sensitive',str(out))

    def test_expiry_target_plan_and_intervening_request(self):
        for change in ({'masks':[]},{'editor_only':True},{'hwnd':97},
                       {'regions':list(reversed(self.plan['regions']))}):
            a=self.observe()
            with self.assertRaisesRegex(ValueError,'COMPARISON_SCOPE_CHANGED'):
                self.observe(compare=a['frame_id'],**change)
        a=self.observe()
        self.w.bound=self.w.bound._replace(process_start=403)
        with self.assertRaisesRegex(ValueError,'COMPARISON_TARGET_CHANGED'):
            self.observe(compare=a['frame_id'])
        for delta in (-1,TTL,TTL+10):
            a=self.observe()
            self.w.clock+=delta
            with self.assertRaisesRegex(ValueError,'COMPARISON_EXPIRED_OR_USED'):
                self.observe(compare=a['frame_id'])
        a=self.observe()
        self.s.close()
        self.assertIsNone(self.s.baseline)
        with self.assertRaisesRegex(ValueError,'COMPARISON_EXPIRED_OR_USED'):
            Session(Doc()).call('observe',dict(self.plan,compare=a['frame_id']))

    def test_invalid_comparison_and_no_authority_for_input(self):
        for change in ({'compare':None},{'compare':'x'},{'compare':True},{'compare':[]},
                       {'prepare':True},{'regions':[dict(id='p',points=[[0,0]])]},
                       {'regions':[dict(id='word',ocr=True,find=['match'])]}):
            with self.assertRaises(ValueError):self.observe(**change)
        with self.assertRaisesRegex(ValueError,'COMPARE_NAMED_REGIONS'):
            self.s.call('observe',{k:v for k,v in self.plan.items() if k!='hwnd'})
        current=self.observe()
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):
            self.s.call('act',dict(ticket=current['frame_id'],action=dict(op='type',text='x'),preview=True))
        self.assertIsNone(self.s.baseline)
        prepared=self.s.call('observe',dict(app='notepad',document='bench.txt',preview=True,prepare=True))
        self.observe()
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):
            self.s.call('act',dict(ticket=prepared['ticket'],action=dict(op='type',text='x'),preview=True))
        self.assertEqual(self.w.calls,0)

    def test_random_differential_exactly_matches_independent_crop_and_mask(self):
        seed=random.Random(810)
        last=None
        original=None
        for _ in range(100):
            for j in range(seed.randrange(5)):
                self.w.frame.putpixel((seed.randrange(250),seed.randrange(100)),tuple(seed.randbytes(3)))
            current=self.observe(compare=last or 'start')
            if original:
                ids=[]
                for item in self.plan['regions']:
                    def reference(src):
                        im=src.copy()
                        im.paste('black',(70,10,100,18))
                        x,y,w,h=item['crop']
                        return im.crop((x,y,x+w,y+h)).tobytes()
                    if reference(original)!=reference(self.w.frame):ids.append(item['id'])
                self.assertEqual(current['changed_regions'],ids)
            original=self.w.frame.copy()
            last=current['frame_id']

    def test_budget_cancellation_and_fallback(self):
        options=dict(regions=[dict(id='a',ocr=True,crop=[0,0,60,64]),
                              dict(id='b',ocr=True,crop=[64,0,60,64])])
        self.plan.update(options)
        with patch('visual.MAX_PIXELS',25000),patch('visual.local_ocr.read',return_value=[]):
            a=self.observe()
            self.w.frame.putpixel((4,4),(2,5,8))
            b=self.observe(compare=a['frame_id'])
            self.assertEqual(b['changed_regions'],['a'])
            self.assertTrue(b['full_analysis'])
            self.assertEqual(len(b['regions']),2)
        def stop():raise ValueError('ESC_STOPPED')
        comparison=Comparison('start',self.plan,None,False)
        with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):
            comparison.analyze(self.w.frame,options,'same',0,stop)
        self.assertIsNone(comparison.new)

    def test_mcp_packet_includes_only_changed_previews(self):
        self.s.request(rpc('initialize'))
        self.s.request(rpc('notifications/initialized',i=None))
        first=self.s.request(tool('observe',**self.plan))['result']['content']
        self.assertEqual(len(first),3)
        token=json.loads(first[0]['text'])['frame_id']
        self.w.frame.putpixel((100,40),(12,13,14))
        second=self.s.request(tool('observe',**dict(self.plan,compare=token)))['result']['content']
        self.assertEqual([r['type'] for r in second],['text','image'])
        payload=json.loads(second[0]['text'])
        self.assertEqual(payload['regions'][0]['preview']['index'],0)
        self.assertEqual(payload['changed_regions'],['right'])
        self.assertNotIn('bench',second[0]['text'])


if __name__=='__main__':
    unittest.main()

"""In-memory proof that focused read-only previews contain all unmasked changes."""
from __future__ import annotations

from base64 import b64decode
from io import BytesIO
from pathlib import Path
import random
import sys
import unittest
from unittest.mock import patch

from PIL import Image

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
from jarvis_mcp import Session
import preview_tiles
from test_jarvis_mcp import Doc
from window_frame import WindowSlice


class TileWindow(Doc):
    def __init__(self):
        super().__init__()
        self.frame=Image.new('RGB',(947,563),'white')
        self.bound=self.bound._replace(target=self.bound.target._replace(bounds=(0,0,*self.frame.size)))
        self.scope=[[9,12,912,530],[36,55,2,17]]
        self.seen=[]

    def pixels_in(self,binding,box):
        self.seen.append(box)
        return WindowSlice(self.frame.size,box,self.frame.crop(box))


class Tiles(unittest.TestCase):
    def setUp(self):
        self.win=TileWindow()
        self.s=Session(self.win)
        self.addCleanup(self.s.close)
        self.plan=dict(app='notepad',document='bench.txt',hwnd=21,compare='start',change_preview=True,
                       regions=[dict(id='main',crop=[45,20,803,461],preview=True)],masks=[[202,72,21,62]])

    def frame(self,prior=None,**change):
        request=self.plan|change
        if prior is not None:request['compare']=prior['frame_id']
        result=self.s.call('observe',request)
        self.assertNotIn('ticket',result)
        self.assertEqual(self.win.calls,0)
        self.assertTrue(result['read_only'])
        return result

    def verify_region(self,response,index=0,offset=(0,0)):
        row=response['regions'][index]
        x,y,w,h=row['crop']
        left,top=offset
        expected=self.win.frame.crop((left+x,top+y,left+x+w,top+y+h))
        expected.paste('black',(202-x,72-y,223-x,134-y))
        image=response['previews'][row['preview']['index']]
        with Image.open(BytesIO(b64decode(image['png']))) as actual:
            self.assertEqual([w,h],row['preview']['size'])
            self.assertEqual(expected.size,actual.size)
            self.assertEqual(expected.tobytes(),actual.tobytes())

    def test_single_pixel_changes_and_later_frames_use_original_plane(self):
        a=self.frame()
        n=preview_tiles.count(803,461)
        self.assertEqual(len(self.s.baseline.pixels[0]),n*32)
        self.assertNotIn('change_preview',a['regions'][0])
        self.verify_region(a)
        for x,y in [(45,20),(847,480),(200,80),(250,200),(43+256,20+65),(301,148)]:
            self.win.frame.putpixel((x,y),(11,12,13))
            a=self.frame(a)
            self.assertEqual(a['changed_regions'],['main'])
            row=a['regions'][0]
            self.assertEqual(row['change_preview'],dict(original=[45,20,803,461],scope='detail',
                              tile=[128,64],changed_tiles=1,total_tiles=n))
            l,t,w,h=row['crop']
            self.assertTrue(45<=l<=x<l+w<=848)
            self.assertTrue(20<=t<=y<t+h<=481)
            self.verify_region(a)
        self.assertEqual(set(self.win.seen),{(45,20,848,481)})

    def test_masked_changes_never_influence_tile_count_or_pixels(self):
        a=self.frame()
        for x,y in ((202,72),(222,133),(44,100),(848,480),(45,481)):
            self.win.frame.putpixel((x,y),(3,5,7))
            a=self.frame(a)
            self.assertEqual(a['comparison'],'unchanged')
            self.assertNotIn('previews',a)
        self.win.frame.putpixel((223,105),(200,6,4))
        b=self.frame(a)
        self.verify_region(b)
        self.assertEqual(b['regions'][0]['change_preview']['changed_tiles'],1)
        self.assertIn('masked',b['regions'][0])

    def test_duplicate_clips_share_only_the_same_preview(self):
        area=self.plan['regions'][0]
        self.plan['regions']+=[area|dict(id='clone'),area|dict(id='part',crop=[100,45,440,220])]
        a=self.frame()
        self.win.frame.putpixel((223,105),(21,21,22))
        b=self.frame(a)
        self.assertEqual(b['changed_regions'],['main','clone','part'])
        self.assertEqual(len(b['previews']),2)
        self.assertEqual([r['preview']['index'] for r in b['regions']],[0,0,1])
        for i in range(3):self.verify_region(b,i)

    def test_editor_subregion_stays_in_editor_coordinates(self):
        self.plan['editor_only']=True
        a=self.frame()
        self.win.frame.putpixel((234,89),(4,6,5))
        b=self.frame(a)
        self.assertTrue(b['editor_only'])
        self.verify_region(b,offset=(9,12))
        self.assertEqual(self.win.seen,[(54,32,857,493)]*2)

    def test_widely_separated_changes_show_full_context(self):
        a=self.frame()
        self.win.frame.putpixel((45,20),(1,2,3))
        self.win.frame.putpixel((847,480),(0,0,0))
        b=self.frame(a)
        row=b['regions'][0]
        self.assertEqual(row['crop'],row['change_preview']['original'])
        self.assertEqual(row['change_preview']['scope'],'full')
        self.assertEqual(row['change_preview']['changed_tiles'],2)
        self.verify_region(b)

    def test_refuse_semantic_queries_and_reusing_frames_in_other_modes(self):
        with patch.object(self.win,'pixels_in',side_effect=AssertionError('not a valid capture')):
            for bad in (dict(ocr=True),dict(points=[[0,0]]),dict(palette=True)):
                with self.assertRaisesRegex(ValueError,'PREVIEW_REGIONS_ONLY'):
                    self.frame(regions=[self.plan['regions'][0]|bad])
            for value in (1,'true',None,{}):
                with self.assertRaisesRegex(ValueError,'INVALID_CHANGE_PREVIEW'):
                    self.frame(change_preview=value)
            with self.assertRaisesRegex(ValueError,'UNEXPECTED_FIELDS'):
                self.s.call('observe',{k:v for k,v in self.plan.items() if k!='compare'})
        a=self.frame()
        with self.assertRaisesRegex(ValueError,'COMPARISON_SCOPE_CHANGED'):self.frame(a,change_preview=False)
        with self.assertRaisesRegex(ValueError,'COMPARISON_EXPIRED_OR_USED'):self.frame(a)
        a=self.frame()
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):
            self.s.call('act',dict(ticket=a['frame_id'],action=dict(op='type',text='x'),preview=True))
        self.assertEqual(self.win.calls,0)

    def test_random_disjoint_tiles_and_ragged_bounds(self):
        rng=random.Random(929)
        for _ in range(160):
            x,y=rng.randrange(60),rng.randrange(50)
            w,h=rng.randrange(1,725),rng.randrange(1,479)
            a=Image.new('RGB',(w,h),'white')
            before=preview_tiles.fingerprints(a,lambda:None)
            points=[(rng.randrange(w),rng.randrange(h)) for _ in range(rng.randrange(1,15))]
            for p in points:a.putpixel(p,(255,255,254))
            after=preview_tiles.fingerprints(a,lambda:None)
            (l,t,u,v),info=preview_tiles.focus((x,y,x+w,y+h),before,after)
            self.assertEqual(info['changed_tiles'],len({(i//128,j//64) for i,j in points}))
            for i,j in points:
                self.assertTrue(x<=l<=i+x<l+u<=x+w)
                self.assertTrue(y<=t<=j+y<t+v<=y+h)

    def test_budget_and_cancellation_discard_baseline(self):
        a=self.frame()
        with patch.object(preview_tiles,'MAX_BLOCKS',1):
            with self.assertRaisesRegex(ValueError,'COMPARE_BUDGET_EXCEEDED'):self.frame(a)
        self.assertIsNone(self.s.baseline)
        def stop():raise ValueError('ESC_STOPPED')
        with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):
            preview_tiles.fingerprints(self.win.frame,stop)


if __name__=='__main__':unittest.main()

"""Bounded OCR scheduling tests. Engines are fakes. No desktop or network."""
import asyncio
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/windows/scripts'))
import local_ocr
import ocr_batch
import visual


class Batch(unittest.TestCase):
    def setUp(self):
        self.image=Image.new('RGB',(51,31),'white')
        self.jobs=[(self.image,[3*i,4,3,5],1+i%3) for i in range(10)]
        self.engines=[]
        self.active=set()
        self.maximum=0
        self.completed=0
        def factory(_):
            item=object()
            self.engines.append(item)
            return item
        for p in (patch.object(ocr_batch,'_state',threading.local()),patch.object(local_ocr,'create_engine',factory)):
            p.start()
            self.addCleanup(p.stop)

    async def recognize(self,engine,image,x,y,scale,words_only):
        self.assertNotIn(engine,self.active)
        self.active.add(engine)
        self.maximum=max(self.maximum,len(self.active))
        await asyncio.sleep((12-x//3)*.0001)
        self.active.remove(engine)
        self.completed+=1
        return dict(size=image.size,at=(x,y),scale=scale,words=words_only)

    def test_positions_sizes_parallel_limit_and_no_reuse_while_busy(self):
        with patch.object(local_ocr,'_recognize',self.recognize):
            out=ocr_batch.read(self.jobs,'ko')
            for j,row in enumerate(out):
                scale=j%3+1
                self.assertEqual(row,dict(size=(3*scale,5*scale),at=(3*j,4),scale=scale,words=False))
            self.assertEqual(len(self.engines),4)
            self.assertEqual(self.maximum,4)
            self.assertEqual(ocr_batch.read(self.jobs,'ko'),out)
            self.assertEqual(len(self.engines),4)
            self.assertEqual(ocr_batch.read(self.jobs,'en',limit=2),out)
            self.assertEqual(len(self.engines),6)
            self.assertEqual(self.active,set())

    def test_pixel_limit_forces_a_single_lane(self):
        with patch.object(local_ocr,'_recognize',self.recognize),patch.object(ocr_batch,'WAVE_PIXELS',14):
            result=ocr_batch.read(self.jobs,'ko')
        self.assertEqual(len(result),10)
        self.assertEqual(self.maximum,1)

    def test_error_settles_siblings_and_discards_pool(self):
        async def fail(engine,image,x,y,scale,words_only):
            if x==6:raise ValueError('OCR_FAILED')
            return await self.recognize(engine,image,x,y,scale,words_only)
        with patch.object(local_ocr,'_recognize',fail):
            with self.assertRaisesRegex(ValueError,'OCR_FAILED'):ocr_batch.read(self.jobs,'ko')
        self.assertFalse(self.active)
        self.assertEqual(self.completed,3)
        self.assertFalse(ocr_batch._state.pool)

    def test_early_validation_skips_engine_and_unsuitable_work(self):
        for bad in ([],self.jobs*15,[(self.image,None,False)],self.jobs+[(self.image,[1,2,51,5],1)]):
            with self.assertRaises(ValueError):ocr_batch.read(bad,'ko')
        with self.assertRaises(ValueError):ocr_batch.read(self.jobs,'ko',limit=8)
        with self.assertRaises(ValueError):ocr_batch.read(self.jobs,'ko',words_only=True)
        self.assertFalse(self.engines)

    def test_cancel_between_groups_never_runs_remaining_items(self):
        def check():
            if self.completed>=4:raise ValueError('ESC_STOPPED')
        with patch.object(local_ocr,'_recognize',self.recognize):
            with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):ocr_batch.read(self.jobs,'ko',check=check)
        self.assertEqual(self.completed,4)
        self.assertFalse(self.active)

    def test_word_boxes_and_single_input_keep_original_path(self):
        data=[(self.image,None,1)]*5
        with patch.object(local_ocr,'_recognize',self.recognize):
            rows=ocr_batch.read(data,'ko',words_only=True)
            self.assertTrue(all(r['words'] and r['size']==self.image.size for r in rows))
        with patch.object(local_ocr,'word_boxes',return_value=['word']) as singleton:
            self.assertEqual(ocr_batch.read(data[:1],'ko',words_only=True),[['word']])
            singleton.assert_called_once_with(self.image,'ko')
        with patch.object(local_ocr,'read',return_value=['line']) as only:
            self.assertEqual(ocr_batch.read(self.jobs[:1],'ko'),[['line']])
            only.assert_called_once_with(self.image,[0,4,3,5],'ko',1)


class Regions(unittest.TestCase):
    def setUp(self):
        self.im=Image.new('RGB',(410,250),'white')
        for j in range(4):self.im.paste((68,78,98),(107,15+60*j,241,31+60*j))
        self.args=dict(regions=[dict(id='r'+str(j),crop=[10,60*j,370,58],ocr=True,scale=1 if j<2 else 'auto')
                               for j in range(4)],masks=[[12,1,14,6]])

    def test_serial_parallel_coordinates_masks_and_query_dedup(self):
        areas=self.args['regions']
        areas.append(areas[0]|dict(id='clone',find=['word','not present']))
        def one(image,box,lang,scale):
            self.assertEqual(lang,'ko')
            return [dict(text='word',box=[16,12,20,15])]
        def many(jobs,lang,**kw):
            self.assertEqual(len(jobs),4)
            self.assertEqual(jobs[0][0].getpixel((4,2)),(0,0,0))
            return [one(im,box,lang,scale) for im,box,scale in jobs]
        with patch.object(visual,'_parallel_reads',return_value={}),patch.object(local_ocr,'read',one):
            previous=visual.analyze(self.im,self.args)
        with patch.object(ocr_batch,'read',side_effect=many) as group:
            after=visual.analyze(self.im,self.args)
            group.assert_called_once()
        self.assertEqual(previous,after)
        self.assertEqual(after['ocr_calls'],4)
        self.assertEqual(after['regions'][-1]['ocr']['matches'][0]['box'],[26,12,20,15])
        self.assertNotIn('lines',after['regions'][-1]['ocr'])
        self.assertEqual(self.im.getpixel((14,2)),(255,255,255))

    def test_do_not_swallow_cancel_or_publish_partial_failures(self):
        for reason in ('REQUEST_CANCELLED','ESC_STOPPED'):
            with patch.object(ocr_batch,'read',side_effect=ValueError(reason)):
                with self.assertRaisesRegex(ValueError,reason):visual.analyze(self.im,self.args)
        for exc in (RuntimeError('sensitive'),ValueError('OCR_UNAVAILABLE')):
            with patch.object(ocr_batch,'read',side_effect=exc):
                result=visual.analyze(self.im,self.args)
            self.assertNotIn('sensitive',str(result))
            self.assertTrue(all(r['ocr']['status']=='unavailable' for r in result['regions']))

    def test_avoid_scheduler_for_over_budget_mixed_or_custom_readers(self):
        with patch.object(ocr_batch,'read',side_effect=AssertionError('unexpected batch')):
            visual.analyze(self.im,self.args,reader=lambda *_:[])
            with patch.object(local_ocr,'read',return_value=[]) as single:
                with patch.object(ocr_batch,'WAVE_PIXELS',32):
                    visual.analyze(self.im,self.args)
                self.args['regions'][0]['lang']='en'
                visual.analyze(self.im,self.args)
                self.assertEqual(single.call_count,8)


if __name__=='__main__':unittest.main()

"""Bounded local OCR. No site requests, credentials or GUI access."""
from pathlib import Path
from threading import Barrier,Event
from unittest import TestCase
from unittest.mock import patch
from io import BytesIO
import sys

from PIL import Image

kit=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(kit/'scripts'),str(kit/'windows/scripts')]
import web_vision
import web_session
import chrome_link
import jarvis_mcp
from base64 import b64encode


def photo(i):
    image=Image.new('RGB',(48,24),'white')
    image.paste('blue',(i,2,i+3,19))
    buf=BytesIO()
    image.save(buf,format='PNG')
    return buf.getvalue()


class Lanes(TestCase):
    def setUp(self):
        self.a,self.b,self.c=[photo(i) for i in (4,18,30)]

    def test_two_independent_lanes_keep_order(self):
        start=Barrier(2,timeout=4)
        def read(raw,isolated=False):
            self.assertTrue(isolated)
            start.wait()
            return {'status':'read','words':[self.a==raw]}
        with patch.object(web_vision,'recognize',side_effect=read) as call:
            result,info=web_vision.recognize_many([self.a,self.b])
        self.assertEqual([r['words'] for r in result],[[True],[False]])
        self.assertEqual(info['max_workers'],2)
        self.assertEqual(call.call_count,2)

    def test_repeated_image_is_processed_once_but_never_shared_or_cached_between_calls(self):
        def read(raw,isolated=False):
            self.assertFalse(isolated)
            return {'status':'read','words':[{'text':'Sample'}]}
        with patch.object(web_vision,'recognize',side_effect=read) as call:
            result,meta=web_vision.recognize_many([self.a]*3)
            result[0]['words'][0]['text']='mutated'
            self.assertEqual(result[1]['words'][0]['text'],'Sample')
            self.assertEqual(meta['within_request_reuse'],2)
            self.assertEqual(call.call_count,1)
            web_vision.recognize_many([self.a])
            self.assertEqual(call.call_count,2)

    def test_third_frame_waits_for_a_lane(self):
        with patch.object(web_vision,'recognize',return_value={'status':'unreadable'}) as read:
            result,meta=web_vision.recognize_many([self.a,self.b,self.c])
            self.assertEqual([r['status'] for r in result],['unreadable']*3)
            self.assertEqual(meta['max_workers'],2)
            self.assertEqual(read.call_count,3)

    def test_only_a_failed_local_engine_falls_back(self):
        def read(raw,isolated=False):
            if raw==self.a and isolated:return {'status':'unavailable'}
            return {'status':'read'}
        with patch.object(web_vision,'recognize',side_effect=read) as call:
            result,meta=web_vision.recognize_many([self.a,self.b,self.b])
        self.assertEqual(call.call_count,3)
        self.assertEqual(meta,dict(images=3,distinct=2,max_workers=2,local_fallbacks=1,
                                   within_request_reuse=1))
        self.assertTrue(all(v['status']=='read' for v in result))

    def test_empty_no_workers(self):
        result,meta=web_vision.recognize_many([])
        self.assertEqual(result,[])
        self.assertEqual(meta['max_workers'],0)

    def test_pre_cancelled_read_has_no_native_call(self):
        flag=Event()
        flag.set()
        with patch.object(web_vision,'recognize') as call:
            with self.assertRaisesRegex(ValueError,'REQUEST_CANCELLED'):
                web_vision.recognize_many([self.a,self.b],cancelled=flag)
            call.assert_not_called()

    def test_mid_read_cancellation_discards_unconfirmed_output(self):
        flag=Event()
        def interrupt(raw,isolated=False):
            flag.set()
            return {'status':'read'}
        with patch.object(web_vision,'recognize',side_effect=interrupt):
            with self.assertRaisesRegex(ValueError,'REQUEST_CANCELLED'):
                web_vision.recognize_many([self.a,self.b],cancelled=flag,workers=1)

    def test_oversize_or_unexpected_type_never_enters_pool(self):
        with patch.object(web_vision,'recognize') as call:
            for group in [[self.a]*4,[b'a'*720001],[42],['wrong'],[None]]:
                with self.assertRaises(ValueError):web_vision.recognize_many(group)
            with self.assertRaises(ValueError):web_vision.recognize_many([self.a],workers=4)
            wide=BytesIO()
            Image.new('RGB',(881,15)).save(wide,format='PNG')
            with self.assertRaises(ValueError):web_vision.recognize_many([wide.getvalue()])
            call.assert_not_called()

    def test_mcp_pixel_order_and_opt_in(self):
        tasks=[{'url':'https://example.org/','images':[1,2],'ocr':True},
               {'url':'https://example.com/','images':[1]}]
        cfg=dict(id='a'*32,key='3'*64,sites=['https://example.org'],optional_https=True,interactive_web=True)
        def scene(url,frames):
            return dict(url=url,sent=False,effect='observed',title='Page',heading='Example',
                        controls=[],searches=[],blocks=[],images=[],tables=[],data=[],
                        pixels=[dict(index=i+1,width=48,height=24,png=b64encode(v).decode()) for i,v in enumerate(frames)])
        def answer(ex,*args):
            ex.authenticated=ex.finished=True
            ex.result=web_session.check({'scenes':[scene(tasks[0]['url'],[self.a,self.b]),
                                                    scene(tasks[1]['url'],[self.c])]},ex.requests)
            return ex.result
        def read(raw,isolated=False):
            self.assertIn(raw,(self.a,self.b))
            return {'status':'read','count':int(raw==self.b)}
        with patch.object(chrome_link,'home',return_value=None),patch.object(chrome_link,'load_config',return_value=cfg), \
             patch.object(chrome_link,'_exchange',side_effect=answer),patch.object(web_vision,'recognize',side_effect=read):
            data=jarvis_mcp.Session().call('chrome_explore',dict(tasks=tasks,timing=True))
        self.assertEqual(data['status'],'observed')
        self.assertEqual(data['preview_ids'],['page1.image1','page1.image2','page2.image1'])
        self.assertEqual([v['ocr']['count'] for v in data['scenes'][0]['pixels']],[0,1])
        self.assertNotIn('ocr',data['scenes'][1]['pixels'][0])
        self.assertEqual(data['image_processing']['images'],2)
        self.assertIn('image_ocr',data['timing']['stages_ms'])

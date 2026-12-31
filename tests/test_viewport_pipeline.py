"""Viewport throughput invariants. Use synthetic pixels and in-memory input adapters only."""
from __future__ import annotations
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch,Mock
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_desktop_seek import scene,placements
import desktop_seek as s
import local_ocr as o
import viewport_words as words
import native


class Pairing(unittest.TestCase):
    def test_two_ocr_calls_start_on_separate_engines_before_either_finishes(self):
        entered=[]
        async def sample(engine,image,*args,**kw):
            entered.append(engine)
            await asyncio.sleep(0)
            self.assertEqual(len(entered),2)
            self.assertTrue(kw['words_only'])
            return image
        front=Image.new('RGB',(64,32))
        back=Image.new('RGB',(180,43))
        with patch.object(o,'engine',return_value='first'),patch.object(o,'second_engine',return_value='second'),\
             patch.object(o,'_recognize',side_effect=sample):
            self.assertEqual(o.paired_words(front,back,'ko'),(front,back))
        self.assertEqual(entered,['first','second'])

    def test_large_pair_uses_the_original_sequential_budget(self):
        a=NS(width=3000,height=1700,size=(3000,1700))
        b=NS(width=2500,height=1600,size=(2500,1600))
        with patch.object(o,'word_boxes',side_effect=['a','b']) as single,patch.object(o,'second_engine') as engine:
            self.assertEqual(o.paired_words(a,b,'ko'),('a','b'))
            self.assertEqual(single.call_count,2)
            engine.assert_not_called()
            with self.assertRaisesRegex(ValueError,'REGION_TOO_LARGE'):
                o.paired_words(a,NS(width=10001,height=8,size=(10001,8)),'ko')

    def test_paired_images_preserve_empty_and_nonempty_results(self):
        black=Image.new('RGB',(90,60))
        white=Image.new('RGB',(90,60),'white')
        words0=[dict(words=[dict(text='target',box=[5,4,74,30])])]
        with patch.object(o,'word_boxes',return_value=words0),patch.object(o,'paired_words') as both:
            left,right=words.decode_pair(black,white,'ko')
            self.assertEqual(left,[])
            self.assertEqual(words.locate(right,'target'),(5,4,74,30))
            both.assert_not_called()
            self.assertEqual(words.decode_pair(black,black,'ko'),([],[]))

    def test_reusing_an_observation_does_not_reuse_a_control_credential(self):
        driver=object.__new__(s.Viewer)
        driver.win=Mock()
        driver.win.activity.return_value=(11,12,13)
        driver.binding=Mock()
        driver.preparing=True
        driver.current=Mock(return_value=[])
        driver.samples=driver.repaints=0
        driver.ocr_ms=0
        driver.text='target'
        driver.lang='ko'
        frame=Image.new('RGB',(200,80),'white')
        driver.pixels=Mock(side_effect=[(frame,'moving',None),(frame,'still',dict(v=1)),(frame,'still',dict(v=2))])
        with patch.object(native,'indicate'),patch.object(s,'analyze',return_value=(placements(),None)),patch.object(s.time,'sleep'):
            result=driver.stable_scene()
        self.assertEqual(driver.pixels.call_count,3)
        self.assertEqual(driver.repaints,1)
        self.assertEqual(result.proof,{'v':2})
        self.assertEqual(result.digest,'still')

    def test_last_sample_on_a_match_produces_no_input_proof(self):
        driver=object.__new__(s.Viewer)
        driver.win=Mock()
        driver.win.activity.return_value=(5,2,1)
        driver.binding=Mock()
        driver.preparing=True
        driver.current=Mock(return_value=[])
        driver.samples=driver.repaints=0
        driver.ocr_ms=0
        driver.text='target'
        driver.lang='ko'
        driver.preview=False
        frame=Image.new('RGB',(200,80),'white')
        driver.pixels=Mock(side_effect=[(frame,'same',None),(frame,'same',dict(v=1))])
        with patch.object(native,'indicate'),patch.object(s,'analyze',return_value=(placements(),(10,10,65,20))),patch.object(s.time,'sleep'):
            self.assertIsNone(driver.stable_scene().proof)

    def test_generic_inputs_cannot_request_editor_clipping_as_a_shortcut(self):
        for args in [dict(prepare=False,editor=True),dict(prepare=True,editor=False),
                     dict(prepare=True,editor=True,read_plan={'preview':True})]:
            with self.assertRaisesRegex(ValueError,'CHECK_SCROLL_SURFACE'):
                native.observe(Mock(),'word',clip_editor=True,**args)
        with self.assertRaisesRegex(ValueError,'CHECK_SCROLL_SURFACE'):
            native.observe(Mock(),'notepad',editor=True,clip_editor=True)

    def test_wheel_dispatch_alone_does_not_verify_motion(self):
        win=Mock()
        win.control=None
        action=dict(op='scroll',steps=1,point=[40,62])
        with patch.object(native,'_preflight',return_value=(NS(),[[],[]])),\
             patch.object(native,'dispatch_reviewed',return_value=2),patch.object(native,'stable_frame') as frame:
            report,image=native._act(win,dict(viewport_guard='internal',activity=[2,3,4]),action,80,None,None)
        self.assertEqual(report['status'],'AWAITING_VIEWPORT')
        self.assertTrue(report['dispatched'])
        self.assertFalse(report['verified'])
        self.assertIsNone(report['changed'])
        self.assertIsNone(image)
        frame.assert_not_called()


class StartingScene(unittest.TestCase):
    def setUp(self):
        self.frame=Image.new('RGB',(250,160),'white')
        self.d=NS(binding=NS(target=NS(app='word')),win=Mock(),area=(20,40,270,200))
        self.d.win.activity.return_value=(1,2,3)
        self.tick=Mock()
        self.gate=Mock()

    def sample(self,img=None):
        current=scene(0)
        current.frame=img or self.frame
        current.activity=(1,2,3)
        return current

    def test_matching_raw_pixels_are_sufficient_when_a_caret_is_reported_late(self):
        self.gate.read.return_value=self.sample()
        mark=s.Review('initial',native.framehash(self.frame),())
        value,kind=s.starting_scene(self.d,self.gate,mark,self.tick)
        self.assertEqual(kind,'pixels')
        self.tick.assert_not_called()

    def test_only_single_reviewed_caret_column_may_differ(self):
        before=self.frame.copy()
        before.paste((10,10,10),(18,30,19,93))
        digest=native.editor_hash(before,[(0,0,250,160),[18,30,1,63]],'word')
        mark=s.Review(digest,native.framehash(before),(38,70,1,63))
        self.gate.read.return_value=self.sample()
        _,kind=s.starting_scene(self.d,self.gate,mark,self.tick)
        self.assertEqual(kind,'reviewed_caret')
        after=self.frame.copy()
        after.paste((10,10,10),(19,30,20,93))
        self.gate.read.return_value=self.sample(after)
        with self.assertRaisesRegex(ValueError,'VIEW_CHANGED'):
            s.starting_scene(self.d,self.gate,mark,self.tick)

    def test_no_match_on_a_different_document_or_during_input(self):
        self.gate.read.return_value=self.sample()
        self.d.win.activity.return_value=(9,3,1)
        with self.assertRaisesRegex(ValueError,'USER_ACTIVE'):
            s.starting_scene(self.d,self.gate,s.Review('other','different',()),self.tick)
        self.d.binding.target.app='excel'
        with self.assertRaisesRegex(ValueError,'VIEW_CHANGED'):
            s.starting_scene(self.d,self.gate,s.Review('other',native.framehash(self.frame),()),self.tick)
        self.tick.assert_not_called()

    def test_repaint_wait_retains_original_fingerprint(self):
        self.gate.read.side_effect=[self.sample(),self.sample(),self.sample()]
        with self.assertRaisesRegex(ValueError,'VIEW_CHANGED'):
            s.starting_scene(self.d,self.gate,s.Review('other','different',()),self.tick)
        self.assertEqual(self.gate.read.call_count,3)


if __name__=='__main__':unittest.main()

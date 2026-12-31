"""Checks for the isolated image-only reader. No Office objects or user documents."""
import sys,threading,unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/windows/scripts'))
import local_ocr
import row_cells as numbers


class Guard:
    lang='ko'
    def __init__(self):
        self.owner=threading.get_ident()
        self.failed=False
    def __call__(self):
        assert threading.get_ident()==self.owner
        if self.failed:raise ValueError('REQUEST_CANCELLED')


class Parallel(unittest.TestCase):
    def setUp(self):
        self.guard=Guard()
        self.boxes=[(10+j*80,10,90+j*80,70) for j in range(4)]
        self.frames=[]
        for _ in range(2):
            im=Image.new('RGB',(600,130),(255,0,0))
            im.paste('white',(10,10,330,70))
            self.frames.append(im)
        self.entered=threading.Event()
        self.continue_ocr=threading.Event()
        self.exited=threading.Event()

    def ocr(self,left,right,lang,*,isolated):
        self.assertEqual(lang,'ko')
        self.assertTrue(isolated)
        self.assertNotEqual(threading.get_ident(),self.guard.owner)
        self.assertTrue(all(im.getextrema()==((255,255),)*3 for im in (left,right)))
        self.entered.set()
        self.assertTrue(self.continue_ocr.wait(3))
        self.exited.set()
        return [],[]

    def test_only_selected_tiles_run_outside_the_guard_thread(self):
        with patch.object(local_ocr,'paired_words',side_effect=self.ocr):
            with numbers.optical_lane(self.frames,self.boxes,self.guard) as job:
                self.assertTrue(self.entered.wait(3))
                self.assertFalse(self.exited.is_set())
                self.guard()
                self.continue_ocr.set()
                self.assertEqual(job(),[(None,None)]*4)
            self.assertTrue(self.exited.is_set())

    def test_cancellation_cannot_release_unchecked_values(self):
        with patch.object(local_ocr,'paired_words',side_effect=self.ocr):
            with self.assertRaisesRegex(ValueError,'REQUEST_CANCELLED'):
                with numbers.optical_lane(self.frames,self.boxes,self.guard) as job:
                    self.assertTrue(self.entered.wait(3))
                    self.guard.failed=True
                    self.continue_ocr.set()
                    job()
            self.assertTrue(self.exited.is_set())

    def test_failed_optical_read_never_returns_a_numeric_value(self):
        with patch.object(local_ocr,'paired_words',side_effect=RuntimeError('STOP')):
            with self.assertRaisesRegex(RuntimeError,'STOP'):
                with numbers.optical_lane(self.frames,self.boxes,self.guard) as job:
                    numbers.checked_values(self.frames,self.boxes,['10']*4,['integer']*4,self.guard,optical=job)

    def test_one_to_three_values_remain_serial(self):
        with patch.object(local_ocr,'paired_words') as reader:
            with numbers.optical_lane(self.frames,self.boxes[:3],self.guard) as job:self.assertIsNone(job)
            reader.assert_not_called()

    def test_truncated_result_does_not_silently_shorten_the_request(self):
        with self.assertRaisesRegex(ValueError,'TABLE_VALUE_COUNT_CHANGED'):
            numbers.checked_values(self.frames,self.boxes,['10']*4,['integer']*4,self.guard,
                                  optical=lambda:[('10','10')]*3)

    def test_isolated_worker_never_reuses_the_callers_ocr_instance(self):
        async def recognize(engine,*args,**kw):return [engine]
        with patch.object(local_ocr,'engine',side_effect=AssertionError('shared engine')),\
             patch.object(local_ocr,'second_engine',side_effect=AssertionError('shared engine')),\
             patch.object(local_ocr,'create_engine',side_effect=['a','b']),\
             patch.object(local_ocr,'_recognize',side_effect=recognize):
            self.assertEqual(local_ocr.paired_words(*self.frames,'ko',isolated=True),(['a'],['b']))


if __name__=='__main__':unittest.main()

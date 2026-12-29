"""Independent expectations must never modify OCR or authorize an action."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
from test_jarvis_mcp import Doc
from jarvis_mcp import Session
import field_review
import visual


def lines(text):
    return [{'text':s,'box':[3,4,5,6]} for s in text.splitlines()] if text else []


class Review(unittest.TestCase):
    def setUp(self):
        self.img=Image.new('RGB',(255,64),'#fafafa')
        self.img.putpixel((20,42),(48,51,55))
        self.area=dict(id='field',ocr=True,review=True,contrast='original')
        self.plan=dict(regions=[self.area])

    def analyze(self,seq,**options):
        values=iter(seq)
        plan=dict(regions=[dict(self.area,**options)])
        return visual.analyze(self.img,plan,reader=lambda *_: lines(next(values)))

    def test_same_answer_can_still_disagree_with_source(self):
        out=self.analyze(['IO']*3,reference='10')
        row=out['regions'][0]
        self.assertEqual(row['review']['status'],'consistent')
        self.assertEqual(row['review']['reference_status'],'conflict')
        self.assertEqual(row['review']['reference_matches'],0)
        self.assertEqual(row['review']['candidates'][0]['text'],'IO')
        self.assertNotIn('verified',row)
        self.assertNotIn('10',str(row))
        self.assertEqual(out['ocr_calls'],3)

    def test_candidate_coverage_is_not_verification(self):
        out=self.analyze(['I0','10','10'],reference='10')
        row=out['regions'][0]
        self.assertEqual(row['review']['reference_matches'],2)
        self.assertEqual(row['review']['status'],'conflict')
        self.assertEqual(row['review']['reference_status'],'conflict')
        self.assertEqual(row['ocr']['lines'][0]['text'],'I0')
        self.assertEqual([c['text'] for c in row['review']['candidates']],['I0','10'])
        self.assertEqual(out['ocr_calls'],3)

    def test_exact_comparison_never_strips_internal_whitespace_or_punctuation(self):
        for values,ref,expected in [
            (['가','가',' 가 '],'가',3),
            (['1,000','1000','1 000'],'1 000',1),
            (['a b','a  b','a B'],'a b',1),
            (['','7','7'],'7',2)]:
            item=self.analyze(values,reference=ref)['regions'][0]['review']
            self.assertEqual(item['reference_matches'],expected)
            if '' in values:
                self.assertEqual(item['reference_status'],'inconclusive')
            if expected==3:self.assertEqual(item['reference_status'],'consistent')

    def test_empty_multiline_and_oversized_fields(self):
        for sample,reason in [('a\nb','MULTIPLE_LINES'),('t'*300,'FIELD_TOO_LONG')]:
            out=self.analyze([sample,'a','a'],reference='a')
            review=out['regions'][0]['review']
            self.assertEqual(review['reason'],reason)
            self.assertEqual(review['status'],'inconclusive')
            self.assertEqual(review['reference_status'],'inconclusive')
            self.assertNotIn('candidates',review)
        self.assertEqual(self.analyze(['','',''])['regions'][0]['review']['blank'],3)

    def test_shared_recognition_but_independent_references(self):
        areas=[dict(self.area,id='a',reference='total'),dict(self.area,id='b',reference='totai'),
               dict(id='ordinary',ocr=True,contrast='original')]
        out=visual.analyze(self.img,dict(regions=areas),reader=lambda *_:lines('total'))
        self.assertEqual(out['ocr_calls'],3)
        a,b,c=out['regions']
        self.assertEqual(a['review']['reference_matches'],3)
        self.assertEqual(b['review']['reference_matches'],0)
        self.assertNotIn('review',c)
        self.assertEqual(a['ocr'],c['ocr'])

    def test_mask_is_applied_before_review_and_probe_sizes_are_bounded(self):
        seen=[]
        area=dict(self.area,crop=[12,25,20,20])
        def reader(view,*args):
            self.assertEqual(view.getbbox(),None)
            seen.append(view.size)
            return []
        visual.analyze(self.img,dict(regions=[area],masks=[[12,25,20,20]]),reader=reader)
        self.assertEqual(len(seen),3)
        self.assertTrue(all(min(pair)>=48 for pair in seen[1:]))
        self.assertEqual(self.img.getpixel((20,42)),(48,51,55))
        for size in [(4,4),(2048,128),(1200,192),(256,256)]:
            for scale in (1,1.5,2,3):
                samples=[field_review._scale(Image.new('RGB',size),s)
                         for s in field_review._variants(scale,size[1])]
                self.assertLessEqual(sum(p.width*p.height for p in samples),field_review.reserve(*size))

    def test_fail_before_ocr_for_invalid_requests_and_read_budgets(self):
        for invalid in (dict(review='true'),dict(reference=''),dict(reference='a\nb'),
                        dict(reference='v'*257),dict(ocr=False,preview=True),
                        dict(find=['1']),dict(scale=2),dict(review=False,reference='1'),
                        dict(crop=[0,0,1,21])):
            with self.assertRaises(ValueError):
                self.analyze(['1']*3,**invalid)
        with self.assertRaisesRegex(ValueError,'TOO_MANY_REVIEWS'):
            visual.validate(dict(regions=[dict(self.area,id='v'+str(i),crop=[i,0,100,36])
                                         for i in range(5)]))
        for size in ((400,300),(2100,12),(2000,200)):
            with self.assertRaisesRegex(ValueError,'SINGLE_LINE_REGION_REQUIRED'):
                visual.validate(self.plan,size)
        with patch.object(visual,'MAX_PIXELS',80):
            with self.assertRaisesRegex(ValueError,'OCR_BUDGET_EXCEEDED'):
                visual.validate(self.plan,(5,5))

    def test_cancellation_and_ocr_errors(self):
        def stop():raise ValueError('ESC_STOPPED')
        with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):
            field_review.review(self.img,'ko',1,[],lambda *_:[],stop)
        w=Doc()
        s=Session(w)
        plan=dict(app='notepad',hwnd=21,document='bench.txt',regions=[self.area],compare='start')
        with patch('visual.local_ocr.read',side_effect=[lines('ok'),RuntimeError('private')]):
            out=s.call('observe',plan)
        self.assertNotIn('private',str(out))
        self.assertNotIn('frame_id',out)
        self.assertEqual(out['ocr_calls'],2)
        self.assertEqual(out['comparison_stopped'],'OCR_UNAVAILABLE')
        self.assertIsNone(s.baseline)
        self.assertIsNone(s.pending)


if __name__=='__main__':unittest.main()

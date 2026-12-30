"""Limits on optional Hangul raster verification, using fabricated examples only."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image,ImageDraw

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'skills/jarvis-io/windows/scripts'),str(ROOT/'bench')]
import label_ink as ink
import table_vision as table
import visual


def sample(text='도착',size=26,bold=False,dark=False):
    font=ink._font(bold,size)
    if not font:raise unittest.SkipTest('Malgun Gothic not installed')
    img=Image.new('RGB',(190,66),'#122134' if dark else 'white')
    ImageDraw.Draw(img).text((12,6),text,font=font,fill='#edf3fa' if dark else '#122134')
    return img


class Pixels(unittest.TestCase):
    def test_exact_dark_light_and_nonmatching_text(self):
        for bold,dark,size in ((True,False,14),(False,True,21),(True,True,36),(False,False,26)):
            image=sample('목록',size,bold,dark)
            self.assertTrue(ink.exact(image,'목록'))
            for other in ('목녹','목 록','없음','',None):self.assertFalse(ink.exact(image,other))
            image.putpixel((8,8),(6,7,9))
            self.assertFalse(ink.exact(image,'목록'))

    def test_one_jamo_alternative_must_match_actual_pixels(self):
        cell={'state':'text','text':'도작'}
        checker=ink.Inspector()
        checker.inspect(sample(),cell,lambda:None)
        self.assertEqual(cell,dict(state='text',text='도착',ocr_candidate='도작',
                                   hangul_check='rendered_alternative'))
        same={'state':'text','text':'도착'}
        checker.inspect(sample(),same,lambda:None)
        self.assertEqual(same['hangul_check'],'pixel_match')
        self.assertNotIn('ocr_candidate',same)
        unrelated=dict(state='text',text='업무')
        checker.inspect(sample(),unrelated,lambda:None)
        self.assertEqual(unrelated['state'],'review')
        self.assertNotIn('text',unrelated)

    def test_neighbors_are_bounded_distinct_and_single_syllable(self):
        for token in ('가','다음','제출일','준비사항'):
            values=list(ink.neighbors(token))
            self.assertEqual(len(set(values)),65*len(token))
            self.assertTrue(all(sum(a!=b for a,b in zip(token,t))==1 for t in values))
        for token in ('123','AB','도착 시각','글자다섯개',None):self.assertEqual(list(ink.neighbors(token)),[])

    def test_two_distinct_matches_or_partial_search_never_select_one(self):
        img=Image.new('RGB',(50,50),'white')
        with patch.object(ink,'_font',return_value=object()),patch.object(ink,'_ink',return_value=True), \
             patch.object(ink,'_matches',side_effect=[False,True,True,False]):
            checker=ink.Inspector()
            a=dict(state='text',text='가')
            checker.inspect(img,a,lambda:None)
            self.assertEqual(a['hangul_check'],'ambiguous')
            self.assertNotIn('text',a)
            checker.remaining=64
            b=dict(state='text',text='나')
            checker.inspect(img,b,lambda:None)
            self.assertEqual(b['hangul_check'],'budget')
            self.assertNotIn('text',b)

    def test_unavailable_font_and_interruption(self):
        img=Image.new('RGB',(100,50),'white')
        img.paste('black',(8,10,41,31))
        c=dict(state='text',text='한글')
        with patch.object(ink,'_font',return_value=None):ink.Inspector().inspect(img,c,lambda:None)
        self.assertEqual(c['state'],'review')
        def stop():raise ValueError('ESC_STOPPED')
        with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):ink.Inspector().inspect(img,c,stop)


class Grids(unittest.TestCase):
    def test_invalid_requests_and_limits(self):
        opts=dict(shape=[2,2],hangul_columns=[0])
        for add in [dict(hangul_columns=[0,0]),dict(hangul_columns=[False]),dict(hangul_columns=[]),
                    dict(integer_columns=[0],header_rows=1),dict(guide='none'),dict(lang='en'),
                    dict(method='batch'),dict(hangul_headers=True),dict(hangul_headers=2),
                    dict(hangul_headers=True,header_rows=0),dict(shape=[33,2])]:
            with self.assertRaises(ValueError):table.validate(opts|add)
        self.assertEqual(table.validate(opts|dict(hangul_headers=True,header_rows=1)),4)
        regions=[dict(id=f'g{i}',grid=opts|dict(shape=[12,3])) for i in range(3)]
        with self.assertRaisesRegex(ValueError,'HANGUL_CHECK_LIMIT'):visual.validate(dict(regions=regions))

    def test_masked_image_and_other_columns_not_passed_to_verifier(self):
        image=Image.new('RGB',(180,100),'white')
        for x in (10,110):
            for y in (14,65):image.paste('black',(x,y,x+42,y+15))
        plan=dict(shape=[2,2],x=[0,90,180],y=[0,50,100],hangul_columns=[0])
        def fake(atlas,*_):
            return [dict(text='읽기',box=[25,14+72*i,42,21]) for i in range(atlas.height//72)]
        with patch.object(ink.Inspector,'inspect') as call:
            grid=table.inspect(image,plan,0,0,[[25,16,3,4]],lambda:None,fake)
            self.assertEqual(grid['cells'][0][0]['state'],'masked')
            call.assert_called_once()
            self.assertEqual(call.call_args.args[0].size,(88,48))

    def test_guides_must_be_separate_readings_of_one_cell(self):
        img=Image.new('RGB',(130,72),'white')
        strip=Image.new('RGB',(200,72),'white')
        tile=table.Tile(0,0,img)
        def lines(word,x):return [dict(words=[dict(text=word,box=[x,15,30,20])])]
        for right,expected in ((lines('검사',248),'검사'),(lines('검수',248),None),
                              (lines('검사',215),None),([],None)):
            with patch('ocr_batch.read',return_value=[lines('검사',236),right]):
                self.assertEqual(table._recheck(tile,strip,lambda:None),expected)
        with patch('ocr_batch.read',side_effect=ValueError('ESC_STOPPED')):
            with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):table._recheck(tile,strip,lambda:None)


if __name__=='__main__':unittest.main()

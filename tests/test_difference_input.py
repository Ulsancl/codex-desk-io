"""Independent reference for clipping, overlapping masks and private-pixel exclusion."""
from io import BytesIO
from pathlib import Path
import random
import struct
import sys
import unittest

from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/scripts'))
import difference_input as diff
from local_files import decode


def render(a,b,plan):
    f=BytesIO()
    diff.emit(a,b,plan,f)
    f.seek(0)
    return decode(f.read(struct.unpack('<I',f.read(4))[0])),f.read()


class Comparison(unittest.TestCase):
    def test_visible_area_exact_under_overlapping_clips(self):
        seed=random.Random(911)
        for n in range(160):
            def rect():
                x,y=seed.randrange(42),seed.randrange(21)
                return [x,y,seed.randint(1,42-x),seed.randint(1,21-y)]
            x,y,w,h=rect()
            masks=[rect() for i in range(n%25)]
            info,_=diff.layout(dict(regions=[dict(id='a',crop=[x,y,w,h])],masks=masks),(42,21))[0]
            visible=sum(not any(l<=i<l+a and t<=j<t+b for l,t,a,b in masks)
                        for i in range(x,x+w) for j in range(y,y+h))
            self.assertEqual(info['visible_pixels'],visible)

    def test_each_mask_is_applied_before_any_pixel_leaves_the_worker(self):
        a=Image.new('RGB',(258,420),'blue')
        b=a.copy()
        b.paste((245,193,31),(52,66,224,355))
        b.paste('red',(0,0,50,420))
        plan=dict(regions=[dict(id='check',crop=[51,5,188,390])],
                  masks=[[50,60,180,295],[219,310,18,62]])
        info,payload=render(a,b,plan)
        first,reference=render(a,a,plan)
        self.assertEqual(info,first)
        self.assertTrue(payload==reference)
        self.assertEqual(set(struct.iter_unpack('<4B',payload)),{(0,0,255,255),(0,0,0,255)})
        self.assertEqual(len(payload),188*390*8)
        self.assertEqual(a.getpixel((90,110)),(0,0,255))
        self.assertEqual(b.getpixel((90,110)),(245,193,31))

    def test_entirely_hidden_does_not_create_an_image_payload(self):
        a=Image.new('RGB',(10,9),'green')
        out,data=render(a,a,dict(regions=[dict(id='test',all=True)],masks=[[0,0,5,9],[5,0,5,9]]))
        self.assertFalse(data)
        self.assertEqual(out['regions'][0]['visible_pixels'],0)

    def test_invalid_plan_or_bounds_not_processed(self):
        base=dict(id='ok',all=True)
        for area in [dict(id='missing'),base|dict(tolerance=-1),base|dict(tolerance=True),
                     base|dict(tolerance=65),base|dict(crop=[0,0,1,1]),base|dict(unknown=1),
                     base|dict(expect='any'),dict(id='a',crop=None)]:
            with self.assertRaises(ValueError):diff.validate(dict(regions=[area]))
        with self.assertRaisesRegex(ValueError,'COMPARE_BUDGET_EXCEEDED'):
            diff.layout(dict(regions=[dict(id='r'+str(i),all=True) for i in range(3)]),(4096,4096))
        with self.assertRaisesRegex(ValueError,'UNIQUE_REGION_ID_REQUIRED'):
            diff.validate(dict(regions=[base,base]))
        with self.assertRaisesRegex(ValueError,'BAD_REGION'):
            diff.layout(dict(regions=[base],masks=[[10,10,50,50]]),(44,40))


if __name__=='__main__':unittest.main()

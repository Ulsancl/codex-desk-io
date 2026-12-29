"""Compare the strip implementation to an independent full raster for every case."""
from hashlib import sha256
from pathlib import Path
import random
import sys
import unittest
from unittest.mock import patch

from PIL import Image

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'skills/jarvis-io/windows/scripts'))
import frame_digest
import native


def expected(image,box,caret,app):
    l,t,r,b=box
    part=image.crop(box)
    if caret:
        x,y,w,h=caret
        if 1<=w<=3 and 5<=h<=160 and l<=x<x+w<=r and t<=y<y+h<=b:
            extra=min(12,h//5) if app=='word' and w==1 else 0
            part.paste((0,0,0),(x-l,max(0,y-t-extra),x+w-l,min(b-t,y+h-t+extra)))
    return sha256(part.tobytes()).hexdigest()


class Exact(unittest.TestCase):
    def test_rgb_layout_and_editor_equivalence(self):
        randomizer=random.Random(9812)
        image=Image.frombytes('RGB',(723,491),randomizer.randbytes(723*491*3))
        untouched=image.tobytes()
        for cap in (1537,61440,1048576):
            with patch.object(frame_digest,'BAND_BYTES',cap):
                self.assertEqual(native.framehash(image),sha256(untouched).hexdigest())
                for i in range(64):
                    box=[randomizer.randrange(40),randomizer.randrange(25),
                         randomizer.randint(505,720),randomizer.randint(241,490)]
                    caret=[randomizer.randint(13,700),randomizer.randint(9,290),
                           1+i%5,randomizer.randint(3,168)] if i%9 else []
                    app='word' if i%2 else 'hwp'
                    self.assertEqual(native.editor_hash(image,(box,caret),app),expected(image,box,caret,app))
        self.assertEqual(image.tobytes(),untouched)

    def test_clipped_caret_borders_span_multiple_rows(self):
        im=Image.new('RGB',(500,200),'white')
        box=(10,20,470,190)
        for c in ([10,20,1,160],[469,30,1,160],[9,22,1,21],[20,32,4,22],[30,41,2,95]):
            with patch.object(frame_digest,'BAND_BYTES',1381):
                self.assertEqual(native.editor_hash(im,(box,c),'word'),expected(im,box,c,'word'))

    def test_all_four_edges_are_kept_in_the_digest(self):
        img=Image.new('RGB',(435,317),'white')
        box=(25,11,431,307)
        mask=(126,76,127,183)
        a=frame_digest.rgb_digest(img,box,mask)
        for x,y,inside in ((25,11,True),(430,306,True),(431,304,False),(40,307,False),
                           (126,75,True),(126,76,False),(126,182,False),(126,183,True),
                           (125,133,True),(127,133,True)):
            img.putpixel((x,y),(255,255,254))
            self.assertEqual(frame_digest.rgb_digest(img,box,mask)!=a,inside)
            img.putpixel((x,y),(255,255,255))

    def test_refuses_bad_bounds_and_honors_cancel(self):
        img=Image.new('RGB',(1024,513),'white')
        with self.assertRaisesRegex(ValueError,'BAD_FRAME'):frame_digest.rgb_digest(img,(-1,0,8,7))
        with self.assertRaisesRegex(ValueError,'BAD_CARET'):frame_digest.rgb_digest(img,(9,2,128,50),(8,8,10,11))
        calls=[]
        def check():
            calls.append(1)
            if len(calls)==2:raise ValueError('REQUEST_CANCELLED')
        with self.assertRaisesRegex(ValueError,'REQUEST_CANCELLED'):frame_digest.rgb_digest(img,check=check)


if __name__=='__main__':unittest.main()

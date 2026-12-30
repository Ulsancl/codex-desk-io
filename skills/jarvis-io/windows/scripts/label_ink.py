"""Confirm a short Hangul reading only when every foreground pixel matches a local rendering."""
from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import re


@lru_cache(maxsize=48)
def _font(bold,size):
    from PIL import ImageFont
    base=Path(os.environ.get('WINDIR',''))
    if os.name!='nt' or not base.is_absolute() or base.drive.startswith('\\\\'):return None
    file=base/'Fonts'/('malgunbd.ttf' if bold else 'malgun.ttf')
    try:return ImageFont.truetype(str(file),size)
    except OSError:return None


def _clipped(image,bg):
    from PIL import Image,ImageChops
    ref=Image.new('RGB',image.size,bg)
    box=ImageChops.difference(ref,image).getbbox()
    if not box:return None
    if not (0<box[0]<box[2]<image.width and 0<box[1]<box[3]<image.height):return None
    return image.crop(box)


def _ink(image):
    if (image.mode!='RGB'
            or image.width*image.height>262144 or image.width<6 or image.height<6):return False
    bg=image.getpixel((0,0))
    target=_clipped(image,bg)
    if target is None or not (8<=target.height<=84 and 5<=target.width<=680):return False
    palette=target.getcolors(512)
    if not palette:return False
    def distance(pixel):return sum((a-b)**2 for a,b in zip(bg,pixel))
    ink=max((rgb for _,rgb in palette),key=distance)
    if distance(ink)<3*24**2:return False
    return target.size,target.tobytes(),bg,ink


def _matches(shape,text):
    from PIL import Image,ImageDraw
    if not shape or type(text) is not str or not re.fullmatch('[가-힣]{1,8}',text):return False
    (w,h),original,bg,ink=shape
    if not h*.5*len(text)<=w<=h*1.8*len(text):return False
    for size in range(max(9,h-3),min(84,h+9)+1):
        if len(text)*size+2<w or (len(text)-.65)*size>w:continue
        for bold in (False,True):
            font=_font(bold,size)
            if font is None:continue
            a,b,u,v=font.getbbox(text)
            if not (h<=v-b<=h+3 and w<=u-a<=w+size//2+3):continue
            frame=Image.new('RGB',(u-a+12,v-b+12),bg)
            ImageDraw.Draw(frame).text((6-a,6-b),text,font=font,fill=ink)
            candidate=_clipped(frame,bg)
            if candidate is not None and (w,h)==candidate.size and original==candidate.tobytes():
                return True
    return False


def exact(image,text):
    return _matches(_ink(image),text)


def neighbors(text):
    """Vary one initial, vowel or final within a precomposed Hangul syllable."""
    if type(text) is not str or not re.fullmatch('[가-힣]{1,4}',text):return
    for i,char in enumerate(text):
        code=ord(char)-0xac00
        initial,rest=divmod(code,21*28)
        vowel,final=divmod(rest,28)
        for old,step,count in ((initial,588,19),(vowel,28,21),(final,1,28)):
            for value in range(count):
                if value!=old:
                    yield text[:i]+chr(ord(char)+(value-old)*step)+text[i+1:]


class Inspector:
    """A fixed number of alternatives per grid. Never use a supplied reference value."""
    def __init__(self):
        self.remaining=520

    def inspect(self,image,cell,check):
        check()
        if cell['state']!='text':return
        reading=cell['text']
        shape=_ink(image)
        if _matches(shape,reading):
            cell['hangul_check']='pixel_match'
            return
        cell.update(state='review',hangul_check='unconfirmed',ocr_candidate=cell.pop('text'))
        if not shape or type(reading) is not str or not re.fullmatch('[가-힣]{1,4}',reading):
            return
        if _font(False,16) is None and _font(True,16) is None:
            return
        # Never use a closest-match distance or a partial search as evidence.
        total=65*len(reading)
        if self.remaining<total:
            cell['hangul_check']='budget'
            return
        self.remaining-=total
        unique=None
        for i,text in enumerate(neighbors(reading)):
            if i%8==0:check()
            if _matches(shape,text):
                if unique is not None:
                    cell['hangul_check']='ambiguous'
                    return
                unique=text
        check()
        if unique is not None:
            cell.update(state='text',hangul_check='rendered_alternative',text=unique)

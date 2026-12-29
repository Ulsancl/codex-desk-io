"""A second, optical opinion for explicitly declared unsigned integer columns."""
from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import re

WIDTH=24
HEIGHT=32


def _symbol(image):
    from PIL import Image,ImageOps
    gray=image.convert('L')
    lo,hi=gray.getextrema()
    if hi-lo<40:return None
    mask=gray.point([255 if v<(lo+hi)/2 else 0 for v in range(256)])
    box=mask.getbbox()
    if not box:return None
    x,y,r,b=box
    if b-y<8 or not .12<=(r-x)/(b-y)<=.91:return None
    tile=ImageOps.pad(mask.crop(box),(WIDTH,HEIGHT),method=Image.Resampling.BILINEAR)
    binary=tile.point([255 if n>=128 else 0 for n in range(256)],mode='1')
    return int.from_bytes(binary.tobytes(),'little')


@lru_cache(maxsize=1)
def _templates():
    """Only process installed local fonts. Never publish or cache glyph files."""
    from PIL import Image,ImageDraw,ImageFont
    root=Path(os.environ.get('WINDIR',''))
    if os.name!='nt' or not root.is_absolute() or root.drive.startswith('\\\\'):return None
    pool={d:set() for d in '0123456789'}
    for face in ('malgun.ttf','malgunbd.ttf','arial.ttf','segoeui.ttf'):
        for size in (16,19,22,25,27,31,36,44,56):
            try:font=ImageFont.truetype(str(root/'Fonts'/face),size)
            except OSError:break
            for digit,patterns in pool.items():
                image=Image.new('L',(90,90),255)
                ImageDraw.Draw(image).text((8,6),digit,font=font,fill=0)
                code=_symbol(image)
                if code is not None:patterns.add(code)
    return {key:tuple(values) for key,values in pool.items()} if all(pool.values()) else None


def candidate(image):
    pool=_templates()
    if not pool:return None
    mask=image.convert('L').point([255 if p<145 else 0 for p in range(256)])
    spans=[m.span() for m in re.finditer(rb'[^\x00]+',bytes(mask.getprojection()[0]))]
    if not 1<=len(spans)<=20:return None
    digits=[]
    heights=[]
    for left,right in spans:
        sample=image.crop((left,0,right,image.height))
        bounds=mask.crop((left,0,right,image.height)).getbbox()
        if not bounds:return None
        heights.append(bounds[3]-bounds[1])
        mark=_symbol(sample)
        if mark is None:return None
        (best,digit),(runner,_)=sorted(
            (min((mark^pattern).bit_count() for pattern in patterns),ch)
            for ch,patterns in pool.items())[:2]
        if best>100 or runner-best<15:return None
        digits.append(digit)
    if min(heights)<.7*max(heights):return None
    if any(b[0]-a[1]>max(heights)*.65 for a,b in zip(spans,spans[1:])):return None
    return ''.join(digits)


def crosscheck(cell,image):
    """Never promote a visual candidate to observed text or replace a digit."""
    value=candidate(image)
    raw=cell.get('text')
    valid=raw is not None and re.fullmatch(r'[0-9]{1,20}',raw)
    if value is not None and raw==value:
        cell['digit_check']='consistent'
    elif value is not None or raw is not None and not valid:
        cell['digit_check']='conflict' if raw is not None and value is not None else 'inconclusive'
        if value is not None:cell['digit_candidate']=value
        if raw is not None:cell['ocr_candidate']=cell.pop('text')
        cell['state']='review'
    else:cell['digit_check']='inconclusive'

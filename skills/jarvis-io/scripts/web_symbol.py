"""Optical evidence for a leading plus-minus sign on an OCR word.

Only use the visible label rectangle. Never infer a sign from its transcript,
the website, the expected value, or the surrounding chart data.
"""
from __future__ import annotations
import re
from statistics import median

_UNSIGNED=re.compile(r'(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?%?')


def _runs(flags):
    return [m.span() for m in re.finditer(rb'[^\x00]+',bytes(flags))]


def _shape(mask):
    """Separated lower stroke and an upper cross, with ink in both arms."""
    columns=_runs(mask.getprojection()[0])
    if len(columns)<2:return None
    (left,right),(next_x,_)=columns[:2]
    width=right-left
    if not 6<=width<=mask.height*1.5 or left>mask.height//3:return None
    if not 1<=next_x-right<=max(3,width//2):return None
    prefix=mask.crop((left,0,right,mask.height))
    runs=_runs(prefix.getprojection()[1])
    if len(runs)!=2:return None
    (top,end),(low,bottom)=runs
    if not .6<=width/(bottom-top)<=1.6 or not 1<=low-end<=max(2,width//3):return None
    if end-top<5 or bottom-low>max(2,width//4):return None
    ink=prefix.tobytes()
    def line(y):return ink[y*width:(y+1)*width]
    if any(line(y).count(255)<.68*width for y in range(low,bottom)):return None
    cross=[y for y in range(top,end) if line(y).count(255)>=.72*width]
    if not cross or cross[-1]-cross[0]+1!=len(cross) or len(cross)>.35*(end-top):return None
    if min(cross[0]-top,end-1-cross[-1])<1:return None
    for y in range(top,end):
        spans=_runs(line(y))
        if len(spans)!=1:return None
        a,b=spans[0]
        if y not in cross and (b-a>.48*width or abs(a+b-width)>.35*width):return None
    return right,next_x,top,bottom


def split(image,box):
    """Return a normalized magnitude crop only if two contrast levels agree."""
    from PIL import ImageOps
    x,y,w,h=box
    if not (8<=h<=120 and h*1.3<=w<=h*15 and w*h<=42000):return None
    if y<2 or x<0 or y+h+2>image.height or x+w>image.width:return None
    field=image.crop((x,y-2,x+w,y+h+2)).convert('L')
    raw=field.tobytes()
    border=raw[:w]+raw[-w:]
    bg=round(median(border))
    if sum(abs(p-bg)>20 for p in border)>len(border)//5:return None
    ink=field.point([abs(v-bg) for v in range(256)])
    strength=ink.getextrema()[1]
    if strength<80:return None
    bounds=[]
    for ratio in (.33,.45,.58,.7):
        mask=ink.point([255 if n>=strength*ratio else 0 for n in range(256)])
        rect=_shape(mask)
        if rect:bounds.append(rect)
    if len(bounds)<2 or any(max(row)-min(row)>2 for row in zip(*bounds)):return None
    _,start,top,bottom=bounds[0]
    area=(start,0,field.width,field.height)
    content=ink.crop(area)
    rect=content.point([255 if n>=strength*.37 else 0 for n in range(256)]).getbbox()
    if not rect:return None
    a,b,c,d=rect
    if not .65*(bottom-top)<=d-b<=1.7*(bottom-top) or c-a<3:return None
    return ImageOps.invert(ImageOps.autocontrast(content.crop(rect)))


def confirm(image,box,tokens,*,isolated=False):
    import local_ocr
    from PIL import Image,ImageOps
    options={text[1:] for text in tokens if len(text)>1 and not text[0].isdigit()
             and _UNSIGNED.fullmatch(text[1:])}
    if len(options)!=1:return None
    magnitude=split(image,box)
    if magnitude is None:return None
    def prepare(scale):
        w,h=magnitude.size
        scaled=magnitude.resize((w*scale,h*scale),Image.Resampling.BICUBIC)
        return ImageOps.expand(scaled,border=20,fill=255).convert('RGB')
    a,b=local_ocr.paired_words(prepare(2),prepare(3),None,isolated=isolated)
    def words(result):return [w['text'] for line in result for w in line['words']]
    left,right=words(a),words(b)
    if len(left)==1 and left==right and left[0] in options:return '±'+left[0]
    return None


def inspect_labels(result,second,image,similar,number,*,isolated=False):
    """Report conflicting signs as review evidence. Never strip a leading dash."""
    examined=confirmed=conflicts=0
    for word in result['words']:
        if word['agreement'] and word['numeric']:continue
        peers=[token for token in second if similar(word,token)]
        if len(peers)!=1:continue
        peer=peers[0]
        if sum(similar(w,peer) for w in result['words'])!=1:continue
        a,b=word['text'],peer['text']
        if (a!=b and number.fullmatch(a) and number.fullmatch(b)
                and a.lstrip('+-−±')==b.lstrip('+-−±')):
            word.update(agreement=False,numeric=False,review_reason='SIGN_CONFLICT',candidates=[a,b])
            conflicts+=1
            continue
        if examined>=12:continue
        if not any(len(t)>1 and not t[0].isdigit() and _UNSIGNED.fullmatch(t[1:]) for t in (a,b)):continue
        examined+=1
        try:value=confirm(image,word['box'],(a,b),isolated=isolated)
        except (OSError,ValueError,RuntimeError):continue
        if value:
            word.update(text=value,agreement=True,numeric=True,confirmed_by_shape=True,value_kind='plus_minus')
            confirmed+=1
    result['agreeing_numbers']+=confirmed
    result['sign_review']={'examined':examined,'confirmed':confirmed,'conflicts':conflicts}
    return result

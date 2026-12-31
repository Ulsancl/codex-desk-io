"""Compare rendered control labels to UI Automation using only the captured control pixels."""
from __future__ import annotations

import unicodedata
from window_frame import require


def key(value):
    return ''.join(unicodedata.normalize('NFC',value).split())


def strip(images):
    """Pack bounded horizontal strips. Do not render expected words or add text."""
    from PIL import Image
    require(0<len(images)<=18 and all(im.mode=='RGB' and im.width*im.height<=160000 and
            5<=im.width<=2200 and 5<=im.height<=360 for im in images),'REDUCE_CONTROL_AREA')
    positions=[]
    x,y=8,10
    last=width=0
    for im in images:
        if x>8 and x+im.width>2800:
            x,y,last=8,y+last+20,0
        positions.append((x,y,x+im.width,y+im.height))
        x+=im.width
        last=max(last,im.height)
        width=max(x+8,width)
    height=y+last+10
    # A short, unselected ribbon word may contain just one glyph in a padded
    # 53px target. Use more samples without drawing any expected characters.
    scale=2 if max(im.height for im in images)<=64 and width*height<=2500000 and max(width,height)<=4500 else 1
    require(width*height*scale**2<=10000000 and max(width,height)*scale<=9000,'REDUCE_CONTROL_AREA')
    canvas=Image.new('RGB',(width,height),images[0].getpixel((0,0)))
    for image,(l,t,r,b) in zip(images,positions):canvas.paste(image,(l,t))
    if scale!=1:
        canvas=canvas.resize((width*scale,height*scale),Image.Resampling.BICUBIC)
        positions=[tuple(z*scale for z in p) for p in positions]
    return canvas,positions


def classify(labels,rects,lines):
    """Every word must fall wholly in one tile. A shared box invalidates both."""
    words=[[] for _ in rects]
    conflict=set()
    for line in lines:
        for word in line['words']:
            x,y,w,h=word['box']
            require(w>0 and h>0,'BAD_OCR_REGION')
            hits=[i for i,(l,t,r,b) in enumerate(rects) if l<x+w and x<r and y<b and t<y+h]
            if not hits:continue
            first=hits[0]
            l,t,r,b=rects[first]
            if len(hits)!=1 or not (l<=x<x+w<=r and t<=y<y+h<=b):
                conflict.update(hits)
                continue
            words[first].append(word['text'])
    require(len(words)==len(labels),'BAD_OCR_REGION')
    return ['review' if i in conflict else 'unreadable' if not data else
            'matched' if key(''.join(data))==key(labels[i]) else 'review' for i,data in enumerate(words)]


def compare(rows,images,lang):
    import local_ocr
    require(len(rows)==len(images),'BAD_OCR_REGION')
    if not images:return
    try:
        image,positions=strip(images)
        observed=local_ocr.word_boxes(image,lang)
        results=classify([row['label'] for row in rows],positions,observed)
    except (ImportError,ValueError,OSError,RuntimeError):
        results=['unavailable']*len(rows)
    for row,status in zip(rows,results):row['visual_text']=status

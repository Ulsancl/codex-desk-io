"""Match complete, rendered words and verify the direction of visible document motion."""
from __future__ import annotations
from collections import Counter
from dataclasses import dataclass
from statistics import median
import unicodedata

from window_frame import require


def canonical(text):
    return ''.join(unicodedata.normalize('NFC',text).split())


@dataclass(frozen=True)
class Span:
    value:str
    box:tuple


def groups(lines,width,height):
    """Do not assemble a match across rows, columns or a wide gap."""
    require(len(lines)<=2048 and sum(len(row['words']) for row in lines)<=8192,'DENSE_DOCUMENT_VIEW')
    out=[]
    for line in lines:
        run=[]
        for word in line['words']:
            x,y,w,h=word['box']
            require(w>0 and h>0 and 0<=x<x+w<=width and 0<=y<y+h<=height,'BAD_OCR_REGION')
            s=canonical(word['text'])
            if not s:continue
            if run:
                a,b,c,d=run[-1].box
                if (x<a or x-(a+c)>max(h,d)*1.45 or min(b+d,y+h)-max(b,y)<min(h,d)*.4):
                    out.append(run)
                    run=[]
            run.append(Span(s,(x,y,w,h)))
        if run:out.append(run)
    return out


def extent(run):
    left=min(item.box[0] for item in run)
    top=min(item.box[1] for item in run)
    right=max(item.box[0]+item.box[2] for item in run)
    bottom=max(item.box[1]+item.box[3] for item in run)
    return left,top,right-left,bottom-top


def locate(groups,wanted):
    """Whitespace can differ in Korean OCR. Require complete tokens and an exact single match."""
    query=canonical(wanted)
    matches=[]
    for group in groups:
        for i,first in enumerate(group):
            if not query.startswith(first.value):continue
            text=''
            for j in range(i,len(group)):
                text+=group[j].value
                if not query.startswith(text):break
                if text==query:
                    matches.append(extent(group[i:j+1]))
                    break
    require(len(matches)<=1,'AMBIGUOUS_TEXT')
    return matches[0] if matches else None


def markers(groups):
    entries=[(''.join(s.value for s in group),extent(group)) for group in groups]
    count=Counter(k for k,_ in entries)
    return {k:box for k,box in entries if 4<=len(k)<=180 and count[k]==1}


def row_count(boxes):
    """Two cells in the same row must never count as independent lines."""
    edge=None
    count=0
    for _,top,_,h in sorted(boxes,key=lambda rect:rect[1]+rect[3]):
        if edge is None or top>=edge:
            count+=1
            edge=top+h
    return count


def movement(start,end,direction,height):
    """Require two different text anchors to agree. Stationary headers do not count."""
    deltas=[]
    for name in start.keys()&end.keys():
        x,y,w,h=start[name]
        a,b,c,d=end[name]
        if abs(x-a)>max(10,h//2) or abs(w-c)>max(8,h//2) or abs(h-d)>max(6,h//3):continue
        shift=y-b if direction=='down' else b-y
        if abs(shift)>=5:deltas.append((shift,start[name],end[name]))
    if len(deltas)<2:return None
    if any(v<0 for v,_,_ in deltas):raise ValueError('CONFLICTING_MOVEMENT')
    step=median(v for v,_,_ in deltas)
    matches=[(a,b) for v,a,b in deltas if abs(v-step)<=max(5,step*.04)]
    agree=min(row_count(a for a,_ in matches),row_count(b for _,b in matches))
    if agree<2 or 2*len(matches)<=len(deltas) or step>=.92*height:return None
    return dict(anchors=agree,shift_px=round(step,1))


def prepare(image,second):
    """Prefer a dark-text reading. Ignore dim editor marks in a dark viewport."""
    from PIL import Image
    w,h=image.size
    require(image.mode=='RGB' and 40<=w<=7200 and 32<=h<=5000 and w*h<=10000000,'BAD_DOCUMENT_VIEW')
    gray=image.convert('L')
    dark=sum(gray.resize((24,24),Image.Resampling.BILINEAR).histogram()[:112])>288
    if dark:
        ink=gray.point([255 if value>=165 else 0 for value in range(256)])
        region=ink.getbbox()
        if region is None:return None
        # Removing empty side margins avoids spending recognition work on blank space.
        l=max(0,region[0]-44)
        r=min(w,region[2]+44)
        normalized=ink.crop((l,0,r,h)).point([255-v for v in range(256)])
        scale=1.1 if second else .9
        scaled=normalized.resize((round((r-l)*scale),round(h*scale)),Image.Resampling.BICUBIC).convert('RGB')
    else:
        l=0
        r=w
        scaled=gray.convert('RGB') if second else image
    sx,sy=(r-l)/scaled.width,h/scaled.height
    return scaled,w,h,l,r,sx,sy


def mapped(view,raw):
    """Convert word locations back to the original crop."""
    import math
    scaled,w,h,l,r,sx,sy=view
    for row in raw:
        for word in row['words']:
            x,y,width,height=word['box']
            require(0<=x<x+width<=scaled.width+1 and 0<=y<y+height<=scaled.height+1,'BAD_OCR_REGION')
            left,top=math.floor(x*sx),math.floor(y*sy)
            right,low=min(r-l,math.ceil((x+width)*sx)),min(h,math.ceil((y+height)*sy))
            word['box']=[left+l,top,right-left,low-top]
    return groups(raw,w,h)


def decode(image,lang,*,second=False):
    from local_ocr import word_boxes
    view=prepare(image,second)
    return [] if view is None else mapped(view,word_boxes(view[0],lang))


def decode_pair(first,second,lang):
    from local_ocr import paired_words,word_boxes
    a,b=prepare(first,False),prepare(second,True)
    if a is None or b is None:
        return tuple([] if v is None else mapped(v,word_boxes(v[0],lang)) for v in (a,b))
    left,right=paired_words(a[0],b[0],lang)
    return mapped(a,left),mapped(b,right)


def agree(first,second):
    require(first is not None and second is not None,'TEXT_NEEDS_REVIEW')
    x,y,w,h=first
    a,b,c,d=second
    overlap=max(0,min(x+w,a+c)-max(x,a))*max(0,min(y+h,b+d)-max(y,b))
    require(overlap>=.70*max(w*h,c*d),'TEXT_NEEDS_REVIEW')
    left,top=min(a,x),min(b,y)
    return left,top,max(x+w,a+c)-left,max(y+h,b+d)-top


def padded(hit,size,groups):
    """Keep a small anti-aliasing margin when there is no neighboring OCR word in it."""
    x,y,w,h=hit
    pad=min(4,max(1,h//8),x-1,y-1,size[0]-x-w-1,size[1]-y-h-1)
    if pad<1:return hit
    for run in groups:
        for item in run:
            a,b,c,d=item.box
            if x<=a and y<=b and a+c<=x+w and b+d<=y+h:continue
            if a<x+w+pad and a+c>x-pad and b<y+h+pad and b+d>y-pad:return hit
    return x-pad,y-pad,w+2*pad,h+2*pad

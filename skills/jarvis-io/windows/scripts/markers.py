"""Count visible placements of a reviewed same-frame symbol. No desktop APIs or input."""
from __future__ import annotations

import re

from local_ocr import region
from window_frame import require

MAX_WORK=33_554_432
MAX_MARKERS=12
MAX_HITS=160
MAX_CANDIDATES=6000
BAND_PIXELS=192*1024


def validate(specs,size):
    require(type(specs) is list and 1<=len(specs)<=MAX_MARKERS,'BAD_MARKER_COUNT')
    seen=set()
    work=0
    for spec in specs:
        require(type(spec) is dict and {'id','sample','within'}<=set(spec)<=
                {'id','sample','within','tolerance'},'BAD_MARKER')
        name=spec['id']
        require(type(name) is str and re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,39}',name)
                and name not in seen,'BAD_MARKER_ID')
        seen.add(name)
        for k in ('sample','within'):
            require(type(spec[k]) is list,'BAD_MARKER_BOX')
            region(size,spec[k])
        w,h=spec['sample'][2:]
        width,height=spec['within'][2:]
        require(4<=w<=160 and 4<=h<=160 and w<=width and h<=height,'BAD_MARKER_BOX')
        delta=spec.get('tolerance',0)
        require(type(delta) is int and 0<=delta<=24,'BAD_MARKER_TOLERANCE')
        work+=width*height*(6 if delta else 1)
    return work


def _touches(a,b):
    x,y,w,h=a
    l,t,u,v=b
    return x<l+u and l<x+w and y<t+v and t<y+h


def validate_grid(grid,specs,size):
    require(type(grid) is dict and set(grid)=={'x','y'} and specs,'BAD_MARKER_GRID')
    for key,limit,maximum in zip(('x','y'),size,(25,49)):
        a=grid[key]
        require(type(a) is list and 2<=len(a)<=maximum and
                all(type(i) is int and 0<=i<=limit for i in a) and
                all(j-i>=4 for i,j in zip(a,a[1:])),'BAD_MARKER_GRID')
    x,y=grid['x'],grid['y']
    within=[x[0],y[0],x[-1]-x[0],y[-1]-y[0]]
    for spec in specs:
        require(spec['within']==within and not _touches(spec['sample'],within),'MARKER_GRID_SCOPE')
    return (len(x)-1)*(len(y)-1)


def place(grid,items,left,top,masks,check):
    """Assign only one fully contained placement per unmasked cell."""
    x=[left+i for i in grid['x']]
    y=[top+i for i in grid['y']]
    info=dict(x=x,y=y,shape=[len(y)-1,len(x)-1],approximate=any(a['tolerance'] for a in items))
    if any(a['status']!='complete' for a in items):
        return dict(info,status='unavailable',reason='INCOMPLETE_MARKERS')
    found=[(s['id'],box) for s in items for box in s['boxes']]
    review=[]
    values=[]
    for row,(t,b) in enumerate(zip(y,y[1:]),1):
        check()
        line=[]
        for column,(l,r) in enumerate(zip(x,x[1:]),1):
            cell=[l,t,r-l,b-t]
            reason=None
            if any(_touches(cell,mask) for mask in masks):reason='masked'
            else:
                matches=[(key,box) for key,box in found if _touches(cell,box)]
                if not matches:reason='unmatched'
                elif len(matches)>1:reason='ambiguous'
                else:
                    name,(a,d,w,h)=matches[0]
                    if not (l<=a<a+w<=r and t<=d<d+h<=b):reason='crossing'
            if reason:review.append(dict(row=row,column=column,reason=reason))
            line.append(None if reason else name)
        values.append(line)
    return dict(info,status='review' if review else 'classified',values=values,review=review)


def _row(view):
    """Rank by adjacent changes to avoid choosing background-only borders."""
    w=view.width
    rows=[]
    packed=view.tobytes()
    for y in range(view.height):
        raw=packed[y*w:(y+1)*w]
        score=sum(raw[i]!=raw[i-1] for i in range(1,len(raw)))
        rows.append((score,y,raw))
    _,y,raw=max(rows)
    return y,raw


def _exact(image,rect,view,channel,check):
    # Scan only rows that can fit the entire symbol, in bounded packed strips.
    l,t,r,b=rect
    offset,row=_row(view.getchannel(channel))
    rows=max(1,BAND_PIXELS//(r-l))
    stop=b-view.height+1
    for y in range(t,stop,rows):
        check()
        data=image.crop((l,y+offset,r,min(stop,y+rows)+offset)).getchannel(channel).tobytes()
        cursor=0
        while True:
            i=data.find(row,cursor)
            if i<0:break
            cursor=i+1
            dy,dx=divmod(i,r-l)
            if dx+view.width<=r-l:yield l+dx,y+dy


def _anchors(view,channel):
    lo,hi=view.getextrema()[channel]
    data=view.getchannel(channel).tobytes()
    points=[]
    for v in (lo,hi):
        for i in (data.index(v),data.rindex(v)):
            y,x=divmod(i,view.width)
            if (x,y) not in points:points.append((x,y))
    return [(x,y,view.getpixel((x,y))[channel]) for x,y in points]


def _near(image,rect,view,delta,channel,check):
    """Every possible match must satisfy the channel bounds at all selected offsets."""
    from PIL import ImageChops
    l,t,r,b=rect
    width=r-l-view.width+1
    end=b-view.height+1
    rows=max(1,BAND_PIXELS//(r-l))
    probes=[]
    for x,y,v in _anchors(view,channel):
        lut=[255 if abs(i-v)<=delta else 0 for i in range(256)]
        probes.append((x,y,lut))
    for top in range(t,end,rows):
        check()
        stop=min(end,top+rows)
        band=image.crop((l,top,r,stop+view.height-1)).getchannel(channel)
        possible=None
        for x,y,lut in probes:
            check()
            # One channel can reject a location. Acceptance needs every pixel in RGB.
            ok=band.crop((x,y,x+width,y+stop-top)).point(lut)
            possible=ok if possible is None else ImageChops.darker(possible,ok)
            if possible.getextrema()[1]<255:break
        else:
            data=possible.tobytes()
            cursor=0
            while True:
                i=data.find(b'\xff',cursor)
                if i<0:break
                cursor=i+1
                dy,dx=divmod(i,width)
                yield l+dx,top+dy


def inspect(image,spec,left,top,masks,check):
    """Original-plane boxes count matches, never the meaning of the symbols."""
    from PIL import ImageChops
    x,y,w,h=spec['sample']
    sx,sy,u,v=spec['within']
    sample=[x+left,y+top,w,h]
    within=[sx+left,sy+top,u,v]
    delta=spec.get('tolerance',0)
    out=dict(id=spec['id'],sample=sample,within=within,tolerance=delta,
             masked_area=any(_touches(within,box) for box in masks))
    if any(_touches(sample,box) for box in masks):
        return dict(out,status='masked_sample')
    view=image.crop((x,y,x+w,y+h))
    contrast,channel=max((hi-lo,i) for i,(lo,hi) in enumerate(view.getextrema()))
    if contrast<max(24,2*delta+8):return dict(out,status='low_contrast')
    rect=(sx,sy,sx+u,sy+v)
    candidates=_near(image,rect,view,delta,channel,check) if delta else _exact(image,rect,view,channel,check)
    hits=[]
    overlap=False
    limit=min(MAX_CANDIDATES,MAX_WORK//(w*h))
    for i,(a,b) in enumerate(candidates):
        if i%64==0:check()
        if i>=limit:return dict(out,status='incomplete',reason='CANDIDATE_LIMIT',at_least=len(hits))
        box=[left+a,top+b,w,h]
        if any(_touches(box,mask) for mask in masks):continue
        actual=image.crop((a,b,a+w,b+h))
        difference=ImageChops.difference(view,actual)
        if delta:
            if any(hi>delta for lo,hi in difference.getextrema()):continue
        elif difference.getbbox() is not None:continue
        if len(hits)>=MAX_HITS:
            return dict(out,status='incomplete',reason='PLACEMENT_LIMIT',at_least=len(hits)+1)
        if not overlap:
            for prior in reversed(hits):
                if prior[1]+h<=box[1]:break
                if _touches(box,prior):
                    overlap=True
                    break
        hits.append(box)
    check()
    return dict(out,status='complete',visible_placements=len(hits),sample_counted=sample in hits,
                overlapping=overlap,boxes=hits)

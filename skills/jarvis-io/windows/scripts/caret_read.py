"""Choose one real editor observation for reading. No retouching or input authority."""
from __future__ import annotations

import time

from local_ocr import region
from window_frame import require


def _intersects(a,b):
    return a[0]<b[2] and b[0]<a[2] and a[1]<b[3] and b[1]<a[3]


def _area(plan,scope):
    (l,t,r,b),caret=scope
    if not caret:return None
    x,y,w,h=caret
    if not (1<=w<=4 and 1<=h<=160 and l<=x<x+w<=r and t<=y<y+h<=b):return None
    size=(r-l,b-t)
    regions=[region(size,a.get('crop')) for a in plan.get('regions',[{}])]
    masks=[region(size,m) for m in plan.get('masks',[])]
    # Most editors report a full caret. HWP can report its lower-left point.
    bottom=y-t+(0 if h==1 else h)
    top=bottom-(96 if h==1 else h+12)
    x-=l
    for rect in regions:
        a,c,d,e=rect
        if not (a+7<=x<=d-10 and c+10<=bottom<=e):continue
        band=(x-7,max(c,top),x+10,min(e,bottom+4))
        if any(_intersects(band,m) for m in masks):continue
        return (band[0]+l,band[1]+t,band[2]+l,band[3]+t),bottom-band[1],regions,masks
    return None


def _stem(image,bottom):
    """Measure a vertical stroke at the OS position, independent of light/dark theme."""
    gray=image.convert('L')
    hist=gray.histogram()
    bg=max(range(256),key=hist.__getitem__)
    px=gray.load()
    longest=0
    for x in range(5,13):
        streak=0
        for y in range(min(gray.height,bottom+3)):
            streak=streak+1 if abs(px[x,y]-bg)>=78 else 0
            if y>=bottom-4:longest=max(longest,streak)
    return longest


def _same_outside(a,b,scope,regions,masks,ignored,check):
    """Compare only what the user authorized. Do not expose any masked changes."""
    from PIL import ImageChops
    ox,oy=scope[0][:2]
    for left,top,right,bottom in regions:
        check()
        rect=(left+ox,top+oy,right+ox,bottom+oy)
        diff=ImageChops.difference(a.crop(rect),b.crop(rect))
        for l,t,r,end in [ignored,*masks]:
            x0=max(l,left);x1=min(r,right)
            y0=max(t,top);y1=min(end,bottom)
            if x0<x1 and y0<y1:
                diff.paste((0,0,0),(x0-left,y0-top,x1-left,y1-top))
        require(diff.getbbox() is None,'SCENE_CHANGED')


def select(image,plan,scope,read_again,check,*,clock=time.monotonic,pause=time.sleep):
    """Brief, explicit, read-only wait. Return an unaltered frame or refuse a race."""
    started=clock()
    frames=1
    def done(frame,status):
        return frame,{'status':status,'frames':frames,'ms':round((clock()-started)*1000,3)}
    area=_area(plan,scope)
    if area is None:return done(image,'not_evaluated')
    band,bottom,regions,masks=area
    initial=image.crop(band)
    score=_stem(initial,bottom)
    if score<8:return done(image,'no_stem')
    from PIL import ImageChops
    deadline=started+plan['wait_for_caret_ms']/1000
    latest=image
    while clock()<deadline:
        check()
        due=min(deadline,clock()+.065)
        while (left:=due-clock())>0:
            pause(min(.012,left))
            check()
        if clock()>=deadline:break
        latest=read_again()
        frames+=1
        check()
        current=latest.crop(band)
        change=ImageChops.difference(initial,current)
        box=change.getbbox()
        if not box:continue
        l,t,r,b=box
        # The visible caret must be anchored to the exact insertion point.
        require(5<=l<=9 and r-l<=6 and 7<=b-t<=172 and abs(bottom-b)<=4,'SCENE_CHANGED')
        bits=change.crop(box).convert('L').point([0 if v<20 else 255 for v in range(256)])
        require(bits.histogram()[255]>=.50*(r-l)*(b-t),'SCENE_CHANGED')
        ox,oy=scope[0][:2]
        delta=(band[0]+l-ox,band[1]+t-oy,band[0]+r-ox,band[1]+b-oy)
        _same_outside(image,latest,scope,regions,masks,delta,check)
        if _stem(current,bottom)+5<score:return done(latest,'clear_phase')
        return done(latest,'ambiguous')
    return done(latest,'persistent')

"""Locate changed, already masked preview tiles without retaining the source pixels."""
from hashlib import sha256

from window_frame import require


WIDTH=128
HEIGHT=64
DIGEST=32
MAX_BLOCKS=8192


def count(w,h):
    return ((w+WIDTH-1)//WIDTH)*((h+HEIGHT-1)//HEIGHT)


def fingerprints(part,check):
    n=count(*part.size)
    require(n<=MAX_BLOCKS,'COMPARE_BUDGET_EXCEEDED')
    out=bytearray()
    for y in range(0,part.height,HEIGHT):
        check()
        for x in range(0,part.width,WIDTH):
            tile=part.crop((x,y,min(part.width,x+WIDTH),min(part.height,y+HEIGHT)))
            out.extend(sha256(tile.tobytes()).digest())
    return bytes(out)


def focus(rect,before,after):
    """Return a single context crop covering every changed tile. Never extend outside rect."""
    left,top,right,bottom=rect
    w,h=right-left,bottom-top
    n=count(w,h)
    require(len(before)==len(after)==DIGEST*n,'COMPARISON_SCOPE_CHANGED')
    l,t,r,b=w,h,0,0
    cols=(w+WIDTH-1)//WIDTH
    changed=0
    for offset in range(0,len(before),DIGEST):
        if before[offset:offset+DIGEST]==after[offset:offset+DIGEST]:continue
        row,col=divmod(offset//DIGEST,cols)
        x,y=col*WIDTH,row*HEIGHT
        l=min(l,x)
        t=min(t,y)
        r=max(r,x+WIDTH)
        b=max(b,y+HEIGHT)
        changed+=1
    require(changed>0,'COMPARISON_SCOPE_CHANGED')
    l,t=max(0,l-32),max(0,t-24)
    r,b=min(w,r+32),min(h,b+24)
    full=3*(r-l)*(b-t)>=2*w*h
    if full:l,t,r,b=0,0,w,h
    return [left+l,top+t,r-l,b-t],dict(original=[left,top,w,h],tile=[WIDTH,HEIGHT],
         changed_tiles=changed,total_tiles=n,scope='full' if full else 'detail')

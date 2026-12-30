"""A single reviewed left drag within a visible, window-relative rectangle."""
from window_frame import require, PROFILES

MAX_VERTICES=96
MAX_STEPS=2048
STRIDE=4
UNTITLED=('제목 없음','Untitled')


def available(app):
    return app in PROFILES and 'drag' in PROFILES[app].actions


def rectangle(area,binding=None):
    require(type(area) is list and len(area)==4 and all(type(x) is int for x in area),'BAD_DRAG_AREA')
    x,y,w,h=area
    require(0<=x<x+w<=65536 and 0<=y<y+h<=65536,'BAD_DRAG_AREA')
    if binding:
        a,b,c,d=binding.client
        ox,oy,r,s=binding.target.bounds
        require(max(a,ox)<=ox+x<ox+x+w<=min(c,r) and max(b,oy)<=oy+y<oy+y+h<=min(d,s),
                'DRAG_AREA_OUTSIDE_CLIENT')
    return x,y,x+w,y+h


def validate(path,area=None):
    require(type(path) is list and 2<=len(path)<=MAX_VERTICES,'BAD_DRAG_PATH')
    left,top,right,bottom=rectangle(area) if area is not None else (0,0,65536,65536)
    total=0
    for i,point in enumerate(path):
        require(type(point) is list and len(point)==2 and all(type(x) is int and 0<=x<65536 for x in point),
                'BAD_DRAG_POINT')
        x,y=point
        require(left<=x<right and top<=y<bottom,'OUTSIDE_DRAG_AREA')
        if i:
            a,b=path[i-1]
            n=max(abs(x-a),abs(y-b))
            require(n>0,'DUPLICATE_DRAG_POINT')
            total+=n
            require(total<=MAX_STEPS,'DRAG_TOO_LONG')
    return total


def pixels(path):
    """Integer centerline including all vertices. Check every pixel, send every fourth."""
    validate(path)
    yield path[0][0],path[0][1],True
    for (x,y),(u,v) in zip(path,path[1:]):
        dx,dy=u-x,v-y
        n=max(abs(dx),abs(dy))
        for i in range(1,n+1):
            yield (x+(i*dx+n//2)//n,y+(i*dy+n//2)//n,i==n or i%STRIDE==0)

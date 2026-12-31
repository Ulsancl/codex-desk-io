"""Detect closed grid cells near one approved column label, with no coordinate presets."""
from dataclasses import dataclass
from window_frame import require

def _mask(gray,vertical):
    from PIL import ImageChops
    diff=ImageChops.difference(gray,ImageChops.offset(gray,int(vertical),int(not vertical)))
    return diff.point([255 if n>=14 else 0 for n in range(256)])


def _lines(mask,vertical,start,end,*,coverage=195):
    """Find thin edges which cross the requested strip."""
    from PIL import Image
    w,h=mask.size
    limit=h if vertical else w
    require(0<=start<end<=limit,'TABLE_GRID_UNCLEAR')
    band=mask.crop((0,start,w,end) if vertical else (start,0,end,h))
    scores=band.resize((w,1) if vertical else (1,h),Image.Resampling.BOX).tobytes()
    groups=[]
    for i,value in enumerate(scores):
        if i==0 or value<coverage:continue
        if not groups or i-groups[-1][-1]>4:groups.append([])
        groups[-1].append(i)
    return [(g[0]+g[-1]+1)//2 for g in groups if g[-1]-g[0]<=7]


def containing(lines,start,extent):
    slots=[idx for idx,(a,b) in enumerate(zip(lines,lines[1:])) if a+2<=start and start+extent<=b-2]
    require(len(slots)==1,'TABLE_GRID_UNCLEAR')
    return slots[0]


def connected(mask,vertical,location,start,end):
    from PIL import Image
    if end-start<14:return False
    band=(location-3,start+3,location+4,end-3) if vertical else (start+3,location-3,end-3,location+4)
    if not (0<=band[0]<band[2]<=mask.width and 0<=band[1]<band[3]<=mask.height):return False
    strip=mask.crop(band)
    result=strip.resize((strip.width,1) if vertical else (1,strip.height),Image.Resampling.BOX)
    return max(result.tobytes())>=207


def closed(vertical,horizontal,box):
    l,t,r,b=box
    return (all(connected(vertical,True,x,t,b) for x in (l,r))
            and all(connected(horizontal,False,y,l,r) for y in (t,b)))


@dataclass(frozen=True)
class Layout:
    xs:tuple
    ys:tuple

    @property
    def rows(self):return len(self.ys)-1
    @property
    def cols(self):return len(self.xs)-1
    def cell(self,i,j):
        require(0<=i<self.rows and 0<=j<self.cols,'TABLE_ADDRESS_OUTSIDE')
        return self.xs[j],self.ys[i],self.xs[j+1],self.ys[i+1]


def grid(image,key_box,*,include_left=False):
    """The row label is the first column of the requested visible grid."""
    l,t,w,h=key_box
    require(0<l<l+w<image.width and 0<t<t+h<image.height and min(w,h)>=6,'TABLE_GRID_UNCLEAR')
    gray=image.convert('L')
    vertical,horizontal=_mask(gray,True),_mask(gray,False)
    initial=_lines(vertical,True,t,min(image.height,t+max(48,h*5)))
    first=containing(initial,l,w)
    left,right=initial[first:first+2]
    ys=_lines(horizontal,False,left+4,right-4)
    top=containing(ys,t,h)
    ys=ys[top:]
    require(3<=len(ys)<=50,'TABLE_GRID_UNCLEAR')
    xs=[left,right]
    if include_left:
        for x in reversed(initial[:first]):
            if not closed(vertical,horizontal,(x,ys[0],xs[0],ys[1])):break
            if not closed(vertical,horizontal,(x,ys[1],xs[0],ys[2])):break
            xs.insert(0,x)
        # A frozen pane or scrollbar can look like a partial last row in
        # a numeric column. Use the same key-column rails as the direct path.
        left,right=xs[:2]
        marks=_lines(horizontal,False,left+4,right-4)
        ys=marks[containing(marks,t,h):]
        require(3<=len(ys)<=50,'TABLE_GRID_UNCLEAR')
    for x in initial[first+2:]:
        box=xs[-1],ys[0],x,ys[1]
        if not closed(vertical,horizontal,box):break
        xs.append(x)
    require(3<=len(xs)<=17,'TABLE_GRID_UNCLEAR')
    count=0
    for a,b in zip(ys,ys[1:]):
        if not closed(vertical,horizontal,(left,a,right,b)):break
        count+=1
    require(count>=2,'NO_VISIBLE_TABLE_BODY')
    layout=Layout(tuple(xs),tuple(ys[:count+1]))
    require(layout.rows*layout.cols<=384,'TABLE_VIEW_TOO_LARGE')
    for t,b in zip(layout.ys,layout.ys[1:]):
        lines=_lines(vertical,True,t+4,b-4,coverage=226)
        require(not any(layout.xs[0]+4<x<layout.xs[-1]-4 and all(abs(x-edge)>4 for edge in layout.xs)
                        for x in lines),'TABLE_COLUMN_BOUNDARY')
    for j in range(layout.cols):
        l,t,r,b=layout.cell(0,j)
        # A missing boundary must not silently combine two physical rows.
        lines=_lines(horizontal,False,l+4,r-4)
        observed=[v for v in lines if layout.ys[0]-3<=v<=layout.ys[-1]+3]
        require(len(observed)==len(layout.ys) and all(abs(a-b)<=2 for a,b in zip(observed,layout.ys)),
                'TABLE_ROW_BOUNDARY')
        for i in range(layout.rows):
            box=layout.cell(i,j)
            require(closed(vertical,horizontal,box),'TABLE_CELL_NOT_CLOSED')
    return layout


def header_column(layout,box):
    x,y,w,h=box
    j=containing(layout.xs,x,w)
    require(j>0 and containing(layout.ys,y,h)==0,'TABLE_HEADERS_MISALIGNED')
    return j

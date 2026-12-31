"""Match a named row and columns to visible grid structure, Office points and real glyphs."""
from __future__ import annotations
import re
from contextlib import contextmanager
from control_model import key,label
from viewport_words import canonical
from window_frame import require

# Only unambiguous, display-ready decimal notation is supported. Never repair an OCR value.
WHOLE=r'(?:0|[1-9][0-9]*|[1-9][0-9]{0,2}(?:,[0-9]{3})+)'


def numeric(value,kind):
    return (type(value) is str and 0<len(value)<=40 and kind in ('integer','decimal') and
            re.fullmatch(WHOLE+(r'\.[0-9]+' if kind=='decimal' else ''),value) is not None)


def selection(args):
    label(args['key_header'])
    for group,limit in (('rows',12),('columns',4)):
        items=args[group]
        require(type(items) is list and 1<=len(items)<=limit,'CHECK_TABLE_SIZE')
        names=set()
        tags=set()
        fields={'id','name_is'} if group=='rows' else {'id','name_is','kind'}
        for item in items:
            require(type(item) is dict and item.keys()==fields,'CHECK_TABLE_LABEL')
            k=key(item['id'])
            label(item['name_is'])
            name=canonical(item['name_is'])
            require(1<=len(name)<=64 and name not in names and k not in tags,'CHECK_TABLE_LABEL')
            if group=='columns':
                require(name!=canonical(args['key_header']) and item['kind'] in ('integer','decimal'),
                        'CHECK_TABLE_COLUMN')
            names.add(name)
            tags.add(k)
    size=len(args['rows'])*len(args['columns'])
    require(size<=32 and (not args.get('preview') or size<=6),'CHECK_TABLE_SIZE')
    return size


def _bitonal(image,style):
    from PIL import ImageFilter
    gray=image.convert('L')
    dark=max(range(256),key=gray.histogram().__getitem__)<128
    if style=='binary':
        threshold=165 if dark else 145
        return gray.point([0 if (v>=threshold if dark else v<=threshold) else 255 for v in range(256)])
    if style=='bold' and not dark:return gray.filter(ImageFilter.MinFilter(3))
    adjusted=gray.point([min(255,max(0,(244-v)*3 if dark else (v-32)*2)) for v in range(256)])
    return adjusted.filter(ImageFilter.MinFilter(3)) if style=='bold' else adjusted


def _sheet(image,rects,style,sx,sy,pad,gap,check):
    from PIL import Image
    tiles=[]
    total=width=0
    for rect in rects:
        check()
        x,y,r,b=rect
        require(2*pad+6<=min(r-x,b-y) and (r-x)*(b-y)<=220000,'CELL_IMAGE_SIZE')
        tile=_bitonal(image.crop((x+pad,y+pad,r-pad,b-pad)),style)
        if sx!=1 or sy!=1:
            tile=tile.resize((round(tile.width*sx),round(tile.height*sy)),Image.Resampling.BICUBIC)
        tiles.append(tile)
        width=max(width,tile.width+2*gap)
        total+=tile.height+2*gap
        require(width*total<=4_000_000 and width<=5000 and total<=7500,'REDUCE_TABLE_REQUEST')
    canvas=Image.new('L',(width,total),255)
    y=gap
    cells=[]
    for tile in tiles:
        x=(width-tile.width)//2
        canvas.paste(tile,(x,y))
        cells.append((x,y,x+tile.width,y+tile.height))
        y+=tile.height+2*gap
    return canvas.convert('RGB'),cells


def allocation(rects,lines):
    """Each OCR word must be wholly in a tile. A value never spans rows."""
    found=[[] for _ in rects]
    require(len(lines)<=1024,'DENSE_TABLE')
    for line in lines:
        bucket={}
        for token in line['words']:
            x,y,w,h=token['box']
            require(0<w and 0<h,'BAD_OCR_REGION')
            zones=[i for i,(l,t,r,b) in enumerate(rects) if l<x+w and x<r and t<y+h and y<b]
            require(len(zones)==1,'CROSS_CELL_TEXT')
            index=zones[0]
            l,t,r,b=rects[index]
            require(l<=x and x+w<=r and t<=y and y+h<=b,'CROSS_CELL_TEXT')
            bucket.setdefault(index,[]).append((x,w,token['text']))
        for i,parts in bucket.items():
            ordered=sorted(parts,key=lambda e:e[0])
            # Do not concatenate numbers across a large unrecognized gap.
            gap=any(x+w+max(5,(rects[i][3]-rects[i][1])//4)<nx
                    for (x,w,_),(nx,_,_) in zip(ordered,ordered[1:]))
            found[i].append(None if gap else ''.join(t for _,_,t in ordered))
    return [r[0] if len(r)==1 else None for r in found]


def dual(frames,rects,a,b,check):
    from local_ocr import paired_words
    require(rects and len(rects)<=32,'CHECK_TABLE_SIZE')
    left,u=_sheet(frames[0],rects,*a,check)
    right,v=_sheet(frames[1],rects,*b,check)
    check()
    first,second=paired_words(left,right,check.lang)
    check()
    return list(zip(allocation(u,first),allocation(v,second)))


def label_in(cell,groups,expected):
    l,t,r,b=cell
    hits=[]
    for group in groups:
        for part in group:
            x,y,w,h=part.box
            if not (l<x+w and x<r and t<y+h and y<b):continue
            if not (l<=x and y>=t and x+w<=r and y+h<=b):return False
            hits.append((x,part.value))
    return ''.join(v for _,v in sorted(hits))==canonical(expected)


def checked_labels(frames,captions,targets,check):
    """A match must refer to exactly the same live label, never a spelling guess."""
    accepted=set()
    for tag,(rect,word) in targets.items():
        if all(label_in(rect,groups,word) for groups in captions):accepted.add(tag)
    todo=[tag for tag in targets if tag not in accepted]
    if todo:
        boxes=[targets[tag][0] for tag in todo]
        pairs=dual(frames,boxes,('smooth',1.4,1.7,6,28),('bold',1.,1.5,6,28),check)
        for tag,reading in zip(todo,pairs):
            wanted=canonical(targets[tag][1])
            if any(isinstance(v,str) and canonical(v)==wanted for v in reading):
                accepted.add(tag)
            elif len(todo)<=10:
                first,second=variants(frames,targets[tag][0],check,labels=True)
                if any(isinstance(v,str) and canonical(v)==wanted for v in first+second):
                    accepted.add(tag)
    return accepted


@contextmanager
def optical_lane(frames,boxes,check):
    """Run only local OCR in a temporary worker. Office objects stay on their owner thread."""
    if len(boxes)<4:
        yield None
        return
    from concurrent.futures import ThreadPoolExecutor,wait
    from local_ocr import paired_words
    require(4<=len(boxes)<=32,'CHECK_TABLE_SIZE')
    left,a=_sheet(frames[0],boxes,'binary',1.,1.,7,16,check)
    right,b=_sheet(frames[1],boxes,'binary',1.5,1.5,7,16,check)
    check()
    with ThreadPoolExecutor(max_workers=1,thread_name_prefix='jarvis-ocr') as pool:
        pending=pool.submit(paired_words,left,right,check.lang,isolated=True)
        def finish():
            while not pending.done():
                check()
                wait([pending],timeout=.035)
            check()
            first,second=pending.result()
            return list(zip(allocation(a,first),allocation(b,second)))
        try:yield finish
        finally:pending.cancel()


def checked_values(frames,boxes,expected,kinds,check,*,optical=None):
    require(len(boxes)==len(expected)==len(kinds),'CHECK_TABLE_SIZE')
    lines=optical() if optical else dual(frames,boxes,('binary',1.,1.,7,16),('binary',1.5,1.5,7,16),check)
    require(len(lines)==len(boxes),'TABLE_VALUE_COUNT_CHANGED')
    accepted=[]
    for (a,b),value,kind in zip(lines,expected,kinds):
        ok=numeric(value,kind) and a==b==value
        accepted.append(ok)
    if 0<accepted.count(False)<=6:
        for i,okay in enumerate(accepted):
            if okay or not numeric(expected[i],kinds[i]):continue
            def conflict(s):
                return numeric(s,kinds[i]) and s.replace(',','')!=expected[i].replace(',','')
            if any(conflict(v) for v in lines[i]):continue
            left,right=variants(frames,boxes[i],check,labels=False)
            accepted[i]=expected[i] in left and expected[i] in right and not any(conflict(v) for v in left+right)
    return accepted


def variants(frames,rect,check,*,labels):
    """A fixed per-cell sheet removes other cells' influence. No expected text is rendered."""
    from PIL import Image
    from local_ocr import paired_words
    def pack(image,profiles):
        x,y,r,b=rect
        pad=6 if labels else 7
        require(2*pad+6<=min(r-x,b-y) and (r-x)*(b-y)<=220000,'CELL_IMAGE_SIZE')
        shots=[]
        for style,sx,sy in profiles:
            tile=_bitonal(image.crop((x+pad,y+pad,r-pad,b-pad)),style)
            shots.append(tile.resize((round(tile.width*sx),round(tile.height*sy)),Image.Resampling.BICUBIC))
        gap=28
        height=sum(im.height+gap*2 for im in shots)
        width=max(im.width for im in shots)+gap*2
        require(height*width<=3000000,'REDUCE_TABLE_REQUEST')
        atlas=Image.new('L',(width,height),255)
        places=[]
        y=gap
        for im in shots:
            x=(width-im.width)//2
            atlas.paste(im,(x,y))
            places.append((x,y,x+im.width,y+im.height))
            y+=im.height+gap*2
        return atlas.convert('RGB'),places
    if labels:
        left=[('smooth',1.4,1.7),('bold',.7,1.),('smooth',1.0,.82),('bold',.9,1.5)]
        right=[('bold',1.,1.5),('bold',1.4,1.7),('bold',.8,.72),('bold',1.,.82)]
    else:
        left=[('smooth',1.35,1.35),('binary',1.,1.),('binary',1.15,1.15)]
        right=[('binary',1.5,1.5),('smooth',1.5,1.5),('binary',1.7,1.7)]
    check()
    a,pa=pack(frames[0],left)
    b,pb=pack(frames[1],right)
    u,v=paired_words(a,b,check.lang)
    check()
    return allocation(pa,u),allocation(pb,v)

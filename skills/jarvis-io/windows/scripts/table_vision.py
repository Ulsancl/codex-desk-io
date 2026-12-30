"""Read a bounded, rectangular table image. No inferred cell values or input."""
from __future__ import annotations

import re
import os
from pathlib import Path
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

import local_ocr
import ocr_batch
from window_frame import require

MAX_CELLS=144
MAX_AREA=4_194_304
BATCH_PIXELS=8_388_608


def label_count(spec):
    rows,cols=spec['shape']
    selected=len(spec.get('hangul_columns',[]))
    return rows*selected+(cols-selected)*(spec['header_rows'] if spec.get('hangul_headers') else 0)


def validate(spec,size=None):
    require(type(spec) is dict and set(spec)<={'shape','x','y','padding','lang','method','guide',
            'integer_columns','header_rows','hangul_columns','hangul_headers'},
            'BAD_GRID_FIELDS')
    require(type(spec.get('lang','ko')) is str and re.fullmatch('[a-zA-Z0-9-]{2,35}',spec.get('lang','ko')),
            'BAD_GRID_LANGUAGE')
    require(spec.get('method','auto') in ('auto','batch','cells'),'BAD_GRID_METHOD')
    require(spec.get('guide','auto') in ('auto','none'),'BAD_GRID_GUIDE')
    pad=spec.get('padding',1)
    require(type(pad) is int and 1<=pad<=20,'BAD_GRID_PADDING')
    shape=spec.get('shape')
    require(type(shape) is list and len(shape)==2 and all(type(v) is int for v in shape) and
            1<=shape[0]<=48 and 1<=shape[1]<=24 and shape[0]*shape[1]<=MAX_CELLS,'BAD_GRID_SHAPE')
    require(type(spec.get('hangul_headers',False)) is bool,'BAD_HANGUL_COLUMNS')
    if 'integer_columns' in spec:
        cols=spec['integer_columns']
        require(type(cols) is list and 1<=len(cols)<=shape[1] and
                all(type(i) is int and 0<=i<shape[1] for i in cols) and len(set(cols))==len(cols),
                'BAD_GRID_COLUMNS')
    if 'integer_columns' in spec or spec.get('hangul_headers'):
        header=spec.get('header_rows')
        require(type(header) is int and int(bool(spec.get('hangul_headers')))<=header<shape[0],'BAD_HEADER_ROWS')
    else:require('header_rows' not in spec,'BAD_HEADER_ROWS')
    if 'hangul_columns' in spec:
        cols=spec['hangul_columns']
        require(type(cols) is list and 1<=len(cols)<=shape[1] and
                all(type(i) is int and 0<=i<shape[1] for i in cols) and len(set(cols))==len(cols)
                and not set(cols).intersection(spec.get('integer_columns',[])),'BAD_HANGUL_COLUMNS')
    if label_count(spec):
        require(spec.get('lang','ko').lower().split('-')[0]=='ko' and
                spec.get('method','auto')=='auto' and spec.get('guide','auto')=='auto',
                'BAD_HANGUL_COLUMNS')
        require(label_count(spec)<=32,'HANGUL_CHECK_LIMIT')
    require(('x' in spec)==('y' in spec),'BOTH_AXES_REQUIRED')
    if size:
        require(size[0]*size[1]<=MAX_AREA and max(size)<=8192 and
                all(s>=n*(2*pad+5) for s,n in zip(size,reversed(shape))),'BAD_GRID_SIZE')
    for axis,n,limit in zip(('x','y'),reversed(shape),size or (8192,8192)):
        if axis not in spec:continue
        edges=spec[axis]
        require(type(edges) is list and len(edges)==n+1 and
                all(type(v) is int and 0<=v<=limit for v in edges) and
                all(b-a>=2*pad+5 for a,b in zip(edges,edges[1:])),'BAD_GRID_EDGES')
    return shape[0]*shape[1]


def _edges(gray,axis,expected,padding):
    from PIL import Image,ImageChops
    w,h=gray.size
    vertical=axis=='x'
    diff=ImageChops.difference(gray,ImageChops.offset(gray,int(vertical),int(not vertical)))
    binary=diff.point([0 if v<14 else 255 for v in range(256)])
    score=binary.resize((w,1) if vertical else (1,h),Image.Resampling.BOX).tobytes()
    # Ignore offset wraparound at zero. An actual edge must have evidence.
    groups=[]
    for i,v in enumerate(score):
        if i==0 or v<170:continue
        if not groups or i-groups[-1][-1]>4:groups.append([])
        groups[-1].append(i)
    if len(groups)!=expected+1 or any(g[-1]-g[0]>6 for g in groups):return None,None
    edges=[(g[0]+g[-1]+1)//2 for g in groups]
    if any(b-a<2*padding+5 for a,b in zip(edges,edges[1:])):return None,None
    return edges,binary


def _segments(binary,vertical,lines,perpendicular):
    """Reject a merged or broken edge even when most other rows have a border."""
    from PIL import Image
    for position in lines:
        for a,b in zip(perpendicular,perpendicular[1:]):
            l,r=max(1,position-3),position+4
            rect=(l,a+3,min(r,binary.width),b-3) if vertical else (a+3,l,b-3,min(r,binary.height))
            part=binary.crop(rect)
            scores=part.resize((part.width,1) if vertical else (1,part.height),Image.Resampling.BOX)
            if max(scores.tobytes())<170:return False
    return True


def geometry(image,spec):
    validate(spec,image.size)
    if 'x' in spec:return spec['x'],spec['y']
    gray=image.convert('L')
    rows,cols=spec['shape']
    x,vertical=_edges(gray,'x',cols,spec.get('padding',1))
    y,horizontal=_edges(gray,'y',rows,spec.get('padding',1))
    if not x or not y:return None
    if not _segments(vertical,True,x,y) or not _segments(horizontal,False,y,x):return None
    return x,y


@dataclass
class Tile:
    row:int
    col:int
    image:object


def _tile(region):
    from PIL import Image,ImageOps
    gray=region.convert('L')
    lo,hi=gray.getextrema()
    if hi==lo:return None,'uniform'
    if hi-lo<18:return None,'low_contrast'
    hist=gray.histogram()
    bg=max(range(256),key=hist.__getitem__)
    if hist[bg]*5<region.width*region.height:return None,'irregular'
    if bg<128:gray=ImageOps.invert(gray);bg=255-bg
    threshold=max(18,(hi-lo)//5)
    bounds=gray.point([255 if bg-v>=threshold else 0 for v in range(256)]).getbbox()
    if not bounds:return None,'low_contrast'
    l,t,r,b=bounds
    if l==0 or t==0 or r==region.width or b==region.height:return None,'touching_edge'
    if r-l<2 or b-t<3:return None,'too_small'
    factor=min(3,40/(b-t),970/(r-l))
    if factor<.35 or (b-t)*factor<12:return None,'irregular'
    width,height=[max(1,round(v*factor)) for v in (r-l,b-t)]
    content=gray.crop(bounds)
    if bg<232:content=ImageOps.autocontrast(content)
    content=content.resize((width,height),Image.Resampling.LANCZOS)
    canvas=Image.new('RGB',(max(width+44,80),72),'white')
    canvas.paste(content,(22,(72-height)//2))
    return canvas,'pending'


@lru_cache(maxsize=1)
def _alignment():
    """A fixed non-data strip helps the local engine recognize very short text."""
    from PIL import Image,ImageDraw,ImageFont
    if os.name!='nt' or not os.environ.get('WINDIR'):return None
    name=Path(os.environ['WINDIR'])/'Fonts/malgun.ttf'
    if not name.drive or name.drive.startswith('\\\\'):return None
    try:font=ImageFont.truetype(str(name),40)
    except OSError:return None
    strip=Image.new('RGB',(200,72),'white')
    ImageDraw.Draw(strip).text((13,5),'가나 다라',font=font,fill='#1B2F49')
    return strip


def _packs(tiles,method,span=48):
    if method=='cells':
        for job in tiles:yield [job]
        return
    # Similar widths avoid materializing a wide page for one long label.
    ordered=sorted(tiles,key=lambda job:job.image.width)
    block=[]
    for tile in ordered:
        if block and (len(block)>=span or tile.image.width>block[0].image.width*2):
            yield block
            block=[]
        block.append(tile)
    if block:yield block


def _assign(batch,image,lines,cells,offset=0):
    # Atlas rows are isolated by blank bands. If a recognition extends into a
    # second row, do not allocate that recognition to either cell.
    buckets=[[] for _ in batch]
    blocked=set()
    for line in lines:
        fragments={}
        for word in (line['words'] if offset else [line]):
            x,y,w,h=word['box']
            if not (0<=x<x+w<=image.width and 0<=y<y+h<=image.height):
                blocked.update(range(len(batch)))
                break
            if x+w<=offset:continue
            first,last=y//72,(y+h-1)//72
            if (first!=last or y%72<3 or (y+h-1)%72>=69 or x<offset or
                    x+w>offset+batch[first].image.width):
                blocked.update(range(first,last+1))
            else:
                text=local_ocr.normal(word['text'])
                if text:fragments.setdefault(first,[]).append(text)
        for idx,texts in fragments.items():buckets[idx].append(' '.join(texts))
    for i,tile in enumerate(batch):
        cell=cells[tile.row][tile.col]
        words=buckets[i]
        if i in blocked:cell['state']='overlap'
        elif len(words)!=1:cell['state']='multiple' if words else 'unread'
        elif len(words[0])>256:cell['state']='too_long'
        else:cell.update(state='text',text=words[0])


def _groups(packs,offset,limit):
    group=[]
    pixels=0
    for batch in packs:
        w=offset+max(z.image.width for z in batch)
        cost=w*72*len(batch)
        if group and (len(group)==limit or pixels+cost>ocr_batch.WAVE_PIXELS):
            yield group
            group=[]
            pixels=0
        group.append((batch,w))
        pixels+=cost
    if group:yield group


def _recheck(tile,strip,check):
    """Two fresh, isolated layouts. Never accept output overlapping the guide."""
    from PIL import Image
    gaps=(12,24)
    inputs=[]
    for gap in gaps:
        left=strip.width+gap
        frame=Image.new('RGB',(left+tile.image.width,72),'white')
        frame.paste(strip,(0,0))
        frame.paste(tile.image,(left,0))
        inputs.append((frame,None,1))
    try:
        repeated=ocr_batch.read(inputs,'ko',words_only=True,check=check)
    except (ImportError,OSError,RuntimeError,ValueError) as exc:
        check()
        if str(exc) in ('ESC_STOPPED','REQUEST_CANCELLED'):raise
        return None
    answers=[]
    for (frame,_,_),lines,gap in zip(inputs,repeated,gaps):
        slot=[[dict(state='pending')]]
        _assign([Tile(0,0,tile.image)],frame,lines,slot,strip.width+gap)
        answers.append(slot[0][0].get('text'))
    if len(answers)==2 and answers[0] and answers[0]==answers[1]:return answers[0]
    return None


def inspect(image,spec,left,top,masks,check,reader):
    from PIL import Image
    layout=geometry(image,spec)
    if layout is None:return dict(status='needs_geometry',reason='GRID_NOT_CONFIRMED',ocr_calls=0)
    xs,ys=layout
    pad=spec.get('padding',1)
    calls=0
    cells=[]
    jobs=[]
    for i,(t,b) in enumerate(zip(ys,ys[1:])):
        check()
        cells.append([])
        for j,(l,r) in enumerate(zip(xs,xs[1:])):
            box=[left+l,top+t,r-l,b-t]
            cell={'box':box}
            cells[-1].append(cell)
            if any(x<left+r and x+w>left+l and y<top+b and y+h>top+t for x,y,w,h in masks):
                cell['state']='masked'
                continue
            part=image.crop((l+pad,t+pad,r-pad,b-pad))
            view,cell['state']=_tile(part)
            if view is not None:jobs.append(Tile(i,j,view))
    lang=spec.get('lang','ko')
    strip=(_alignment() if reader is None and lang.lower().split('-')[0]=='ko' and
           spec.get('guide','auto')=='auto' and jobs else None)
    offset=strip.width if strip is not None else 0
    method=spec.get('method','auto')
    cap=16 if offset else 48
    if method=='auto' and offset and 'integer_columns' in spec:
        # Short Korean labels can be read differently in a tall strip.
        # Keep them isolated when the user identified the integer columns.
        numeric=[]
        labels=[]
        for job in jobs:
            target=(numeric if job.col in spec['integer_columns'] and job.row>=spec['header_rows']
                    else labels)
            target.append(job)
        packs=[*_packs(labels,'cells'),*_packs(numeric,'batch',cap)]
    else:packs=list(_packs(jobs,method,cap))
    used=sum((offset+max(z.image.width for z in batch))*72*len(batch) for batch in packs)
    require(used<=BATCH_PIXELS,'GRID_BUDGET_EXCEEDED')
    for group in _groups(packs,offset,1 if reader is not None else ocr_batch.LANES):
        inputs=[]
        for batch,width in group:
            check()
            atlas=Image.new('RGB',(width,len(batch)*72),'white')
            for k,tile in enumerate(batch):
                if offset:atlas.paste(strip,(0,k*72))
                atlas.paste(tile.image,(offset,k*72))
            inputs.append((atlas,None,1))
        calls+=len(inputs)
        try:
            results=([reader(inputs[0][0],None,lang,1)] if reader is not None else
                     ocr_batch.read(inputs,lang,words_only=bool(offset),check=check))
            require(len(results)==len(group),'OCR_FAILED')
        except (ImportError,OSError,RuntimeError,ValueError) as e:
            check()
            if str(e) in ('ESC_STOPPED','REQUEST_CANCELLED'):raise
            reason=str(e) if str(e) in ('OCR_LANGUAGE_UNAVAILABLE','OCR_UNAVAILABLE') else 'OCR_FAILED'
            return dict(status='unavailable',reason=reason,ocr_calls=calls)
        check()
        for (batch,_),(atlas,_,_),lines in zip(group,inputs,results):
            _assign(batch,atlas,lines,cells,offset)
    if 'integer_columns' in spec:
        from grid_digits import crosscheck
        for tile in jobs:
            check()
            if tile.col in spec['integer_columns'] and tile.row>=spec['header_rows']:
                crosscheck(cells[tile.row][tile.col],tile.image)
    if label_count(spec):
        from label_ink import Inspector
        inspector=Inspector()
        extra=0
        for tile in jobs:
            i,j=tile.row,tile.col
            if j not in spec.get('hangul_columns',[]) and not (
                    spec.get('hangul_headers') and i<spec.get('header_rows',0)):continue
            check()
            cell=cells[i][j]
            original=image.crop((xs[j]+pad,ys[i]+pad,xs[j+1]-pad,ys[i+1]-pad))
            if cell['state']=='text':
                inspector.inspect(original,cell,check)
            elif cell['state'] in ('overlap','unread') and strip is not None and extra<4:
                cost=2*(offset+24+tile.image.width)*72
                if cost+used>BATCH_PIXELS:continue
                extra+=1
                used+=cost
                calls+=2
                answer=_recheck(tile,strip,check)
                if answer:
                    candidate=dict(state='text',text=answer)
                    inspector.inspect(original,candidate,check)
                    if candidate['state']=='text':
                        cell['initial_state']=cell['state']
                        cell.update(candidate)
                    else:cell['hangul_check']='unconfirmed'
    counts=Counter(cell['state'] for row in cells for cell in row)
    return dict(status='ok',geometry='manual' if 'x' in spec else 'lines',
                guide='ko' if offset else 'none',method=method,
                x=[left+v for v in xs],y=[top+v for v in ys],shape=list(spec['shape']),
                counts=dict(sorted(counts.items())),cells=cells,ocr_calls=calls)

"""Measure a visible chart against user-confirmed linear ticks. Estimates only."""
from __future__ import annotations

from decimal import Decimal,ROUND_FLOOR,ROUND_CEILING,localcontext
from functools import lru_cache
import re

from window_frame import require

MAX_WORK=16_777_216
MAX_SAMPLES=96
ID=r'[A-Za-z][A-Za-z0-9_-]{0,39}'
NUMBER=r'-?(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,8})?'


def _number(value):
    require(type(value) in (int,str) and re.fullmatch(NUMBER,str(value)),'BAD_PLOT_NUMBER')
    return Decimal(value)


def _calibration(ticks,limit):
    require(type(ticks) is list and 2<=len(ticks)<=10,'CHECK_AXIS_TICKS')
    parsed=[]
    for pair in ticks:
        require(type(pair) is list and len(pair)==2 and type(pair[0]) is int and
                0<=pair[0]<limit,'CHECK_AXIS_TICKS')
        parsed.append((pair[0],_number(pair[1])))
    parsed.sort()
    require(len({p for p,_ in parsed})==len(parsed),'DUPLICATE_AXIS_TICK')
    x,a=parsed[0]
    y,b=parsed[-1]
    require(y-x>=20 and a!=b,'AXIS_TOO_SHORT')
    slope=(b-a)/(y-x)
    for pos,value in parsed[1:-1]:
        require(abs(a+(pos-x)*slope-value)<=abs(slope)*Decimal('1.25'),'NONLINEAR_AXIS')
    return x,y,a,slope


def validate(spec,size):
    require(type(spec) is dict and {'kind','scale','ticks','samples'}<=spec.keys()<=
            {'kind','scale','ticks','samples','baseline','orientation','tolerance','unit','grid_lines'},'BAD_PLOT')
    kind=spec['kind']
    require(kind in ('bars','line') and spec['scale']=='linear','LINEAR_AXIS_REQUIRED')
    require(type(spec.get('grid_lines',False)) is bool and
            (kind=='bars' or 'grid_lines' not in spec),'BAD_PLOT')
    direction=spec.get('orientation','vertical')
    require(direction in ('vertical','horizontal'),'BAD_ORIENTATION')
    if 'unit' in spec:
        require(type(spec['unit']) is str and 0<len(spec['unit'])<=24 and
                not re.search(r'[\x00-\x1f\x7f-\x9f\ud800-\udfff]',spec['unit']),'BAD_UNIT')
    base=spec.get('baseline')
    tolerance=spec.get('tolerance',16)
    require(type(tolerance) is int and 0<=tolerance<=48,'BAD_TOLERANCE')
    across,limit=size if direction=='vertical' else size[::-1]
    x,y,_,_=_calibration(spec['ticks'],limit)
    if kind=='bars':require(type(base) is int and x<=base<=y,'BASELINE_REQUIRED')
    else:require('baseline' not in spec,'UNEXPECTED_BASELINE')
    samples=spec['samples']
    require(type(samples) is list and 1<=len(samples)<=MAX_SAMPLES,'BAD_PLOT_SAMPLE_COUNT')
    names=set()
    work=0
    for s in samples:
        require(type(s) is dict and {'id','band','color'}<=s.keys()<={'id','band','color','reference'},
                'BAD_PLOT_SAMPLE')
        name=s['id']
        require(type(name) is str and re.fullmatch(ID,name) and name not in names,'BAD_PLOT_ID')
        names.add(name)
        require(type(s['color']) is str and re.fullmatch(r'#[a-fA-F0-9]{6}',s['color']),'BAD_PLOT_COLOR')
        band=s['band']
        require(type(band) is list and len(band)==2 and all(type(n) is int for n in band)
                and 0<=band[0]<band[1]<=across,'BAD_SAMPLE_BAND')
        require(band[1]-band[0]>=(5 if kind=='bars' else 1),'BAND_TOO_NARROW')
        if 'reference' in s:_number(s['reference'])
        if size!=(65536,65536):
            work+=limit*(band[1]-band[0])
            require(work<=MAX_WORK,'PLOT_BUDGET_EXCEEDED')
    return work


@lru_cache(maxsize=64)
def _lut(channel,delta):
    return tuple(255 if abs(x-channel)<=delta else 0 for x in range(256))


def _mask(image,color,delta):
    from PIL import ImageChops
    rgb=tuple(bytes.fromhex(color[1:]))
    layers=[channel.point(_lut(c,delta)) for channel,c in zip(image.split(),rgb)]
    return ImageChops.darker(ImageChops.darker(layers[0],layers[1]),layers[2])


def _bar(mask,base):
    rect=mask.getbbox()
    if not rect:return 'not_found',None
    left,top,right,bottom=rect
    w,h=right-left,bottom-top
    if w<3 or h<3:return 'too_small',None
    if top==0 or bottom==mask.height:return 'clipped',None
    if left==0 or right==mask.width:return 'check_band',None
    start,end=top,bottom-1
    if min(abs(start-base),abs(end-base))>2:return 'baseline_mismatch',None
    peak=start if abs(start-base)>abs(end-base) else end
    if abs(peak-base)<3:return 'too_small',None
    occupied=mask.crop(rect).histogram()[255]
    if occupied*100<94*w*h:return 'ambiguous',None
    # Small rectangular gaps may be JPEG noise. Distinct bars and gaps at a
    # boundary must not silently become one tall or wide sample.
    sx,sy=mask.crop(rect).getprojection()
    if 0 in sx or 0 in sy:return 'ambiguous',None
    for a in (top,bottom-1):
        if mask.crop((left,a,right,a+1)).histogram()[255]*10<w*7:return 'ambiguous',None
    return 'estimate',(Decimal(peak),Decimal(2),rect)


def _grid_bar(mask,base):
    """Allow narrow grid stripes across a solid bar. Never join large gaps,
    use the reference to select a peak, or interpolate missing end points."""
    box=mask.getbbox()
    if not box:return 'not_found',None
    x,y,r,b=box
    width,height=r-x,b-y
    if min(width,height)<5:return 'too_small',None
    if x==0 or r==mask.width:return 'check_band',None
    if y==0 or b==mask.height:return 'clipped',None
    if min(abs(base-y),abs(base-b+1))>3:return 'baseline_mismatch',None
    part=mask.crop(box)
    columns,_=part.getprojection()
    if 0 in columns:return 'ambiguous',None
    raw=part.tobytes()
    density=[raw.count(255,i*width,(i+1)*width) for i in range(height)]
    # A tick label or a faint edge can contain a few pixels of the same
    # colour. Only trim sparse fringe pixels outside the dense rectangle.
    first=next((i for i,n in enumerate(density) if n*10>=width*8),height)
    last=next((i for i in reversed(range(height)) if density[i]*10>=width*8),-1)
    if last-first<4:return 'ambiguous',None
    fringe=density[:first]+density[last+1:]
    if max(fringe,default=0)*5>width or sum(fringe)*2>width:return 'ambiguous',None
    raw=raw[first*width:(last+1)*width]
    y,b=y+first,y+last+1
    box=(x,y,r,b)
    height=b-y
    if min(abs(base-y),abs(base-b+1))>3:return 'baseline_mismatch',None
    gap=lost=0
    for row in range(height):
        line=raw[row*width:(row+1)*width]
        count=line.count(255)
        if count*10>=width*8:
            if line.rfind(255)-line.find(255)+1>count+1:return 'ambiguous',None
            gap=0
        else:
            if row in (0,height-1) or count*5>width:return 'ambiguous',None
            gap+=1
            lost+=1
            if gap>2 or lost*5>height:return 'ambiguous',None
    peak=y if abs(y-base)>abs(b-1-base) else b-1
    return 'estimate',(Decimal(peak),Decimal(3),box)


def _line(mask):
    # Use a narrow sample column (or row for horizontal value axes). Reject
    # crossings, dashed gaps and thick bands instead of filling them in.
    if mask.width>31:return 'check_band',None
    found=[]
    for i in range(mask.width):
        column=mask.crop((i,0,i+1,mask.height))
        rect=column.getbbox()
        if not rect:continue
        _,top,_,bottom=rect
        if top<=0 or bottom==mask.height:return 'clipped',None
        if bottom-top>16 or column.histogram()[255]!=bottom-top:return 'ambiguous',None
        found.append((i,top,bottom-1))
    if not found:return 'not_found',None
    if len(found)!=mask.width:return 'incomplete',None
    if any(abs(a[1]+a[2]-b[1]-b[2])>24 for a,b in zip(found,found[1:])):
        return 'ambiguous',None
    _,lo,hi=found[(len(found)-1)//2]
    center=Decimal(lo+hi)/2
    margin=max(abs(Decimal(n)-center) for v in found for n in v[1:])+1
    return 'estimate',(center,margin,mask.getbbox())


def _format(value):
    display=format(value,'.16f').rstrip('0').rstrip('.')
    return '0' if display=='-0' else display


def _measurement(mask,kind,baseline,calibration,sample,grid_lines=False):
    measure=_grid_bar if grid_lines else _bar
    state,result=measure(mask,baseline) if kind=='bars' else _line(mask)
    if result is None:return {'state':state},None
    pixel,spread,rect=result
    start,end,origin,slope=calibration
    if not start<=pixel<=end:return {'state':'outside_ticks'},None
    value=origin+(pixel-start)*slope
    # Include an additional pixel for tick placement. This interval concerns
    # raster sampling only. Axis labels and a chart's accuracy need separate review.
    radius=(spread+1)*abs(slope)
    unit=Decimal(1).scaleb(min(0,abs(slope).adjusted()-1))
    low=(value-radius).quantize(unit,rounding=ROUND_FLOOR)
    high=(value+radius).quantize(unit,rounding=ROUND_CEILING)
    out={'state':'estimate','pixel':float(pixel),'value':_format(value.quantize(unit)),
         'interval':[_format(low),_format(high)]}
    if 'reference' in sample:
        ref=_number(sample['reference'])
        out['reference_status']='inside_interval' if low<=ref<=high else 'outside_interval'
    return out,rect


def inspect(image,spec,left,top,masks,check):
    from PIL import Image
    validate(spec,image.size)
    with localcontext() as ctx:
        ctx.prec=46
        vertical=spec.get('orientation','vertical')=='vertical'
        axis=_calibration(spec['ticks'],image.height if vertical else image.width)
        output={'kind':spec['kind'],'orientation':'vertical' if vertical else 'horizontal',
                'per_pixel':_format(abs(axis[3])),'estimates_only':True,'samples':[]}
        if 'unit' in spec:output['unit']=spec['unit']
        if 'baseline' in spec:output['baseline_value']=_format(axis[2]+(spec['baseline']-axis[0])*axis[3])
        for s in spec['samples']:
            check()
            a,b=s['band']
            region=(a,0,b,image.height) if vertical else (0,a,image.width,b)
            l,t,r,d=region
            row={'id':s['id']}
            output['samples'].append(row)
            if any(x<left+r and x+w>left+l and y<top+d and y+h>top+t for x,y,w,h in masks):
                row.update(state='masked')
                continue
            sample=image.crop(region)
            if not vertical:sample=sample.transpose(Image.Transpose.TRANSPOSE)
            mask=_mask(sample,s['color'],spec.get('tolerance',16))
            info,box=_measurement(mask,spec['kind'],spec.get('baseline'),axis,s,spec.get('grid_lines',False))
            row.update(info)
            if box:
                x,y,xx,yy=box
                row['box']=([left+a+x,top+y,xx-x,yy-y] if vertical else
                            [left+y,top+a+x,yy-y,xx-x])
        check()
        return output

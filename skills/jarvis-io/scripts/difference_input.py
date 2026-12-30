"""Local decoder for diff. Stream only scoped RGB strips, with private pixels already masked."""
from __future__ import annotations
import argparse
from pathlib import Path
import re
import struct
import sys

HERE=Path(__file__).resolve().parent
if __package__ in ('',None):sys.path.insert(0,str(HERE))
from local_files import decode,encode,read_local,require,safe_error
from picture import FORMATS,image_from_bytes
from local_ocr import region

PIXELS=16_777_216
STRIP=32_768


def _box(value,size):
    require(type(value) is list,'BAD_REGION')
    return region(size,value)


def validate(spec,size=(65536,65536)):
    require(type(spec) is dict and set(spec)<={'regions','masks'},'BAD_COMPARISON')
    areas=spec.get('regions')
    masks=spec.get('masks',[])
    require(type(areas) is list and 1<=len(areas)<=12,'BAD_REGION_COUNT')
    require(type(masks) is list and len(masks)<=24,'BAD_MASK_COUNT')
    for mask in masks:_box(mask,size)
    seen=set()
    work=0
    for area in areas:
        require(type(area) is dict and set(area)<={'id','crop','all','tolerance','expect'} and
                (('crop' in area and 'all' not in area) or (area.get('all') is True and 'crop' not in area)),
                'EXPLICIT_COMPARE_SCOPE')
        key=area.get('id')
        require(type(key) is str and re.fullmatch('[a-zA-Z][a-zA-Z0-9_-]{0,39}',key)
                and key not in seen,'UNIQUE_REGION_ID_REQUIRED')
        seen.add(key)
        tol=area.get('tolerance',0)
        require(type(tol) is int and 0<=tol<=64,'BAD_TOLERANCE')
        require(area.get('expect','same') in ('same','changed'),'BAD_EXPECTATION')
        if 'crop' in area or size!=(65536,65536):
            l,t,r,b=_box(area.get('crop',[0,0,*size]),size)
            work+=(r-l)*(b-t)
            require(work<=2*PIXELS and r-l<=STRIP,'COMPARE_BUDGET_EXCEEDED')


def _masked_area(rects):
    """Sweep the y boundaries, accumulating each pixel of intersecting masks once."""
    cuts=sorted({v for rect in rects for v in (rect[1],rect[3])})
    total=0
    for t,b in zip(cuts,cuts[1:]):
        end=0
        for x,u in sorted((l,r) for l,y,r,v in rects if y<b and t<v):
            total+=max(0,u-max(x,end))*(b-t)
            end=max(end,u)
    return total


def layout(plan,size):
    validate(plan,size)
    masks=[region(size,m) for m in plan.get('masks',[])]
    rows=[]
    for area in plan['regions']:
        x,y,r,b=region(size,area.get('crop'))
        cuts=[(max(x,l),max(y,t),min(r,u),min(b,v)) for l,t,u,v in masks if x<u and l<r and y<v and t<b]
        visible=(r-x)*(b-y)-_masked_area(cuts)
        info=dict(id=area['id'],crop=[x,y,r-x,b-y],tolerance=area.get('tolerance',0),
                  visible_pixels=visible,expect=area.get('expect'))
        rows.append((info,cuts))
    return rows


def emit(first,second,spec,output):
    require(first.size==second.size,'COMPARE_DIMENSIONS_DIFFER')
    rows=layout(spec,first.size)
    head=encode(dict(size=list(first.size),regions=[row for row,_ in rows]))
    output.write(struct.pack('<I',len(head)))
    output.write(head)
    for info,cuts in rows:
        if not info['visible_pixels']:continue
        x,y,w,h=info['crop']
        stride=STRIP//w
        for top in range(y,y+h,stride):
            end=min(top+stride,y+h)
            for image in (first,second):
                band=image.crop((x,top,x+w,end))
                for l,t,r,b in cuts:
                    if t<end and top<b:
                        band.paste((0,0,0),(l-x,max(top,t)-top,r-x,min(b,end)-top))
                output.write(band.tobytes('raw','RGBX'))


def main():
    p=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    p.add_argument('--worker',required=True,action='store_true')
    p.add_argument('before')
    p.add_argument('after')
    p.add_argument('plan')
    args=p.parse_args()
    try:
        require(not sys.stdout.isatty(),'PIPE_REQUIRED')
        data=sys.stdin.buffer.read(65537) if args.plan=='-' else read_local(args.plan,{'.json'},65536)
        require(len(data)<=65536,'REQUEST_TOO_LARGE')
        plan=decode(data)
        validate(plan)
        def load(path):
            return image_from_bytes(read_local(path,FORMATS),Path(path).suffix.lower())
        with load(args.before) as first:
            validate(plan,first.size)
            with load(args.after) as second:emit(first,second,plan,sys.stdout.buffer)
        return 0
    except Exception as exc:
        sys.stderr.buffer.write(encode(dict(error=safe_error(exc)))+b'\n')
        return 1


if __name__=='__main__':sys.exit(main())

"""Read-only, bounded regions from one authorized RGB frame. Never creates an input ticket."""
from __future__ import annotations

import base64
import io
import json
import math
import re
from collections import Counter

import local_ocr
import ocr_batch
import field_review
import table_vision
import plot_read
import markers
from window_frame import require

MAX_ENCODED=6*1024*1024
MAX_PIXELS=16_777_216
MAX_TEXT=256*1024
IDENTIFIER=r'[a-zA-Z][a-zA-Z0-9_-]{0,39}'


def validate(plan,size=(65536,65536)):
    """Validate every region and mask before capturing or returning any part."""
    require(isinstance(plan,dict) and set(plan)<={'regions','masks'},'UNKNOWN_ANALYSIS_FIELD')
    areas=plan.get('regions')
    masks=plan.get('masks',[])
    require(isinstance(areas,list) and 1<=len(areas)<=12,'BAD_REGION_COUNT')
    require(isinstance(masks,list) and len(masks)<=24,'BAD_MASK_COUNT')
    for mask in masks:
        require(isinstance(mask,list),'BAD_MASK')
        local_ocr.region(size,mask)
    names=set()
    previews=0
    fields=set()
    grid_cells=0
    label_jobs=0
    grid_pixels=0
    plot_pixels=0
    marker_count=0
    marker_work=0
    marker_cells=0
    ocr_pixels=0
    jobs=set()
    for area in areas:
        require(type(area) is dict and set(area)<={
            'id','crop','preview','max_edge','ocr','scale','lang','find','contrast','points','palette','radius',
            'review','reference','grid','plot','markers','marker_grid'
        },'UNKNOWN_REGION_FIELD')
        key=area.get('id')
        require(isinstance(key,str) and re.fullmatch(IDENTIFIER,key) and key not in names,
                'UNIQUE_REGION_ID_REQUIRED')
        names.add(key)
        if 'crop' in area:require(isinstance(area['crop'],list),'BAD_REGION')
        l,t,r,b=local_ocr.region(size,area.get('crop'))
        for k in ('preview','ocr','palette','review'):
            require(type(area.get(k,False)) is bool,'BAD_REGION_FLAG')
        require('markers' in area or 'grid' in area or 'plot' in area or any(area.get(k) for k in ('preview','ocr','points','palette')),
                'EMPTY_REGION')
        if 'markers' in area:
            marker_work+=markers.validate(area['markers'],(r-l,b-t))
            marker_count+=len(area['markers'])
            require(marker_count<=markers.MAX_MARKERS and marker_work<=markers.MAX_WORK,'MARKER_BUDGET_EXCEEDED')
        if 'marker_grid' in area:
            marker_cells+=markers.validate_grid(area['marker_grid'],area.get('markers'),(r-l,b-t))
            require(marker_cells<=table_vision.MAX_CELLS,'TOO_MANY_MARKER_CELLS')
        if 'plot' in area:
            plot_pixels+=plot_read.validate(area['plot'],(r-l,b-t))
            require(plot_pixels<=plot_read.MAX_WORK,'PLOT_BUDGET_EXCEEDED')
        if 'grid' in area:
            require(not area.get('ocr') and not area.get('review'),'GRID_HAS_OWN_OCR')
            known=size!=(65536,65536) or 'crop' in area
            grid_cells+=table_vision.validate(area['grid'],(r-l,b-t) if known else None)
            label_jobs+=table_vision.label_count(area['grid'])
            require(label_jobs<=32,'HANGUL_CHECK_LIMIT')
            require(grid_cells<=table_vision.MAX_CELLS,'TOO_MANY_GRID_CELLS')
            if known:grid_pixels+=(r-l)*(b-t)
            require(grid_pixels<=2*MAX_PIXELS,'GRID_BUDGET_EXCEEDED')
        previews+=int(area.get('preview',False))
        require(previews<=4,'TOO_MANY_PREVIEWS')
        if 'max_edge' in area:
            edge=area['max_edge']
            require(area.get('preview') and type(edge) is int and 96<=edge<=2048,'BAD_PREVIEW_LIMIT')
        if 'points' in area:
            points=area['points']
            require(isinstance(points,list) and 1<=len(points)<=16,'BAD_POINTS')
            for p in points:
                require(isinstance(p,list) and len(p)==2 and all(type(x) is int for x in p) and
                        0<=p[0]<r-l and 0<=p[1]<b-t,'POINT_OUTSIDE_REGION')
        if 'radius' in area:
            require('points' in area and type(area['radius']) is int and 1<=area['radius']<=16,
                    'BAD_SAMPLE_RADIUS')
        require('reference' not in area or area.get('review'),'REVIEW_REQUIRED')
        if area.get('review'):
            known=size!=(65536,65536) or 'crop' in area
            field_review.validate(area,r-l if known else None,b-t if known else None)
        if not area.get('ocr'):
            require(not set(area).intersection(('scale','lang','find','contrast')),'OCR_REQUIRED')
            continue
        scale=area.get('scale','auto')
        lang=area.get('lang','ko')
        contrast=area.get('contrast','auto')
        require((scale=='auto' or type(scale) is int and 1<=scale<=3) and type(lang) is str and
                re.fullmatch(r'[a-zA-Z0-9-]{2,35}',lang) and
                contrast in ('original','dark','auto'),'BAD_OCR_OPTIONS')
        if 'find' in area:
            queries=area['find']
            require(isinstance(queries,list) and 1<=len(queries)<=16 and
                    all(type(q) is str and q.strip() and len(q)<=200 and
                        not re.search(r'[\x00-\x1f\ud800-\udfff]',q) for q in queries),'BAD_QUERIES')
        job=(l,t,r,b,scale,lang,contrast)
        if area.get('review') and job not in fields:
            fields.add(job)
            require(len(fields)<=field_review.MAX_FIELDS,'TOO_MANY_REVIEWS')
            if known:
                ocr_pixels+=field_review.reserve(r-l,b-t)
                require(ocr_pixels<=2*MAX_PIXELS,'OCR_BUDGET_EXCEEDED')
        if job not in jobs and (size!=(65536,65536) or 'crop' in area):
            minimum=1 if scale=='auto' else scale
            pixels=(r-l)*(b-t)*minimum**2
            require(pixels<=MAX_PIXELS and max(r-l,b-t)*minimum<=10000,'REGION_TOO_LARGE')
            jobs.add(job)
            ocr_pixels+=pixels
            require(ocr_pixels<=2*MAX_PIXELS,'OCR_BUDGET_EXCEEDED')
    return previews


def _color(rgb):
    return '#%02X%02X%02X'%rgb


def _point(image,x,y,left,top,radius):
    center=image.getpixel((x,y))
    out={'xy':[x+left,y+top],'hex':_color(center)}
    if radius:
        square=image.crop((max(0,x-radius),max(0,y-radius),
                           min(image.width,x+radius+1),min(image.height,y+radius+1)))
        pixels=square.get_flattened_data() if hasattr(square,'get_flattened_data') else square.getdata()
        count=Counter(pixels)
        total=square.width*square.height
        majority,n=count.most_common(1)[0]
        out['neighborhood']={'samples':total,'center_fraction':round(count[center]/total,4),
                             'majority_hex':_color(majority) if n*2>total else None,
                             'center_differs':n*2>total and majority!=center}
    return out


def _palette(image):
    from PIL import Image
    # Report real sampled colors, never interpolated bins or semantic labels.
    thumb=image.resize((min(128,image.width),min(128,image.height)),Image.Resampling.NEAREST)
    pixels=thumb.get_flattened_data() if hasattr(thumb,'get_flattened_data') else thumb.getdata()
    return [{'hex':_color(rgb),'fraction':round(n/(thumb.width*thumb.height),5)}
            for rgb,n in Counter(pixels).most_common(5)]


def _contrast(image,mode):
    if mode=='original':return image,'original'
    from PIL import Image,ImageOps
    if mode=='auto':
        tiny=image.resize((32,32),Image.Resampling.BILINEAR).convert('L')
        if sum(tiny.histogram()[:96])<=614:return image,'original'
    return ImageOps.invert(image.convert('L')).convert('RGB'),'dark'


def _scale(image,extra):
    """Estimate text height from horizontal ink runs without looking at expected strings."""
    from PIL import Image
    pixels=image.width*image.height
    cap=min(3,10000//max(image.size))
    while cap>1 and (pixels*cap**2>MAX_PIXELS or pixels*(cap**2-1)>extra):
        cap-=1
    if cap<2:return 1
    # Sample columns, keeping full vertical resolution. Background-dominated
    # pages yield visible line bands. Avoid enlarging a dense photograph.
    reduced=image
    if image.width>1024:
        reduced=image.resize((1024,image.height),Image.Resampling.NEAREST)
    gray=reduced.convert('L')
    hist=gray.histogram()
    bg=max(range(256),key=hist.__getitem__)
    if hist[bg]*5<gray.width*gray.height:return 1
    mask=gray.point([255 if abs(i-bg)>=48 else 0 for i in range(256)])
    profile=mask.resize((1,mask.height),Image.Resampling.BOX).tobytes()
    bands=sorted(len(run) for run in re.findall(rb'[^\x00]+',profile) if 4<=len(run)<=100)
    if not bands:return 1
    height=bands[len(bands)//2]
    return min(cap,3 if height<11 else 2 if height<=17 else 1.5 if height<=27 else 1)


def _auto_image(image,scale):
    """Skip exact solid margins and retain the inverse coordinate transform."""
    from PIL import Image,ImageChops
    offset=0
    if scale>1 and image.width>=180 and image.width*image.height<=4_194_304:
        bg=Image.new('RGB',image.size,image.getpixel((0,0)))
        content=ImageChops.difference(image,bg).getbbox()
        if content:
            start=max(0,content[0]-12)
            end=min(image.width,content[2]+12)
            if end-start<=image.width*.8:
                offset=start
                image=image.crop((start,0,end,image.height))
    width,height=image.size
    if scale!=1:
        # Floor to keep the actual allocation within the preflight limit.
        image=image.resize((int(width*scale),int(height*scale)),Image.Resampling.BILINEAR)
    return image,(offset,width,height)


def _restore_auto(lines,image,mapping):
    offset,width,height=mapping
    def original(box):
        x,y,w,h=box
        left=max(0,x*width//image.width)
        top=max(0,y*height//image.height)
        right=min(width,((x+w)*width+image.width-1)//image.width)
        bottom=min(height,((y+h)*height+image.height-1)//image.height)
        return [left+offset,top,max(0,right-left),max(0,bottom-top)]
    return [{'text':r['text'],'box':original(r['box'])} for r in lines]


def _read_auto(image,lang,scale):
    frame,mapping=_auto_image(image,scale)
    return _restore_auto(local_ocr.read(frame,None,lang,1),frame,mapping)


def _spare_pixels(image,areas):
    # Reserve all explicitly requested work and at least 1x for each auto job.
    jobs=set()
    extra=set()
    total=0
    for area in areas:
        if not area.get('ocr'):continue
        l,t,r,b=local_ocr.region(image.size,area.get('crop'))
        scale=area.get('scale','auto')
        key=(l,t,r,b,scale,area.get('lang','ko'),area.get('contrast','auto'))
        if area.get('review') and key not in extra:
            extra.add(key)
            total+=field_review.reserve(r-l,b-t)
        if key in jobs:continue
        jobs.add(key)
        total+=(r-l)*(b-t)*(1 if scale=='auto' else scale**2)
    return 2*MAX_PIXELS-total


def _find(lines,queries):
    """Report unique exact normalized *lines*. Partial matches are evidence, not actions."""
    buckets={}
    for line in lines:
        buckets.setdefault(local_ocr.normal(line['text']),[]).append(line['box'])
    result=[]
    for q in queries:
        matches=buckets.get(local_ocr.normal(q),[])
        status='unique' if len(matches)==1 else 'multiple' if matches else 'missing'
        result.append({'status':status,**({'box':matches[0]} if len(matches)==1 else {})})
    return result


def _preview(image,edge,available):
    from PIL import Image
    edge=min(edge,max(image.size))
    for _ in range(3):
        if max(image.size)>edge:
            size=tuple(max(1,round(n*edge/max(image.size))) for n in image.size)
            frame=image.resize(size,Image.Resampling.LANCZOS,reducing_gap=2.0)
        else:
            frame=image.copy() if image.info else image
        # Do not copy EXIF, ICC, text chunks, orientation or identity metadata.
        frame.info.clear()
        raw=io.BytesIO()
        frame.save(raw,format='PNG',compress_level=2)
        payload=raw.getbuffer()
        required=4*((len(payload)+2)//3)
        if required<=available:
            return list(frame.size),base64.b64encode(payload).decode('ascii')
        if edge<=96:break
        edge=max(96,int(.9*edge*math.sqrt(available/required)))
    raise ValueError('IMAGE_TOO_LARGE')


def _masked(image,rect,masks):
    l,t,r,b=rect
    if rect!=(0,0,*image.size):
        part=image.crop(rect)
    elif masks or image.info:
        part=image.copy()
    else:
        part=image
    hits=[]
    for x,y,w,h in masks:
        a=max(l,x); c=min(r,x+w); d=max(t,y); e=min(b,y+h)
        if a<c and d<e:
            part.paste((0,0,0),(a-l,d-t,c-l,e-t))
            hits.append([a,d,c-a,e-d])
    return part,hits


def _parallel_reads(image,areas,masks,spare,check):
    """Batch small, independent regions only. Large or mixed plans stay sequential."""
    work={}
    for area in areas:
        if not area.get('ocr'):continue
        if area.get('review'):return {}
        rect=local_ocr.region(image.size,area.get('crop'))
        key=rect,area.get('scale','auto'),area.get('lang','ko'),area.get('contrast','auto')
        work.setdefault(key,None)
    if len(work)<3 or len({key[2] for key in work})!=1:return {}
    worst=sum((r-l)*(b-t)*(9 if scale=='auto' else scale**2)
              for (l,t,r,b),scale,_,_ in work)
    if worst>ocr_batch.WAVE_PIXELS:return {}
    jobs=[]
    for key in work:
        check()
        rect,scale,lang,mode=key
        part,_=_masked(image,rect,masks)
        ready,chosen=_contrast(part,mode)
        mapping=None
        selected=scale
        if scale=='auto':
            selected=_scale(ready,spare)
            spare-=part.width*part.height*(selected**2-1)
            ready,mapping=_auto_image(ready,selected)
        jobs.append((ready,None,1 if mapping else scale))
        work[key]=(selected,chosen,mapping)
    try:
        rows=ocr_batch.read(jobs,lang,check=check)
        require(len(rows)==len(jobs),'OCR_FAILED')
    except (ImportError,OSError,RuntimeError,ValueError) as exc:
        check()
        if str(exc) in ('ESC_STOPPED','REQUEST_CANCELLED'):raise
        return {key:(_failure(exc),[]) for key in work}
    results={}
    for key,(ready,_,_),lines in zip(work,jobs,rows):
        selected,chosen,mapping=work[key]
        if mapping:lines=_restore_auto(lines,ready,mapping)
        l,t=key[0][:2]
        normalized=[{'text':line['text'],'box':[line['box'][0]+l,line['box'][1]+t,*line['box'][2:]]}
                    for line in lines]
        results[key]=({'status':'ok','contrast':chosen,'lang':lang,'scale':selected},normalized)
    return results


def _failure(exc):
    reason=str(exc)
    if reason not in ('OCR_UNAVAILABLE','OCR_LANGUAGE_UNAVAILABLE','REGION_TOO_LARGE'):
        reason='OCR_FAILED'
    return {'status':'unavailable','reason':reason}


def analyze(image,plan,*,check=lambda:None,reader=None,encoded_limit=None):
    """OCR coordinates use the original plane even for downscaled preview images."""
    require(image.mode=='RGB' and image.width>0 and image.height>0 and
            image.width*image.height<=MAX_PIXELS,'BAD_FRAME')
    validate(plan,image.size)
    spare=_spare_pixels(image,plan['regions'])
    masks=plan.get('masks',[])
    reviews={}
    extra_reads=0
    crops={}
    remaining={(local_ocr.region(image.size,a.get('crop')),a.get('max_edge',1280))
               for a in plan['regions'] if a.get('preview')}
    frames=[]
    results=[]
    if encoded_limit is None:encoded_limit=MAX_ENCODED
    require(type(encoded_limit) is int and 0<encoded_limit<=MAX_ENCODED,'IMAGE_TOO_LARGE')
    jobs=_parallel_reads(image,plan['regions'],masks,spare,check) if reader is None else {}
    budget=encoded_limit
    text_budget=MAX_TEXT
    last_rect=None
    for area in plan['regions']:
        check()
        rect=local_ocr.region(image.size,area.get('crop'))
        l,t,r,b=rect
        if rect!=last_rect:
            part,overlap=_masked(image,rect,masks)
            last_rect=rect
        row={'id':area['id'],'crop':[l,t,r-l,b-t]}
        if overlap:row['masked']=overlap
        if 'markers' in area:
            row['markers']=[markers.inspect(part,s,l,t,overlap,check) for s in area['markers']]
            if 'marker_grid' in area:
                row['marker_grid']=markers.place(area['marker_grid'],row['markers'],l,t,overlap,check)
        if 'plot' in area:row['plot']=plot_read.inspect(part,area['plot'],l,t,overlap,check)
        if 'grid' in area:
            row['grid']=table_vision.inspect(part,area['grid'],l,t,overlap,check,reader)
            extra_reads+=row['grid']['ocr_calls']
            check()
        if area.get('palette'):row['palette']=_palette(part)
        if 'points' in area:
            row['points']=[_point(part,x,y,l,t,area.get('radius',0)) for x,y in area['points']]
        if area.get('ocr'):
            scale=area.get('scale','auto')
            lang=area.get('lang','ko')
            mode=area.get('contrast','auto')
            key=(rect,scale,lang,mode)
            if key not in jobs:
                check()
                ready,chosen=_contrast(part,mode)
                selected=_scale(ready,spare) if scale=='auto' else scale
                if scale=='auto':
                    spare-=part.width*part.height*(selected**2-1)
                try:
                    if reader is None and scale=='auto':
                        lines=_read_auto(ready,lang,selected)
                    else:
                        lines=(reader or local_ocr.read)(ready,None,lang,selected)
                    normalized=[{'text':line['text'],'box':[line['box'][0]+l,line['box'][1]+t,*line['box'][2:]]}
                                for line in lines]
                    jobs[key]=({'status':'ok','contrast':chosen,'lang':lang,'scale':selected},normalized)
                except (ImportError,OSError,RuntimeError,ValueError) as exc:
                    if str(exc) in ('ESC_STOPPED','REQUEST_CANCELLED'):raise
                    jobs[key]=(_failure(exc),[])
                check()
            status,lines=jobs[key]
            row['ocr']=dict(status)
            if status['status']=='ok':
                if area.get('review'):
                    if key not in reviews:
                        normalized,_=_contrast(part,mode)
                        review,count=field_review.review(normalized,lang,status['scale'],lines,reader,check)
                        reviews[key]=review
                        extra_reads+=count
                    row['review']=field_review.compare(reviews[key],area.get('reference'))
                if 'find' in area:
                    row['ocr']['matches']=_find(lines,area['find'])
                else:
                    row['ocr'].update(lines=lines[:80],truncated=len(lines)>80)
        if area.get('preview'):
            check()
            key=(rect,area.get('max_edge',1280))
            if key not in crops:
                dims,png=_preview(part,key[1],budget//len(remaining))
                remaining.remove(key)
                budget-=len(png)
                frames.append({'id':area['id'],'png':png})
                crops[key]={'index':len(frames)-1,'size':dims}
            row['preview']=crops[key]
        text_budget-=len(json.dumps(row,ensure_ascii=False,separators=(',',':')).encode('utf-8'))
        require(text_budget>=0,'ANALYSIS_TOO_LARGE')
        results.append(row)
    check()
    out={'size':list(image.size),'regions':results,'read_only':True,'ocr_calls':len(jobs)+extra_reads}
    if frames:out['previews']=frames
    return out

"""Propose a bounded cross-tab layout from repeated keys in a single approved image."""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
from pathlib import Path
import re

import evidence
from local_files import checked_path,decode,encode,read_local,require
from matrix_source import _geometry,_intersects
from picture import FORMATS,image_from_bytes
import local_ocr
import ocr_batch
import visual


def validate(plan,size=(65536,65536)):
    evidence.schema(plan,('body','shape','row_band','column_band','legend','lang','scale'),
                    ('masks','source_sha256'))
    shape=plan['shape']
    require(type(shape) is list and len(shape)==2 and all(type(i) is int for i in shape)
            and 1<=shape[0]<=48 and 1<=shape[1]<=24 and shape[0]*shape[1]<=144,'BAD_GRID_SHAPE')
    require(type(plan['scale']) is int and 1<=plan['scale']<=3 and
            type(plan['lang']) is str and re.fullmatch('[a-zA-Z0-9-]{2,35}',plan['lang']),'BAD_HEADER_OCR')
    if 'source_sha256' in plan:
        require(type(plan['source_sha256']) is str and re.fullmatch('[a-f0-9]{64}',plan['source_sha256']),
                'BAD_SOURCE_HASH')
    body,side,top=(plan[k] for k in ('body','row_band','column_band'))
    boxes=[body,side,top]
    legend=plan['legend']
    require(type(legend) is list and 1<=len(legend)<=12,'BAD_LEGEND')
    probes=[]
    for n,spec in enumerate(legend):
        evidence.schema(spec,('sample','box'))
        boxes.extend((spec['sample'],spec['box']))
        probes.append(dict(id='s'+str(n),sample=spec['sample'],within=body))
    obs=dict(regions=[dict(id='chart',markers=probes)],masks=plan.get('masks',[]))
    visual.validate(obs,size)
    for i,box in enumerate(boxes):
        require(type(box) is list,'BAD_MARKER_BOX')
        local_ocr.region(size,box)
        require(not any(_intersects(box,p) for p in boxes[:i]),'HEADER_OVERLAP')
        require(not any(_intersects(box,p) for p in obs['masks']),'MASKED_SCOPE')
    require(side[1]==body[1] and side[3]==body[3] and top[0]==body[0] and top[2]==body[2],
            'BAND_MUST_SPAN_TABLE')
    require(body[2]>=4*shape[1] and body[3]>=4*shape[0],'BAD_GRID_SHAPE')
    return obs


def _boundaries(boxes,axis,n,per,lo,hi):
    pairs=sorted((box[axis],box[axis]+box[axis+2]) for box in boxes)
    require(len(pairs)==n*per,'MARKER_COUNT_MISMATCH')
    ranges=[]
    for i in range(n):
        group=pairs[i*per:(i+1)*per]
        centers=[a+b for a,b in group]
        require(max(centers)-min(centers)<=min(12,min(b-a for a,b in group)),
                'MARKERS_MISALIGNED')
        ranges.append((min(a for a,_ in group),max(b for _,b in group)))
    borders=[lo]
    for (_,end),(start,_) in zip(ranges,ranges[1:]):
        require(start-end>=2,'MARKERS_TOO_CLOSE')
        borders.append((start+end)//2)
    return borders+[hi]


def locate(image,plan):
    observation=validate(plan,image.size)
    marks=visual.analyze(image,observation)['regions'][0]['markers']
    require(all(m['status']=='complete' and not m['overlapping'] for m in marks),'UNCERTAIN_MARKERS')
    boxes=[b for m in marks for b in m['boxes']]
    nr,nc=plan['shape']
    a,b,w,h=plan['body']
    x=_boundaries(boxes,0,nc,nr,a,a+w)
    y=_boundaries(boxes,1,nr,nc,b,b+h)
    from markers import place
    grid=place(dict(x=x,y=y),marks,0,0,[],lambda:None)
    require(grid['status']=='classified','REVIEW_MARKER_GRID')
    rx,_,rw,_=plan['row_band']
    _,cy,_,ch=plan['column_band']
    return dict(x=x,y=y,
                columns=[dict(box=[l,cy,r-l,ch]) for l,r in zip(x,x[1:])],
                rows=[dict(box=[rx,t,rw,d-t]) for t,d in zip(y,y[1:])],
                legend=[dict(s) for s in plan['legend']])


def _readings(image,boxes,lang,scale):
    """Use three distinct, inward-only crops. Never read a neighboring label."""
    result=[]
    for dx,dy in ((0,0),(2,0),(1,1)):
        jobs=[]
        for left,top,w,h in boxes:
            require(w>=12 and h>=10,'LABEL_BOX_TOO_SMALL')
            jobs.append((image,[left+dx,top+dy,w-2*dx,h-2*dy],scale))
        lines=ocr_batch.read(jobs,lang)
        require(len(lines)==len(boxes),'OCR_RESPONSE_INVALID')
        values=[]
        for (_,box,_),entries in zip(jobs,lines):
            s=entries[0]['text'] if len(entries)==1 else ''
            text=evidence.label(s,128,True)
            values.append((text,box))
        result.append(values)
    return list(zip(*result))


def propose(data,kind,plan,values=False):
    validate(plan)
    digest=sha256(data).hexdigest()
    require(digest==plan.get('source_sha256',digest),'SOURCE_CHANGED')
    image=image_from_bytes(data,kind)
    selector=locate(image,plan)
    selector.update(source_sha256=digest,header_check=dict(lang=plan['lang'],scale=plan['scale']),
                    masks=plan.get('masks',[]))
    items=[(k,i,entry) for k in ('columns','rows','legend') for i,entry in enumerate(selector[k],1)]
    # Check geometry and total work with distinct temporary identifiers before OCR.
    for k,i,item in items:item['text']=k+str(i)
    _geometry(selector,image.size)
    answers=_readings(image,[item['box'] for _,_,item in items],plan['lang'],plan['scale'])
    review=[]
    unresolved=False
    for (section,index,item),attempts in zip(items,answers):
        votes=Counter(text for text,_ in attempts if text)
        winner=next((key for key,count in votes.items() if count>=2),None)
        if not winner or votes[winner]<3:
            reason='no_agreement' if not winner else 'conflict' if len(votes)>1 else 'partial'
            note=dict(section=section,index=index,box=item['box'],reason=reason)
            if values:note['candidates']=list(votes)
            review.append(note)
        if winner:
            item.update(text=winner,box=next(box for text,box in attempts if text==winner))
        else:unresolved=True
    summary=dict(source_sha256=digest,shape=plan['shape'],checked_labels=len(items),review=review,
                 x=selector['x'],y=selector['y'],status='unresolved' if unresolved else 'draft',
                 saved=False,approved=False)
    if unresolved:return summary,None
    _geometry(selector,image.size)
    if values:summary['selection']=selector
    return summary,selector


def run(path,plan,destination=None,*,values=False):
    validate(plan)
    if destination is not None:
        require(Path(destination).suffix.lower()=='.json','JSON_DESTINATION')
        checked_path(destination,destination=True)
    data=read_local(path,FORMATS)
    result,selector=propose(data,Path(path).suffix.lower(),plan,values)
    if destination is not None and selector:
        require(read_local(path,FORMATS)==data,'SOURCE_CHANGED')
        target=checked_path(destination,destination=True)
        content=encode(selector)+b'\n'
        with target.open('xb') as f:f.write(content)
        require(read_local(target,{'.json'},256*1024)==content,'DRAFT_CHECK_FAILED')
        result['saved']=True
    return result


def bind(request,mappings):
    """Only explicit CLI pairs may provide a selector. No path is read from a plan."""
    if not mappings:return request
    require(type(request) is dict and type(request.get('sources')) is list and
            2<=len(request['sources'])<=8 and len(mappings)<=8 and
            all(type(item) is dict for item in request['sources']),'BAD_MAPPING')
    wanted=[entry.get('id') for entry in request['sources'] if entry.get('layout')=='matrix' and
            entry.get('select')=={'mapping':'external'}]
    ids=[k for k,_ in mappings]
    require(len(ids)==len(set(ids)) and all(type(k) is str and evidence.ID.fullmatch(k) for k in wanted)
            and sorted(wanted)==sorted(ids),'MAPPING_SCOPE_MISMATCH')
    parsed={}
    for key,path in mappings:
        values=decode(read_local(path,{'.json'},256*1024))
        _geometry(values)
        require(values['header_check']!='reviewed','MAP_REQUIRES_OCR')
        parsed[key]=values
    result=[]
    for source in request['sources']:
        if source.get('select')=={'mapping':'external'}:
            require(source.get('layout')=='matrix' and source.get('id') in parsed,'MAPPING_SCOPE_MISMATCH')
            result.append(source|dict(select=parsed[source['id']]))
        else:result.append(source)
    return request|dict(sources=result)

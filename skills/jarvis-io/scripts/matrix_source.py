"""Recover (row label, column label, value) observations from a checked cross-tab."""
from __future__ import annotations

from hashlib import sha256
import re

import evidence
from local_files import require
from picture import FORMATS,image_from_bytes
import table_source
import visual
import local_ocr
import ocr_batch


def _axis(text):
    return evidence.label(text,128)


def _labels(values):
    out=[_axis(v) for v in values]
    require(len(set(out))==len(out),'DUPLICATE_MATRIX_HEADING')
    return out


def _intersects(a,b):
    x,y,w,h=a
    l,t,u,v=b
    return x<l+u and l<x+w and y<t+v and t<y+h


def _geometry(plan,size=(65536,65536)):
    evidence.schema(plan,('source_sha256','header_check','x','y','legend','columns','rows'),('masks',))
    require(type(plan['source_sha256']) is str and re.fullmatch('[a-f0-9]{64}',plan['source_sha256']),
            'BAD_SOURCE_HASH')
    check=plan['header_check']
    if check!='reviewed':
        evidence.schema(check,('lang','scale'))
        require(type(check['lang']) is str and re.fullmatch('[a-zA-Z0-9-]{2,35}',check['lang'])
                and type(check['scale']) is int and 1<=check['scale']<=3,'BAD_HEADER_OCR')
    x,y=plan['x'],plan['y']
    for seq,n,limit in ((x,25,size[0]),(y,49,size[1])):
        require(type(seq) is list and 2<=len(seq)<=n and all(type(v) is int and 0<=v<=limit for v in seq)
                and all(j-i>=4 for i,j in zip(seq,seq[1:])),'BAD_MARKER_GRID')
    rect=[x[0],y[0],x[-1]-x[0],y[-1]-y[0]]
    require(type(plan['legend']) is list and 1<=len(plan['legend'])<=12,'BAD_LEGEND')
    probes=[]
    sample_boxes=[]
    matchers=[]
    labels={}
    for group,count in (('columns',len(x)-1),('rows',len(y)-1),('legend',len(plan['legend']))):
        entries=plan[group]
        require(type(entries) is list and len(entries)==count,'BAD_MATRIX_HEADINGS')
        for i,entry in enumerate(entries):
            evidence.schema(entry,('text','box','sample') if group=='legend' else ('text','box'))
            a,t,r,b=local_ocr.region(size,entry['box'])
            require(entry['box'] and not _intersects(entry['box'],rect),'HEADER_IN_DATA')
            if group=='columns':require(x[i]<=a<r<=x[i+1],'HEADER_OUTSIDE_COLUMN')
            if group=='rows':require(y[i]<=t<b<=y[i+1],'HEADER_OUTSIDE_ROW')
            probes.append((_axis(entry['text']),entry['box']))
            if group!='legend':continue
            sample=entry['sample']
            require(type(sample) is list,'BAD_MARKER_BOX')
            l,u,m,v=local_ocr.region(size,sample)
            require((u<b and t<v and max(a-m,l-r)<=64) or (l<r and a<m and max(t-v,u-b)<=64),
                    'LEGEND_LABEL_TOO_FAR')
            key='s'+str(i)
            matchers.append(dict(id=key,sample=sample,within=rect))
            sample_boxes.append(sample)
            labels[key]=_axis(entry['text'])
        _labels([s['text'] for s in entries])
    observation=dict(regions=[dict(id='data',markers=matchers,marker_grid={'x':x,'y':y})],
                     masks=plan.get('masks',[]))
    visual.validate(observation,size)
    boxes=sample_boxes+[box for _,box in probes]
    for i,box in enumerate(boxes):
        require(not any(_intersects(box,other) for other in boxes[:i]),'HEADER_OVERLAP')
        require(not any(_intersects(box,mask) for mask in observation['masks']),'MASKED_HEADER')
    if check!='reviewed':
        scale=check['scale']
        require(all(max(box[2:])*scale<=10000 for _,box in probes) and
                sum(box[2]*box[3]*scale**2 for _,box in probes)<=visual.MAX_PIXELS,
                'OCR_BUDGET_EXCEEDED')
    return observation,probes,labels


def validate(request,source,kind):
    require(source.get('layout')=='matrix' and type(request.get('dimensions')) is list and
            len(request['dimensions'])==2 and not {'keys','value','table','source_rows'}.intersection(source),
            'BAD_MATRIX_LAYOUT')
    names=_labels(request['dimensions'])
    require(_axis(request['measure']) not in names,'DUPLICATE_MATRIX_HEADING')
    plan=source['select']
    if kind in FORMATS:
        require(request.get('value_kind')=='text' and 'missing' not in source,'MARKER_TEXT_REQUIRED')
        _geometry(plan)
        return None
    rect,depth=table_source.validate(kind,plan)
    l,t,r,b=rect
    require(depth==1 and not plan.get('row_headers') and r>l and
            0 not in plan.get('percent_columns',[]) and (r-l)*(b-t)<=evidence.MAX_KEYS,
            'BAD_MATRIX_DIMENSIONS')
    if request.get('value_kind')=='text':require(not plan.get('percent_columns'),'TEXT_NO_CONVERSION')
    return rect


def _symbols(data,kind,plan):
    digest=sha256(data).hexdigest()
    require(plan['source_sha256']==digest,'SOURCE_CHANGED')
    image=image_from_bytes(data,kind)
    options,probes,legend=_geometry(plan,image.size)
    check=plan['header_check']
    if check!='reviewed':
        results=ocr_batch.read([(image,box,check['scale']) for _,box in probes],check['lang'])
        require(len(results)==len(probes),'IMAGE_HEADER_MISMATCH')
        for (label,_),lines in zip(probes,results):
            require(len(lines)==1 and evidence.label(lines[0]['text'],160)==label,'IMAGE_HEADER_MISMATCH')
    status=visual.analyze(image,options)['regions'][0]['marker_grid']
    require(status['status']=='classified' and not status['approximate'],'REVIEW_MARKER_GRID')
    rows=_labels([s['text'] for s in plan['rows']])
    cols=_labels([s['text'] for s in plan['columns']])
    matrix=[[legend[key] for key in line] for line in status['values']]
    verified=check!='reviewed'
    locator=f'기호 표 {len(rows)}행 {len(cols)}열, 범례와 머리글 {len(probes)}개 '+('OCR 대조' if verified else '지정 문구')
    meta=dict(format='image',sha256=digest,first_row=1,formula_count=0,
              matrix=dict(rows=len(rows),columns=len(cols),first_column=1,x=status['x'],y=status['y'],
                          masks=plan.get('masks',[]),header_check='ocr' if verified else 'reviewed'))
    return rows,cols,matrix,dict(local=meta,locator=locator)


def _document(data,kind,plan,rect,heading,text):
    l,t,r,b=rect
    selected=table_source.inspect(data,kind,plan,text_columns=range(r-l+1) if text else (0,))
    original=selected['table']
    require(not original['spans'] and all(len(c)==1 for c in original['columns']),'AMBIGUOUS_MATRIX')
    require(_axis(original['columns'][0][0])==heading,'HEADER_CHANGED')
    cols=_labels([v[0] for v in original['columns'][1:]])
    rows=_labels([v['values'][0] for v in original['data']])
    matrix=[v['values'][1:] for v in original['data']]
    meta=selected['local']|dict(first_row=t+1,matrix=dict(rows=len(rows),columns=len(cols),first_column=l+1))
    return rows,cols,matrix,dict(local=meta,locator=selected['locator'])


def unpack(request,source,kind,data):
    rect=validate(request,source,kind)
    headers=_labels(request['dimensions']+[request['measure']])
    plan=source['select']
    if kind in FORMATS:
        rows,cols,matrix,out=_symbols(data,kind,plan)
    else:
        rows,cols,matrix,out=_document(data,kind,plan,rect,headers[0],request.get('value_kind')=='text')
    require(len(rows)==len(matrix) and all(len(line)==len(cols) for line in matrix),'BAD_MATRIX_SHAPE')
    values=[[row,col,matrix[i][j]] for i,row in enumerate(rows) for j,col in enumerate(cols)]
    selectors=[dict(index=i,path=[v]) for i,v in enumerate(headers)]
    out.update(table=dict(headers=headers,rows=values),keys=selectors[:2],value=selectors[2])
    return out

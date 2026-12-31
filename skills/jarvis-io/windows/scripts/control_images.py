"""Cropped, opt-in intermediate observations. No coordinates from the caller and no disk writes."""
from __future__ import annotations
import time

from controls import _contains
from window_frame import informative,require
import native
import semantic_controls

LIMIT=6*1024*1024


def resolve(request,goals,targets):
    require(type(request) is list and 1<=len(request)<=3 and
            all(type(key) is str and key in goals and targets[key]['role'] in
                ('tab_item','checkbox','radio','button') for key in request) and
            len(set(request))==len(request),'CHECK_INTERMEDIATE_PREVIEW')
    return tuple(request)


def capture(driver,screen,stage,requested):
    w=driver.win
    b=driver.current()
    require(not driver.read_only_end,'FINAL_READ_ONLY')
    activity=w.activity()
    left,top,_,_=b.target.bounds
    expected={}
    specs={}
    rectangles=[]
    for key in requested:
        info=screen.get(key)
        require(info and info['role']==driver.targets[key]['role'] and info['state']!='unknown',
                'INTERMEDIATE_CONTROL_CHANGED')
        x,y,width,height=info['box']
        require(min(width,height)>=5 and width*height<=180000 and
                _contains(b.client,(x+left,y+top,x+width+left,y+height+top)),'CONTROL_PREVIEW_TOO_LARGE')
        expected[key]=info
        specs[key]=driver.targets[key]
        rectangles.append((x,y,x+width,y+height))
    x,y=min(v[0] for v in rectangles),min(v[1] for v in rectangles)
    r,d=max(v[2] for v in rectangles),max(v[3] for v in rectangles)
    require((r-x)*(d-y)<=1600000,'CONTROL_PREVIEW_TOO_LARGE')
    def check():
        require(driver.current()==b,'TARGET_CHANGED')
        require(w.activity()==activity,'USER_ACTIVE')
        require(semantic_controls.refresh(w,b,specs,expected)==expected,'INTERMEDIATE_CONTROL_CHANGED')
    def read():
        frame=native.stable_frame(w,b,(x,y,r,d))
        return [frame.crop(rect) for rect in rectangles]
    # Selected-state decoration may lag the accessible property. Observe a
    # stable pair of real crops. Never send an input or alter the pixels here.
    check()
    previous=read()
    for attempt in range(3):
        time.sleep(.024)
        check()
        current=read()
        if all(native.framehash(first)==native.framehash(second) for first,second in zip(previous,current)):
            check()
            require(all(informative(im) for im in current),'UNRENDERED_TARGET')
            return [dict(id=stage+'.'+key,png=native.details(im,{'preview':True})['png'])
                    for key,im in zip(requested,current)]
        previous=current
    raise ValueError('INTERMEDIATE_IMAGE_CHANGED')


def collect(driver,model,screen,start,end,prior=0):
    saved=[]
    total=prior
    for idx in range(start,end):
        stage,_=model.via[idx]
        if stage not in model.previews:continue
        items=capture(driver,screen,stage,model.previews[stage])
        total+=sum(len(row['png']) for row in items)
        require(total<=LIMIT,'IMAGE_TOO_LARGE')
        saved.extend(items)
    return saved

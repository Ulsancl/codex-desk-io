"""Discover visible tools in a small area of one approved window. No action handles are returned."""
from __future__ import annotations
import ctypes as c
from ctypes import wintypes as t
import re
import time
import unicodedata

from controls import _contains,_hit
from interaction import check,indicate
from local_ocr import region
from semantic_controls import query,state
from uia_point import Automation,V,PV,_invoke
from window_frame import api,require,PROFILES
import native

ROLES=('button','checkbox','radio','tab_item')
TABS=('word','excel','powerpoint')
MAX_HITS=18
MAX_PX=1600000


def validate(args):
    require(type(args) is dict and {'app','hwnd','roles'}<=args.keys()<=
            {'app','hwnd','document','folder','roles','within','band','labels','preview','ocr','lang'},
            'CHECK_DISCOVERY_FIELDS')
    app=args['app']
    require(type(app) is str and app in PROFILES and 'click' in PROFILES[app].actions,
            'ACTION_UNAVAILABLE_FOR_APP')
    require(type(args['hwnd']) is int and 0<args['hwnd']<=0xffffffff,'EXACT_DOCUMENT_REQUIRED')
    target={k:args[k] for k in ('app','document','folder') if k in args}
    native.parse(dict(op='locate',**target),False)
    roles=args['roles']
    require(type(roles) is list and 1<=len(roles)<=len(ROLES) and
            all(type(x) is str and x in ROLES for x in roles) and len(set(roles))==len(roles),'CHECK_CONTROL_ROLE')
    require(('within' in args)!=('band' in args) and
            ('band' not in args or args['band']=='top'),'SELECT_CONTROL_AREA')
    if 'within' in args:
        require(type(args['within']) is list,'BAD_REGION')
        region((65536,65536),args['within'])
    if 'tab_item' in roles:
        require(app in TABS and args.get('band')=='top','ONLY_OFFICE_RIBBON_TABS')
    for flag in ('labels','preview','ocr'):
        require(type(args.get(flag,False)) is bool,'BAD_ARGUMENT')
    require(not (args.get('ocr') or args.get('preview')) or args.get('labels'),'LABELS_REQUIRED_FOR_COMPARISON')
    if 'lang' in args:
        require(args.get('ocr') and type(args['lang']) is str and
                re.fullmatch('[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8}){0,2}',args['lang']),'BAD_OCR_LANG')
    return target


def area(b,args):
    x,y,r,bottom=b.target.bounds
    left,top,right,low=b.client
    if 'within' in args:
        a,t,c,z=region((r-x,bottom-y),args['within'])
        rect=(a+x,t+y,c+x,z+y)
    else:
        width=min(right,r)-max(left,x)
        height=min(low,bottom)-max(top,y)
        require(width>0 and height>0,'BAD_REGION')
        a,t=max(left,x),max(top,y)
        rect=(a,t,a+width,t+min(height//4,max(60,round(140*b.dpi/96))))
    require(_contains(b.client,rect) and _contains(b.target.bounds,rect),'OUTSIDE_CLIENT')
    size=(rect[2]-rect[0])*(rect[3]-rect[1])
    require(0<size<=min(MAX_PX,(right-left)*(low-top)//2),'REDUCE_CONTROL_AREA')
    return rect


def safe_label(value):
    if type(value) is not str or not 1<=len(value)<=64 or value!=value.strip():return False
    if any(unicodedata.category(x) in ('Cc','Cf','Cs','Zl','Zp') for x in value):return False
    # A control label can contain a document title, host or account. Omit
    # likely identifiers entirely, even when labels were requested.
    if re.search(r'[@\\/:]|[0-9]{6}|(?:^|\S)\.[a-z0-9]{1,9}(?:$|\s)',value,re.I):return False
    return True


def caption(client,item,info,*,allow_text=False):
    require((info.role in ROLES or allow_text and info.role=='text') and
            client.refresh(item,info.pid)==info,'CONTROL_CHANGED')
    value=V()
    try:
        _invoke(item,23,(PV,),c.byref(value))
        if not value.value:return None
        n=api(client.automation,'SysStringLen',c.c_uint,V)(value)
        if not 1<=n<=64:return None
        text=c.wstring_at(value,n)
    finally:
        if value.value:api(client.automation,'SysFreeString',None,V)(value)
    require(client.refresh(item,info.pid)==info,'CONTROL_CHANGED')
    return text if safe_label(text) else None


def _crop(box):
    x,y,w,h=box
    return x,y,x+w,y+h


def discover(win,b,args,*,provider=Automation,find=query,read_label=caption,read_state=state,remember=None,
             scene=None):
    target=b.target
    owner=b.calculator_content[1] if b.calculator_content else target.pid
    allowed=area(b,args) if scene is None else scene.area(b)
    x0,y0,_,_=target.bounds
    expose=args.get('labels',False)
    need_pixels=args.get('ocr',False) or args.get('preview',False)
    deadline=time.monotonic()+7
    def valid():
        check(win)
        require(time.monotonic()<deadline,'CONTROL_TIMEOUT')
        require(win.active()==target.hwnd and win.binding(target.hwnd,target.app,target.title_digest)==b,
                'TARGET_CHANGED')
    valid()
    indicate(win,b,'observe')
    rows=[]
    from ribbon_scope import select
    host=select(win,b,allowed,args['roles'])
    with provider() as client,find(client,host.hwnd if host else target.hwnd,owner,None,roles=args['roles']) as hits:
        valid()
        if host:host.check(win,b)
        eligible=[]
        for item in hits:
            check(win)
            info=client.read(item,owner)
            require(info.pid==owner and info.role in args['roles'],'CONTROL_OWNER_CHANGED')
            if not _contains(allowed,info.bounds):continue
            if info.native_hwnd:
                require(win.visible(info.native_hwnd) and win.root(info.native_hwnd,2)==target.hwnd,
                        'CONTROL_CHANGED')
            l,t0,r,d=info.bounds
            if min(r-l,d-t0)<5 or (r-l)*(d-t0)>160000:continue
            eligible.append((item,info))
        require(len(eligible)<=MAX_HITS,'REDUCE_CONTROL_AREA')
        live=[]
        for item,info in eligible:
            l,t0,r,d=info.bounds
            x,y=(l+r)//2,(t0+d)//2
            valid()
            child=_hit(win,b,x,y)
            if host:host.hit(child)
            with client.element(x,y) as hit:
                observed=client.read(hit,owner)
                if observed!=info:continue
                if scene is None and (not info.enabled or not win.enabled(child)):continue
                name=read_label(client,hit,info) if expose and info.role!='image' else None
                if child!=_hit(win,b,x,y):raise ValueError('HIT_CHANGED')
                row=dict(role=info.role,box=[l-x0,t0-y0,r-l,d-t0],
                         enabled=bool(info.enabled and win.enabled(child)),state=read_state(client,item,info))
                if scene is not None:
                    row['hit']=child
                    row['native_handle']=info.native_hwnd
                if name:row['label']=name
                live.append((row,info,child))
        live.sort(key=lambda v:(v[0]['box'][1],v[0]['box'][0],v[0]['role']))
        safe=[]
        for n,(row,info,child) in enumerate(live,1):
            row['id']='control'+str(n)
            rows.append(row)
            if 'label' in row:
                row['unique_in_area']=sum(1 for p,_,_ in live if p['role']==row['role'] and
                                         p.get('label')==row['label'])==1
                safe.append(row)
        images=[]
        if scene is not None:
            valid()
            scene.capture(win,b,allowed,rows)
        elif need_pixels and safe:
            valid()
            box=(allowed[0]-x0,allowed[1]-y0,allowed[2]-x0,allowed[3]-y0)
            frame=native.stable_frame(win,b,box)
            for row in safe:
                images.append(frame.crop(_crop(row['box'])))
            if args.get('ocr'):
                from control_ocr import compare
                compare(safe,images,args.get('lang'))
        # Re-read the current provider identity after screen or OCR work. A changed
        # element can never leave stale labels paired with a new image.
        for row,info,child in live:
            l,t0,r,d=info.bounds
            x,y=(l+r)//2,(t0+d)//2
            valid()
            require(_hit(win,b,x,y)==child and
                    bool(info.enabled and win.enabled(child))==row['enabled'],'HIT_CHANGED')
            with client.element(x,y) as hit:
                require(client.read(hit,owner)==info,'CONTROL_CHANGED')
                if row.get('label'):
                    require(read_label(client,hit,info)==row['label'],'CONTROL_CHANGED')
                require(read_state(client,hit,info,current=True)==row['state'],'CONTROL_STATE_CHANGED')
        valid()
    output=dict(status='observed',read_only=True,input_ready=False,controls=rows,
                search_root='ribbon' if host else 'window',
                area=[allowed[0]-x0,allowed[1]-y0,allowed[2]-allowed[0],allowed[3]-allowed[1]],
                labels_returned=len(safe),images_read=len(images),linked=0)
    if args.get('ocr') and safe and remember:
        from control_reference import Scope
        scope=Scope.collect(win,b,output['area'],safe,images)
        if scope.marks:
            remember(scope)
            output['linked']=len(scope.marks)
    if args.get('preview') and safe:
        payloads=[native.details(img,dict(preview=True))['png'] for img in images]
        require(sum(map(len,payloads))<=6*1024*1024,'IMAGE_TOO_LARGE')
        output.update(previews=[dict(id=row['id'],png=raw) for row,raw in zip(safe,payloads)],
                      preview_ids=[v['id'] for v in safe])
    valid()
    if host:host.check(win,b)
    return output


def run(win,args,remember=None):
    target=validate(args)
    chosen=native.locate(win,dict(op='locate',**target))
    h=args['hwnd']
    require(chosen['hwnd']==h and chosen['foreground'],'TARGET_NOT_FOREGROUND')
    title=None
    if target['app']!='calculator':
        _,title=native.named_target(win,target['app'],target['document'],h,target.get('folder'))
    b=native.exact_binding(win,h,target['app'],title)
    return discover(win,b,args,remember=remember)

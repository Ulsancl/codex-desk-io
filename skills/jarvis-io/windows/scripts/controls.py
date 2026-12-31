"""Scoped, non-interactive inspection of user-selected points in a named window."""
from __future__ import annotations

import re
import time
import unicodedata

from interaction import check,indicate
from local_ocr import region
from uia_point import Automation,LABEL_ROLES,ROLES
from window_frame import require


def validate(items,size=(65536,65536),*,semantic=False):
    require(type(items) is list and 1<=len(items)<=8,'BAD_CONTROL_COUNT')
    seen=set()
    for item in items:
        require(type(item) is dict and {'id','point'}<=item.keys()<=
                {'id','point','within','role','name_is'},'BAD_CONTROL_FIELDS')
        key=item['id']
        require(type(key) is str and re.fullmatch('[a-zA-Z][a-zA-Z0-9_-]{0,39}',key) and key not in seen,
                'BAD_CONTROL_ID')
        seen.add(key)
        if 'within' in item:require(type(item['within']) is list,'BAD_REGION')
        l,t,r,b=region(size,item.get('within'))
        point=item['point']
        require(type(point) is list and len(point)==2 and all(type(z) is int for z in point) and
                l<=point[0]<r and t<=point[1]<b,'BAD_CONTROL_POINT')
        if 'role' in item:require(item['role'] in ROLES.values(),'BAD_CONTROL_ROLE')
        if 'name_is' in item:
            q=item['name_is']
            require((item.get('role') in LABEL_ROLES or semantic and item.get('role')=='tab_item')
                    and type(q) is str and q.strip() and
                    len(q)<=128 and not any(unicodedata.category(c) in ('Cc','Cf','Cs','Zl','Zp') for c in q),
                    'CHECK_CONTROL_NAME_SCOPE')


def _inside(rect,x,y):
    l,t,r,b=rect
    return l<=x<r and t<=y<b


def _contains(parent,child):
    l,t,r,b=parent
    return l<=child[0]<child[2]<=r and t<=child[1]<child[3]<=b


def click_spec(guard,size=(65536,65536),*,semantic=False):
    """A label comparison, not a UIA action. Accept only a fully bounded client button."""
    require(type(guard) is dict and set(guard)=={'role','point','box','name_is'} and
            type(guard['role']) is str and (guard['role'] in LABEL_ROLES or
            semantic and guard['role']=='tab_item'),'BAD_CLICK_GUARD')
    item=dict(id='expected',role=guard['role'],point=guard['point'],
              within=guard['box'],name_is=guard['name_is'])
    validate([item],size,semantic=semantic)
    require(guard['name_is']==guard['name_is'].strip(),'BAD_CLICK_GUARD')
    return item


def confirm_click(win,binding,guard,*,semantic=False):
    l,t,r,b=binding.target.bounds
    item=click_spec(guard,(r-l,b-t),semantic=semantic)
    x,y,w,h=guard['box']
    require(_contains(binding.client,(l+x,t+y,l+x+w,t+y+h)),'OUTSIDE_CLIENT')
    px,py=guard['point']
    hit=_hit(win,binding,l+px,t+py)
    require(win.enabled(hit),'CONTROL_GUARD_FAILED')
    extra={'semantic':True} if semantic and item['role']=='tab_item' else {}
    record=inspect(win,binding,[item],**extra)['controls'][0]
    require(record.get('status')=='observed' and record.get('box')==guard['box'] and
            record.get('name_matches') is True and record.get('role_matches') is True and
            record.get('enabled') is True,'CONTROL_GUARD_FAILED')
    require(_hit(win,binding,l+px,t+py)==hit and win.enabled(hit),'HIT_CHANGED')
    return hit


def _hit(win,binding,x,y):
    from ctypes.wintypes import POINT
    require(_inside(binding.client,x,y),'OUTSIDE_CLIENT')
    child=win.hit(POINT(x,y))
    require(child and win.root(child,2)==binding.target.hwnd,'OCCLUDED')
    if binding.calculator_content:
        require(binding.target.app=='calculator' and binding.target.kind=='ApplicationFrameWindow' and
                binding.calculator_content[0]==binding.focus==child,'CONTROL_OWNER_CHANGED')
    return child


def inspect(win,binding,items,*,provider=Automation,semantic=False):
    """No names or values in the result. No approval token is created."""
    target=binding.target
    x0,y0,r,b=target.bounds
    size=r-x0,b-y0
    validate(items,size,semantic=semantic)
    deadline=time.monotonic()+5
    def fresh():
        check(win)
        require(time.monotonic()<=deadline,'CONTROL_TIMEOUT')
        require(win.active()==target.hwnd,'FOREGROUND_CHANGED')
        require(win.binding(target.hwnd,target.app,target.title_digest)==binding,'TARGET_CHANGED')
    fresh()
    indicate(win,binding,'observe')
    results=[]
    points=[]
    try:
        with provider() as client:
            for item in items:
                fresh()
                dx,dy=item['point']
                x,y=dx+x0,dy+y0
                child=_hit(win,binding,x,y)
                points.append((x,y,child))
                with client.element(x,y) as element:
                    check(win)
                    owner=binding.calculator_content[1] if binding.calculator_content else target.pid
                    info=client.read(element,owner)
                    require(info.pid==owner,'CONTROL_OWNER_CHANGED')
                    if info.native_hwnd:
                        if binding.calculator_content:require(info.native_hwnd==child,'CONTROL_OWNER_CHANGED')
                        require(win.visible(info.native_hwnd) and win.root(info.native_hwnd,2)==target.hwnd,
                                'CONTROL_CHANGED')
                    require(_inside(info.bounds,x,y),'CONTROL_CHANGED')
                    box=(info.bounds[0]-x0,info.bounds[1]-y0,info.bounds[2]-x0,info.bounds[3]-y0)
                    allowed=region(size,item.get('within'))
                    result={'id':item['id']}
                    if not _contains(allowed,box):
                        result.update(status='outside_scope')
                    else:
                        result.update(status='observed',role=info.role,enabled=info.enabled,
                                      focused=info.focused,box=[box[0],box[1],box[2]-box[0],box[3]-box[1]])
                        if 'role' in item:result['role_matches']=item['role']==info.role
                        if 'name_is' in item:
                            if result['role_matches'] and (info.role in LABEL_ROLES or semantic and info.role=='tab_item'):
                                fresh()
                                require(_hit(win,binding,x,y)==child,'HIT_CHANGED')
                                extra={'allow_tab':True} if semantic and info.role=='tab_item' else {}
                                result['name_matches']=client.matches(element,info,item['name_is'],**extra)
                            else:result['name_matches']=None
                    results.append(result)
            fresh()
            for x,y,child in points:require(_hit(win,binding,x,y)==child,'HIT_CHANGED')
            fresh()
    except OSError:
        raise ValueError('UIA_UNAVAILABLE') from None
    return dict(read_only=True,controls=results,size=list(size),input_ready=False,captured=False)

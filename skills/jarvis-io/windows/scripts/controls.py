"""Scoped, non-interactive inspection of user-selected points in a named window."""
from __future__ import annotations

import re
import time
import unicodedata

from interaction import check,indicate
from local_ocr import region
from uia_point import Automation,LABEL_ROLES,ROLES
from window_frame import require


def validate(items,size=(65536,65536)):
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
            require(item.get('role') in LABEL_ROLES and type(q) is str and q.strip() and
                    len(q)<=128 and not any(unicodedata.category(c) in ('Cc','Cf','Cs','Zl','Zp') for c in q),
                    'CHECK_CONTROL_NAME_SCOPE')


def _inside(rect,x,y):
    l,t,r,b=rect
    return l<=x<r and t<=y<b


def _contains(parent,child):
    l,t,r,b=parent
    return l<=child[0]<child[2]<=r and t<=child[1]<child[3]<=b


def _hit(win,binding,x,y):
    from ctypes.wintypes import POINT
    require(_inside(binding.client,x,y),'OUTSIDE_CLIENT')
    child=win.hit(POINT(x,y))
    require(child and win.root(child,2)==binding.target.hwnd,'OCCLUDED')
    return child


def inspect(win,binding,items,*,provider=Automation):
    """No names or values in the result. No approval token is created."""
    target=binding.target
    x0,y0,r,b=target.bounds
    size=r-x0,b-y0
    validate(items,size)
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
                    info=client.read(element,target.pid)
                    require(info.pid==target.pid,'CONTROL_OWNER_CHANGED')
                    if info.native_hwnd:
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
                            if info.role in LABEL_ROLES and result['role_matches']:
                                fresh()
                                require(_hit(win,binding,x,y)==child,'HIT_CHANGED')
                                result['name_matches']=client.matches(element,info,item['name_is'])
                            else:result['name_matches']=None
                    results.append(result)
            fresh()
            for x,y,child in points:require(_hit(win,binding,x,y)==child,'HIT_CHANGED')
            fresh()
    except OSError:
        raise ValueError('UIA_UNAVAILABLE') from None
    return dict(read_only=True,controls=results,size=list(size),input_ready=False,captured=False)

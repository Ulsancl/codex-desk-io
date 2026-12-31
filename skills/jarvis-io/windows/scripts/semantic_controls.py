"""Exact, target-local UI Automation search. A read gives no authority to invoke a control."""
from __future__ import annotations
from contextlib import contextmanager
from ctypes import wintypes as t
import ctypes as c
import time

from controls import _contains,_hit
from interaction import check
from office_window import _Variant
from uia_point import Automation,V,PV,_invoke,_release,ROLES
from window_frame import api,require

KINDS={name:value for value,name in ROLES.items() if name in ('button','checkbox','radio','tab_item','text')}
SELECTED=30079
TOGGLE=30086


def label(client,element):
    # Only elements already matched by exact name AND control type reach this method.
    name=V()
    try:
        _invoke(element,55,(PV,),c.byref(name))
        require(name.value,'CONTROL_NAME_UNAVAILABLE')
        n=api(client.automation,'SysStringLen',c.c_uint,V)(name)
        require(0<n<=128,'CONTROL_NAME_UNAVAILABLE')
        return c.wstring_at(name,n)
    finally:
        if name.value:api(client.automation,'SysFreeString',None,V)(name)


def state(client,element,info,*,current=False):
    if info.role=='button':return 'enabled' if info.enabled else 'disabled'
    if info.role in ('text','image'):return 'shown'
    prop=TOGGLE if info.role=='checkbox' else SELECTED
    result=_Variant()
    try:
        _invoke(element,11 if current else 13,(c.c_int,t.BOOL,c.POINTER(_Variant)),prop,True,c.byref(result))
        if prop==TOGGLE:
            if result.vt!=3 or result.value.number not in (0,1):return 'unknown'
            return 'on' if result.value.number else 'off'
        if result.vt!=11 or result.value.word not in (0,-1):return 'unknown'
        return 'selected' if result.value.word else 'clear'
    finally:api(client.automation,'VariantClear',c.c_long,c.POINTER(_Variant))(c.byref(result))


@contextmanager
def query(client,hwnd,pid,selectors,*,roles=None):
    # Use only fixed SDK operations. Cache scoped properties in a single provider query.
    handles=[]
    def output(obj,index,params,*args):
        ptr=V()
        handles.append(ptr)
        _invoke(obj,index,(*params,PV),*args,c.byref(ptr))
        require(ptr.value,'UIA_UNAVAILABLE')
        return ptr
    def equal(key,value):
        var=_Variant()
        try:
            if type(value) is bool:
                var.vt=11
                var.value.word=-1 if value else 0
            elif type(value) is int:
                var.vt=3
                var.value.number=value
            else:
                var.vt=8
                var.value.pointer=api(client.automation,'SysAllocString',V,t.LPCWSTR)(value)
                require(var.value.pointer,'UIA_UNAVAILABLE')
            return output(client.client,23,(c.c_int,_Variant),key,var)
        finally:
            api(client.automation,'VariantClear',c.c_long,c.POINTER(_Variant))(c.byref(var))
    def combine(values,op):
        while len(values)>1:
            values=[output(client.client,op,(V,V),values[i],values[i+1]) if i+1<len(values) else values[i]
                    for i in range(0,len(values),2)]
        return values[0]
    try:
        require(c.sizeof(_Variant)==24,'UIA_UNAVAILABLE')
        root=output(client.client,6,(t.HWND,),hwnd)
        cache=output(client.cache,5,())
        for prop in (SELECTED,TOGGLE):_invoke(cache,3,(c.c_int,),prop)
        if roles is not None:
            visible=KINDS|{'image':50006}
            require(selectors is None and 1<=len(roles)<=6 and
                    all(r in visible for r in roles),'CHECK_CONTROL_ROLE')
            # Role discovery caches no accessible name or value. Retrieve a
            # requested label only after checking visibility, area and hit.
            exact=[equal(30003,visible[role]) for role in roles]
        else:
            _invoke(cache,3,(c.c_int,),30005)
            by_role={}
            for v in selectors:by_role.setdefault(v['role'],[]).append(v['name_is'])
            exact=[combine([equal(30003,KINDS[role]),combine([equal(30005,value) for value in names],28)],25)
                   for role,names in by_role.items()]
        match=combine([combine(exact,28),equal(30002,pid),equal(30019,False),equal(30022,False)],25)
        hits=output(root,8,(c.c_int,V,V),4,match,cache)
        size=client._int(hits,3)
        require(0<=size<=(256 if roles is not None else 32),'TOO_MANY_MATCHES')
        yield [output(hits,4,(c.c_int,),i) for i in range(size)]
    finally:
        for ptr in reversed(handles):_release(ptr)


def search(win,b,selectors,*,provider=Automation,find=query,read_label=label,read_state=state,terminal_check=None,stats=None):
    """Keep only requested identifiers, status and geometry. Never enumerate windows or read field values."""
    start=time.monotonic()
    t0=b.target
    owner=b.calculator_content[1] if b.calculator_content else t0.pid
    specs={(v['role'],v['name_is']):v for v in selectors}
    require(0<len(specs)==len(selectors)<=12,'CHECK_TARGETS')
    matches={s['id']:[] for s in selectors}
    def valid():
        check(win)
        require(time.monotonic()-start<=4.0,'CONTROL_TIMEOUT')
        require(win.active()==t0.hwnd,'FOREGROUND_CHANGED')
        if terminal_check:terminal_check()
        else:require(win.binding(t0.hwnd,t0.app,t0.title_digest)==b,'TARGET_CHANGED')
    valid()
    x0,y0,_,_=t0.bounds
    from ribbon_scope import resolve
    host=resolve(win,b,selectors)
    if host and stats is not None:stats['ribbon_searches']=stats.get('ribbon_searches',0)+1
    try:
        with provider() as client,find(client,host.hwnd if host else t0.hwnd,owner,selectors) as hits:
            valid()
            if host:host.check(win,b)
            for element in hits:
                check(win)
                info=client.read(element,owner)
                require(info.pid==owner and info.role in KINDS,'CONTROL_OWNER_CHANGED')
                if info.native_hwnd:
                    require(win.visible(info.native_hwnd) and win.root(info.native_hwnd,2)==t0.hwnd,'CONTROL_CHANGED')
                if not _contains(b.client,info.bounds):continue
                spec=specs.get((info.role,read_label(client,element)))
                require(spec is not None,'CONTROL_CHANGED')
                l,top,r,bottom=info.bounds
                if 'within' in spec:
                    x,y,w,h=spec['within']
                    if not _contains((x+x0,y+y0,x0+x+w,y0+y+h),info.bounds):continue
                box=[l-x0,top-y0,r-l,bottom-top]
                point=[(l+r)//2-x0,(top+bottom)//2-y0]
                child=_hit(win,b,point[0]+x0,point[1]+y0)
                if host:host.hit(child)
                matches[spec['id']].append(dict(state=read_state(client,element,info),enabled=info.enabled,
                                               role=info.role,box=box,point=point))
    except OSError:raise ValueError('UIA_UNAVAILABLE') from None
    valid()
    if host:host.check(win,b)
    require(all(len(v)<=1 for v in matches.values()),'AMBIGUOUS_CONTROL')
    return {key:v[0] for key,v in matches.items() if v}


def refresh(win,b,specs,previous,*,provider=Automation,read_state=state):
    """Re-resolve all known points as a read, never as a click. No old COM objects.
    A partial mapping or any moved control requires a complete search.
    """
    if previous.keys()!=specs.keys() or any(s['role']=='text' for s in specs.values()):return None
    t0=b.target
    x0,y0,_,_=t0.bounds
    owner=b.calculator_content[1] if b.calculator_content else t0.pid
    out={}
    def valid():
        check(win)
        require(win.active()==t0.hwnd and win.binding(t0.hwnd,t0.app,t0.title_digest)==b,'TARGET_CHANGED')
    valid()
    with provider() as client:
        for prop in (SELECTED,TOGGLE):_invoke(client.cache,3,(c.c_int,),prop)
        for key,spec in specs.items():
            earlier=previous[key]
            l,top,w,h=earlier['box']
            rect=(x0+l,y0+top,x0+l+w,y0+top+h)
            if not _contains(b.client,rect):return None
            x,y=x0+l+w//2,y0+top+h//2
            valid()
            child=_hit(win,b,x,y)
            with client.element(x,y) as item:
                info=client.read(item,owner)
                require(info.pid==owner,'CONTROL_OWNER_CHANGED')
                if info.native_hwnd:
                    require(win.visible(info.native_hwnd) and win.root(info.native_hwnd,2)==t0.hwnd,
                            'CONTROL_CHANGED')
                if info.role!=spec['role'] or info.bounds!=rect:return None
                if not client.matches(item,info,spec['name_is'],allow_tab=info.role=='tab_item'):return None
                current=read_state(client,item,info)
                if current=='unknown':return None
                require(_hit(win,b,x,y)==child,'HIT_CHANGED')
                out[key]=dict(role=info.role,enabled=info.enabled,state=current,
                              box=[l,top,w,h],point=[x-x0,y-y0])
    valid()
    return out


def confirm_state(win,b,guard,expected):
    if guard['role']=='button':
        # confirm_click already verified its enabled state.
        require(expected=='enabled','CONTROL_STATE_CHANGED')
        return
    spec={'role':guard['role'],'name_is':guard['name_is']}
    result=refresh(win,b,{'action':spec},{'action':{'box':guard['box']}})
    require(result and result['action']['enabled'] and result['action']['state']==expected,
            'CONTROL_STATE_CHANGED')

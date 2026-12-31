"""One explicit, visible, empty, focused Win32 Edit. No arbitrary keys or submission."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as t
import time

from caret_guard import notepad_offset
from controls import _contains,_hit
from interaction import check
import native
from scene_window import APP
from uia_point import Automation
from window_frame import api,require

# ES_PASSWORD, ES_READONLY, ES_MULTILINE. Limit this path to ordinary
# single-line editors, both before and after the one reviewed delivery.
DISALLOWED=0x20|0x800|0x4


def _basic(w,b):
    check(w)
    t=b.target
    require(t.app==APP and b.focus_class=='edit' and b.focus!=t.hwnd and
            native.exact_binding(w,t.hwnd,t.app,t.title_digest)==b and
            w.owner(b.focus)[0]==t.pid and w.visible(b.focus) and w.enabled(b.focus) and
            not w.style(b.focus,-16)&DISALLOWED,'CHECK_EMPTY_FIELD')


def _message(w,b,number,size=0,pointer=0):
    require(number in (0x000d,0x000e),'CHECK_EMPTY_FIELD')
    _basic(w,b)
    send=api(c.WinDLL('user32',use_last_error=True),'SendMessageTimeoutW',
             t.LPARAM,t.HWND,t.UINT,t.WPARAM,t.LPARAM,t.UINT,t.UINT,c.POINTER(c.c_size_t))
    result=c.c_size_t()
    require(send(b.focus,number,size,pointer,0x22,300,c.byref(result)),'FIELD_UNAVAILABLE')
    _basic(w,b)
    return result.value


def pin(w,b,label,area):
    _basic(w,b)
    rect=t.RECT()
    require(w.bounds(b.focus,c.byref(rect)),'CHECK_EMPTY_FIELD')
    bounds=(rect.left,rect.top,rect.right,rect.bottom)
    require(_contains(b.client,bounds) and _contains(area,bounds),'OUTSIDE_CLIENT')
    x,y=(rect.left+rect.right)//2,(rect.top+rect.bottom)//2
    require(_hit(w,b,x,y)==b.focus,'HIT_CHANGED')
    with Automation() as client,client.element(x,y) as element:
        info=client.read(element,b.target.pid)
        require(info.focused and info.enabled and info.role=='edit' and info.native_hwnd==b.focus and
                info.bounds==bounds and client.matches(element,info,label,allow_field=True),
                'FIELD_LABEL_MISMATCH')
    _basic(w,b)
    require(_hit(w,b,x,y)==b.focus,'HIT_CHANGED')
    return bounds


def offer(w,b,area,rows,label):
    if b.focus_class!='edit':return
    matching=[r for r in rows if r['role']=='text' and r.get('label')==label]
    if not (len(matching)==1 and matching[0].get('rendered') and
            matching[0].get('visual_text','matched')=='matched'):return
    if len(rows)>=18:return
    _basic(w,b)
    # Never request the contents of an existing field.
    if _message(w,b,0x000e)!=0:return
    left,top,right,bottom=pin(w,b,label,area)
    require(notepad_offset(b.focus)==0 and _message(w,b,0x000e)==0,'FIELD_CHANGED')
    index=len(rows)+1
    x,y=b.target.bounds[:2]
    rows.append(dict(index=index,role='edit',label=label,enabled=True,state='empty',
                     unique_in_area=True,rendered=True,hit=b.focus,
                     box=[left-x,top-y,right-left,bottom-top]))


def verify_empty(w,b,guard):
    require(type(guard) is dict and guard.keys()=={'label','bounds'},'CHECK_EMPTY_FIELD')
    rect=guard['bounds']
    require(pin(w,b,guard['label'],rect)==rect and notepad_offset(b.focus)==0 and
            _message(w,b,0x000e)==0,'FIELD_CHANGED')


def guard_for(view,row):
    x,y=view.binding.target.bounds[:2]
    left,top,width,height=row['box']
    return dict(label=row['label'],bounds=(left+x,top+y,left+x+width,top+y+height))


def fill(view,row,text,activity):
    w,b=view.win,view.binding
    guard=guard_for(view,row)
    require(b.focus==row['hit'],'FOCUS_CHANGED')
    action={'op':'type','text':text}
    proof=dict(view.proof,activity=list(activity),empty_field=guard,entry_digest=native.digest(action))
    result,_=native.apply_once(w,proof,action,timeout=60)
    require(result.get('dispatched') is True,'UNKNOWN_ENTRY_RESULT')
    # Confirm only the submitted string. No value or digest is ever returned.
    units=len(text.encode('utf-16-le'))//2
    end=time.monotonic()+.85
    after=w.activity()
    for n in range(2):
        while True:
            require(w.activity()==after and time.monotonic()<end,'FIELD_UNCONFIRMED')
            size=_message(w,b,0x000e)
            if size==units:break
            require(n==0 and size<units,'FIELD_UNCONFIRMED')
            time.sleep(.02)
        require(pin(w,b,guard['label'],guard['bounds'])==guard['bounds'] and
                notepad_offset(b.focus)==units,'FIELD_UNCONFIRMED')
        value=c.create_unicode_buffer(units+2)
        require(_message(w,b,0x000d,units+2,c.addressof(value))==units and
                value.value==text and w.activity()==after and time.monotonic()<end,
                'FIELD_UNCONFIRMED')
        if not n:time.sleep(.025)
    return after

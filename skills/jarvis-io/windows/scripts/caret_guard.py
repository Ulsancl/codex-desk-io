"""Confirm a single insertion point without retrieving text or changing focus."""
from __future__ import annotations
import ctypes as c
from ctypes import wintypes as t
import ntpath
import math
import time

from interaction import check
from native_api import EDITORS
from office_window import OfficeWindow
from window_frame import api,require
from uia_point import Automation,Guid,PV,V,_guid,_invoke,_release


class WordWindow(OfficeWindow):
    properties=frozenset(('Hwnd','Document','FullName','ReadOnly','ProtectionType','TrackRevisions',
                          'Application','Options','Overtype','Selection','Type','Start','End','StoryType',
                          'Range','Tables','Fields','ContentControls','Count'))


def validate(guard,*,known=False):
    from native import document_name,folder_name
    require(type(guard) is dict and 'document' in guard and type(guard['document']) is str and
            set(guard)<={'document','folder','offset'},'BAD_CARET_GUARD')
    name=guard['document']
    app='word' if name.lower().endswith('.docx') else 'notepad'
    document_name(app,name)
    if app=='word':name=ntpath.join(folder_name('hwp',guard.get('folder')),name)
    else:require('folder' not in guard,'UNEXPECTED_FOLDER')
    if known or 'offset' in guard:
        value=guard.get('offset')
        require(type(value) is int and 0<=value<0x7fffffff,'BAD_CARET_OFFSET')
    return app,name


def _single(start,end):
    require(type(start) is int and type(end) is int and 0<=start<=end<0x7fffffff,
            'UNAVAILABLE_CARET')
    require(start==end,'SELECTED_TEXT_PRESENT')
    return start


def notepad_offset(hwnd):
    # EM_GETSEL returns positions only. No text messages, clipboard or hooks.
    call=api(c.WinDLL('user32',use_last_error=True),'SendMessageTimeoutW',
             t.LPARAM,t.HWND,t.UINT,c.POINTER(t.DWORD),c.POINTER(t.DWORD),t.UINT,t.UINT,
             c.POINTER(c.c_size_t))
    a,b=t.DWORD(0xffffffff),t.DWORD(0xffffffff)
    packed=c.c_size_t()
    require(call(hwnd,0x00b0,c.byref(a),c.byref(b),0x22,350,c.byref(packed)),'UNAVAILABLE_CARET')
    return _single(a.value,b.value)


def _rectangle(automation,array):
    require(array.value and api(automation,'SafeArrayGetDim',c.c_uint,V)(array)==1,'UNAVAILABLE_CARET')
    def bound(name):
        out=c.c_long()
        fn=api(automation,name,c.c_long,V,c.c_uint,c.POINTER(c.c_long))
        require(fn(array,1,c.byref(out))==0,'UNAVAILABLE_CARET')
        return out.value
    vt=c.c_ushort()
    kind=api(automation,'SafeArrayGetVartype',c.c_long,V,c.POINTER(c.c_ushort))
    require(kind(array,c.byref(vt))==0 and vt.value==5,'UNAVAILABLE_CARET')
    first=bound('SafeArrayGetLBound')
    require(bound('SafeArrayGetUBound')-first==3,'SINGLE_CARET_REQUIRED')
    get=api(automation,'SafeArrayGetElement',c.c_long,V,c.POINTER(c.c_long),V)
    result=[]
    for i in range(first,first+4):
        value=c.c_double()
        require(get(array,c.byref(c.c_long(i)),c.byref(value))==0 and
                math.isfinite(value.value) and abs(value.value)<2**30,'UNAVAILABLE_CARET')
        result.append(round(value.value))
    return result


def _active_range(client,binding):
    # IUIAutomationTextPattern2.GetCaretRange -> a single bounding rectangle.
    # Do not expand the range, read its text, select, move or activate anything.
    item,pattern,where,arr=V(),V(),V(),V()
    try:
        _invoke(client.client,10,(t.HWND,V,PV),binding.focus,client.cache,c.byref(item))
        initial=client.read(item,binding.target.pid)
        require(initial.focused and initial.enabled and initial.role in ('edit','document') and
                initial.native_hwnd==binding.focus,'CARET_EDITOR_REQUIRED')
        cls=_guid('506a921a-fcc9-409f-b23b-37eb74106872')
        _invoke(item,14,(c.c_int,c.POINTER(Guid),PV),10024,c.byref(cls),c.byref(pattern))
        active=t.BOOL()
        _invoke(pattern,10,(c.POINTER(t.BOOL),PV),c.byref(active),c.byref(where))
        require(active.value and where.value,'UNAVAILABLE_CARET')
        _invoke(where,10,(PV,),c.byref(arr))
        box=_rectangle(client.automation,arr)
        require(client.refresh(item,binding.target.pid)==initial,'CONTROL_CHANGED')
        return box
    finally:
        if arr.value:api(client.automation,'SafeArrayDestroy',c.c_long,V)(arr)
        _release(where)
        _release(pattern)
        _release(item)


def active_rectangle(win,binding,viewport):
    target=binding.target
    require(target.app=='notepad' and target.kind.casefold()=='notepad' and
            binding.focus_class=='richeditd2dpt','CARET_EDITOR_REQUIRED')
    def fresh():
        check(win)
        require(win.active()==target.hwnd and win.root(binding.focus,2)==target.hwnd and
                win.owner(binding.focus)[0]==target.pid and win.visible(binding.focus) and
                win.enabled(binding.focus) and not win.style(binding.focus,-16)&0x820 and
                win.binding(target.hwnd,'notepad',target.title_digest)==binding,'CARET_EDITOR_REQUIRED')
    fresh()
    before=notepad_offset(binding.focus)
    try:
        with Automation() as client:
            x,y,w,h=_active_range(client,binding)
    except OSError:raise ValueError('UNAVAILABLE_CARET') from None
    fresh()
    require(notepad_offset(binding.focus)==before,'CARET_POSITION_CHANGED')
    l,top,r,b=viewport
    x-=target.bounds[0]
    y-=target.bounds[1]
    require(1<=w<=4 and 5<=h<=160 and l<=x<x+w<=r and top<=y<y+h<=b,'VISIBLE_INSERTION_POINT_REQUIRED')
    return [x,y,w,h]


def _word_spot(client,hwnd,path,fresh):
    root=client.obj
    require(client.scalar(root,'Hwnd')&0xffffffff==hwnd,'WORD_SCOPE_CHANGED')
    with client.child(root,'Document') as doc:
        require(ntpath.normcase(client.scalar(doc,'FullName'))==ntpath.normcase(path),'WORD_DOCUMENT_CHANGED')
        require(client.scalar(doc,'ReadOnly') is False and client.scalar(doc,'ProtectionType')==-1
                and client.scalar(doc,'TrackRevisions') is False,'WORD_NOT_EDITABLE')
        with client.child(doc,'Application') as app,client.child(app,'Options') as opts:
            require(client.scalar(opts,'Overtype') is False,'OVERTYPE_ENABLED')
    fresh()
    with client.child(root,'Selection') as selected:
        require(client.scalar(selected,'StoryType')==1,'MAIN_TEXT_REQUIRED')
        require(client.scalar(selected,'Type')==1,'SELECTED_TEXT_PRESENT')
        offset=_single(client.scalar(selected,'Start'),client.scalar(selected,'End'))
        with client.child(selected,'Range') as r:
            for name in ('Tables','Fields','ContentControls'):
                with client.child(r,name) as group:require(client.scalar(group,'Count')==0,'COMPLEX_WORD_SELECTION')
        return offset


def verify(win,binding,guard,*,provider=WordWindow,reader=notepad_offset):
    app,path=validate(guard)
    t0=binding.target
    require(t0.app==app and binding.focus_class in EDITORS[app] and
            t0.kind.casefold()==('opusapp' if app=='word' else 'notepad'),'CARET_EDITOR_REQUIRED')
    deadline=time.monotonic()+3
    def fresh():
        check(win)
        require(time.monotonic()<deadline,'CARET_CHECK_TIMEOUT')
        require(win.active()==t0.hwnd and win.root(binding.focus,2)==t0.hwnd and
                win.owner(binding.focus)[0]==t0.pid and win.visible(binding.focus) and win.enabled(binding.focus),
                'CARET_EDITOR_REQUIRED')
        require(win.binding(t0.hwnd,app,t0.title_digest)==binding,'TARGET_CHANGED')
        if app=='notepad':
            require(not win.style(binding.focus,-16)&0x820,'PROTECTED_FIELD')
    fresh()
    try:
        if app=='word':
            with provider(binding.focus) as client:
                a=_word_spot(client,t0.hwnd,path,fresh)
                fresh()
                b=_word_spot(client,t0.hwnd,path,fresh)
        else:
            a=reader(binding.focus)
            fresh()
            b=reader(binding.focus)
    except OSError:raise ValueError('UNAVAILABLE_CARET') from None
    fresh()
    require(a==b and a==guard.get('offset',a),'CARET_POSITION_CHANGED')
    return _single(a,b)

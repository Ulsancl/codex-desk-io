"""Windows UI Automation client restricted to one element at an exact point.

Uses the public Windows SDK IUIAutomation2 vtable. No tree walkers, events,
Invoke, SetFocus, Value, TextPattern or element enumeration.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as t
import os
from typing import NamedTuple
from uuid import UUID

from window_frame import api,require

ROLES={50000:'button',50001:'calendar',50002:'checkbox',50003:'combo',50004:'edit',
       50005:'link',50006:'image',50007:'list_item',50008:'list',50009:'menu',50010:'menubar',
       50011:'menu_item',50012:'progress',50013:'radio',50014:'scrollbar',50015:'slider',
       50016:'spinner',50017:'statusbar',50018:'tab',50019:'tab_item',50020:'text',
       50021:'toolbar',50022:'tooltip',50023:'tree',50024:'tree_item',50025:'custom',
       50026:'group',50027:'thumb',50028:'data_grid',50029:'data_item',50030:'document',
       50031:'split_button',50032:'window',50033:'pane',50034:'header',50035:'header_item',
       50036:'table',50037:'titlebar',50038:'separator',50039:'zoom',50040:'appbar'}
LABEL_ROLES=frozenset(('button','checkbox','radio','split_button','menu_item'))
V=c.c_void_p
PV=c.POINTER(V)


class Guid(c.Structure):
    _fields_=[('bytes',c.c_ubyte*16)]


class Control(NamedTuple):
    pid:int
    role:str
    bounds:tuple
    enabled:bool
    focused:bool
    native_hwnd:int=0


def _guid(value):
    return Guid.from_buffer_copy(UUID(value).bytes_le)


def _invoke(ptr,index,types,*args):
    require(ptr and ptr.value,'UIA_UNAVAILABLE')
    table=c.cast(ptr,c.POINTER(PV)).contents
    # The slot is always a fixed SDK index from this module. No user selection.
    fn=c.WINFUNCTYPE(c.c_long,V,*types)(table[index])
    hr=fn(ptr,*args)
    if index!=2:require(hr>=0,'UIA_UNAVAILABLE')


def _release(ptr):
    if ptr.value:
        _invoke(ptr,2,())
        ptr.value=None


class Automation:
    # IUIAutomation2 inherits IUIAutomation's method order on Windows 8+.
    CLSID='e22ad333-b25f-460c-83d0-0581107395c9'
    IID='34723aff-0c9d-49d0-9896-7ab52df8cd8a'

    def __enter__(self):
        require(os.name=='nt' and c.sizeof(V)==8 and c.sizeof(t.POINT)==8 and
                c.sizeof(t.RECT)==16 and c.sizeof(t.BOOL)==4,'UIA_UNAVAILABLE')
        self.client=V()
        self.cache=V()
        self.ole=c.WinDLL('ole32')
        self.automation=c.WinDLL('oleaut32')
        user=c.WinDLL('user32')
        self.visible=api(user,'IsWindowVisible',t.BOOL,t.HWND)
        self.owner=api(user,'GetWindowThreadProcessId',t.DWORD,t.HWND,c.POINTER(t.DWORD))
        initialize=api(self.ole,'CoInitializeEx',c.c_long,V,t.DWORD)
        # This client is used on a worker with no GUI. Do not change an
        # incompatible apartment or alter any application or system setting.
        require(initialize(None,0) in (0,1),'UIA_THREAD_UNAVAILABLE')
        try:
            create=api(self.ole,'CoCreateInstance',c.c_long,c.POINTER(Guid),V,t.DWORD,c.POINTER(Guid),PV)
            hr=create(c.byref(_guid(self.CLSID)),None,1,c.byref(_guid(self.IID)),c.byref(self.client))
            require(hr>=0 and self.client.value,'UIA_UNAVAILABLE')
            _invoke(self.client,61,(t.DWORD,),400)  # connection timeout, this client only
            _invoke(self.client,63,(t.DWORD,),350)  # transaction timeout
            _invoke(self.client,20,(PV,),c.byref(self.cache))
            _invoke(self.cache,7,(c.c_int,),1)  # TreeScope_Element only
            for prop in (30001,30002,30003,30008,30010,30019,30020,30022):
                _invoke(self.cache,3,(c.c_int,),prop)
            return self
        except BaseException:
            self.__exit__(None,None,None)
            raise

    def __exit__(self,exc_type,exc,tb):
        try:
            _release(self.cache)
            _release(self.client)
        finally:api(self.ole,'CoUninitialize',None)()

    @contextmanager
    def element(self,x,y):
        item=V()
        try:
            _invoke(self.client,11,(t.POINT,V,PV),t.POINT(x,y),self.cache,c.byref(item))
            require(item.value,'UIA_UNAVAILABLE')
            yield item
        finally:_release(item)

    @staticmethod
    def _int(item,slot):
        out=c.c_int()
        _invoke(item,slot,(c.POINTER(c.c_int),),c.byref(out))
        return out.value

    def read(self,item,owner,*,current=False):
        shift=32 if not current else 0
        require(self._int(item,20+shift)==owner,'CONTROL_OWNER_CHANGED')
        require(self._int(item,35+shift)==0,'CONTROL_PROTECTED')
        require(self._int(item,38+shift)==0,'CONTROL_OFFSCREEN')
        handle=t.HWND()
        _invoke(item,36+shift,(c.POINTER(t.HWND),),c.byref(handle))
        if handle.value:
            # Some framework providers report IsOffscreen=false for a
            # hidden HWND. Check the OS window and its owner independently.
            pid=t.DWORD()
            require(self.visible(handle),'CONTROL_OFFSCREEN')
            require(self.owner(handle,c.byref(pid)) and pid.value==owner,'CONTROL_OWNER_CHANGED')
        kind=self._int(item,21+shift)
        rect=t.RECT()
        _invoke(item,43+shift,(c.POINTER(t.RECT),),c.byref(rect))
        return Control(owner,ROLES.get(kind,'unknown'),(rect.left,rect.top,rect.right,rect.bottom),
                       bool(self._int(item,28+shift)),bool(self._int(item,26+shift)),handle.value or 0)

    def refresh(self,item,owner):
        # IUIAutomationElement::BuildUpdatedCache returns a new object.
        # Fetch a fresh set before and after the scoped name check. The
        # request only includes properties of this one element, never its name.
        refreshed=V()
        try:
            _invoke(item,9,(V,PV),self.cache,c.byref(refreshed))
            require(refreshed.value,'UIA_UNAVAILABLE')
            return self.read(refreshed,owner)
        finally:_release(refreshed)

    def matches(self,item,info,expected,*,allow_tab=False,allow_field=False):
        require((info.role in LABEL_ROLES or allow_tab and info.role=='tab_item' or
                 allow_field and info.role=='edit' and info.focused and info.enabled)
                and self.refresh(item,info.pid)==info,
                'CONTROL_CHANGED')
        name=V()
        try:
            _invoke(item,23,(PV,),c.byref(name))
            require(name.value,'CONTROL_NAME_UNAVAILABLE')
            length=api(self.automation,'SysStringLen',c.c_uint,V)(name)
            require(0<length<=256,'CONTROL_NAME_UNAVAILABLE')
            matched=c.wstring_at(name,length)==expected
        finally:
            if name.value:api(self.automation,'SysFreeString',None,V)(name)
        require(self.refresh(item,info.pid)==info,'CONTROL_CHANGED')
        return matched

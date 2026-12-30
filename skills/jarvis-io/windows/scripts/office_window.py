"""A scoped IDispatch property reader for one authorized, focused Office surface."""
from __future__ import annotations
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as t
import os

from uia_point import Guid,V,PV,_guid,_release
from window_frame import api,require


class _Data(c.Union):
    _fields_=[('word',c.c_short),('number',c.c_long),('longlong',c.c_longlong),('floating',c.c_double),
              ('pointer',V),('record',V*2)]


class _Variant(c.Structure):
    _fields_=[('vt',c.c_ushort),('reserved',c.c_ushort*3),('value',_Data)]


class _Params(c.Structure):
    _fields_=[('values',V),('names',V),('count',t.UINT),('named',t.UINT)]


def _call(obj,slot,types,*args):
    require(obj and obj.value,'OFFICE_SELECTION_UNAVAILABLE')
    table=c.cast(obj,c.POINTER(PV)).contents
    result=c.WINFUNCTYPE(c.c_long,V,*types)(table[slot])(obj,*args)
    require(result>=0,'OFFICE_SELECTION_UNAVAILABLE')


class OfficeWindow:
    """Fixed property getters only. Never sets a value or changes the selection."""
    properties=frozenset()

    def __init__(self,hwnd):
        self.hwnd=hwnd
        self.obj=V()

    def __enter__(self):
        require(os.name=='nt' and c.sizeof(V)==8 and c.sizeof(_Variant)==24 and c.sizeof(_Params)==24,
                'OFFICE_SELECTION_UNAVAILABLE')
        self.ole=c.WinDLL('ole32')
        self.oa=c.WinDLL('oleaut32')
        acc=c.WinDLL('oleacc')
        self.clear=api(self.oa,'VariantClear',c.c_long,c.POINTER(_Variant))
        self.length=api(self.oa,'SysStringLen',c.c_uint,V)
        start=api(self.ole,'CoInitializeEx',c.c_long,V,t.DWORD)
        require(start(None,0) in (0,1),'OFFICE_THREAD_UNAVAILABLE')
        try:
            native=api(acc,'AccessibleObjectFromWindow',c.c_long,t.HWND,t.DWORD,c.POINTER(Guid),PV)
            iid=_guid('00020400-0000-0000-C000-000000000046')
            require(native(self.hwnd,0xfffffff0,c.byref(iid),c.byref(self.obj))>=0 and self.obj.value,
                    'OFFICE_SELECTION_UNAVAILABLE')
            return self
        except BaseException:
            self.__exit__(None,None,None)
            raise

    def __exit__(self,*_):
        try:_release(self.obj)
        finally:api(self.ole,'CoUninitialize',None)()

    def _resolve_property(self,obj,name):
        null=Guid()
        member=c.c_long()
        label=t.LPWSTR(name)
        _call(obj,5,(c.POINTER(Guid),c.POINTER(t.LPWSTR),t.UINT,t.DWORD,c.POINTER(c.c_long)),
              c.byref(null),c.byref(label),1,0x0409,c.byref(member))
        return member.value

    @contextmanager
    def _property(self,obj,name):
        require(name in self.properties,'FIXED_OFFICE_READ_ONLY')
        null=Guid()
        member=self._resolve_property(obj,name)
        args=_Params()
        result=_Variant()
        try:
            # IDispatch::Invoke with DISPATCH_PROPERTYGET, zero arguments.
            _call(obj,6,(c.c_long,c.POINTER(Guid),t.DWORD,t.WORD,c.POINTER(_Params),c.POINTER(_Variant),V,V),
                  member,c.byref(null),0x0409,2,c.byref(args),c.byref(result),None,None)
            yield result
        finally:self.clear(c.byref(result))

    @contextmanager
    def child(self,obj,name):
        with self._property(obj,name) as v:
            require(v.vt==9 and v.value.pointer,'OFFICE_SELECTION_UNAVAILABLE')
            yield V(v.value.pointer)

    def scalar(self,obj,name):
        require(name!='Value2','FIXED_OFFICE_READ_ONLY')
        with self._property(obj,name) as v:
            if v.vt==11:return bool(v.value.word)
            if v.vt==8 and name in ('Name','FullName'):
                require(v.value.pointer and 0<self.length(v.value.pointer)<=1024,'OFFICE_SCOPE_CHANGED')
                return c.wstring_at(v.value.pointer,self.length(v.value.pointer))
            if v.vt==2:return int(v.value.word)
            if v.vt==3:return int(v.value.number)
            if v.vt==20:return int(v.value.longlong)
            if v.vt==5 and v.value.floating.is_integer():return int(v.value.floating)
            raise ValueError('OFFICE_SELECTION_UNAVAILABLE')

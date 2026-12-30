"""Launch a fresh local Microsoft Word automation server for one validated work copy."""
from __future__ import annotations
import ctypes as c
from ctypes import wintypes as t
import time
from pathlib import Path

from batch_office import Doc,_arg,_invoke
from office_window import _Variant
from uia_point import Guid,V,PV,_guid,_release
from window_frame import api,require


class IsolatedWord(Doc):
    properties=Doc.properties|{'Visible','ActiveWindow'}

    def __init__(self):
        super().__init__(None)
        self.initialized=False
        self.pid=None

    def start(self,win,path,check):
        check()
        require(path.suffix.lower()=='.docx','WRONG_DOCUMENT_TYPE')
        self.ole=c.WinDLL('ole32')
        self.oa=c.WinDLL('oleaut32')
        self.clear=api(self.oa,'VariantClear',c.c_long,c.POINTER(_Variant))
        self.length=api(self.oa,'SysStringLen',c.c_uint,V)
        init=api(self.ole,'CoInitializeEx',c.c_long,V,t.DWORD)
        require(init(None,0) in (0,1),'OFFICE_THREAD_UNAVAILABLE')
        self.initialized=True
        create=api(self.ole,'CoCreateInstance',c.c_long,c.POINTER(Guid),V,t.DWORD,c.POINTER(Guid),PV)
        cls=_guid('000209ff-0000-0000-c000-000000000046')  # Word.Application
        dispatch=_guid('00020400-0000-0000-c000-000000000046')
        self.since=time.time_ns()//100+116444736000000000
        require(create(c.byref(cls),None,4,c.byref(dispatch),c.byref(self.obj))>=0 and self.obj.value,
                'NEW_WORD_INSTANCE_REQUIRED')
        require(self.scalar(self.obj,'Visible') is False,'WORD_ALREADY_VISIBLE')
        with self.child(self.obj,'Documents') as docs:
            require(self.scalar(docs,'Count')==0,'SHARED_OFFICE_PROCESS')
            out=_Variant()
            try:
                with _arg(self,str(path)) as arg:_invoke(docs,'Open',check,argument=arg,ret=out)
                require(out.vt==9 and out.value.pointer and self.scalar(docs,'Count')==1,'OPEN_UNCONFIRMED')
                require(Path(self.scalar(V(out.value.pointer),'FullName'))==path,'WORD_DOCUMENT_CHANGED')
            finally:self.clear(c.byref(out))
        visible=_Variant()
        visible.vt=11
        visible.value.word=-1
        _invoke(self.obj,'Visible',check,argument=visible)
        with self.child(self.obj,'ActiveWindow') as w:
            self.hwnd=self.scalar(w,'Hwnd')&0xffffffff
            self.pid,exe,kind=win.owner(self.hwnd)
            require(exe.lower()=='winword.exe' and kind.casefold()=='opusapp','WORD_SCOPE_CHANGED')

    def close(self):
        if self.initialized:
            try:
                if self.obj.value:_release(self.obj)
            finally:
                api(self.ole,'CoUninitialize',None)()
                self.initialized=False

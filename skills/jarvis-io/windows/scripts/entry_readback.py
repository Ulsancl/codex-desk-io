"""Compare one authorized live field with a literal. Never return surrounding text."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as t
import ntpath
import time
from contextlib import contextmanager
from pathlib import Path

import native
from office_window import _Variant,_Params,_call
from window_frame import api,require
from uia_point import Guid,V
from caret_guard import WordWindow,_word_spot,notepad_offset
from excel_cell import FocusedWindow,validate as cell_spec


def classify(value,expected):
    if value in (None,''):return 'blank'
    return 'match' if value==expected else 'conflict'


def field(client,obj,name,expected):
    with client._property(obj,name) as value:
        if value.vt==0:return 'blank'
        if value.vt!=8:return 'conflict'
        n=client.length(value.value.pointer) if value.value.pointer else 0
        if not n:return 'blank'
        if n!=len(expected.encode('utf-16-le'))//2:return 'conflict'
        return classify(c.wstring_at(value.value.pointer,n),expected)


class Sheet(FocusedWindow):
    properties=FocusedWindow.properties|{'Saved'}

    def address(self,sheet,addr):
        # The single-entry API still accepts exactly one A1 coordinate.
        import re
        require(re.fullmatch('[A-Z]{1,3}[1-9][0-9]{0,6}',addr),'BAD_CELL_ADDRESS')
        return self._bounded_range(sheet,addr)

    @contextmanager
    def _bounded_range(self,sheet,addr):
        label=t.LPWSTR('Range')
        zero=Guid()
        prop=c.c_long()
        _call(sheet,5,(c.POINTER(Guid),c.POINTER(t.LPWSTR),t.UINT,t.DWORD,c.POINTER(c.c_long)),
              c.byref(zero),c.byref(label),1,0x0409,c.byref(prop))
        arg=_Variant()
        out=_Variant()
        arg.vt=8
        arg.value.pointer=api(self.oa,'SysAllocString',V,t.LPCWSTR)(addr)
        require(arg.value.pointer,'OFFICE_SELECTION_UNAVAILABLE')
        args=_Params(c.cast(c.byref(arg),V),None,1,0)
        try:
            _call(sheet,6,(c.c_long,c.POINTER(Guid),t.DWORD,t.WORD,c.POINTER(_Params),c.POINTER(_Variant),V,V),
                  prop.value,c.byref(zero),0x0409,2,c.byref(args),c.byref(out),None,None)
            require(out.vt==9 and out.value.pointer,'EXCEL_CELL_UNAVAILABLE')
            yield V(out.value.pointer)
        finally:
            self.clear(c.byref(out))
            self.clear(c.byref(arg))


class Paragraph(WordWindow):
    properties=WordWindow.properties|{'Paragraphs','First','Text','Saved'}


def excel(binding,scope,expected):
    path,sheet,row,col=cell_spec(scope)
    require(binding.focus_class=='excel7','EXCEL_GRID_FOCUS_REQUIRED')
    with Sheet(binding.focus) as client:
        win=client.obj
        require(client.scalar(win,'Hwnd')&0xffffffff==binding.target.hwnd,'TARGET_CHANGED')
        with client.child(win,'SelectedSheets') as group:
            require(client.scalar(group,'Count')==1,'EXCEL_GROUPED_SHEETS')
        with client.child(win,'ActiveSheet') as ws:
            require(client.scalar(ws,'Name')==sheet and client.scalar(ws,'Visible')==-1
                    and client.scalar(ws,'ProtectContents') is False,'EXCEL_SHEET_CHANGED')
            with client.child(ws,'Parent') as book:
                require(ntpath.normcase(client.scalar(book,'FullName'))==ntpath.normcase(path)
                        and client.scalar(book,'ReadOnly') is False,'EXCEL_WORKBOOK_CHANGED')
                clean=client.scalar(book,'Saved')
            with client.address(ws,scope['cell']) as selected:
                require(client.scalar(selected,'Row')==row and client.scalar(selected,'Column')==col
                        and client.scalar(selected,'CountLarge')==1 and client.scalar(selected,'MergeCells') is False
                        and client.scalar(selected,'HasFormula') is False,'EXCEL_CELL_CHANGED')
                for area in ('EntireRow','EntireColumn'):
                    with client.child(selected,area) as span:require(client.scalar(span,'Hidden') is False,'HIDDEN_SELECTION')
                return field(client,selected,'Value2',expected),clean


def word(binding,path,expected,fresh):
    require(binding.focus_class in native.EDITORS['word'],'CARET_EDITOR_REQUIRED')
    with Paragraph(binding.focus) as client:
        offset=_word_spot(client,binding.target.hwnd,str(path),fresh)
        with client.child(client.obj,'Document') as doc:
            clean=client.scalar(doc,'Saved')
            with client.child(doc,'Paragraphs') as paragraphs,client.child(paragraphs,'First') as first:
                with client.child(first,'Range') as r:
                    require(client.scalar(r,'Start')==0,'FIRST_PARAGRAPH_REQUIRED')
                    n=client.scalar(r,'End')
                    if n==1 and field(client,r,'Text','\r')=='match':return 'blank',clean
                    if n!=len(expected.encode('utf-16-le'))//2+1:return 'conflict',clean
                    require(offset==n-1,'CARET_POSITION_CHANGED')
                    return field(client,r,'Text',expected+'\r'),clean


def note(binding,expected):
    require(binding.focus_class in native.EDITORS['notepad'],'CARET_EDITOR_REQUIRED')
    # EM_GETLINE reads at most the authorized length plus CRLF and one guard character.
    n=len(expected.encode('utf-16-le'))//2
    hwnd=binding.focus
    offset=notepad_offset(hwnd)
    read=api(c.WinDLL('user32',use_last_error=True),'SendMessageTimeoutW',t.LPARAM,
             t.HWND,t.UINT,t.WPARAM,V,t.UINT,t.UINT,c.POINTER(c.c_size_t))
    buf=c.create_unicode_buffer(n+4)
    c.cast(buf,c.POINTER(c.c_ushort))[0]=n+3
    copied=c.c_size_t()
    require(read(hwnd,0x00c4,0,c.cast(buf,V),0x22,400,c.byref(copied)) and copied.value<=n+3,
            'NOTE_LINE_UNAVAILABLE')
    value=c.wstring_at(buf,copied.value).rstrip('\r\n')
    status=classify(value,expected)
    if status=='match':require(offset==n,'CARET_POSITION_CHANGED')
    if status=='blank':require(offset==0,'CARET_POSITION_CHANGED')
    return status,None


def live(win,app,path,expected,guard,pin):
    spec=dict(app=app,document=Path(path).name)
    target=native.locate(win,dict(op='locate',**spec))
    require(target['foreground'] and pin['hwnd']==target['hwnd'],'TARGET_NOT_FOREGROUND')
    hwnd,title=native.named_target(win,app,spec['document'],pin['hwnd'])
    binding=native.exact_binding(win,hwnd,app,title)
    require(binding.target.pid==pin['pid'] and binding.process_start==pin['started']
            and binding.focus==pin['focus'],'TARGET_CHANGED')
    until=time.monotonic()+3
    def fresh():
        native.check(win)
        require(time.monotonic()<until and win.active()==hwnd and
                native.exact_binding(win,hwnd,app,title)==binding,'TARGET_CHANGED')
    def sample():
        fresh()
        if app=='excel':return excel(binding,guard['cell_guard'],expected)
        if app=='word':return word(binding,path,expected,fresh)
        require(app=='notepad','UNSUPPORTED_APP')
        return note(binding,expected)
    a=sample()
    b=sample()
    fresh()
    require(a==b,'LIVE_FIELD_CHANGED')
    return a

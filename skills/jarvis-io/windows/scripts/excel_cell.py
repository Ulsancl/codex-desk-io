"""Read-only checks on the focused, explicitly named Excel cell. No application lookup."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as t
import ntpath
import os
import re
import time
import unicodedata

from interaction import check
from uia_point import Guid,V,PV,_guid,_release
from window_frame import api,require

PROPERTIES=frozenset(('Hwnd','ActiveSheet','SelectedSheets','Count','Parent','FullName','ReadOnly',
                      'Visible','Name','ProtectContents','Selection','ActiveCell','CountLarge','MergeCells',
                      'Row','Column','HasFormula','EntireRow','EntireColumn','Hidden','Value2'))


def validate(options):
    from native import folder_name,document_name
    require(type(options) is dict and set(options)=={'folder','document','sheet','cell','empty'} and
            options['empty'] is True,'EXCEL_EMPTY_GUARD_REQUIRED')
    document_name('excel',options['document'])
    folder=folder_name('hwp',options['folder'])
    require(not re.search(r'[. ](?:\\|$)',folder),'BAD_WORKBOOK_FOLDER')
    sheet=options['sheet']
    require(type(sheet) is str and sheet.strip()==sheet and 1<=len(sheet)<=31 and
            not sheet.startswith("'") and not sheet.endswith("'") and
            not re.search(r'[:\\/*?\[\]]',sheet) and
            all(unicodedata.category(ch) not in ('Cc','Cf','Cs','Zl','Zp') for ch in sheet),
            'BAD_SHEET_NAME')
    addr=options['cell']
    m=re.fullmatch('([A-Z]{1,3})([1-9][0-9]{0,6})',addr) if type(addr) is str else None
    require(m,'BAD_CELL_ADDRESS')
    col=0
    for ch in m[1]:col=col*26+ord(ch)-64
    row=int(m[2])
    require(1<=row<=1048576 and 1<=col<=16384,'BAD_CELL_ADDRESS')
    return ntpath.join(folder,options['document']),sheet,row,col


class _Data(c.Union):
    _fields_=[('word',c.c_short),('number',c.c_long),('longlong',c.c_longlong),('floating',c.c_double),
              ('pointer',V),('record',V*2)]


class _Variant(c.Structure):
    _fields_=[('vt',c.c_ushort),('reserved',c.c_ushort*3),('value',_Data)]


class _Params(c.Structure):
    _fields_=[('values',V),('names',V),('count',t.UINT),('named',t.UINT)]


def _call(obj,slot,types,*args):
    require(obj and obj.value,'EXCEL_SELECTION_UNAVAILABLE')
    table=c.cast(obj,c.POINTER(PV)).contents
    result=c.WINFUNCTYPE(c.c_long,V,*types)(table[slot])(obj,*args)
    require(result>=0,'EXCEL_SELECTION_UNAVAILABLE')


class FocusedWindow:
    """Fixed property getters only. Never sets a value or changes the selection."""
    def __init__(self,hwnd):
        self.hwnd=hwnd
        self.obj=V()

    def __enter__(self):
        require(os.name=='nt' and c.sizeof(V)==8 and c.sizeof(_Variant)==24 and c.sizeof(_Params)==24,
                'EXCEL_SELECTION_UNAVAILABLE')
        self.ole=c.WinDLL('ole32')
        self.oa=c.WinDLL('oleaut32')
        acc=c.WinDLL('oleacc')
        self.clear=api(self.oa,'VariantClear',c.c_long,c.POINTER(_Variant))
        self.length=api(self.oa,'SysStringLen',c.c_uint,V)
        start=api(self.ole,'CoInitializeEx',c.c_long,V,t.DWORD)
        require(start(None,0) in (0,1),'EXCEL_THREAD_UNAVAILABLE')
        try:
            native=api(acc,'AccessibleObjectFromWindow',c.c_long,t.HWND,t.DWORD,c.POINTER(Guid),PV)
            iid=_guid('00020400-0000-0000-C000-000000000046')
            require(native(self.hwnd,0xfffffff0,c.byref(iid),c.byref(self.obj))>=0 and self.obj.value,
                    'EXCEL_SELECTION_UNAVAILABLE')
            return self
        except BaseException:
            self.__exit__(None,None,None)
            raise

    def __exit__(self,*_):
        try:_release(self.obj)
        finally:api(self.ole,'CoUninitialize',None)()

    @contextmanager
    def _property(self,obj,name):
        require(name in PROPERTIES,'FIXED_EXCEL_READ_ONLY')
        null=Guid()
        member=c.c_long()
        label=t.LPWSTR(name)
        _call(obj,5,(c.POINTER(Guid),c.POINTER(t.LPWSTR),t.UINT,t.DWORD,c.POINTER(c.c_long)),
              c.byref(null),c.byref(label),1,0x0409,c.byref(member))
        args=_Params()
        result=_Variant()
        try:
            # IDispatch::Invoke with DISPATCH_PROPERTYGET, zero arguments.
            _call(obj,6,(c.c_long,c.POINTER(Guid),t.DWORD,t.WORD,c.POINTER(_Params),c.POINTER(_Variant),V,V),
                  member.value,c.byref(null),0x0409,2,c.byref(args),c.byref(result),None,None)
            yield result
        finally:self.clear(c.byref(result))

    @contextmanager
    def child(self,obj,name):
        with self._property(obj,name) as v:
            require(v.vt==9 and v.value.pointer,'EXCEL_SELECTION_UNAVAILABLE')
            yield V(v.value.pointer)

    def scalar(self,obj,name):
        require(name!='Value2','FIXED_EXCEL_READ_ONLY')
        with self._property(obj,name) as v:
            if v.vt==11:return bool(v.value.word)
            if v.vt==8 and name in ('Name','FullName'):
                require(v.value.pointer and 0<self.length(v.value.pointer)<=1024,'EXCEL_SCOPE_CHANGED')
                return c.wstring_at(v.value.pointer,self.length(v.value.pointer))
            if v.vt==2:return int(v.value.word)
            if v.vt==3:return int(v.value.number)
            if v.vt==20:return int(v.value.longlong)
            if v.vt==5 and v.value.floating.is_integer():return int(v.value.floating)
            raise ValueError('EXCEL_SELECTION_UNAVAILABLE')

    def empty(self,cell):
        # Explicitly authorized blankness check. Do not convert, print, copy
        # or retain the contents of a previously filled cell.
        with self._property(cell,'Value2') as v:return v.vt==0


def verify(win,binding,options,*,provider=FocusedWindow):
    path,sheet,row,col=validate(options)
    target=binding.target
    require(target.app=='excel' and target.kind=='XLMAIN' and binding.focus_class=='excel7',
            'EXCEL_GRID_FOCUS_REQUIRED')
    end=time.monotonic()+3
    def fresh():
        check(win)
        require(time.monotonic()<end,'EXCEL_CHECK_TIMEOUT')
        require(win.active()==target.hwnd and win.root(binding.focus,2)==target.hwnd and
                win.owner(binding.focus)[0]==target.pid,'EXCEL_SCOPE_CHANGED')
        require(win.binding(target.hwnd,'excel',target.title_digest)==binding,'TARGET_CHANGED')
    def verify_sheet(client,ws):
        require(client.scalar(ws,'Name')==sheet and client.scalar(ws,'Visible')==-1,
                'EXCEL_SHEET_CHANGED')
        with client.child(ws,'Parent') as book:
            require(ntpath.normcase(client.scalar(book,'FullName'))==ntpath.normcase(path),'EXCEL_WORKBOOK_CHANGED')
            require(client.scalar(book,'ReadOnly') is False and client.scalar(ws,'ProtectContents') is False,
                    'EXCEL_NOT_EDITABLE')
    def position(client,cell):
        require(client.scalar(cell,'Row')==row and client.scalar(cell,'Column')==col,
                'EXCEL_CELL_CHANGED')
    def spot(client):
        window=client.obj
        require(client.scalar(window,'Hwnd')&0xffffffff==target.hwnd,'EXCEL_SCOPE_CHANGED')
        with client.child(window,'SelectedSheets') as group:
            require(client.scalar(group,'Count')==1,'EXCEL_GROUPED_SHEETS')
        with client.child(window,'ActiveSheet') as ws:verify_sheet(client,ws)
        with client.child(window,'ActiveCell') as active:position(client,active)
    fresh()
    try:
        with provider(binding.focus) as client:
            spot(client)
            fresh()
            with client.child(client.obj,'Selection') as selected:
                require(client.scalar(selected,'CountLarge')==1 and client.scalar(selected,'MergeCells') is False,
                        'EXCEL_SINGLE_CELL_REQUIRED')
                position(client,selected)
                with client.child(selected,'Parent') as ws:verify_sheet(client,ws)
                for area in ('EntireRow','EntireColumn'):
                    with client.child(selected,area) as span:
                        require(client.scalar(span,'Hidden') is False,'HIDDEN_SELECTION')
                fresh()
                require(client.scalar(selected,'HasFormula') is False and client.empty(selected),
                        'EXCEL_CELL_OCCUPIED')
            spot(client)
            fresh()
    except OSError:raise ValueError('EXCEL_SELECTION_UNAVAILABLE') from None
    return True

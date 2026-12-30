"""Narrow Office operations for a private work copy opened by the batch runner.

No program IDs, method names, formulas or executable input come from the plan.
Access is tied to an approved window's native object model. No application Quit.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as t
import ntpath

from entry_readback import Sheet,Paragraph,field
from office_window import _call,_Variant,_Params
from uia_point import Guid,V
from window_frame import require,api


@contextmanager
def _arg(client,value):
    v=_Variant()
    if type(value) is str:
        v.vt=8
        v.value.pointer=api(client.oa,'SysAllocString',V,t.LPCWSTR)(value)
        require(v.value.pointer,'OFFICE_ARGUMENT_UNAVAILABLE')
    elif type(value) is int and -2147483648<=value<=2147483647:
        v.vt=3
        v.value.number=value
    else:
        require(type(value) in (int,float),'UNSUPPORTED_LITERAL')
        v.vt=5
        v.value.floating=float(value)
    try:yield v
    finally:client.clear(c.byref(v))


def _invoke(obj,op,check,*,argument=None,ret=None):
    # Fixed set. In particular no Run, Evaluate, macro, SaveAs or shell support.
    flags={'Item':3,'InsertBefore':1,'Value2':4,'NumberFormat':4,'Save':1,'Close':1,'Open':1,'Visible':4}
    require(op in flags and (argument is not None)==(op not in ('Save','Close'))
            and (ret is not None)==(op in ('Item','Open')),'UNSUPPORTED_BATCH_OPERATION')
    member=c.c_long()
    name=t.LPWSTR(op)
    null=Guid()
    _call(obj,5,(c.POINTER(Guid),c.POINTER(t.LPWSTR),t.UINT,t.DWORD,c.POINTER(c.c_long)),
          c.byref(null),c.byref(name),1,0x0409,c.byref(member))
    params=_Params()
    named=c.c_long(-3)
    if argument is not None:
        params.count=1
        params.values=c.cast(c.byref(argument),V)
        if flags[op]==4:
            params.named=1
            params.names=c.cast(c.byref(named),V)
    check()
    _call(obj,6,(c.c_long,c.POINTER(Guid),t.DWORD,t.WORD,c.POINTER(_Params),V,V,V),
          member.value,c.byref(null),0x0409,flags[op],c.byref(params),
          c.byref(ret) if ret is not None else None,None,None)


class Book(Sheet):
    properties=Sheet.properties|{'Application','Workbooks','Windows','Count','HasArray','Locked'}


class Doc(Paragraph):
    properties=Paragraph.properties|{'Documents','Windows','StoryType','Revisions','ProtectionType'}


@contextmanager
def _paragraph(client,doc,n,check):
    require(type(n) is int and 1<=n<=10000,'BAD_POSITION')
    with client.child(doc,'Paragraphs') as items:
        require(n<=client.scalar(items,'Count'),'MISSING_PARAGRAPH')
        value=_Variant()
        try:
            with _arg(client,n) as index:_invoke(items,'Item',check,argument=index,ret=value)
            require(value.vt==9 and value.value.pointer,'NO_PARAGRAPH')
            with client.child(V(value.value.pointer),'Range') as r:
                require(client.scalar(r,'StoryType')==1,'MAIN_TEXT_REQUIRED')
                for section in ('Tables','Fields','ContentControls','Revisions'):
                    with client.child(r,section) as group:
                        require(client.scalar(group,'Count')==0,'COMPLEX_WORD_TARGET')
                yield r
        finally:client.clear(c.byref(value))


def _excel_value(client,cell,item):
    if type(item.value) is str:return field(client,cell,'Value2',item.value)
    with client._property(cell,'Value2') as v:
        if v.vt==0:return 'blank'
        if v.vt==5:return 'match' if item.matches(v.value.floating) else 'conflict'
        if v.vt==3:return 'match' if item.matches(v.value.number) else 'conflict'
        if v.vt==2:return 'match' if item.matches(v.value.word) else 'conflict'
        return 'conflict'


def _word_value(client,r,item):
    length=client.scalar(r,'End')-client.scalar(r,'Start')
    if length==1 and field(client,r,'Text','\r')=='match':return 'blank'
    if length!=len(item.value.encode('utf-16-le'))//2+1:return 'conflict'
    return field(client,r,'Text',item.value+'\r')


class Adapter:
    def __init__(self,ctx):
        self.ctx=ctx
        self.excel=ctx.plan.app=='excel'

    def __enter__(self):
        b=self.ctx.binding()
        require(b.focus_class in (('excel7',) if self.excel else ('_wwg',)),'OFFICE_EDITOR_REQUIRED')
        self.client=(Book if self.excel else Doc)(b.focus)
        self.client.__enter__()
        try:
            with self.document() as (doc,_):
                require(self.client.scalar(doc,'Saved') is True,'UNSAVED_WORK_COPY')
            return self
        except BaseException:
            self.client.__exit__(None,None,None)
            raise

    def __exit__(self,*args):self.client.__exit__(*args)

    def check(self):self.ctx.binding()

    @contextmanager
    def document(self):
        client=self.client
        self.check()
        require(client.scalar(client.obj,'Hwnd')&0xffffffff==self.ctx.pin['hwnd'],'OFFICE_WINDOW_CHANGED')
        with client.child(client.obj,'Application') as app:
            with client.child(app,'Workbooks' if self.excel else 'Documents') as group:
                require(client.scalar(group,'Count')==1,'SHARED_OFFICE_PROCESS')
        if self.excel:
            with client.child(client.obj,'SelectedSheets') as group:
                require(client.scalar(group,'Count')==1,'EXCEL_GROUPED_SHEETS')
            with client.child(client.obj,'ActiveSheet') as sheet:
                require(client.scalar(sheet,'Name')==self.ctx.plan.sheet and client.scalar(sheet,'Visible')==-1
                        and client.scalar(sheet,'ProtectContents') is False,'EXCEL_SHEET_CHANGED')
                with client.child(sheet,'Parent') as doc:
                    self.scope(doc)
                    yield doc,sheet
        else:
            with client.child(client.obj,'Document') as doc:
                self.scope(doc)
                require(client.scalar(doc,'ProtectionType')==-1 and client.scalar(doc,'TrackRevisions') is False,
                        'WORD_NOT_EDITABLE')
                yield doc,None

    def scope(self,doc):
        client=self.client
        require(ntpath.normcase(client.scalar(doc,'FullName'))==ntpath.normcase(str(self.ctx.path))
                and client.scalar(doc,'ReadOnly') is False,'OFFICE_DOCUMENT_CHANGED')
        with client.child(doc,'Windows') as windows:require(client.scalar(windows,'Count')==1,'SHARED_OFFICE_WINDOW')
        self.check()

    @contextmanager
    def position(self,doc,sheet,item):
        if self.excel:
            client=self.client
            with client.address(sheet,item.position) as r:
                from read_cached import coordinates
                x,y=coordinates(item.position)
                require(client.scalar(r,'Row')==y and client.scalar(r,'Column')==x and
                        client.scalar(r,'CountLarge')==1 and client.scalar(r,'MergeCells') is False and
                        client.scalar(r,'HasFormula') is False and client.scalar(r,'HasArray') is False,
                        'EXCEL_CELL_CHANGED')
                for area in ('EntireRow','EntireColumn'):
                    with client.child(r,area) as span:
                        require(client.scalar(span,'Hidden') is False,'HIDDEN_SELECTION')
                yield r
        else:
            with _paragraph(self.client,doc,item.position,self.check) as r:yield r

    def value(self,r,item):
        return (_excel_value if self.excel else _word_value)(self.client,r,item)

    def verify(self,start,end,*,empty=False):
        with self.document() as (doc,sheet):
            for item in self.ctx.plan.items[start:end]:
                self.check()
                with self.position(doc,sheet,item) as r:
                    require(self.value(r,item)==('blank' if empty else 'match'),'LIVE_BATCH_MISMATCH')
        self.check()

    def write(self,item):
        client=self.client
        with self.document() as (doc,sheet):
            with self.position(doc,sheet,item) as r:
                require(self.value(r,item)=='blank','TARGET_NOT_EMPTY')
                if self.excel and type(item.value) is str:
                    with _arg(client,'@') as fmt:_invoke(r,'NumberFormat',self.check,argument=fmt)
                    require(self.value(r,item)=='blank','TARGET_NOT_EMPTY')
                with _arg(client,item.value) as arg:
                    _invoke(r,'Value2' if self.excel else 'InsertBefore',self.check,argument=arg)
            self.check()
            with self.position(doc,sheet,item) as r:
                require(self.value(r,item)=='match','WRITE_UNCONFIRMED')
        self.check()

    def save(self):
        with self.document() as (doc,_):
            _invoke(doc,'Save',self.check)
            require(self.client.scalar(doc,'Saved') is True,'SAVE_UNCONFIRMED')
        self.check()

    def close_copy(self):
        # Only the temporary file we launched. No arguments to suppress a prompt.
        with self.document() as (doc,_):
            require(self.client.scalar(doc,'Saved') is True,'UNSAVED_WORK_COPY')
            _invoke(doc,'Close',self.check)

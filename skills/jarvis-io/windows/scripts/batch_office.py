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
    from office_pause import dispatch
    with dispatch(op):
        _call(obj,6,(c.c_long,c.POINTER(Guid),t.DWORD,t.WORD,c.POINTER(_Params),V,V,V),
              member.value,c.byref(null),0x0409,flags[op],c.byref(params),
              c.byref(ret) if ret is not None else None,None,None)


class Book(Sheet):
    properties=Sheet.properties|{'Application','Workbooks','Windows','Count','HasArray','Locked','Worksheets'}


class Doc(Paragraph):
    properties=Paragraph.properties|{'Documents','Windows','StoryType','Revisions','ProtectionType','Content',
                                     'Rows','Columns','Uniform','RowIndex','ColumnIndex','Cells'}

    @contextmanager
    def resolved_names(self,*objects):
        # A DISPID is valid only on its owning IDispatch object. Keep the
        # exact live references for one save group and never cache values.
        require(getattr(self,'_names',None) is None,'WORD_SCOPE_CHANGED')
        self._names={id(obj):(obj,obj.value,{}) for obj in objects}
        try:yield
        finally:self._names=None

    def _resolve_property(self,obj,name):
        names=getattr(self,'_names',None)
        if not names or id(obj) not in names:return super()._resolve_property(obj,name)
        ref,pointer,known=names[id(obj)]
        require(obj is ref and obj.value==pointer and pointer,'WORD_SCOPE_CHANGED')
        if name not in known:known[name]=super()._resolve_property(obj,name)
        return known[name]


def body_expected(items,n):
    """Available only when every paragraph of this private copy is in scope."""
    if {x.position for x in items}!=set(range(1,len(items)+1)):return None
    lines=['']*len(items)
    for entry in items[:n]:lines[entry.position-1]=entry.value
    return '\r'.join(lines)+'\r'


@contextmanager
def _paragraph(client,doc,n,check):
    with client.child(doc,'Paragraphs') as items:
        with _at(client,items,n,check) as r:yield r


@contextmanager
def _at(client,items,n,check,*,boundary=False,guard=None,doc=None):
    require(type(n) is int and 1<=n<=10000,'BAD_POSITION')
    require(n<=client.scalar(items,'Count'),'MISSING_PARAGRAPH')
    value=_Variant()
    try:
        with _arg(client,n) as index:_invoke(items,'Item',check,argument=index,ret=value)
        require(value.vt==9 and value.value.pointer,'NO_PARAGRAPH')
        with client.child(V(value.value.pointer),'Range') as r:
            require(client.scalar(r,'StoryType')==1,'MAIN_TEXT_REQUIRED')
            if not boundary:
                from word_revisions import target
                for section in ('Tables','Fields','ContentControls'):
                    with client.child(r,section) as group:
                        require(client.scalar(group,'Count')==0,'COMPLEX_WORD_TARGET')
                target(client,r,guard,doc)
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
        self.whole=False
        self.plain=frozenset()
        self.layout=()
        self.inspected_tables=set()

    def __enter__(self):
        b=self.ctx.binding()
        require(b.focus_class in (('excel7',) if self.excel else ('_wwg',)),'OFFICE_EDITOR_REQUIRED')
        self.client=(Book if self.excel else Doc)(b.focus)
        self.client.__enter__()
        try:
            if self.excel:
                from excel_runs import Cells
                self.matrix=Cells(self.client)
            elif self.ctx.plan.word_cells:
                from batch_records import snapshot
                self.layout=snapshot(self.ctx.plan,self.ctx.initial).word_layout
                require(self.layout,'WORD_LAYOUT_CHANGED')
            elif hasattr(self.ctx.store,'inputs'):
                from batch_records import snapshot
                original=self.ctx.store.inputs.context
                now=snapshot(self.ctx.plan,self.ctx.initial)
                self.plain=original.plain_blanks & now.plain_blanks
            with self.document() as (doc,_):
                live=getattr(self.ctx,'handoff',None)
                pending=bool(live and live.get('stage')!='verified_save' and live['attempted']>live['committed'])
                require(self.client.scalar(doc,'Saved') is (not pending),'UNSAVED_WORK_COPY')
                if not self.excel and not self.layout and body_expected(self.ctx.plan.items,0) is not None:
                    with self.client.child(doc,'Paragraphs') as group:
                        self.whole=self.client.scalar(group,'Count')==len(self.ctx.plan.items)
            return self
        except BaseException:
            self.client.__exit__(None,None,None)
            raise

    def __exit__(self,*args):self.client.__exit__(*args)

    def check(self):self.ctx.binding()

    @contextmanager
    def document(self,worksheet=None):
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
                    if worksheet is None or worksheet==self.ctx.plan.sheet:
                        yield doc,sheet
                    else:
                        with self.worksheet(doc,worksheet) as selected:yield doc,selected
        else:
            with client.child(client.obj,'Document') as doc:
                self.scope(doc)
                require(client.scalar(doc,'ProtectionType')==-1 and client.scalar(doc,'TrackRevisions') is False,
                        'WORD_NOT_EDITABLE')
                yield doc,None

    @contextmanager
    def worksheet(self,doc,name):
        """A named sheet in the already pinned workbook. Never select or activate other tabs."""
        require(self.excel and name in self.ctx.plan.sheets,'WORKSHEET_OUT_OF_SCOPE')
        client=self.client
        with client.child(doc,'Worksheets') as collection:
            target=_Variant()
            try:
                with _arg(client,name) as index:_invoke(collection,'Item',self.check,argument=index,ret=target)
                require(target.vt==9 and target.value.pointer,'EXCEL_SHEET_CHANGED')
                sheet=V(target.value.pointer)
                require(client.scalar(sheet,'Name')==name and client.scalar(sheet,'Visible')==-1
                        and client.scalar(sheet,'ProtectContents') is False,'EXCEL_SHEET_CHANGED')
                with client.child(sheet,'Parent') as book:self.scope(book)
                yield sheet
            finally:client.clear(c.byref(target))

    def scope(self,doc):
        client=self.client
        require(ntpath.normcase(client.scalar(doc,'FullName'))==ntpath.normcase(str(self.ctx.path))
                and client.scalar(doc,'ReadOnly') is False,'OFFICE_DOCUMENT_CHANGED')
        with client.child(doc,'Windows') as windows:require(client.scalar(windows,'Count')==1,'SHARED_OFFICE_WINDOW')
        self.check()

    @contextmanager
    def position(self,doc,sheet,item,run=None):
        if self.excel:
            client=self.client
            if self.ctx.plan.sheets:
                require(item.worksheet in self.ctx.plan.sheets and client.scalar(sheet,'Name')==item.worksheet,
                        'WORKSHEET_OUT_OF_SCOPE')
            if run:
                from excel_runs import checked
                checked(run)
                require(run.items[0]==item,'EXCEL_RUN_MISMATCH')
            obj=client._bounded_range(sheet,run.address) if run else client.address(sheet,item.position)
            with obj as r:
                from read_cached import coordinates
                x,y=coordinates(item.position)
                if self.ctx.plan.sheets:
                    with client.child(r,'Parent') as owner:
                        require(client.scalar(owner,'Name')==item.worksheet,'EXCEL_SHEET_CHANGED')
                require(client.scalar(r,'Row')==y and client.scalar(r,'Column')==x and
                        client.scalar(r,'CountLarge')==(len(run.items) if run else 1) and client.scalar(r,'MergeCells') is False and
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

    def groups(self,start,end):
        items=self.ctx.plan.items[start:end]
        if self.layout:
            for item in items:yield item,None
        elif self.excel:
            from excel_runs import runs
            for run in runs(items):
                yield run.items[0],run if len(run.items)>1 else None
        else:
            from word_runs import runs
            yield from runs(items,self.plain)

    @contextmanager
    def writing(self,start,end):
        if self.layout:
            from word_grid import scope
            with scope(self,start,end,writing=True) as targets:yield targets.write
            return
        if self.excel or end-start<2:
            yield self.write
            return
        from word_runs import writer
        with writer(self,self.ctx.plan.items[start:end]) as write:yield write

    def verify(self,start,end,*,empty=False):
        if start==end:return
        if self.layout:
            from word_grid import scope
            with scope(self,start,end) as targets:targets.verify_many(start,end,empty)
            return
        if self.excel:
            from itertools import groupby
            for worksheet,values in groupby(self.groups(start,end),key=lambda p:p[0].worksheet):
                with self.document(worksheet) as (doc,sheet):
                    for item,run in values:
                        self.check()
                        with self.position(doc,sheet,item,run) as r:
                            if run:self.matrix.verify_range(r,run,empty)
                            else:require(self.value(r,item)==('blank' if empty else 'match'),'LIVE_BATCH_MISMATCH')
            self.check()
            return
        with self.document() as (doc,sheet):
            if self.whole:
                # Compare the whole sequence, including the still-empty suffix,
                # in one read. Never read a different or partially approved range.
                expected=body_expected(self.ctx.plan.items,start if empty else end)
                with self.client.child(doc,'Content') as body:
                    self.check()
                    require(self.client.scalar(body,'StoryType')==1 and self.client.scalar(body,'Start')==0
                            and self.client.scalar(body,'End')==len(expected.encode('utf-16-le'))//2,
                            'LIVE_BATCH_MISMATCH')
                    require(field(self.client,body,'Text',expected)=='match','LIVE_BATCH_MISMATCH')
                    self.check()
                return
            import word_runs
            for entries in word_runs.spans(self.ctx.plan.items[start:end]):
                if len(entries)>=4:
                    word_runs.verify(self.client,doc,entries,empty,self.check)
                else:
                    for entry in entries:
                        self.check()
                        with self.position(doc,sheet,entry) as r:
                            require(self.value(r,entry)==('blank' if empty else 'match'),'LIVE_BATCH_MISMATCH')
            self.check()

    def write(self,item,run=None):
        require(not self.layout,'WORD_GRID_SCOPE_REQUIRED')
        client=self.client
        with self.document(item.worksheet) as (doc,sheet):
            with self.position(doc,sheet,item,run) as r:
                def bound():
                    self.check()
                    if self.excel and self.ctx.plan.sheets:
                        with client.child(client.obj,'ActiveSheet') as pinned:
                            require(client.scalar(pinned,'Name')==self.ctx.plan.sheet,'EXCEL_SHEET_CHANGED')
                        with client.child(client.obj,'SelectedSheets') as group:
                            require(client.scalar(group,'Count')==1,'EXCEL_GROUPED_SHEETS')
                        require(client.scalar(sheet,'Name')==item.worksheet and client.scalar(sheet,'Visible')==-1
                                and client.scalar(sheet,'ProtectContents') is False,'EXCEL_SHEET_CHANGED')
                        self.scope(doc)
                    if self.excel:
                        require(client.scalar(r,'HasFormula') is False and client.scalar(r,'HasArray') is False,
                                'EXCEL_CELL_CHANGED')
                    if run:self.matrix.verify_range(r,run,True)
                    else:require(self.value(r,item)=='blank','TARGET_NOT_EMPTY')
                    self.check()
                if self.excel and type(item.value) is str:
                    with _arg(client,'@') as fmt:_invoke(r,'NumberFormat',bound,argument=fmt)
                data=self.matrix.build(run) if run else _arg(client,item.value)
                with data as arg:
                    _invoke(r,'Value2' if self.excel else 'InsertBefore',bound,argument=arg)
                # Read the very same object while its COM reference is pinned.
                # The block check independently obtains new ranges before Save.
                self.check()
                if run:self.matrix.verify_range(r,run,False)
                else:require(self.value(r,item)=='match','WRITE_UNCONFIRMED')
        self.check()

    def save(self):
        with self.document() as (doc,_):
            _invoke(doc,'Save',self.check)
            require(self.client.scalar(doc,'Saved') is True,'SAVE_UNCONFIRMED')
        self.check()

    def confirm_saved(self):
        with self.document() as (doc,_):
            require(self.client.scalar(doc,'Saved') is True,'UNSAVED_WORK_COPY')
        self.check()

    def close_copy(self):
        # Only the temporary file we launched. No arguments to suppress a prompt.
        with self.document() as (doc,_):
            require(self.client.scalar(doc,'Saved') is True,'UNSAVED_WORK_COPY')
            _invoke(doc,'Close',self.check)

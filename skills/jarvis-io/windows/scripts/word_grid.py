"""Word main-story body and table coordinates. Never use the user's selection."""
from __future__ import annotations
from contextlib import contextmanager,ExitStack
import ctypes as c
from ctypes import wintypes as t
import ntpath

from batch_records import Item,Problem
from entry_readback import field
from office_window import _call,_Params,_Variant
from uia_point import Guid,V
from window_frame import require
from word_cells import cell_pos,parse_position,segment


def rows(items,sizes):
    """Partition into ordered full rows or individual positions. Never widen a partial row."""
    i=0
    while i<len(items):
        item=items[i]
        if type(item.position) is str:
            table,row,col=parse_position(item.position)
            require(1<=table<=len(sizes),'MISSING_WORD_POSITION')
            height,width=sizes[table-1]
            require(1<=row<=height and 1<=col<=width,'MISSING_WORD_POSITION')
            start=i
            count=0
            while (col==1 and count<32 and row+count<=height and i+width<=len(items)
                   and all(items[i+j-1].position==cell_pos(table,row+count,j) for j in range(1,width+1))):
                i+=width
                count+=1
            if i-start>=4:
                yield (table,row,count,width),items[start:i]
                continue
            i=start
        yield None,(item,)
        i+=1


def ordered_checks(items,layout):
    """Group only adjacent body paragraphs inside a single table-free gap."""
    i=0
    while i<len(items):
        item=items[i]
        j=i+1
        if type(item.position) is int:
            _,size,first=segment(layout,item.position)
            while (j<len(items) and j-i<128 and first+j-i<=size
                   and type(items[j].position) is int and items[j].position==item.position+j-i):
                j+=1
            yield ('body' if j>i+1 else 'item'),None,items[i:j]
        else:
            while j<len(items) and type(items[j].position) is str:j+=1
            for info,group in rows(items[i:j],layout[1]):
                yield ('rows' if info is not None else 'item'),info,group
        i=j


def row_text(group,width,empty):
    require(len(group)>0 and 1<=width<=63 and not len(group)%width,'WORD_TABLE_DIMENSIONS_CHANGED')
    mark='\r\x07'
    return ''.join(('' if empty else v.value)+mark+(mark if i%width==0 else '')
                   for i,v in enumerate(group,1))


def approved_span(items,sizes,start,end,empty):
    """A checkpoint may bisect a fully approved row. Validate both sides
    without including a cell the plan did not explicitly select.
    """
    require(0<=start<end<=len(items),'BAD_WORD_RANGE')
    left,right=start,end
    for index in (start,end-1):
        location=items[index].position
        if type(location) is not str:continue
        table,row,col=parse_position(location)
        require(1<=table<=len(sizes),'MISSING_WORD_POSITION')
        height,width=sizes[table-1]
        require(row<=height and col<=width,'MISSING_WORD_POSITION')
        a=index-col+1
        b=a+width
        if a<0 or b>len(items) or width<4:continue
        if all(items[a+j-1].position==cell_pos(table,row,j) for j in range(1,width+1)):
            left=min(left,a)
            right=max(right,b)
    filled=start if empty else end
    # Empty strings are read-only expectations, never passed to a writer.
    return tuple(items[i] if i<filled else Item(items[i].position,'') for i in range(left,right))


@contextmanager
def _item(client,tables,n,check,limit):
    from batch_office import _arg,_invoke
    require(type(n) is int and 1<=n<=limit,'BAD_WORD_TABLE')
    result=_Variant()
    try:
        with _arg(client,n) as index:_invoke(tables,'Item',check,argument=index,ret=result)
        require(result.vt==9 and result.value.pointer,'WORD_TABLE_UNAVAILABLE')
        yield V(result.value.pointer)
    finally:client.clear(c.byref(result))


def _table(client,tables,n,check):
    return _item(client,tables,n,check,64)


def geometry(client,table,size,check,recheck=None):
    height,width=size
    uniform=client.scalar(table,'Uniform')
    require(type(uniform) is bool,'SIMPLE_TABLE_REQUIRED')
    with client.child(table,'Columns') as columns:
        require(client.scalar(columns,'Count')==width,'WORD_TABLE_DIMENSIONS_CHANGED')
    with client.child(table,'Range') as span,client.child(span,'Cells') as cells:
        require(client.scalar(span,'StoryType')==1 and client.scalar(cells,'Count')==height*width,
                'WORD_TABLE_DIMENSIONS_CHANGED')
    with client.child(table,'Rows') as rows:
        require(client.scalar(rows,'Count')==height,'WORD_TABLE_DIMENSIONS_CHANGED')
        # First proof in each new editor covers every row. Later passes
        # repeat the global dimensions and the rows in this operation.
        # The saved XML pass always checks the entire grid for merged cells.
        if not uniform:
            for n in range(1,height+1) if recheck is None else sorted(recheck):
                require(1<=n<=height,'MISSING_WORD_POSITION')
                with _item(client,rows,n,check,500) as row,client.child(row,'Cells') as cells:
                    require(client.scalar(cells,'Count')==width,'WORD_TABLE_DIMENSIONS_CHANGED')
    check()


@contextmanager
def _cell(client,table,row,col,check,members=None,*,guard=None,doc=None):
    require(type(row) is int and type(col) is int and 1<=row<=500 and 1<=col<=63,'BAD_WORD_CELL')
    null=Guid()
    member=c.c_long()
    if members is not None and id(table) in members:
        ref,pointer,number=members[id(table)]
        require(ref is table and table.value==pointer and pointer,'WORD_TABLE_CHANGED')
        member.value=number
    else:
        name=t.LPWSTR('Cell')
        _call(table,5,(c.POINTER(Guid),c.POINTER(t.LPWSTR),t.UINT,t.DWORD,c.POINTER(c.c_long)),
              c.byref(null),c.byref(name),1,0x0409,c.byref(member))
        if members is not None:members[id(table)]=(table,table.value,member.value)
    pair=(_Variant*2)()
    for arg,value in zip(pair,(col,row)):
        arg.vt=3
        arg.value.number=value
    parameters=_Params(c.cast(pair,V),None,2,0)
    out=_Variant()
    try:
        check()
        _call(table,6,(c.c_long,c.POINTER(Guid),t.DWORD,t.WORD,c.POINTER(_Params),V,V,V),
              member.value,c.byref(null),0x0409,1,c.byref(parameters),c.byref(out),None,None)
        require(out.vt==9 and out.value.pointer,'WORD_CELL_UNAVAILABLE')
        point=V(out.value.pointer)
        require(client.scalar(point,'RowIndex')==row and client.scalar(point,'ColumnIndex')==col,
                'WORD_CELL_CHANGED')
        with client.child(point,'Range') as r:
            require(client.scalar(r,'StoryType')==1,'MAIN_TEXT_REQUIRED')
            from word_revisions import target
            for area in ('Fields','ContentControls','Paragraphs','Cells'):
                with client.child(r,area) as group:
                    require(client.scalar(group,'Count')==(1 if area in ('Paragraphs','Cells') else 0),
                            'COMPLEX_WORD_TARGET')
            target(client,r,guard,doc)
            yield r
    finally:client.clear(c.byref(out))


class Locations:
    def __init__(self,editor,doc,stack,items):
        self.editor=editor
        self.client=client=editor.client
        self.doc=doc
        self.guard=None
        self.stack=stack
        self.layout=editor.layout
        self.gaps,self.sizes=self.layout
        self.tables=stack.enter_context(client.child(doc,'Tables'))
        require(client.scalar(self.tables,'Count')==len(self.sizes),'WORD_TABLE_COUNT_CHANGED')
        self.loaded={}
        self.members={}
        self.authorized={}
        for item in items:
            if type(item.position) is str:
                t,y,_=parse_position(item.position)
                self.authorized.setdefault(t,set()).add(y)
        self.path=ntpath.normcase(str(editor.ctx.path))

    def table(self,index):
        require(1<=index<=len(self.sizes),'MISSING_WORD_POSITION')
        if index not in self.loaded:
            obj=self.stack.enter_context(_table(self.client,self.tables,index,self.editor.check))
            relevant=self.authorized.get(index,set()) if index in self.editor.inspected_tables else None
            geometry(self.client,obj,self.sizes[index-1],self.editor.check,relevant)
            self.editor.inspected_tables.add(index)
            self.loaded[index]=obj
        return self.loaded[index]

    def edge(self,n,member):
        with self.client.child(self.table(n),'Range') as r:
            require(self.client.scalar(r,'StoryType')==1,'MAIN_TEXT_REQUIRED')
            return self.client.scalar(r,member)

    def edges(self,index):
        a=self.edge(index,'End') if index else 0
        if index<len(self.sizes):
            b=self.edge(index+1,'Start')
        else:
            with self.client.child(self.doc,'Content') as content:b=self.client.scalar(content,'End')
        require(type(a) is int and type(b) is int and 0<=a<b,'WORD_RANGE_CHANGED')
        return a,b

    def verify_body(self,items):
        """Compare the exact requested paragraph run. Never read another gap or a table cell."""
        from word_runs import _range,expected
        from batch_office import _at
        client=self.client
        check=self.editor.check
        require(2<=len(items)<=128,'BAD_WORD_RANGE')
        reference=expected(items,False)
        index,size,first=segment(self.layout,items[0].position)
        last=first+len(items)-1
        require(last<=size,'BAD_WORD_RANGE')
        check()
        a,b=self.edges(index)
        with _range(client,self.doc,a,b,check) as gap,client.child(gap,'Paragraphs') as paras,ExitStack() as stack:
            require(client.scalar(paras,'Count')==size,'PARAGRAPH_COUNT_CHANGED')
            whole=first==1 and last==size
            if whole:
                left,right,block=a,b,gap
            else:
                head=stack.enter_context(_at(client,paras,first,check,boundary=True))
                tail=stack.enter_context(_at(client,paras,last,check,boundary=True))
                left,right=client.scalar(head,'Start'),client.scalar(tail,'End')
                require(a<=left<right<=b,'WORD_RANGE_CHANGED')
                block=stack.enter_context(_range(client,self.doc,left,right,check))
            for key in ('Tables','Fields','ContentControls','Revisions'):
                with client.child(block,key) as members:
                    require(client.scalar(members,'Count')==0,'COMPLEX_WORD_TARGET')
            if not whole:
                with client.child(block,'Paragraphs') as approved:
                    require(client.scalar(approved,'Count')==len(items),'PARAGRAPH_COUNT_CHANGED')
                require(client.scalar(head,'Start')==left and client.scalar(tail,'End')==right,'WORD_RANGE_CHANGED')
            check()
            require(client.scalar(block,'Start')==left and client.scalar(block,'End')==right
                    and self.edges(index)==(a,b),'WORD_RANGE_CHANGED')
            if (right-left!=len(reference.encode('utf-16-le'))//2 or
                    field(client,block,'Text',reference)!='match'):
                for item in items:self.verify(item,False)
                raise ValueError('WORD_RANGE_CHANGED')
            check()

    @contextmanager
    def point(self,item):
        from word_runs import _range
        from batch_office import _at
        client=self.client
        self.editor.check()
        if type(item.position) is str:
            t,y,x=parse_position(item.position)
            require(y in self.authorized.get(t,set()),'BAD_WORD_RANGE')
            table=self.table(t)
            rows,cols=self.sizes[t-1]
            require(y<=rows and x<=cols,'MISSING_WORD_POSITION')
            with _cell(client,table,y,x,self.editor.check,self.members,guard=self.guard,doc=self.doc) as r:
                yield r,'\r\x07'
        else:
            # Main-story Paragraphs also contains the paragraphs in cells.
            # Recompute the segment between two tables each time text shifts.
            i,count,local=segment(self.layout,item.position)
            a,b=self.edges(i)
            with _range(client,self.doc,a,b,self.editor.check) as span,client.child(span,'Paragraphs') as group:
                require(client.scalar(group,'Count')==count,'PARAGRAPH_COUNT_CHANGED')
                with _at(client,group,local,self.editor.check,guard=self.guard,doc=self.doc) as r:
                    require(a<=client.scalar(r,'Start')<client.scalar(r,'End')<=b,'WORD_RANGE_CHANGED')
                    yield r,'\r'

    def verify(self,item,empty):
        with self.point(item) as (r,end):
            self.editor.check()
            if field(self.client,r,'Text',('' if empty else item.value)+end)!='match':
                raise Problem('LIVE_BATCH_MISMATCH',item.position)
            self.editor.check()

    def verify_span(self,info,group,empty):
        from word_runs import _range
        n,start,height,width=info
        client=self.client
        check=self.editor.check
        reference=row_text(group,width,empty)
        check()
        with client.child(self.table(n),'Rows') as selected,ExitStack() as stack:
            def select(i):
                row=stack.enter_context(_item(client,selected,i,check,500))
                return stack.enter_context(client.child(row,'Range'))
            first=select(start)
            last=first if height==1 else select(start+height-1)
            a,b=client.scalar(first,'Start'),client.scalar(last,'End')
            # Range offsets count a CR+cell marker as one unit. Text returns
            # both characters and one extra marker after every complete row.
            if b-a!=len(reference.encode('utf-16-le'))//2-height*(width+1):
                for item in group:self.verify(item,empty)
                raise ValueError('WORD_RANGE_CHANGED')
            with _range(client,self.doc,a,b,check) as block:
                for k,count in (('Rows',height),('Cells',height*width),('Tables',1),('Fields',0),
                                 ('ContentControls',0),('Revisions',0),('Paragraphs',height*(width+1))):
                    with client.child(block,k) as members:
                        require(client.scalar(members,'Count')==count,'WORD_TABLE_DIMENSIONS_CHANGED')
                check()
                require(client.scalar(first,'Start')==a and client.scalar(last,'End')==b,'WORD_RANGE_CHANGED')
                if field(client,block,'Text',reference)!='match':
                    for item in group:self.verify(item,empty)
                    raise ValueError('WORD_RANGE_CHANGED')
                check()

    def verify_many(self,start,end,empty):
        checks=approved_span(self.editor.ctx.plan.items,self.sizes,start,end,empty)
        for kind,info,group in ordered_checks(checks,self.layout):
            if kind=='item':self.verify(group[0],False)
            elif kind=='body':self.verify_body(group)
            else:self.verify_span(info,group,False)

    def write(self,item):
        from batch_office import _arg,_invoke
        client=self.client
        with self.point(item) as (r,end),_arg(client,item.value) as value:
            def blank():
                self.editor.check()
                require(client.scalar(self.tables,'Count')==len(self.sizes) and
                        ntpath.normcase(client.scalar(self.doc,'FullName'))==self.path and
                        client.scalar(self.doc,'ReadOnly') is False and client.scalar(self.doc,'ProtectionType')==-1
                        and client.scalar(self.doc,'TrackRevisions') is False,'WORD_NOT_EDITABLE')
                if self.guard:self.guard.confirm(client,self.doc)
                if field(client,r,'Text',end)!='match':raise Problem('TARGET_NOT_EMPTY',item.position)
                self.editor.check()
            _invoke(r,'InsertBefore',blank,argument=value)
            self.editor.check()
            if field(client,r,'Text',item.value+end)!='match':raise Problem('WRITE_UNCONFIRMED',item.position)
            self.editor.check()


@contextmanager
def scope(editor,start,end,*,writing=False):
    from word_revisions import write_group
    with editor.document() as (doc,_),ExitStack() as stack:
        points=Locations(editor,doc,stack,editor.ctx.plan.items[start:end])
        stack.enter_context(editor.client.resolved_names(editor.client.obj,doc,points.tables))
        if writing:points.guard=stack.enter_context(write_group(editor,doc,end-start))
        yield points
        require(editor.client.scalar(points.tables,'Count')==len(points.sizes),'WORD_TABLE_COUNT_CHANGED')
        editor.check()

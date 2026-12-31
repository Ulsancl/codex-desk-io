"""Transfer fully selected, homogeneous lines and rectangles in the supplied order."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as t
from dataclasses import dataclass

from office_window import _Variant
from uia_point import V
from window_frame import api,require

VT_VARIANT=12
ARRAY_OF_VARIANTS=0x2000|VT_VARIANT


class Bounds(c.Structure):
    _fields_=[('count',t.ULONG),('lower',t.LONG)]


@dataclass(frozen=True)
class Run:
    items:tuple
    x:int
    y:int
    columns:int
    rows:int
    by_column:bool=False

    @property
    def address(self):return self.items[0].position+':'+self.items[-1].position

    @property
    def textual(self):return type(self.items[0].value) is str


def runs(items,limit=32):
    from read_cached import coordinates
    require(type(limit) is int and 1<=limit<=32,'BAD_TRANSFER_LIMIT')
    i=0
    while i<len(items):
        start=i
        x,y=coordinates(items[start].position)
        textual=type(items[start].value) is str
        dx=dy=0
        i+=1
        while (i<len(items) and i-start<limit and (type(items[i].value) is str)==textual
               and items[i].worksheet==items[start].worksheet):
            u,v=coordinates(items[i].position)
            if i-start==1:
                if (u-x,v-y) not in ((0,1),(1,0)):break
                dx,dy=u-x,v-y
            if (u,v)!=(x+dx*(i-start),y+dy*(i-start)):break
            i+=1
        span=i-start
        count=1
        # Only consume a wrap if every cell of the next row/column is
        # explicitly present. Never infer cells inside an enclosing box.
        while span>=2 and i+span<=len(items) and (count+1)*span<=limit:
            line=items[i:i+span]
            if not all(v.worksheet==items[start].worksheet and (type(v.value) is str)==textual
                       and coordinates(v.position)==(x+dx*k+dy*count,y+dy*k+dx*count)
                       for k,v in enumerate(line)):break
            i+=span
            count+=1
        columns,rows=((count,span) if dy else (span,count))
        yield Run(tuple(items[start:i]),x,y,columns,rows,by_column=bool(dy and count>1))


def checked(run):
    require(2<=len(run.items)<=32 and run==next(runs(run.items)),'DISCONTIGUOUS_TARGETS')


class Cells:
    """Documented Automation array API. No pointer arithmetic or arbitrary array shapes."""
    def __init__(self,client):
        self.client=client
        oa=client.oa
        self.dim=api(oa,'SafeArrayGetDim',t.UINT,V)
        self.lower=api(oa,'SafeArrayGetLBound',c.c_long,V,t.UINT,c.POINTER(t.LONG))
        self.upper=api(oa,'SafeArrayGetUBound',c.c_long,V,t.UINT,c.POINTER(t.LONG))
        self.size=api(oa,'SafeArrayGetElemsize',t.UINT,V)
        self.create=api(oa,'SafeArrayCreate',V,t.WORD,t.UINT,c.POINTER(Bounds))
        self.put=api(oa,'SafeArrayPutElement',c.c_long,V,c.POINTER(t.LONG),c.POINTER(_Variant))
        self.get=api(oa,'SafeArrayGetElement',c.c_long,V,c.POINTER(t.LONG),c.POINTER(_Variant))

    def validate(self,variant,run):
        require(variant.vt==ARRAY_OF_VARIANTS and variant.value.pointer,'EXCEL_ARRAY_REQUIRED')
        p=variant.value.pointer
        require(self.dim(p)==2 and self.size(p)==c.sizeof(_Variant),'BAD_CELL_MATRIX')
        for axis,count in ((1,run.rows),(2,run.columns)):
            a,b=t.LONG(),t.LONG()
            require(self.lower(p,axis,c.byref(a))==0 and self.upper(p,axis,c.byref(b))==0
                    and a.value==1 and b.value==count,'BAD_CELL_MATRIX')
        return p

    @staticmethod
    def index(run,i):
        require(type(i) is int and 0<=i<len(run.items),'BAD_CELL_MATRIX')
        if run.by_column:return (t.LONG*2)(1+i%run.rows,1+i//run.rows)
        return (t.LONG*2)(1+i//run.columns,1+i%run.columns)

    @contextmanager
    def build(self,run):
        from batch_office import _arg
        checked(run)
        out=_Variant()
        dims=(Bounds*2)(Bounds(run.rows,1),Bounds(run.columns,1))
        out.value.pointer=self.create(VT_VARIANT,2,dims)
        require(out.value.pointer,'NO_ARRAY_MEMORY')
        out.vt=ARRAY_OF_VARIANTS
        try:
            ptr=self.validate(out,run)
            for i,item in enumerate(run.items):
                with _arg(self.client,item.value) as arg:
                    require(self.put(ptr,self.index(run,i),c.byref(arg))==0,'EXCEL_ARRAY_BUILD_FAILED')
            yield out
        finally:self.client.clear(c.byref(out))

    def compare(self,variant,run,empty):
        p=self.validate(variant,run)
        for i,item in enumerate(run.items):
            v=_Variant()
            try:
                require(self.get(p,self.index(run,i),c.byref(v))==0,'EXCEL_READBACK_FAILED')
                if empty:
                    require(v.vt==0,'TARGET_NOT_EMPTY')
                elif run.textual:
                    n=len(item.value.encode('utf-16-le'))//2
                    require(v.vt==8 and v.value.pointer and self.client.length(v.value.pointer)==n
                            and item.matches(c.wstring_at(v.value.pointer,n)),'WRITE_UNCONFIRMED')
                else:
                    require(v.vt in (2,3,5),'NUMERIC_CELL_REQUIRED')
                    value={5:'floating',2:'word',3:'number'}[v.vt]
                    require(item.matches(getattr(v.value,value)),'WRITE_UNCONFIRMED')
            finally:self.client.clear(c.byref(v))

    def verify_range(self,r,run,empty):
        with self.client._property(r,'Value2') as variant:
            self.compare(variant,run,empty)

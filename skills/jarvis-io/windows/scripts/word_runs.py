"""Bulk comparisons, bounded plain paragraphs and per-paragraph insertion for styled text."""
from __future__ import annotations
from contextlib import contextmanager,ExitStack
import ctypes as c
from ctypes import wintypes as t
import ntpath
from typing import NamedTuple

from entry_readback import field
from office_window import _call,_Params,_Variant
from uia_point import Guid,V
from window_frame import require


def spans(items):
    """Preserve input order and never cross a gap or include neighboring text."""
    start=0
    for i in range(1,len(items)+1):
        if i==len(items) or i-start==128 or items[i].position!=items[i-1].position+1:
            yield items[start:i]
            start=i


class BlankBlock(NamedTuple):
    items:tuple


def runs(items,plain):
    """Multi-paragraph input is restricted to adjacent, unformatted blank slots."""
    i=0
    while i<len(items):
        j=i+1
        if items[i].position in plain:
            while (j<len(items) and j-i<32 and items[j].position in plain
                   and items[j].position==items[j-1].position+1):j+=1
        if j-i<4:
            yield items[i],None
            i+=1
        else:
            yield items[i],BlankBlock(tuple(items[i:j]))
            i=j


def expected(items,empty):
    require(type(empty) is bool and 1<=len(items)<=128 and
            all(type(v.position) is int and 1<=v.position<=10000
                and v.position==items[0].position+i for i,v in enumerate(items)),'DISCONTIGUOUS_TARGETS')
    return '\r'*len(items) if empty else ''.join(item.value+'\r' for item in items)


@contextmanager
def _range(client,doc,first,last,check):
    require(type(first) is int and type(last) is int and 0<=first<last<2**31,'WORD_RANGE_CHANGED')
    null=Guid()
    label=t.LPWSTR('Range')
    member=c.c_long()
    _call(doc,5,(c.POINTER(Guid),c.POINTER(t.LPWSTR),t.UINT,t.DWORD,c.POINTER(c.c_long)),
          c.byref(null),c.byref(label),1,0x0409,c.byref(member))
    # Document.Range(Start, End). IDispatch receives positional arguments in reverse.
    values=(_Variant*2)()
    for slot,offset in zip(values,(last,first)):
        slot.vt=3
        slot.value.number=offset
    args=_Params(c.cast(values,V),None,2,0)
    out=_Variant()
    try:
        check()
        _call(doc,6,(c.c_long,c.POINTER(Guid),t.DWORD,t.WORD,c.POINTER(_Params),V,V,V),
              member.value,c.byref(null),0x0409,1,c.byref(args),c.byref(out),None,None)
        require(out.vt==9 and out.value.pointer,'WORD_RANGE_UNAVAILABLE')
        segment=V(out.value.pointer)
        require(client.scalar(segment,'StoryType')==1 and client.scalar(segment,'Start')==first
                and client.scalar(segment,'End')==last,'WORD_RANGE_CHANGED')
        yield segment
    finally:client.clear(c.byref(out))


def verify(client,doc,items,empty,check):
    from batch_office import _at
    literal=expected(items,empty)
    # Boundary objects supply only offsets. Inspect protections, content and
    # count on the complete range, including both endpoints, before reading.
    with client.child(doc,'Paragraphs') as group,ExitStack() as stack:
        first=stack.enter_context(_at(client,group,items[0].position,check,boundary=True))
        last=stack.enter_context(_at(client,group,items[-1].position,check,boundary=True))
        a,b=client.scalar(first,'Start'),client.scalar(last,'End')
        require(b-a==len(literal.encode('utf-16-le'))//2,'LIVE_BATCH_MISMATCH')
        with _range(client,doc,a,b,check) as segment:
            for area in ('Tables','Fields','ContentControls','Revisions','Paragraphs'):
                with client.child(segment,area) as members:
                    count=len(items) if area=='Paragraphs' else 0
                    require(client.scalar(members,'Count')==count,'COMPLEX_WORD_TARGET')
            check()
            require(client.scalar(first,'Start')==a and client.scalar(last,'End')==b
                    and field(client,segment,'Text',literal)=='match','LIVE_BATCH_MISMATCH')
            check()
            return a,b


def replace_blanks(editor,doc,items,check):
    """Preserve paragraph count and the final mark. No arbitrary selection or offset."""
    from batch_office import _arg
    require(4<=len(items)<=32 and all(i.position in editor.plain for i in items),'PLAIN_BLANKS_REQUIRED')
    payload=expected(items,False)[:-1]
    client=editor.client
    start,end=verify(client,doc,items,True,editor.check)
    require(end-start==len(items),'WORD_RANGE_CHANGED')
    separators='\r'*(len(items)-1)
    with _range(client,doc,start,end-1,editor.check) as r,_arg(client,payload) as arg:
        label=t.LPWSTR('Text')
        member=c.c_long()
        null=Guid()
        _call(r,5,(c.POINTER(Guid),c.POINTER(t.LPWSTR),t.UINT,t.DWORD,c.POINTER(c.c_long)),
              c.byref(null),c.byref(label),1,0x0409,c.byref(member))
        key=c.c_long(-3)
        args=_Params(c.cast(c.byref(arg),V),c.cast(c.byref(key),V),1,1)
        check()
        require(client.scalar(r,'Start')==start and client.scalar(r,'End')==end-1 and
                field(client,r,'Text',separators)=='match','TARGET_NOT_EMPTY')
        editor.check()
        from office_pause import dispatch
        with dispatch('Text'):
            _call(r,6,(c.c_long,c.POINTER(Guid),t.DWORD,t.WORD,c.POINTER(_Params),V,V,V),
                  member.value,c.byref(null),0x0409,4,c.byref(args),None,None,None)
        editor.check()
        # Check the exact object we just wrote. The full paragraph block is
        # independently located and inspected again immediately before Save.
        require(client.scalar(r,'Start')==start
                and client.scalar(r,'End')==start+len(payload.encode('utf-16-le'))//2
                and field(client,r,'Text',payload)=='match','WRITE_UNCONFIRMED')
        editor.check()


@contextmanager
def writer(editor,items):
    """Keep the same verified objects alive only until the next save boundary."""
    from batch_office import _arg,_at,_invoke,_word_value
    from word_revisions import write_group
    client=editor.client
    require(not editor.excel and editor.ctx.plan.app=='word','WORD_ONLY')
    name=ntpath.normcase(str(editor.ctx.path))
    with editor.document() as (doc,_),ExitStack() as stack:
        def use(obj,key):return stack.enter_context(client.child(obj,key))
        application=use(client.obj,'Application')
        documents=use(application,'Documents')
        windows=use(doc,'Windows')
        paragraphs=use(doc,'Paragraphs')
        stack.enter_context(client.resolved_names(client.obj,doc,documents,windows,paragraphs))
        total=client.scalar(paragraphs,'Count')
        individual=sum(run is None for _,run in runs(items,editor.plain))
        guard=stack.enter_context(write_group(editor,doc,individual))

        def check():
            editor.check()
            require(client.scalar(client.obj,'Hwnd')&0xffffffff==editor.ctx.pin['hwnd'],'OFFICE_WINDOW_CHANGED')
            require(client.scalar(documents,'Count')==1 and client.scalar(windows,'Count')==1,'SHARED_OFFICE_PROCESS')
            require(ntpath.normcase(client.scalar(doc,'FullName'))==name
                    and client.scalar(doc,'ReadOnly') is False,'OFFICE_DOCUMENT_CHANGED')
            require(client.scalar(doc,'ProtectionType')==-1 and client.scalar(doc,'TrackRevisions') is False,
                    'WORD_NOT_EDITABLE')
            require(client.scalar(paragraphs,'Count')==total,'PARAGRAPH_COUNT_CHANGED')
            editor.check()

        def write(item,run=None):
            editor.check()
            if run is not None:
                require(type(run) is BlankBlock and run.items[0]==item,'WORD_RUN_MISMATCH')
                replace_blanks(editor,doc,run.items,check)
                return
            with _at(client,paragraphs,item.position,editor.check,guard=guard,doc=doc) as r:
                with _arg(client,item.value) as value:
                    def blank():
                        check()
                        if guard:guard.confirm(client,doc)
                        require(_word_value(client,r,item)=='blank','TARGET_NOT_EMPTY')
                        editor.check()
                    _invoke(r,'InsertBefore',blank,argument=value)
                editor.check()
                require(_word_value(client,r,item)=='match','WRITE_UNCONFIRMED')
        yield write
        check()

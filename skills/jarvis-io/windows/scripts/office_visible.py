"""Read only the displayed text and native indices at verified grid-cell centers."""
from __future__ import annotations
import ctypes as c
from ctypes import wintypes as t
import ntpath
from contextlib import contextmanager
from dataclasses import dataclass

from office_window import OfficeWindow,_Variant,_Params,_call
from uia_point import Guid,V
from window_frame import require


class PointReader(OfficeWindow):
    properties=frozenset(('Hwnd','ActiveSheet','Name','Parent','FullName','Document','Visible','ProtectContents',
                          'ProtectionType','TrackRevisions','Row','Column','Count','MergeCells','Cells','StoryType',
                          'RowIndex','ColumnIndex','Rows','Columns','Range','Text','Tables','Uniform','Font','Hidden','Fields',
                          'ContentControls','Revisions','Start'))

    @contextmanager
    def _object(self,obj,member,numbers):
        """Fixed read-only Office queries. No caller-provided methods or indices."""
        require(member in ('RangeFromPoint','Item') and
                ((member=='RangeFromPoint' and len(numbers)==2 and obj is self.obj) or
                 (member=='Item' and numbers==(1,))),'BAD_TABLE_QUERY')
        code=self._resolve_property(obj,member)
        variants=(_Variant*len(numbers))()
        for i,n in enumerate(reversed(numbers)):
            require(type(n) is int and -(2**31)<=n<2**31,'BAD_TABLE_POINT')
            variants[i].vt=3
            variants[i].value.number=n
        args=_Params(c.cast(variants,V),None,len(numbers),0)
        value=_Variant()
        zero=Guid()
        try:
            _call(obj,6,(c.c_long,c.POINTER(Guid),t.DWORD,t.WORD,c.POINTER(_Params),c.POINTER(_Variant),V,V),
                  code,c.byref(zero),0x0409,3 if member=='Item' else 1,c.byref(args),c.byref(value),None,None)
            require(value.vt==9 and value.value.pointer,'NO_VISIBLE_CELL')
            yield V(value.value.pointer)
        finally:self.clear(c.byref(value))

    def _text(self,cell,word):
        with self._property(cell,'Text') as raw:
            require(raw.vt==8 and raw.value.pointer,'NO_VISIBLE_CELL')
            count=self.length(raw.value.pointer)
            require(0<count<=180,'BAD_DISPLAY_VALUE')
            text=c.wstring_at(raw.value.pointer,count)
        if word:
            require(text.endswith('\r\x07'),'WORD_CELL_REQUIRED')
            text=text[:-2]
        require(text and not any(ord(k)<32 for k in text),'SINGLE_LINE_REQUIRED')
        return text

    def identity(self,app,window,name):
        require(self.scalar(self.obj,'Hwnd')&0xffffffff==window,'OFFICE_WINDOW_CHANGED')
        if app=='word':
            with self.child(self.obj,'Document') as doc:
                require(self.scalar(doc,'ProtectionType')==-1 and self.scalar(doc,'TrackRevisions') is False,
                        'WORD_SCOPE_CHANGED')
                path=self.scalar(doc,'FullName')
                sheet=None
        else:
            require(app=='excel','DOCUMENT_VIEW_UNAVAILABLE')
            with self.child(self.obj,'ActiveSheet') as page:
                require(self.scalar(page,'Visible')==-1 and self.scalar(page,'ProtectContents') is False,
                        'EXCEL_SHEET_CHANGED')
                sheet=self.scalar(page,'Name')
                with self.child(page,'Parent') as doc:path=self.scalar(doc,'FullName')
        require(ntpath.isabs(path) and len(ntpath.splitdrive(path)[0])==2 and
                ntpath.basename(path)==name,'OFFICE_DOCUMENT_CHANGED')
        return (path,sheet)

    def cell(self,app,point,identity):
        with self._object(self.obj,'RangeFromPoint',point) as region:
            if app=='excel':
                require(self.scalar(region,'Count')==1 and self.scalar(region,'MergeCells') is False,
                        'SINGLE_CELL_REQUIRED')
                with self.child(region,'Parent') as page:
                    require(self.scalar(page,'Name')==identity[1],'EXCEL_SHEET_CHANGED')
                    with self.child(page,'Parent') as doc:
                        require(self.scalar(doc,'FullName')==identity[0],'OFFICE_DOCUMENT_CHANGED')
                row,col=(self.scalar(region,k) for k in ('Row','Column'))
                return Cell(row,col,None,self._text(region,False))
            require(app=='word' and self.scalar(region,'StoryType')==1,'MAIN_TEXT_REQUIRED')
            with self.child(region,'Cells') as cells:
                require(self.scalar(cells,'Count')==1,'SINGLE_CELL_REQUIRED')
                with self._object(cells,'Item',(1,)) as one:
                    row,col=(self.scalar(one,k) for k in ('RowIndex','ColumnIndex'))
                    with self.child(one,'Range') as part:
                        require(self.scalar(part,'StoryType')==1,'MAIN_TEXT_REQUIRED')
                        with self.child(part,'Document') as doc:
                            require(self.scalar(doc,'FullName')==identity[0],'OFFICE_DOCUMENT_CHANGED')
                        with self.child(part,'Font') as font:
                            require(self.scalar(font,'Hidden')==0,'HIDDEN_TEXT')
                        for k in ('Fields','ContentControls','Revisions'):
                            with self.child(part,k) as group:
                                require(self.scalar(group,'Count')==0,'COMPLEX_WORD_TARGET')
                        with self.child(part,'Tables') as group:
                            require(self.scalar(group,'Count')==1,'SINGLE_TABLE_REQUIRED')
                            with self._object(group,'Item',(1,)) as table:
                                require(type(self.scalar(table,'Uniform')) is bool,'TABLE_GRID_UNCLEAR')
                                with self.child(table,'Rows') as rows, self.child(table,'Columns') as columns:
                                    height,width=self.scalar(rows,'Count'),self.scalar(columns,'Count')
                                    require(1<=row<=height<=500 and 1<=col<=width<=63,'TABLE_GRID_UNCLEAR')
                                with self.child(one,'Row') as current,self.child(current,'Cells') as row_cells:
                                    require(self.scalar(row_cells,'Count')==width,'TABLE_GRID_UNCLEAR')
                                with self.child(table,'Range') as block,self.child(block,'Cells') as all_cells:
                                    require(self.scalar(all_cells,'Count')==width*height,'TABLE_GRID_UNCLEAR')
                                    index=self.scalar(block,'Start')
                        return Cell(row,col,index,self._text(part,True))


@dataclass(frozen=True)
class Cell:
    row:int
    column:int
    table:int|None
    text:str

    def __post_init__(self):
        require(type(self.row) is int and self.row>0 and type(self.column) is int and self.column>0
                and (self.table is None or type(self.table) is int and self.table>=0),'NO_VISIBLE_CELL')

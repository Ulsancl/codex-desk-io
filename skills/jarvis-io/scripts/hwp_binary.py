"""Read selected HWP 5 body records. Never open, convert or execute embedded objects.
본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
https://swlab.hancom.com/support/downloadCenter/hwpOwpml
"""
from __future__ import annotations

import re
import struct
import zlib

from local_files import MIB,require
from package_io import Grid

NOTICE='본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.'
MAX_PART=8*MIB
PARA=66
TEXT=67
CONTROL=71
LIST=72
TABLE=77


def _expand(raw,maximum):
    stream=zlib.decompressobj(-15)
    try:out=stream.decompress(raw,maximum+1)
    except zlib.error:raise ValueError('INVALID_HWP_COMPRESSION') from None
    require(len(out)<=maximum,'EXPANSION_LIMIT')
    require(stream.eof and not stream.unconsumed_tail,'INCOMPLETE_HWP_SECTION')
    if stream.unused_data:
        # Some writers append an integrity trailer to the raw deflate stream.
        require(stream.unused_data==struct.pack('<II',zlib.crc32(out),len(out)),'BAD_SECTION_TRAILER')
    return out


def _records(data):
    offset=0
    rows=[]
    previous=-1
    while offset<len(data):
        require(offset+4<=len(data) and len(rows)<160000,'BAD_HWP_RECORD')
        word=struct.unpack_from('<I',data,offset)[0]
        offset+=4
        tag,level,length=word&1023,(word>>10)&1023,word>>20
        if length==4095:
            require(offset+4<=len(data),'BAD_HWP_RECORD')
            length=struct.unpack_from('<I',data,offset)[0]
            offset+=4
        require(offset+length<=len(data) and level<=min(64,previous+1),'BAD_HWP_RECORD')
        rows.append((tag,level,data[offset:offset+length]))
        previous=level
        offset+=length
    require(rows and rows[0][:2]==(PARA,0),'MISSING_HWP_PARAGRAPH')
    return rows


def _blocks(rows,start,end,level,tag):
    anchor=None
    for i in range(start,end):
        t,l,_=rows[i]
        if l<level:break
        if l==level and t==tag:
            if anchor is not None:yield anchor,i
            anchor=i
    if anchor is not None:yield anchor,end


def _characters(raw,warnings):
    require(len(raw)%2==0 and len(raw)<=512*1024,'BAD_HWP_TEXT')
    result=[]
    flags=set()
    start=pos=0
    def ordinary(end):
        if end==start:return
        try:s=raw[start:end].decode('utf-16le')
        except UnicodeError:raise ValueError('BAD_HWP_TEXT') from None
        if re.search(r'[\ue000-\uf8ff\ufffe\uffff]',s):flags.add('private_or_unsupported_glyph')
        result.append(s)
    while pos<len(raw):
        value=raw[pos]|(raw[pos+1]<<8)
        if value>=32:
            pos+=2
            continue
        ordinary(pos)
        width=16 if 1<=value<=23 and value not in (10,13) else 2
        if width==16:
            require(pos+16<=len(raw) and raw[pos:pos+2]==raw[pos+14:pos+16],'TRUNCATED_HWP_CONTROL')
        if value==13:require(pos+2==len(raw),'BAD_PARAGRAPH_END')
        elif value==9:result.append('\t')
        elif value==10:result.append('\n')
        elif value in (30,31):result.append(' ')
        elif value in (3,4):flags.add('field_result_unverified')
        elif value==24:
            result.append('\u00ad')
            flags.add('conditional_hyphen')
        elif value!=2:
            result.append('\ufffc')
            flags.add('control_omitted')
        pos+=width
        start=pos
    ordinary(pos)
    warnings.update(flags)
    return ''.join(result),bool(flags)


def _paragraph(rows,index,end,warnings):
    tag,level,header=rows[index]
    require(tag==PARA and len(header)>=22,'BAD_HWP_PARAGRAPH')
    count=struct.unpack_from('<I',header)[0]&0x7fffffff
    runs=[raw for t,l,raw in rows[index+1:end] if t==TEXT and l==level+1]
    if not runs:
        require(count<=1,'MISSING_HWP_TEXT')
        return '',False
    require(len(runs)==1 and len(runs[0])==2*count,'BAD_HWP_TEXT_LENGTH')
    return _characters(runs[0],warnings)


class HwpGrid(Grid):
    def __init__(self,rows,cols):
        super().__init__(rows,cols)
        self.unverified=set()

    def select(self,index,rows,columns):
        out=super().select(index,rows,columns)
        marked=[[r,c] for r,c in sorted(self.unverified)
                if rows[0]<=r<=rows[1] and columns[0]<=c<=columns[1]]
        if marked:out['unverified_cells']=marked
        return out


def _table(records,pos,end,warnings,budget):
    data=records[pos][2]
    require(len(data)>=20,'BAD_HWP_TABLE')
    n,m=struct.unpack_from('<HH',data,4)
    require(n*m<=budget and len(data)>=20+2*n,'BAD_HWP_TABLE')
    grid=HwpGrid(n,m)
    for first,stop in _blocks(records,pos+1,end,2,LIST):
        payload=records[first][2]
        require(len(payload)>=34,'BAD_HWP_CELL')
        count=struct.unpack_from('<H',payload)[0]
        x,y,w,h=struct.unpack_from('<4H',payload,8)
        chunks=[]
        uncertain=False
        for i,j in _blocks(records,first+1,stop,2,PARA):
            text,marked=_paragraph(records,i,j,warnings)
            chunks.append(text)
            uncertain|=marked
        require(count and count==len(chunks),'BAD_HWP_CELL_PARAGRAPHS')
        grid.add(y+1,x+1,h,w,'\n'.join(chunks))
        if uncertain:grid.unverified.add((y+1,x+1))
    return grid.finish()


class Hwp:
    kind='hwp'
    unit='section'

    def __init__(self,storage):
        self.storage=storage
        header=storage.get(('FileHeader',),256)
        require(len(header)==256 and header[:32]==b'HWP Document File'.ljust(32,b'\0'),'BAD_HWP_HEADER')
        version,flags,license_flags=struct.unpack_from('<III',header,32)
        require(version>>16==0x0500,'UNSUPPORTED_HWP_VERSION')
        protected=sum(1<<k for k in (1,2,4,8,10,13))
        require(not flags&protected and not license_flags&2,'PROTECTED_HWP')
        require(not flags&(1<<14) and not flags>>18,'UNSUPPORTED_HWP_FLAGS')
        require(('viewtext',) not in storage.directories,'PROTECTED_HWP')
        self.compressed=bool(flags&1)
        parts=[]
        for path in storage.entries:
            if path[:1]!=('bodytext',):continue
            require(len(path)==2 and re.fullmatch(r'section(?:0|[1-9][0-9]{0,3})',path[1]),
                    'UNSUPPORTED_BODY_STREAM')
            parts.append(int(path[1][7:]))
        require(1<=len(parts)<=512 and sorted(parts)==list(range(len(parts))),'MISSING_HWP_SECTION')
        self.parts=[('bodytext','section'+str(i)) for i in range(len(parts))]
        self.remaining=32*MIB
        self.cells=150000

    def load(self,index):
        require(type(index) is int and 1<=index<=len(self.parts),'PART_NOT_FOUND')
        limit=min(self.remaining,MAX_PART)
        raw=self.storage.get(self.parts[index-1],MAX_PART)
        body=_expand(raw,limit) if self.compressed else raw
        require(len(body)<=limit,'EXPANSION_LIMIT')
        self.remaining-=len(body)
        records=_records(body)
        require(all(tag==PARA for tag,level,_ in records if level==0),'BAD_HWP_SECTION')
        paragraphs=[]
        tables=[]
        warnings={'body_text_only'}
        for first,stop in _blocks(records,0,len(records),0,PARA):
            text,_=_paragraph(records,first,stop,warnings)
            paragraphs.append(text)
            require(len(paragraphs)<=50000,'TEXT_LIMIT')
            for i in range(first+1,stop):
                tag,level,payload=records[i]
                if tag!=CONTROL or level!=1 or payload[:4]!=b' lbt':continue
                k=i+1
                while k<stop and records[k][1]>1:k+=1
                ids=[j for j in range(i+1,k) if records[j][0]==TABLE and records[j][1]==2]
                require(len(ids)==1 and not any(t==TABLE and l>2 for t,l,_ in records[i+1:k]),
                        'UNSUPPORTED_NESTED_HWP_TABLE')
                require(len(tables)<256,'TABLE_LIMIT')
                grid=_table(records,ids[0],k,warnings,self.cells)
                self.cells-=len(grid.covered)
                tables.append(grid)
        return dict(paragraphs=paragraphs,tables=tables,images=[],charts=[],warnings=sorted(warnings))

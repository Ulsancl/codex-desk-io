"""Small constructed HWP/CFB test bytes. Not a full word processor or a shippable document.
본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
"""
from __future__ import annotations

import struct
import zlib

FREE=0xffffffff
END=0xfffffffe
FAT=0xfffffffd


def control(code,payload=b''):
    return struct.pack('<H12sH',code,payload,code)


def record(tag,depth,payload,*,long=False):
    large=long or len(payload)>=4095
    size=4095 if large else len(payload)
    return struct.pack('<I',tag|(depth<<10)|(size<<20))+(struct.pack('<I',len(payload)) if large else b'')+payload


def paragraph(text,depth=0,*,long=False):
    buf=(text.encode('utf-16le') if isinstance(text,str) else text)+b'\r\0'
    header=struct.pack('<I',0x80000000|len(buf)//2)+bytes(20)
    return record(66,depth,header)+(record(67,depth+1,buf,long=long) if len(buf)>2 else b'')+record(68,depth+1,bytes(8))


def grid(cells,rows=3,columns=3):
    out=[record(71,1,b' lbt'+bytes(38)),record(77,2,struct.pack('<IHH',0,rows,columns)+bytes(14+rows*2))]
    for row,col,rs,cs,text in cells:
        phrases=text if isinstance(text,list) else [text]
        payload=struct.pack('<IIHHHH',len(phrases),0,col-1,row-1,cs,rs)+bytes(31)
        out.append(record(72,2,payload))
        out.extend(paragraph(s,2) for s in phrases)
    return b''.join(out)


def sample():
    return (paragraph('검증용 자료')+paragraph(control(11,b' lbt'))+
            grid([(1,1,1,1,'구분'),(1,2,1,1,'수량'),(1,3,1,1,'비고'),
                  (2,1,1,1,'항목 A'),(2,2,1,1,'0'),(2,3,2,1,['두 행','공통']),
                  (3,1,1,1,'항목 B'),(3,2,1,1,'12')])+paragraph('본문 끝'))


def deflated(data,trailer=True):
    codec=zlib.compressobj(level=6,wbits=-15)
    raw=codec.compress(data)+codec.flush()
    if trailer:raw+=struct.pack('<II',zlib.crc32(data),len(data))
    return raw


def container(sections=None,*,flags=1,rights=0,v4=False,version=0x05000302,raw=False):
    """Small two-level storage with one FAT sector, short streams and optional large streams."""
    sections=sections or [sample()]
    block=4096 if v4 else 512
    def pad(payload,n):return payload+b'\0'*(-len(payload)%n)
    def entry(label,kind,*,left=FREE,right=FREE,child=FREE,start=END,length=0):
        name=(label+'\0').encode('utf-16le')
        out=bytearray(128)
        out[:len(name)]=name
        struct.pack_into('<HBBIII',out,64,len(name),kind,1,left,right,child)
        struct.pack_into('<IQ',out,116,start,length)
        return out
    def chain(data,start,n):
        for i in range(n):data[start+i]=start+i+1 if i+1<n else END
    header=b'HWP Document File'.ljust(32,b'\0')+struct.pack('<IIII',version,flags,rights,4)+bytes(208)
    payloads=[header,'PREVIEW NOT BODY'.encode('utf-16le')]
    payloads.extend(deflated(v) if flags&1 and not raw else v for v in sections)
    n_dirs=((3+len(sections)+1)*128+block-1)//block
    fat=[FREE]*(block//4)
    fat[0]=FAT
    chain(fat,1,n_dirs)
    mini=[FREE]*(block//4)
    chains=[]
    small=b''
    large=[]
    for p in payloads:
        if len(p)<4096:
            start=len(small)//64
            extra=pad(p,64)
            chain(mini,start,len(extra)//64)
            small+=extra
            chains.append((start,len(p)))
        else:
            chains.append(None)
            large.append(p)
    mini_sid=1+n_dirs
    root_sid=mini_sid+1
    fat[mini_sid]=END
    body=pad(small,block)
    chain(fat,root_sid,len(body)//block)
    for p in large:
        start=root_sid+len(body)//block
        content=pad(p,block)
        chain(fat,start,len(content)//block)
        body+=content
        chains[chains.index(None)]=(start,len(p))
    dirs=[entry('Root Entry',5,child=1,start=root_sid,length=len(small)),
          entry('BodyText',1,left=3,right=2,child=4)]
    for i,(sid,n) in enumerate(chains):
        name=['FileHeader','PrvText'][i] if i<2 else 'Section'+str(i-2)
        dirs.append(entry(name,2,right=i+3 if 2<=i<len(chains)-1 else FREE,start=sid,length=n))
    meta=bytearray(block)
    meta[:8]=bytes.fromhex('d0cf11e0a1b11ae1')
    struct.pack_into('<5H',meta,24,62,4 if v4 else 3,0xfffe,12 if v4 else 9,6)
    struct.pack_into('<9I',meta,40,n_dirs if v4 else 0,1,1,0,4096,mini_sid,1,END,0)
    struct.pack_into('<109I',meta,76,0,*([FREE]*108))
    pack='<'+str(block//4)+'I'
    return bytes(meta)+struct.pack(pack,*fat)+pad(b''.join(dirs),block)+struct.pack(pack,*mini)+body

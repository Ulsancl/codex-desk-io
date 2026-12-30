"""Read bounded, in-memory Microsoft compound documents. No activation or path extraction."""
from __future__ import annotations

from dataclasses import dataclass
import struct

from local_files import MIB,require

FREE=0xffffffff
END=0xfffffffe
FAT=0xfffffffd
DIF=0xfffffffc
SIGNATURE=bytes.fromhex('d0cf11e0a1b11ae1')


def _ceil(n,d):
    return (n+d-1)//d


def _ids(data):
    require(len(data)%4==0,'BAD_ALLOCATION')
    return struct.unpack('<'+str(len(data)//4)+'I',data)


@dataclass(frozen=True)
class Stream:
    size:int
    offsets:tuple
    chunk:int


class Compound:
    """Validate all allocation chains, then read only named streams."""
    def __init__(self,data):
        require(type(data) is bytes and 512<=len(data)<=32*MIB and data[:8]==SIGNATURE,'BAD_COMPOUND')
        self.data=data
        version,endian,shift,mini=struct.unpack_from('<4H',data,26)
        require((version,shift) in ((3,9),(4,12)) and endian==0xfffe and mini==6,'BAD_COMPOUND_VERSION')
        self.size=1<<shift
        require(len(data)%self.size==0,'BAD_COMPOUND_SIZE')
        self.count=len(data)//self.size-1
        per=self.size//4
        dirs,fats,root,_,cutoff,mini_start,mini_count,dif_start,dif_count=struct.unpack_from('<9I',data,40)
        require(self.count>=2 and (version==4 or dirs==0) and cutoff==4096 and
                _ceil(self.count,per)<=fats<=min(1024,self.count) and
                dif_count==_ceil(max(0,fats-109),per-1) and
                mini_count<=min(self.count,_ceil(len(data),64*per)+1),'BAD_COMPOUND_HEADER')
        self.used=set()
        ids=list(_ids(data[76:512]))
        expansion=[]
        ptr=dif_start
        for _ in range(dif_count):
            self._claim(ptr)
            expansion.append(ptr)
            block=_ids(self._sector(ptr))
            ids.extend(block[:-1])
            ptr=block[-1]
        require(ptr==END or (not dif_count and ptr==FREE),'BAD_DIFAT_CHAIN')
        require(all(i==FREE for i in ids[fats:]),'BAD_DIFAT_LENGTH')
        ids=ids[:fats]
        for i in ids:self._claim(i)
        self.fat=_ids(b''.join(self._sector(i) for i in ids))
        require(all(self.fat[i]==FAT for i in ids) and all(self.fat[i]==DIF for i in expansion),
                'INVALID_SECTOR_ROLE')
        directory=self._chain(root,dirs if version==4 else None,2*MIB//self.size)
        require(directory,'MISSING_DIRECTORY')
        raw=b''.join(self._sector(i) for i in directory)
        entries=[raw[i:i+128] for i in range(0,len(raw),128)]
        require(entries[0][66]==5 and self._name(entries[0])=='Root Entry' and
                self._links(entries[0])[:2]==(FREE,FREE),'MISSING_ROOT')
        first,mini_size=self._extent(entries[0])
        require(mini_size<=len(data) and mini_size%64==0,'BAD_MINI_STREAM')
        mini_blocks=self._chain(first,_ceil(mini_size,self.size),self.count)
        map_ids=self._chain(mini_start,mini_count,self.count)
        self.mini_fat=_ids(b''.join(self._sector(i) for i in map_ids))
        self.mini_count=mini_size//64
        require(self.mini_count<=len(self.mini_fat),'SHORT_MINI_FAT')
        self.mini_used=set()
        self.entries={}
        self.directories=set()
        todo=[(self._links(entries[0])[2],())]
        seen={0}
        logical=0
        while todo:
            index,parent=todo.pop()
            if index==FREE:continue
            require(0<index<len(entries) and index not in seen and len(parent)<32,'BAD_DIRECTORY_TREE')
            seen.add(index)
            item=entries[index]
            name=self._name(item)
            path=(*parent,name.casefold())
            require(path not in self.directories and path not in self.entries,'DUPLICATE_STREAM')
            left,right,child=self._links(item)
            todo.extend(((left,parent),(right,parent)))
            if item[66]==1:
                self.directories.add(path)
                todo.append((child,path))
                continue
            require(item[66]==2 and child==FREE,'BAD_STREAM_NODE')
            sid,n=self._extent(item)
            logical+=n
            require(logical<=len(data),'ALLOCATION_LIMIT')
            if n<4096:
                units=self._chain(sid,_ceil(n,64),64,small=True)
                offsets=tuple((1+mini_blocks[i*64//self.size])*self.size+(i*64)%self.size for i in units)
                chunk=64
            else:
                units=self._chain(sid,_ceil(n,self.size),self.count)
                offsets=tuple((i+1)*self.size for i in units)
                chunk=self.size
            self.entries[path]=Stream(n,offsets,chunk)
        require(all(i in seen or e[66]==0 for i,e in enumerate(entries)),'UNLINKED_DIRECTORY')

    @staticmethod
    def _name(entry):
        n=struct.unpack_from('<H',entry,64)[0]
        require(4<=n<=64 and n%2==0 and entry[n-2:n]==b'\0\0','BAD_DIRECTORY_NAME')
        try:name=entry[:n-2].decode('utf-16le')
        except UnicodeError:raise ValueError('BAD_DIRECTORY_NAME') from None
        require(not any(c in name for c in '\0\\/!:'),'BAD_DIRECTORY_NAME')
        return name

    @staticmethod
    def _links(entry):return struct.unpack_from('<3I',entry,68)

    @staticmethod
    def _extent(entry):return struct.unpack_from('<IQ',entry,116)

    def _sector(self,index):
        require(0<=index<self.count,'BAD_SECTOR')
        start=(index+1)*self.size
        return self.data[start:start+self.size]

    def _claim(self,index,small=False):
        used=self.mini_used if small else self.used
        require(0<=index<(self.mini_count if small else self.count) and index not in used,'BAD_SECTOR')
        used.add(index)

    def _chain(self,index,expected,limit,small=False):
        if expected==0:
            require(index in (END,FREE),'BAD_EMPTY_CHAIN')
            return ()
        mapping=self.mini_fat if small else self.fat
        out=[]
        while index!=END:
            require(len(out)<limit and (expected is None or len(out)<expected),'CHAIN_LIMIT')
            self._claim(index,small)
            out.append(index)
            index=mapping[index]
        require(expected is None or len(out)==expected,'SHORT_CHAIN')
        return out

    def get(self,path,limit):
        item=self.entries.get(tuple(part.casefold() for part in path))
        require(item is not None,'STREAM_NOT_FOUND')
        require(item.size<=limit,'STREAM_TOO_LARGE')
        return b''.join(self.data[i:i+item.chunk] for i in item.offsets)[:item.size]

    def close(self):
        self.data=b''
        self.entries.clear()

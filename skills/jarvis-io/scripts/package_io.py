"""Read bounded XML package parts in memory. Never extract or follow a URL."""
from __future__ import annotations
from io import BytesIO
from pathlib import PurePosixPath
import re
import stat
import unicodedata
from xml.etree import ElementTree as ET
from zipfile import BadZipFile,ZipFile,ZIP_STORED,ZIP_DEFLATED

from local_files import MIB,require


def check_name(name):
    require(type(name) is str and name and len(name)<=512 and
            not re.search(r'[\x00-\x1f\\:?%#]|^/|(?:^|/)\.{1,2}(?:/|$)|//',name),
            'UNSAFE_ARCHIVE_PATH')


def tag(element):
    return element.tag.rsplit('}',1)[-1]


class Package:
    def __init__(self,data):
        require(type(data) is bytes and len(data)<=32*MIB,'FILE_TOO_LARGE')
        try:
            self.zip=ZipFile(BytesIO(data))
        except (ValueError,BadZipFile):
            raise ValueError('INVALID_ARCHIVE') from None
        try:
            require(0<len(self.zip.filelist)<=4096,'ARCHIVE_MEMBER_LIMIT')
            total=0
            self.paths=set()
            seen=set()
            for item in self.zip.filelist:
                name=item.filename
                check_name(name)
                key=unicodedata.normalize('NFC',name).casefold()
                require(key not in seen and name==item.orig_filename,'DUPLICATE_OR_INVALID_MEMBER')
                seen.add(key)
                require(not item.flag_bits&1,'PROTECTED_DOCUMENT')
                require(not stat.S_ISLNK(item.external_attr>>16),'UNSAFE_ARCHIVE_PATH')
                require(item.compress_type in (ZIP_STORED,ZIP_DEFLATED),'UNSUPPORTED_COMPRESSION')
                total+=item.file_size
                require(item.file_size<=16*MIB and total<=96*MIB,'EXPANSION_LIMIT')
                require(not key.endswith(('.exe','.scr','.cmd','.bat','.dll','.ps1','.vbs')) and
                        'vbaproject' not in key and not key.startswith(('activex/','ppt/activex/','word/activex/')),
                        'ACTIVE_CONTENT_UNSUPPORTED')
                if not item.is_dir():self.paths.add(name)
            self.remaining=128*MIB
        except BaseException:
            self.zip.close()
            raise

    def close(self):
        self.zip.close()

    def get(self,name,limit=16*MIB):
        check_name(name)
        require(name in self.paths,'MISSING_PACKAGE_PART')
        info=self.zip.getinfo(name)
        require(info.file_size<=limit and info.file_size<=self.remaining,'PART_TOO_LARGE')
        self.remaining-=info.file_size
        try:
            data=self.zip.read(info)
        except (RuntimeError,ValueError,BadZipFile):
            raise ValueError('UNREADABLE_PACKAGE_PART') from None
        require(len(data)==info.file_size,'INCOMPLETE_PACKAGE_PART')
        return data

    def xml(self,name):
        data=self.get(name,8*MIB)
        require(b'\0' not in data and b'<!ENTITY' not in data and b'<!DOCTYPE' not in data,
                'UNSUPPORTED_XML')
        require(data.count(b'<')<=400000,'XML_NODE_LIMIT')
        try:
            root=ET.fromstring(data,parser=ET.XMLParser(encoding='utf-8'))
        except (ValueError,ET.ParseError,LookupError):
            raise ValueError('INVALID_XML') from None
        # Avoid recursion into malformed documents and accidental quadratic traversals.
        level=[root]
        for _ in range(96):
            level=[item for p in level for item in p]
            if not level:break
        require(not level,'XML_NESTING_LIMIT')
        return root

    def image(self,name):
        from picture import FORMATS,image_from_bytes
        ext=PurePosixPath(name).suffix.lower()
        require(ext in FORMATS,'UNSUPPORTED_IMAGE_TYPE')
        return image_from_bytes(self.get(name),ext)


def number(value,low=1,high=50000):
    require(type(value) is str and re.fullmatch(r'[0-9]{1,6}',value),'INVALID_DIMENSION')
    n=int(value)
    require(low<=n<=high,'INVALID_DIMENSION')
    return n


class Grid:
    """One-based cell anchors with explicit coverage, never duplicate merged text."""
    def __init__(self,rows,columns):
        require(rows>0 and columns>0 and rows*columns<=50000,'TABLE_LIMIT')
        self.rows=rows
        self.columns=columns
        self.data={}
        self.covered=set()
        self.spans=[]

    def add(self,r,c,rs,cs,text):
        require(1<=r<=r+rs-1<=self.rows and 1<=c<=c+cs-1<=self.columns,'INVALID_MERGE')
        require(len(text)<=32767,'CELL_TOO_LONG')
        for y in range(r,r+rs):
            for x in range(c,c+cs):
                require((y,x) not in self.covered,'OVERLAPPING_CELLS')
                self.covered.add((y,x))
        self.data[(r,c)]=text
        if rs!=1 or cs!=1:self.spans.append([r,c,rs,cs])

    def finish(self):
        require(len(self.covered)==self.rows*self.columns,'INCOMPLETE_TABLE')
        return self

    def select(self,index,rows,columns):
        top,bottom=rows
        left,right=columns
        require(1<=top<=bottom<=self.rows and 1<=left<=right<=self.columns,'OUTSIDE_TABLE')
        require((bottom-top+1)*(right-left+1)<=5000,'CELL_LIMIT')
        merges=[s for s in self.spans if s[0]<=bottom and s[0]+s[2]>top and s[1]<=right and s[1]+s[3]>left]
        return {'index':index,'rows':rows,'columns':columns,'merges':merges,
                'values':[[self.data.get((r,c)) for c in range(left,right+1)] for r in range(top,bottom+1)]}

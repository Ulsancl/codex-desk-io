"""Bounded local files. Never dereference web links or merge an output directory."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat

MIB=1024*1024


def require(ok,reason):
    if not ok:
        raise ValueError(reason)


def checked_path(raw,*,destination=False,directory=False):
    raw=os.fspath(raw)
    require(isinstance(raw,str) and raw.strip() and not re.search(r'^[\\/]{2}|[\x00-\x1f]',raw)
            and not any(part=='..' for part in re.split(r'[\\/]',raw))
            and ':' not in re.sub('^[A-Za-z]:[\\\\/]','',raw),'LOCAL_PATH_REQUIRED')
    path=Path(raw).absolute()
    if os.name=='nt':
        from ctypes import windll
        require(re.fullmatch('[a-zA-Z]:',path.drive) and windll.kernel32.GetDriveTypeW(path.anchor) in (2,3,6),
                'LOCAL_DRIVE_REQUIRED')
    require(path.parent!=path,'NO_ROOT_TARGET')
    for item in (*reversed(path.parents),path):
        if os.name=='nt':
            require(not item.name.endswith(('.', ' ')) and not item.is_reserved(),'LOCAL_PATH_REQUIRED')
        if destination and item==path:
            require(not os.path.lexists(path),'DESTINATION_EXISTS')
            continue
        info=item.lstat()
        attrs=getattr(info,'st_file_attributes',0)
        require(not stat.S_ISLNK(info.st_mode) and not getattr(item,'is_junction',lambda:False)()
                and not getattr(info,'st_reparse_tag',0)&0x20000000,'NO_LINKS')
        require(not attrs&(0x1000|0x40000|0x400000),'ONLINE_ONLY_UNSUPPORTED')
        if item!=path or directory:
            require(stat.S_ISDIR(info.st_mode),'LOCAL_DIRECTORY_REQUIRED')
        else:
            require(stat.S_ISREG(info.st_mode) and info.st_nlink==1,'LOCAL_FILE_REQUIRED')
    return path


def read_local(raw,extensions,limit=32*MIB):
    path=checked_path(raw)
    require(path.suffix.lower() in extensions,'UNEXPECTED_FILE_TYPE')
    before=path.lstat()
    require(type(limit) is int and 0<=before.st_size<=limit,'FILE_TOO_LARGE')
    with path.open('rb') as stream:
        opened=os.fstat(stream.fileno())
        require(os.path.samestat(before,opened) and
                opened.st_size==before.st_size and opened.st_mtime_ns==before.st_mtime_ns,'FILE_CHANGED')
        # Request exactly the checked size and one byte to detect growth. A
        # small document must never allocate a maximum-sized input buffer.
        data=stream.read(before.st_size+1)
        last=os.fstat(stream.fileno())
    after=path.lstat()
    require(os.path.samestat(before,after) and before.st_size==last.st_size==after.st_size==len(data)
            and before.st_mtime_ns==last.st_mtime_ns==after.st_mtime_ns and after.st_nlink==1,'FILE_CHANGED')
    return data


def unique(pairs):
    obj=dict(pairs)
    require(len(obj)==len(pairs),'DUPLICATE_FIELDS')
    return obj


def decode(raw):
    def bad_number(_):
        raise ValueError('BAD_NUMBER')
    try:
        return json.loads(raw.decode('utf-8-sig'),object_pairs_hook=unique,parse_constant=bad_number)
    except (UnicodeError,json.JSONDecodeError,RecursionError):
        raise ValueError('BAD_JSON') from None


def safe_error(exc):
    if isinstance(exc,FileExistsError):return 'DESTINATION_EXISTS'
    if isinstance(exc,FileNotFoundError):return 'FILE_NOT_FOUND'
    if isinstance(exc,PermissionError):return 'FILE_ACCESS_DENIED'
    if type(exc) is ValueError and str(exc)=='Window title mismatch':return 'TITLE_CHANGED'
    if type(exc) is ValueError and re.fullmatch(r'[A-Z_]{2,64}',str(exc)):return str(exc)
    return 'PROCESSING_FAILED'


def encode(data):
    return json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf-8')

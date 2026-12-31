"""Atomic writes to private run records. No retries for application commands or user permissions."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import time

from local_files import MIB,checked_path,read_local,require

LIMITS={'progress.json':MIB,'batch-state.json':65536,'desktop-state.json':4096,'desktop-resume.json':4096}
DELAYS=(.012,.024,.048,.096,.16,.20)


def shared_reader(path):
    """On Windows, rename with an open reader may surface as error 5.
    Check for an actual sharing violation using only read access. Never change
    attributes, alter permissions, find other processes, or close their handles.
    """
    if os.name!='nt':return False
    import ctypes as c
    from ctypes import wintypes as t
    k=c.WinDLL('kernel32',use_last_error=True)
    op=k.CreateFileW
    op.argtypes=(t.LPCWSTR,t.DWORD,t.DWORD,t.LPVOID,t.DWORD,t.DWORD,t.HANDLE)
    op.restype=t.HANDLE
    handle=op(str(path),0x80000000,0,None,3,0x00200000,None)  # read only, existing, do not follow links
    if handle==t.HANDLE(-1).value:return c.get_last_error() in (32,33)
    k.CloseHandle.argtypes=(t.HANDLE,)
    k.CloseHandle(handle)
    return False


def contention(exc,path):
    code=getattr(exc,'winerror',None)
    return os.name=='nt' and (code in (32,33) or code==5 and shared_reader(path))


class Record:
    def __init__(self,path,resume):
        require(path.name in LIMITS,'INVALID_RECORD')
        self.path=checked_path(path,destination=not resume)
        self.limit=LIMITS[path.name]
        self.previous=None
        self.identity=None
        self.waits=0
        if resume:
            self.identity=self.path.lstat()
            self.previous=read_local(self.path,{'.json'},self.limit)
            require(os.path.samestat(self.identity,self.path.lstat()),'PROGRESS_CHANGED')

    def check(self):
        if self.previous is None:
            require(not os.path.lexists(self.path),'DESTINATION_EXISTS')
            return
        require(os.path.lexists(self.path) and os.path.samestat(self.identity,self.path.lstat())
                and self.previous==read_local(self.path,{'.json'},self.limit)
                and os.path.samestat(self.identity,self.path.lstat()),'PROGRESS_CHANGED')

    def put(self,data,check_root):
        require(type(data) is bytes and 0<len(data)<=self.limit,'INVALID_RECORD')
        check_root()
        with tempfile.NamedTemporaryFile(dir=self.path.parent,suffix='.writing',delete=False) as f:
            tmp=Path(f.name)
            info=os.fstat(f.fileno())
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            for step in range(len(DELAYS)+1):
                check_root()
                require(os.path.samestat(info,tmp.lstat()) and read_local(tmp,{'.writing'},self.limit)==data,
                        'PENDING_RECORD_CHANGED')
                try:
                    self.check()
                    if self.previous is None:
                        if os.name=='nt':os.rename(tmp,self.path)
                        else:os.link(tmp,self.path)
                    else:os.replace(tmp,self.path)
                except OSError as error:
                    if self.previous is None or not contention(error,self.path):raise
                    require(step<len(DELAYS),'PROGRESS_BUSY')
                    self.waits+=1
                    time.sleep(DELAYS[step])
                    continue
                self.identity=info
                self.previous=data
                return
        finally:
            try:
                if os.path.samestat(tmp.lstat(),info):tmp.unlink()
            except FileNotFoundError:pass

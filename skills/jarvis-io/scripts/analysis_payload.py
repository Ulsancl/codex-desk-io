"""Short-lived, content-bound template bytes for an unfinished local study. No paths in the payload."""
from __future__ import annotations
import os
from hashlib import sha256
from local_files import MIB,checked_path,read_local,require

NAME='analysis-payload.bin'
MAGIC=b'JARVIS-STUDY-1\x00'
KEYS=('template.xlsx','template.docx','template.txt')
LIMIT=20*MIB+256
BAD='ANALYSIS_PAYLOAD_CHANGED'


def encode_payload(intent,assets):
    # No browser data structures, arbitrary filenames, serialized objects or compression.
    keys=KEYS if KEYS[0] in assets else ()
    bodies=[assets[k] for k in keys]
    header=MAGIC+sha256(intent).digest()+sha256(assets['verified.json']).digest()
    sizes=b''.join(len(body).to_bytes(4,'big') for body in bodies)
    raw=header+bytes([len(keys)])+sizes+b''.join(bodies)
    require(len(raw)+32<=LIMIT,'REDUCE_STUDY')
    return raw+sha256(raw).digest()


def unpack(raw,intent,documents):
    prefix=MAGIC+sha256(intent).digest()
    keys=KEYS if documents else ()
    index=len(prefix)+32
    start=index+1+4*len(keys)
    require(start+32<=len(raw)<=LIMIT and raw.startswith(prefix) and
            raw[index]==len(keys) and sha256(raw[:-32]).digest()==raw[-32:],BAD)
    parts={}
    pos=start
    for i,key in enumerate(keys):
        n=int.from_bytes(raw[index+1+i*4:index+5+i*4],'big')
        require(n<=16*MIB and pos+n<=len(raw)-32,BAD)
        parts[key]=raw[pos:pos+n]
        pos+=n
    require(pos==len(raw)-32,BAD)
    return raw[len(prefix):index].hex(),parts


class Payload:
    def __init__(self,path):
        self.path=path
        self.identity=checked_path(path).stat()
        data=self.read()
        self.digest=sha256(data).digest()

    def read(self):
        body=read_local(self.path,{'.bin'},LIMIT)
        require(os.path.samestat(self.identity,checked_path(self.path).stat()),BAD)
        return body

    def get(self):
        data=self.read()
        require(sha256(data).digest()==self.digest,BAD)
        return data

    def discard(self):
        # Only this transaction's exact temporary bytes, after checking the full draft.
        self.get()
        require(os.path.samestat(self.identity,self.path.lstat()),BAD)
        self.path.unlink()

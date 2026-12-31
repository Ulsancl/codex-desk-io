"""Recover a verified prefix of a local follow-up without a browser or Office operation."""
from __future__ import annotations
import os
from pathlib import Path
from types import SimpleNamespace

from batch_records import digest
from batch_store import publish
from local_files import checked_path,encode,decode,MIB,read_local,require
import study_report,analysis_payload

INTENT='analysis-input.json'
READY='analysis-ready.json'
LOCK='.run.lock'
DRAFT='study-draft'
TARGET='study-research'
FINAL='complete.json'
LIMIT=8192


def packed(value):return encode(value)+b'\n'


def exists(path):
    try:path.lstat()
    except FileNotFoundError:return False
    return True


def read(path):return read_local(path,{'.json'},LIMIT)


class Delivery:
    """Only local generated files. Flags come from verified disk states, never from a job's text."""
    def __init__(self,folder,mode,scope,check,boundary=None):
        self.boundary=boundary
        require(boundary is None or mode=='analyze' and callable(boundary),'INVALID_WORKER_MESSAGE')
        self.root=folder
        self.input=folder/INTENT
        self.ready=folder/READY
        self.draft=folder/DRAFT
        self.target=folder/TARGET
        self.final=folder/FINAL
        self.spool=folder/analysis_payload.NAME
        self.payload=None
        self.kept=0
        self.reused_templates=False
        self.intent=packed(dict(schema=1,scope=digest(encode(['analysis-v1',str(folder),*scope]))))
        self.parent_check=check
        check()
        new=mode=='analyze'
        self.finished=exists(self.final)
        self.legacy=self.finished and not exists(self.input) and not exists(self.ready)
        self.reused=False
        self.proof=None
        self.ready_bytes=None
        self.point=None
        require(mode!='verify-analysis' or self.finished,'INCOMPLETE_ANALYSIS')
        if new:
            self.names({LOCK})
            publish(self.input,self.intent)
            self.note('input')
        if self.legacy:
            require(not new and not exists(self.spool) and not exists(self.draft) and exists(self.target),'ANALYSIS_CHANGED')
            self.point='complete'
            self.reused=True
            return
        require(exists(self.input) and read(self.input)==self.intent,'ANALYSIS_SCOPE_CHANGED')
        if exists(self.spool):
            require(mode=='resume-analysis' and not self.finished and not exists(self.target),'ANALYSIS_CHANGED')
            allowed={LOCK,INTENT,analysis_payload.NAME}
            if exists(self.ready):allowed.add(READY)
            if exists(self.draft):
                require(READY in allowed,'ANALYSIS_CHANGED')
                allowed.add(DRAFT)
                checked_path(self.draft,directory=True)
                self.point='draft' if exists(self.draft/'verified.json') else 'partial'
            else:self.point='payload'
            self.names(allowed)
            self.payload=analysis_payload.Payload(self.spool)
            self.reused=True
            return
        if not exists(self.ready):
            self.names({INTENT,LOCK})
            if not new:self.point='input'
            return
        require(not new and exists(self.target)!=exists(self.draft),'REVIEW_INCOMPLETE_ANALYSIS')
        if self.finished:
            require(exists(self.target),'ANALYSIS_CHANGED')
            self.point='complete'
        else:self.point='report' if exists(self.target) else 'draft'
        self.reused=True
        self.names(self.expected())
        self.proof=read(self.directory()/'verified.json')
        self.ready_bytes=self.binding(self.proof)
        self.check()

    def note(self,phase):
        if self.boundary:
            self.check()
            self.boundary(phase,digest(self.intent),self.check)

    def expected(self):
        names={LOCK,INTENT,READY,self.directory().name}
        if self.payload:names.add(analysis_payload.NAME)
        if self.finished:names.add(FINAL)
        return names

    def directory(self):
        return self.target if self.point in ('complete','report') else self.draft

    def binding(self,proof):
        return packed(dict(schema=1,input=digest(self.intent),manifest=digest(proof)))

    def check(self):
        self.parent_check()
        if self.legacy:return
        require(read(self.input)==self.intent,'ANALYSIS_SCOPE_CHANGED')
        if self.ready_bytes is not None:
            require(read(self.ready)==self.ready_bytes,'ANALYSIS_MANIFEST_CHANGED')

    def names(self,allowed):
        require({p.name for p in self.root.iterdir()}==allowed,'REVIEW_INCOMPLETE_ANALYSIS')

    def stage(self,target,assets):
        self.check()
        require(target==self.draft and self.ready_bytes is None,'ANALYSIS_CHANGED')
        self.proof=assets['verified.json']
        raw=analysis_payload.encode_payload(self.intent,assets)
        if self.payload is None:
            require(not self.reused,'ANALYSIS_CHANGED')
            self.names({INTENT,LOCK})
            publish(self.spool,raw)
            self.payload=analysis_payload.Payload(self.spool)
        require(self.payload.get()==raw,'ANALYSIS_PAYLOAD_CHANGED')
        bound=self.binding(self.proof)
        if not exists(self.ready):
            self.names({INTENT,LOCK,analysis_payload.NAME})
            self.check()
            publish(self.ready,bound)
        self.ready_bytes=bound
        self.check()
        self.note('payload')
        if not exists(target):
            self.names({INTENT,LOCK,READY,analysis_payload.NAME})
            checked_path(target,directory=True,destination=True).mkdir(mode=0o700)
        self.names(self.expected())
        identity=checked_path(target,directory=True).stat()
        names={p.name for p in target.iterdir()}
        order=list(assets)
        # Only a contiguous verified prefix can survive a crash. Never overwrite,
        # adopt extra files, fill a gap, or rebuild modified content.
        require(names==set(order[:len(names)]),'ANALYSIS_DRAFT_CHANGED')
        self.kept=len(names)
        for index,name in enumerate(order):
            self.check()
            require(os.path.samestat(identity,checked_path(target,directory=True).stat()),'OUTPUT_CHANGED')
            path=target/name
            if index<self.kept:
                require(read_local(path,{path.suffix},20*MIB)==assets[name],'ANALYSIS_DRAFT_CHANGED')
            else:
                require(not exists(path),'ANALYSIS_DRAFT_CHANGED')
                publish(path,assets[name])
                if index+1==min(4,len(order)-1):self.note('partial')

    def build(self,data,documents,step):
        self.check()
        key='draft' if self.directory()==self.draft else 'research'
        existing=self.reused and self.payload is None
        held=None
        if self.payload:
            _,held=analysis_payload.unpack(self.payload.get(),self.intent,documents)
        self.reused_templates=documents and self.reused
        ctx=SimpleNamespace(journal=SimpleNamespace(root=self.root,published={key} if existing else set()),
                            resume=existing,check=self.check,stage_report=self.stage,held_templates=held)
        goal=SimpleNamespace(key=key,spec=dict(prepare_documents=documents))
        result=study_report.write(data,goal,ctx,step)
        require(result['verified'] and result['reused']==existing,'ANALYSIS_CHANGED')
        self.files={Path(k).name for k in result['outputs']}
        if existing:self.kept=len(self.files)
        self.identity=checked_path(self.directory(),directory=True).stat()
        if not self.legacy:self.names(self.expected())
        return result

    def verify_at(self,path):
        self.check()
        require(os.path.samestat(self.identity,checked_path(path,directory=True).stat()),'OUTPUT_CHANGED')
        proof=read(path/'verified.json')
        if not self.legacy:
            require(proof==self.proof and {p.name for p in path.iterdir()}==self.files,'ANALYSIS_CHANGED')
        manifest=decode(proof)
        require(type(manifest) is dict and (set(manifest)|{'verified.json'})==self.files
                and 'verified.json' not in manifest,'ANALYSIS_MANIFEST_CHANGED')
        for name in self.files-{'verified.json'}:
            file=path/name
            require(digest(read_local(file,{file.suffix},20*MIB))==manifest[name],'STUDY_CHANGED')
        require(os.path.samestat(self.identity,checked_path(path,directory=True).stat())
                and read(path/'verified.json')==proof,'ANALYSIS_CHANGED')
        self.check()
        return proof

    def commit(self,receipt,confirm):
        source=self.directory()
        proof=self.verify_at(source)
        body=receipt|dict(study=digest(proof))
        if not self.legacy:
            body['delivery']=digest(self.ready_bytes)
            self.names(self.expected())
        encoded=packed(body)
        if not self.finished:
            if source==self.draft:
                self.note('draft')
                if self.payload:
                    confirm()
                    self.check()
                    self.payload.discard()
                    self.payload=None
                    self.names(self.expected())
                # Keep the completed directory intact. Only its name changes.
                checked_path(self.target,directory=True,destination=True)
                self.check()
                os.rename(source,self.target)
                require(self.verify_at(self.target)==proof,'ANALYSIS_CHANGED')
            self.names({LOCK,INTENT,READY,TARGET})
            self.note('report')
            self.check()
            confirm()
            self.check()
            publish(self.final,encoded)
        require(read(self.final)==encoded,'ANALYSIS_CHANGED')
        if not self.legacy:self.names({LOCK,INTENT,READY,TARGET,FINAL})
        self.check()
        confirm()
        self.note('complete')
        return encoded,proof

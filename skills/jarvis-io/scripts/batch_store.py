"""Single-writer checkpoints for application batches. Never replace the source or final document."""
from __future__ import annotations
import os
from pathlib import Path
from io import BytesIO
import secrets
import tempfile
from zipfile import is_zipfile

from batch_records import Plan,compare,digest,snapshot
from batch_state import HEX,MAX_GENERATION,STAGES,validate
from local_files import MIB,checked_path,decode,encode,read_local,require
from state_write import Record
from phase_clock import Phases

STATE='batch-state.json'


class Input:
    def __init__(self,request,source):
        import desktop_goal
        self.request=checked_path(request)
        self.source=checked_path(source)
        self.plan_bytes=read_local(self.request,{'.json'},MIB)
        self.plan=Plan.parse(decode(self.plan_bytes))
        self.raw=read_local(self.source,{self.plan.ext})
        desktop_goal.check_document(self.plan.app,self.raw)
        self.signature=digest(encode([str(self.source),digest(self.raw),digest(self.plan_bytes)]))
        original=snapshot(self.plan,self.raw)
        require(original.prefix(self.plan)==0,'BATCH_REQUIRES_BLANK_TARGETS')
        self.context=original

    def check(self):
        require(self.plan_bytes==read_local(self.request,{'.json'},MIB)
                and self.raw==read_local(self.source,{self.plan.ext}),'BATCH_INPUT_CHANGED')


def create(path,raw):
    """New file only, including after a collision. No symlinks or path traversal."""
    path=checked_path(path,destination=True)
    with path.open('xb') as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    require(read_local(path,{path.suffix},max(32*MIB,len(raw)))==raw,'SAVED_FILE_MISMATCH')


def publish(path,raw):
    folder=checked_path(path.parent,directory=True)
    checked_path(path,destination=True)
    with tempfile.NamedTemporaryFile(dir=folder,delete=False,suffix='.partial') as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    try:
        require(read_local(f.name,{'.partial'})==raw,'FINAL_WRITE_MISMATCH')
        if os.name=='nt':
            os.rename(f.name,path)  # fails if the name already exists on Windows
        else:os.link(f.name,path)
    finally:Path(f.name).unlink(missing_ok=True)


class Store:
    def __init__(self,root,inputs,*,resume):
        self.inputs=inputs
        self.plan=inputs.plan
        self.root=checked_path(root,directory=True)
        self.identity=self.root.stat()
        self.final=self.root/('result'+self.plan.ext)
        self.file=self.root/STATE
        self.produced=[]
        self.marker_rechecks=0
        self.opening_rechecks=0
        self.focus_review={}
        self.clock=Phases()
        self.count=len(self.plan.items)
        self._final_audit=None
        self.record=Record(self.file,resume)
        if resume:
            s=decode(self.record.previous)
            validate(s,inputs.signature,self.count,self.plan.every)
            self.state=s
            self.observed=s.get('observed',s['committed'])
            self.opening_rechecks=s.get('opening_rechecks',0)
            self.last()
        else:
            self.observed=0
            self.state=dict(schema=1,job=inputs.signature,token=secrets.token_hex(8),stage='ready',
                            generation=0,committed=0,attempted=0,restarts=0,saves=0,writes=0,lost=0,
                            sha=digest(inputs.raw))
            require(not os.path.lexists(self.file),'DESTINATION_EXISTS')
            self.write('ready')

    @property
    def work(self):
        return self.root/('Jio'+self.state['token']+'-'+str(self.state['generation'])+self.plan.ext)

    def root_ok(self):
        require(os.path.samestat(self.identity,checked_path(self.root,directory=True).stat()),'OUTPUT_CHANGED')

    def next_record(self,stage,**data):
        require(stage in STAGES,'BAD_BATCH_PHASE')
        next_state=dict(self.state,stage=stage,**data)
        if self.opening_rechecks:next_state['opening_rechecks']=self.opening_rechecks
        next_state['observed']=max(next_state['committed'],min(next_state['attempted'],self.observed))
        if stage!='restarting':next_state.pop('abandoned_copy',None)
        validate(next_state,self.inputs.signature,self.count,self.plan.every)
        return next_state

    def write(self,stage,**data):
        self.root_ok()
        next_state=self.next_record(stage,**data)
        self.record.put(encode(next_state),self.root_ok)
        if 'abandoned_copy' not in next_state:self.state.pop('abandoned_copy',None)
        self.state.update(next_state)
        self.observed=next_state['observed']

    def acknowledged(self,end):
        require(self.state['stage']=='writing' and self.observed<end==self.state['attempted'],
                'BAD_LIVE_ACKNOWLEDGEMENT')
        # The next already-required atomic record persists this high-water
        # mark. Never infer acknowledgement from an in-progress transfer.
        self.observed=end

    def interruption_counts(self):
        s=self.state
        known,unknown=s.get('confirmed_unsaved',0),s.get('unconfirmed',0)
        return dict(confirmed_unsaved=known,unconfirmed=unknown,prior_unclassified=s['lost']-known-unknown)

    def checkpoint(self,count):
        require(type(count) is int and 0<count<=self.count,'INVALID_CHECKPOINT')
        return self.root/('saved-'+str(count)+self.plan.ext)

    def commit_fields(self,n,mark):
        return dict(committed=n,attempted=n,sha=mark,saves=self.state['saves']+1)

    def expected_commit(self,mark):
        """Hash exactly one allowed transition, without editing the record."""
        s=self.state
        require(s['stage']=='saving' and s['committed']<s['attempted']==self.observed==s.get('observed')
                and type(mark) is str and HEX.fullmatch(mark) and mark!=s['sha'],'NO_VERIFIED_SAVE')
        return digest(encode(self.next_record('committed',**self.commit_fields(s['attempted'],mark))))

    def audit_final(self,raw):
        """Only within this store. Always hash bytes read now, never reuse on path or timestamp."""
        mark=digest(raw)
        require(self.state['committed']==self.count and mark==self.state['sha'],'CHECKPOINT_CHANGED')
        key=(self.inputs.signature,self.count,mark)
        if self._final_audit is None or self._final_audit[0]!=key:
            report={}
            compare(self.plan,raw,self.inputs.context,minimum=self.count,maximum=self.count,
                    formula_report=report)
            self._final_audit=(key,report.copy())
        return self._final_audit[1].copy()

    def last(self):
        self.root_ok()
        n=self.state['committed']
        raw=read_local(self.checkpoint(n),{self.plan.ext}) if n else self.inputs.raw
        if n==self.count:self.audit_final(raw)
        else:
            require(digest(raw)==self.state['sha'],'CHECKPOINT_CHANGED')
            if n:compare(self.plan,raw,self.inputs.context,minimum=n,maximum=n)
            else:require(self.inputs.context.prefix(self.plan)==0,'BATCH_REQUIRES_BLANK_TARGETS')
        return raw

    def confirm_abandoned(self,data):
        """Never interpret a failed write as a checkpoint or repair its work file in place."""
        mark=self.state.get('abandoned_copy')
        require(mark is not None and self.interrupted(data)
                and ('missing' if data is None else digest(data))==mark,'UNEXPECTED_DISK_CHANGE')

    def interrupted(self,data):
        return (not data or (self.plan.app!='notepad' and data.startswith(b'PK') and not is_zipfile(BytesIO(data))))

    def work_bytes(self):
        # A permission or sharing error must never be interpreted as a missing save.
        self.root_ok()
        path=self.work
        try:path.lstat()
        except FileNotFoundError:
            self.root_ok()
            return None
        return read_local(path,{self.plan.ext})

    def begin(self):
        self.inputs.check()
        require(self.state['generation']<MAX_GENERATION,'GENERATION_LIMIT')
        if 'abandoned_copy' in self.state:
            self.confirm_abandoned(self.work_bytes())
        require(not os.path.lexists(self.final),'DESTINATION_EXISTS')
        raw=self.last()
        self.write('opening',generation=self.state['generation']+1,attempted=self.state['committed'])
        create(self.work,raw)
        return raw

    def advance(self,raw,n):
        self.inputs.check()
        self.root_ok()
        require(self.state['stage']=='saving' and self.state['committed']<n==self.state['attempted']
                and n-self.state['committed']<=self.plan.every,'UNEXPECTED_SAVE_BOUNDARY')
        compare(self.plan,raw,self.inputs.context,minimum=n,maximum=n)
        output=self.checkpoint(n)
        if os.path.lexists(output):require(read_local(output,{self.plan.ext})==raw,'CHECKPOINT_CHANGED')
        else:
            create(output,raw)
            self.produced.append((output,output.stat(),digest(raw)))
        self.write('committed',**self.commit_fields(n,digest(raw)))
        # Keep two generations. Never remove a file from an earlier invocation
        # or a snapshot that has been moved, replaced or changed by the user.
        if len(self.produced)>2:
            old,info,mark=self.produced.pop(0)
            try:
                self.root_ok()
                if (os.path.samestat(info,checked_path(old).stat()) and
                        digest(read_local(old,{self.plan.ext}))==mark and os.path.samestat(info,old.lstat())):
                    old.unlink()
            except (OSError,ValueError):pass

    def reconcile(self,*,crash):
        """Only the last verified prefix can be reused. A newer prefix needs a save intent."""
        self.inputs.check()
        self.last()
        s=self.state
        if not s['generation']:return
        before=s['committed']
        sent=s['attempted']
        confirmed=self.observed
        data=self.work_bytes()
        if 'abandoned_copy' in s:
            require(not crash,'UNEXPECTED_DISK_CHANGE')
            self.confirm_abandoned(data)
            return
        if data is None:
            if s['stage']=='opening':return
            require(crash and s['stage']=='saving','MISSING_WORKING_FILE')
        abandoned={}
        damaged=crash and s['stage']=='saving' and self.interrupted(data)
        if damaged:
            # The crash was observed on a pinned process while saving a private
            # copy. Preserve any interrupted output and fork from verified bytes.
            # Record the failed save and interruption counts together. A controller
            # loss after this record must not lose or double-count the same exit.
            abandoned=dict(abandoned_saves=s.get('abandoned_saves',0)+1,
                           abandoned_copy='missing' if data is None else digest(data))
        elif digest(data)!=s['sha']:
            require(s['stage']=='saving','UNEXPECTED_DISK_CHANGE')
            n=compare(self.plan,data,self.inputs.context,minimum=before,maximum=sent)
            require(n==sent and n>before,'PARTIAL_SAVE_REVIEW')
            self.advance(data,n)
        committed=s['committed']
        known=max(0,confirmed-committed)
        self.write('restarting',restarts=s['restarts']+int(crash and committed<self.count),
                   confirmed_unsaved=s.get('confirmed_unsaved',0)+known,
                   unconfirmed=s.get('unconfirmed',0)+sent-committed-known,
                   exits=s.get('exits',s['restarts'])+int(crash),attempted=committed,
                   lost=s['lost']+sent-committed,**abandoned)

    def finish(self):
        self.inputs.check()
        self.record.check()
        require(self.state['committed']==self.count,'INCOMPLETE_DOCUMENT')
        raw=self.last()
        formulas=self.audit_final(raw)
        if not os.path.lexists(self.final):
            require(self.state['stage']!='complete','MISSING_VERIFIED_OUTPUT')
            publish(self.final,raw)
        result=read_local(self.final,{self.plan.ext})
        require(result==raw,'FINAL_CHANGED')
        self.record.check()
        reused=self.state['stage']=='complete'
        if not reused:self.write('complete')
        return dict(status='verified',app=self.plan.app,positions=self.count,committed=self.count,formulas=formulas,
                    **(dict(focus_review=self.focus_review.copy()) if self.focus_review else {}),
                    interrupted=self.interruption_counts(),
                    editor_handoffs=self.state.get('editor_handoffs',0),live_retained=self.state.get('retained',0),
                    recovered_save=self.state.get('recovered_save',0),opening_rechecks=self.opening_rechecks,
                    restarts=self.state['restarts'],verified_saves=self.state['saves'],
                    exits=self.state.get('exits',0),abandoned_saves=self.state.get('abandoned_saves',0),
                    transfers=self.state.get('transfers',self.state['writes']),
                    attempts=self.state['writes'],uncommitted=self.state['lost'],reused=reused,
                    output=self.final.name,sha256=digest(result))

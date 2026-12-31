"""Single-writer checkpoints for application batches. Never replace the source or final document."""
from __future__ import annotations
import os
from pathlib import Path
from io import BytesIO
import re
import secrets
import tempfile
from zipfile import is_zipfile

from batch_records import Plan,compare,digest,snapshot
from local_files import MIB,checked_path,decode,encode,read_local,require
from state_write import Record
from phase_clock import Phases

STATE='batch-state.json'
STAGES={'ready','opening','active','writing','saving','committed','restarting','stopped','complete'}
HEX=re.compile(r'[a-f0-9]{64}')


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
        self.clock=Phases()
        self.count=len(self.plan.items)
        self.record=Record(self.file,resume)
        if resume:
            s=decode(self.record.previous)
            require(type(s) is dict and type(s.get('schema')) is int and s['schema']==1 and s.get('job')==inputs.signature
                    and type(s.get('stage')) is str and s['stage'] in STAGES and type(s.get('token')) is str
                    and re.fullmatch('[a-f0-9]{16}',s['token']),'BATCH_SCOPE_CHANGED')
            require(all(type(s.get(key)) is int and s[key]>=0 for key in
                        ('generation','committed','attempted','restarts','saves','writes','lost'))
                    and all(type(s.get(key,0)) is int and 0<=s.get(key,0)<=1000000 for key in
                            ('exits','abandoned_saves','transfers','closed_generation','editor_handoffs','retained',
                             'handoff_attempts','observed','confirmed_unsaved','unconfirmed','recovered_save',
                             'opening_rechecks'))
                    and s.get('confirmed_unsaved',0)+s.get('unconfirmed',0)<=s['lost']
                    and s['committed']<=s.get('observed',s['committed'])<=s['attempted']
                    and s.get('closed_generation',0)<=s['generation'] and s.get('editor_handoffs',0)<=1
                    and s.get('handoff_attempts',0)<=1
                    and s.get('retained',0)<=self.plan.every*s.get('editor_handoffs',0)
                    and s.get('recovered_save',0)<=min(s['committed'],self.plan.every*s.get('editor_handoffs',0))
                    and (not s.get('recovered_save') or s.get('handoff_attempts')==1)
                    and not (s.get('recovered_save') and s.get('retained'))
                    and s['committed']<=s['attempted']<=self.count
                    and s['generation']<1000 and type(s.get('sha')) is str and HEX.fullmatch(s['sha'])
                    and (s['stage']!='complete' or s['committed']==s['attempted']==self.count),
                    'INVALID_CHECKPOINT')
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
        return next_state

    def write(self,stage,**data):
        self.root_ok()
        next_state=self.next_record(stage,**data)
        self.record.put(encode(next_state),self.root_ok)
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

    def last(self):
        self.root_ok()
        n=self.state['committed']
        raw=read_local(self.checkpoint(n),{self.plan.ext}) if n else self.inputs.raw
        require(digest(raw)==self.state['sha'],'CHECKPOINT_CHANGED')
        compare(self.plan,raw,self.inputs.context,minimum=n,maximum=n)
        return raw

    def begin(self):
        self.inputs.check()
        require(not os.path.lexists(self.final),'DESTINATION_EXISTS')
        raw=self.last()
        self.write('opening',generation=self.state['generation']+1,attempted=self.state['committed'])
        create(self.work,raw)
        return raw

    def advance(self,raw,n):
        self.inputs.check()
        self.root_ok()
        require(self.state['committed']<n<=self.state['attempted'],'UNEXPECTED_SAVE_BOUNDARY')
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
        if not os.path.lexists(self.work):
            if s['stage']=='opening':return
            require(crash and s['stage']=='saving','MISSING_WORKING_FILE')
            data=None
        else:data=read_local(self.work,{self.plan.ext})
        damaged=crash and s['stage']=='saving' and (not data or
                (self.plan.app!='notepad' and data.startswith(b'PK') and not is_zipfile(BytesIO(data))))
        if damaged:
            # The crash was observed on a pinned process while saving a private
            # copy. Preserve any interrupted output and fork from verified bytes.
            self.write('restarting',abandoned_saves=s.get('abandoned_saves',0)+1)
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
                   exits=s.get('exits',0)+int(crash),attempted=committed,
                   lost=s['lost']+sent-committed)

    def finish(self):
        self.inputs.check()
        require(self.state['committed']==self.count,'INCOMPLETE_DOCUMENT')
        raw=self.last()
        formulas={}
        compare(self.plan,raw,self.inputs.context,minimum=self.count,formula_report=formulas)
        if not os.path.lexists(self.final):
            require(self.state['stage']!='complete','MISSING_VERIFIED_OUTPUT')
            publish(self.final,raw)
        result=read_local(self.final,{self.plan.ext})
        require(result==raw,'FINAL_CHANGED')
        compare(self.plan,result,self.inputs.context,minimum=self.count)
        reused=self.state['stage']=='complete'
        if not reused:self.write('complete')
        return dict(status='verified',app=self.plan.app,positions=self.count,committed=self.count,formulas=formulas,
                    interrupted=self.interruption_counts(),
                    editor_handoffs=self.state.get('editor_handoffs',0),live_retained=self.state.get('retained',0),
                    recovered_save=self.state.get('recovered_save',0),opening_rechecks=self.opening_rechecks,
                    restarts=self.state['restarts'],verified_saves=self.state['saves'],
                    exits=self.state.get('exits',0),abandoned_saves=self.state.get('abandoned_saves',0),
                    transfers=self.state.get('transfers',self.state['writes']),
                    attempts=self.state['writes'],uncommitted=self.state['lost'],reused=reused,
                    output=self.final.name,sha256=digest(result))

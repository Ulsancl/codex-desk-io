"""Single authorized line, foreground only. Durable intent before SendInput, verify before save."""
from __future__ import annotations

import argparse
import base64
from hashlib import sha256
import os
from pathlib import Path
import sys
import tempfile
import time

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent/'windows/scripts')]
from local_files import MIB,checked_path,decode,encode,read_local,require,safe_error
from run_state import exclusive
from recovery import can_restart,stopped
import confirm
import desktop_goal

KINDS={'.xlsx':'excel','.docx':'word','.txt':'notepad'}
PREVIEW='editor.png'
RECORD='entry.json'
LIFETIME=120


def fingerprint(raw):return sha256(raw).hexdigest()


def scope(file,plan):
    import native
    path=checked_path(file)
    app=KINDS.get(path.suffix.lower())
    require(app and type(plan) is dict and set(plan)==(
        {'text','sheet','cell'} if app=='excel' else {'text'}),'CHECK_ENTRY_PLAN')
    text=plan['text']
    native.validate(dict(op='type',text=text))
    require(text.strip()==text and len(text.encode('utf-16-le'))<=240,'CHECK_ENTRY_TEXT')
    target=desktop_goal.validate(dict(app=app,document=path.name),True)
    if app=='excel':
        from excel_cell import validate
        require(not text.startswith(('=','-','+','@',"'")),'FORMULA_BLOCKED')
        options=dict(folder=str(path.parent),document=path.name,sheet=plan['sheet'],cell=plan['cell'],empty=True)
        validate(options)
        guard=dict(cell_guard=options)
    else:
        guard=dict(caret_guard=dict(document=path.name,offset=0))
        if app=='word':guard['caret_guard']['folder']=str(path.parent)
    return path,target,text,guard


def disk(path,app,plan):
    raw=read_local(path,{path.suffix.lower()})
    if app=='excel':
        pos=confirm.wb.coordinates(plan['cell'])
        value=confirm.excel(raw,plan,pos)
    elif app=='word':value=confirm.word(raw,1)
    else:value=confirm.note(raw,1)
    status='match' if value==plan['text'] else 'blank' if value in (None,'') else 'conflict'
    return status,fingerprint(raw)


def write_state(folder,state):
    checked_path(folder,directory=True)
    with tempfile.NamedTemporaryFile(dir=folder,delete=False) as file:
        file.write(encode(state))
        file.flush()
        os.fsync(file.fileno())
    try:os.replace(file.name,folder/RECORD)
    finally:Path(file.name).unlink(missing_ok=True)


def check_record(record,identity):
    require(type(record) is dict and record.get('schema')==1 and record.get('job')==identity
            and record.get('stage') in ('review','type_intent','text_observed','save_intent','verified','blocked'),
            'ENTRY_SCOPE_CHANGED')
    return record


def decision(stage,stored,unchanged,live=None,*,recover=False):
    if stored=='match':return 'already_saved'
    require(stored=='blank' and unchanged,'ENTRY_FILE_CHANGED')
    if stage=='review' and not recover:
        require(live=='blank','TARGET_NOT_EMPTY')
        return 'type'
    if stage in ('type_intent','text_observed') and recover:
        require(live=='match','DELIVERY_UNCERTAIN')
        return 'save'
    raise ValueError('NO_REPLAY')


def send_progress(phase,app):
    sys.stderr.buffer.write(encode(dict(stage=phase,app=app,worker=os.getpid()))+b'\n')
    sys.stderr.buffer.flush()


class Entry:
    def __init__(self,args):
        self.args=args
        self.plan=decode(read_local(args.request,{'.json'},16384))
        self.path,self.spec,self.text,self.guard=scope(args.file,self.plan)
        self.app=self.spec['app']
        self.identity=fingerprint(encode([str(self.path),self.plan]))
        self.folder=Path(args.journal)
        self.state={}
        self.session=None

    def record(self,stage):
        self.state['stage']=stage
        write_state(self.folder,self.state)
        if self.args.events:send_progress(stage,self.app)

    def current(self):
        import native
        win=self.session.win
        native.check(win)
        target=native.locate(win,dict(op='locate',**self.spec))
        require(target['foreground'],'TARGET_NOT_FOREGROUND')
        hwnd,title=native.named_target(win,self.app,self.path.name,target['hwnd'])
        b=native.exact_binding(win,hwnd,self.app,title)
        pin=dict(hwnd=hwnd,pid=b.target.pid,started=b.process_start,focus=b.focus)
        if self.state.get('pin'):require(pin==self.state['pin'],'TARGET_CHANGED')
        return pin

    def live(self):
        from entry_readback import live
        return live(self.session.win,self.app,self.path,self.text,self.guard,self.state['pin'])

    def observe(self,initial):
        pin=self.current()
        request=dict(**self.spec,hwnd=pin['hwnd'],editor_only=True,prepare=True,preview=True,
                     wait_for_target_ms=2800)
        if initial:request.update(self.guard)
        return self.session.call('observe',request)

    def review(self,original):
        import native
        win=self.session.win
        target=desktop_goal.local_document(self.path,self.spec) if self.args.open else None
        with native.active_request(win):
            bound=desktop_goal.ensure_window(win,self.spec,lambda:native.check(win),focus=True,opening=target,timeout=16)
            self.state=dict(schema=1,stage='review',job=self.identity,original=original,
                            pin=self.current(),created=time.time_ns(),type_attempts=0,save_attempts=0)
            win.control.finish()
        # The document caption often precedes the first visible insertion point.
        # Retry only observation, never a click, activation or pending input.
        until=time.monotonic()+2
        seek=self.args.body
        returned=False
        while True:
            try:
                proof=self.observe(True)
                break
            except ValueError as error:
                if seek and str(error) in ('MAIN_TEXT_REQUIRED','VISIBLE_INSERTION_POINT_REQUIRED','CARET_CHANGED'):
                    import word_body
                    seek=False
                    returned=word_body.restore(win,self.path,self.state['pin'])
                    until=time.monotonic()+2
                    continue
                if str(error) not in ('VISIBLE_INSERTION_POINT_REQUIRED','GUI_BUSY',
                                      'UNAVAILABLE_CARET','CARET_CHANGED') or time.monotonic()>=until:raise
                native.check(win)
                time.sleep(.06)
        status,clean=self.live()
        require(status=='blank' and clean is not False,'UNSAVED_OR_OCCUPIED')
        if self.app=='notepad':
            require(not win.caption(bound['hwnd']).lstrip().startswith(('*','●','•')),'UNSAVED_DOCUMENT')
        png=base64.b64decode(proof['png'],validate=True)
        with checked_path(self.folder/PREVIEW,destination=True).open('xb') as f:f.write(png)
        self.state['preview']=fingerprint(png)
        self.record('review')
        return dict(status='review',app=self.app,opened=bound['launched'],preview=PREVIEW,
                    returned_to_body=returned,input_sent=False)

    def check_source(self):
        status,before=disk(self.path,self.app,self.plan)
        require(status=='blank' and before==self.state['original'],'ENTRY_FILE_CHANGED')
        self.current()

    def type_once(self):
        require(self.state['type_attempts']==0 and self.state['save_attempts']==0,'NO_REPLAY')
        proof=self.observe(True)
        observed,clean=self.live()
        require(observed=='blank' and clean is not False,'UNSAVED_OR_OCCUPIED')
        self.check_source()
        self.state['type_attempts']=1
        self.record('type_intent')
        reply=self.session.call('act',dict(ticket=proof['ticket'],preview=True,prepare_finish=True,
                                           action=dict(op='type',text=self.text),**self.guard))
        if self.app=='excel':
            require(reply.get('next_action')=='commit_cell' and reply.get('ticket'),'CHECK_EXCEL_EDIT')
            self.session.call('act',dict(ticket=reply['ticket'],preview=True,
                              action=dict(op='commit_cell',document=self.path.name)))
        # Read the live field after all input. The checkpoint is intentionally
        # distinct from a disk save; an acknowledgement alone is insufficient.
        value,_=self.live()
        require(value=='match','DELIVERY_UNCERTAIN')
        self.state['activity']=fingerprint(encode(self.session.win.activity()))
        self.record('text_observed')

    def save_once(self):
        require(self.state['save_attempts']==0 and self.state['type_attempts']==1,'NO_REPLAY')
        proof=self.observe(False)
        self.check_source()
        value,_=self.live()
        require(value=='match','DELIVERY_UNCERTAIN')
        if 'activity' in self.state:
            require(fingerprint(encode(self.session.win.activity()))==self.state['activity'],'ACTIVITY_AFTER_ENTRY')
        self.state['save_attempts']=1
        self.record('save_intent')
        self.session.call('act',dict(ticket=proof['ticket'],preview=True,
                                    action=dict(op='save',document=self.path.name)))

    def saved(self):
        import native
        end=time.monotonic()+5
        while True:
            native.check(self.session.win)
            try:
                result,_=disk(self.path,self.app,self.plan)
                if result=='match':return
                require(result=='blank','SAVED_VALUE_DIFFERENT')
            except (FileNotFoundError,PermissionError):pass
            require(time.monotonic()<end,'SAVE_UNCONFIRMED')
            time.sleep(.065)

    def summary(self,action):
        return dict(status='verified',app=self.app,action=action,
                    type_attempts=self.state.get('type_attempts',0),save_attempts=self.state.get('save_attempts',0))

    def execute(self):
        from jarvis_mcp import Session
        import native
        reviewing=self.args.mode=='review'
        recovering=self.args.mode=='recover'
        with exclusive(self.folder,not reviewing) as folder:
            self.folder=folder
            stored,original=disk(self.path,self.app,self.plan)
            if not reviewing:
                self.state=check_record(decode(read_local(folder/RECORD,{'.json'},65536)),self.identity)
            if stored=='match':
                if reviewing:
                    self.state=dict(schema=1,stage='verified',job=self.identity)
                self.record('verified')
                return self.summary('already_saved')
            require(stored=='blank','ENTRY_FILE_CHANGED')
            if not reviewing:
                stage=self.state['stage']
                if recovering and stage=='save_intent':
                    # Office can finish its disk write after the controller exits.
                    # Observe the file only. Never send a second save shortcut.
                    until=time.monotonic()+3
                    while time.monotonic()<until:
                        require(not stopped(),'CANCELLED')
                        try:
                            if disk(self.path,self.app,self.plan)[0]=='match':
                                self.record('verified')
                                return self.summary('save_completed')
                        except (FileNotFoundError,PermissionError):pass
                        time.sleep(.08)
                    raise ValueError('SAVE_UNCONFIRMED')
                require((stage=='review' and not recovering) or
                        (stage in ('type_intent','text_observed') and recovering),'NO_REPLAY')
                require(original==self.state['original'],'ENTRY_FILE_CHANGED')
                require(0<=(time.time_ns()-self.state['created'])/1e9<LIFETIME,'STALE_REVIEW')
                require(fingerprint(read_local(folder/PREVIEW,{'.png'},8*MIB))==self.state['preview'],'REVIEW_CHANGED')
            self.session=Session(native.Desktop())
            try:
                if reviewing:return self.review(original)
                self.current()
                live,_=self.live()
                action=decision(stage,stored,True,live,recover=recovering)
                if action=='type':self.type_once()
                self.save_once()
                self.saved()
                self.record('verified')
                return self.summary('saved_without_retyping' if recovering else 'typed_and_saved')
            except Exception:
                # A normal guard failure, Esc or rejected action must never be
                # interpreted as a crashed worker or silently retried.
                if self.state and not reviewing:self.record('blocked')
                raise
            finally:self.session.close()


def parse(argv):
    parser=argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('mode',choices=('review','execute','recover'))
    parser.add_argument('request')
    parser.add_argument('file')
    parser.add_argument('journal')
    parser.add_argument('--open',action='store_true')
    parser.add_argument('--body',action='store_true')
    parser.add_argument('--events',action='store_true')
    parser.add_argument('--recover-once',action='store_true')
    args=parser.parse_args(argv)
    require(not args.open or args.mode=='review','OPEN_ONLY_DURING_REVIEW')
    require(not args.body or args.open and Path(args.file).suffix.lower()=='.docx','BODY_NEW_WORD_ONLY')
    require(not args.recover_once or args.mode=='execute','RECOVERY_REQUIRES_EXECUTE')
    return args


def supervise(args,argv):
    import recovery
    command=[x for x in argv if x!='--recover-once']
    require(command[0]=='execute','MODE_FIRST')
    start=time.perf_counter()
    code,payload,cancelled=recovery.worker(command,script='entry_once.py')
    restart=False
    if can_restart(code,payload,cancelled):
        job=Entry(args)
        state=check_record(decode(read_local(job.folder/RECORD,{'.json'},65536)),job.identity)
        require(state['stage'] in ('review','type_intent','text_observed','save_intent','verified')
                and not stopped(),'NO_SAFE_CHECKPOINT')
        if args.events:send_progress('recover',job.app)
        # The review state predates the durable type intent, so there is proof
        # no input was attempted. All later states can only compare or save.
        mode='execute' if state['stage']=='review' else 'recover'
        code,payload,cancelled=recovery.worker([mode,*command[1:]],script='entry_once.py')
        restart=True
    require(payload,'CANCELLED' if cancelled else 'WORKER_EXIT')
    result=decode(payload)
    result.update(restarted=restart,total_ms=round((time.perf_counter()-start)*1000,2))
    return code,result


def main(argv):
    started=time.perf_counter()
    try:
        args=parse(argv)
        if args.recover_once:code,out=supervise(args,argv)
        else:code,out=0,Entry(args).execute()
    except Exception as e:
        code,out=2,dict(status='stopped',reason=safe_error(e),retry_input=False)
    out['ms']=round(1000*(time.perf_counter()-started),2)
    sys.stdout.buffer.write(encode(out)+b'\n')
    return code


if __name__=='__main__':sys.exit(main(sys.argv[1:]))

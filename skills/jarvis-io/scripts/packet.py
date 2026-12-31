"""Verify a prepared study, then operate on an explicit list of app copies in order."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import re
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent/'windows/scripts')]

import batch
import packet_guard
import packet_steps
from batch_records import APPS,Problem,digest
from batch_store import Input,Store,publish
from local_files import MIB,checked_path,decode,encode,read_local,require,safe_error
from run_state import Progress,exclusive

FILE_NAMES={'evidence.json','report.html',*(app+'.json' for app in APPS),
            *('template'+ext for ext,_ in APPS.values())}
MODES=('plan','create','resume','verify')
FINAL='complete.json'
HEADER='packet.json'
SHA=re.compile('[0-9a-f]{64}')


def watch_review(base,worker,editor):
    if worker:base=digest(encode([base,'verified-boundary-once']))
    if editor:base=digest(encode([base,'verified-editor-once']))
    return base


def files_match(folder,index):
    for name,mark in index.items():
        file=folder/name
        require(digest(read_local(file,{file.suffix},16*MIB))==mark,'STUDY_CHANGED')


class Packet:
    """Hashes bind the review to these paths and the chosen order, not to the user's permission."""
    def __init__(self,args):
        self.args=args
        apps=args.apps
        require(type(apps) is list and 1<=len(apps)<=len(APPS)
                and all(type(a) is str and a in APPS for a in apps)
                and len(apps)==len(set(apps)),'SELECT_APPS')
        require(args.mode in MODES and type(args.close_copy) is bool
                and type(args.recover_app) is int and 0<=args.recover_app<=3
                and type(args.timeout) is int and 15<=args.timeout<=300,'CHECK_PACKET_OPTIONS')
        require(args.mode!='verify' or not (args.recover_app or args.close_copy or args.notepad_copy),
                'VERIFY_ONLY')
        require(type(args.recover_worker_once) is bool,'CHECK_PACKET_OPTIONS')
        if args.recover_worker_once:
            require(len(apps)>1 and args.close_copy and args.mode!='verify','WORKER_REQUIRES_CLOSED_COPIES')
        require(type(args.recover_editor_once) is bool,'CHECK_EDITOR_WATCH')
        self.step=getattr(args,'step_app',None)
        if self.step is not None:
            require(type(self.step) is str and self.step in apps and args.close_copy and len(apps)>1
                    and args.mode!='verify','CHECK_STEP_APP')
            require(args.mode!='create' or self.step==apps[0],'STEP_OUT_OF_ORDER')
        if args.recover_editor_once:
            require(args.recover_worker_once,'CHECK_EDITOR_WATCH')
        if args.notepad_copy is not None:
            from batch_window import classic_test_path
            require('notepad' in apps,'NOTEPAD_ONLY')
            classic_test_path(args.notepad_copy)
        self.source=checked_path(args.source,directory=True)
        self.identity=self.source.stat()
        exists=os.path.lexists(args.out)
        self.out=checked_path(args.out,directory=True,destination=not exists)
        require(not self.out.is_relative_to(self.source) and not self.source.is_relative_to(self.out),
                'SEPARATE_PACKET_FOLDER')
        self.manifest=read_local(self.source/'verified.json',{'.json'},8192)
        self.index=decode(self.manifest)
        require(type(self.index) is dict and set(self.index)==FILE_NAMES and
                all(type(v) is str and SHA.fullmatch(v) for v in self.index.values()),'STUDY_DOCUMENTS_REQUIRED')
        files_match(self.source,self.index)
        self.model=packet_guard.prepared(self.source)
        self.inputs={}
        for app in apps:
            ext=APPS[app][0]
            inputs=Input(self.source/(app+'.json'),self.source/('template'+ext))
            require(inputs.plan.app==app and digest(inputs.raw)==self.index['template'+ext]
                    and digest(inputs.plan_bytes)==self.index[app+'.json'],'STUDY_CHANGED')
            packet_guard.validate(self.model,inputs.plan,inputs.raw)
            self.inputs[app]=inputs
        self.counts={a:len(i.plan.items) for a,i in self.inputs.items()}
        self.total=sum(self.counts.values())
        self.key=digest(encode(['jarvis-set-v1',str(self.source),str(self.out),digest(self.manifest),
                                [[a,i.signature] for a,i in self.inputs.items()]]))
        self.reviewed=digest(encode([self.key,args.recover_app,args.close_copy,args.notepad_copy]))
        self.reviewed=watch_review(self.reviewed,args.recover_worker_once,args.recover_editor_once)
        self.reviewed=packet_steps.review(self.reviewed,self.step)
        self.header=encode(dict(schema=1,key=self.key,apps=apps,positions=self.counts))+b'\n'
        if args.mode in ('create','resume'):
            require(args.reviewed is not None,'PACKET_PLAN_REQUIRED')
            require(args.reviewed==self.reviewed,'PACKET_SCOPE_CHANGED')
        else:require(args.reviewed is None,'CHECK_PACKET_OPTIONS')
        self.check()

    def check(self):
        require(os.path.samestat(self.identity,checked_path(self.source,directory=True).stat())
                and read_local(self.source/'verified.json',{'.json'},8192)==self.manifest,'STUDY_CHANGED')
        files_match(self.source,self.index)

    def describe(self):
        return dict(status='planned',opens_app=False,reviewed=self.reviewed,positions=self.counts,step_app=self.step,
                    total=self.total,save_every={a:i.plan.every for a,i in self.inputs.items()},
                    apps=list(self.inputs),recover_app=self.args.recover_app,close_copy=self.args.close_copy,
                    recover_worker_once=self.args.recover_worker_once,recover_editor_once=self.args.recover_editor_once,
                    evidence=self.index['evidence.json'],study_sha256=digest(self.manifest))


def validate_file(path,expected,code):
    require(os.path.lexists(path) and read_local(path,{'.json'},8192)==expected,code)


def receipt(root,store):
    return root/(store.plan.app+'-saved.json')


def editor_history(store):
    s=store.state
    history=dict(handoffs=s['editor_handoffs'],positions=s.get('retained',0))
    if s.get('recovered_save'):history['recovered_save']=s['recovered_save']
    return history


def receipt_fields(store,formulas):
    """The store must already have been checked against the final file."""
    s=store.state
    return dict(app=store.plan.app,positions=store.count,sha256=s['sha'],
                output=store.plan.app+'/'+store.final.name,formulas=formulas,
                restarts=s['restarts'],exits=s.get('exits',0),uncommitted=s['lost'])


def row(store):
    require(store.state['stage']=='complete','INCOMPLETE_DOCUMENT')
    # finish cannot publish a missing result in the complete phase.
    record=store.finish()
    require(record['reused'],'INCOMPLETE_DOCUMENT')
    name=store.plan.app
    if name=='excel':
        f=record['formulas']
        require(f.get('unsupported')==0 and f.get('no_cache')==0,'INCOMPLETE_FORMULA_CHECK')
    require(record['sha256']==store.state['sha'] and record['positions']==store.count
            and record['output']==store.final.name,'PACKET_RESULT_CHANGED')
    return receipt_fields(store,record['formulas'])


def seal(folder,store,*,write=False):
    result=row(store)
    expected=encode(result)+b'\n'
    target=receipt(folder,store)
    if write and not os.path.lexists(target):publish(target,expected)
    validate_file(target,expected,'PACKET_RECEIPT_CHANGED')
    return result


class StudyStore(Store):
    def __init__(self,folder,inputs,model,resume):
        self.model=model
        self._confirmed_model=None
        super().__init__(folder,inputs,resume=resume)

    def match_model(self,raw):
        key=(self.inputs.signature,digest(encode(self.model)),digest(raw))
        if key!=self._confirmed_model:
            packet_guard.validate(self.model,self.plan,raw)
            self._confirmed_model=key

    def last(self):
        raw=super().last()
        self.match_model(raw)
        return raw

    def advance(self,raw,n):
        self.match_model(raw)
        super().advance(raw,n)


class Span:
    """Each editor shares the parent's Esc signal, deadline and aggregate counter."""
    def __init__(self,parent,base,app):
        self.parent=parent
        self.base=base
        self.app=app
        self.stopped=parent.stopped

    def check(self):self.parent.check()

    @property
    def done(self):return self.parent.done-self.base

    @done.setter
    def done(self,n):self.parent.done=self.base+n

    @property
    def stage(self):return self.parent.stage

    @stage.setter
    def stage(self,value):self.parent.stage=self.app+'/'+value


def acquire(packet,stack,progress):
    resuming=packet.args.mode!='create'
    root=stack.enter_context(exclusive(packet.out,resuming))
    info=root.stat()
    if resuming:validate_file(root/HEADER,packet.header,'PACKET_SCOPE_CHANGED')
    stores={}
    for app,inputs in packet.inputs.items():
        progress.check()
        sub=stack.enter_context(exclusive(root/app,resuming))
        stores[app]=StudyStore(sub,inputs,packet.model,resume=resuming)
    if not resuming:publish(root/HEADER,packet.header)
    def safe():
        progress.check()
        require(os.path.samestat(info,checked_path(root,directory=True).stat()),'OUTPUT_CHANGED')
        validate_file(root/HEADER,packet.header,'PACKET_SCOPE_CHANGED')
        packet.check()
        for store in stores.values():store.root_ok()
    safe()
    return stores,safe


def prior(packet,stores):
    """Prove an uninterrupted prefix before opening any app, even on resume."""
    done=[]
    pending=False
    full=os.path.lexists(packet.out/FINAL)
    verify=packet.args.mode=='verify'
    for store in stores.values():
        s=store.state
        recorded=os.path.lexists(receipt(packet.out,store))
        if s['stage']=='complete':
            require(not pending,'PACKET_ORDER_CHANGED')
            if not recorded:
                # A controller may have stopped after writing result.* and
                # closing this app, but before the set receipt was published.
                require(not full and not verify,'PACKET_RECEIPT_CHANGED')
                pending=True
            done.append(seal(packet.out,store,write=not recorded))
            continue
        require(not full and not recorded,'PACKET_RECEIPT_CHANGED')
        require(not verify,'INCOMPLETE_PACKET')
        if pending:
            require(s['stage']=='ready' and not s['generation'] and not s['committed']
                    and not os.path.lexists(store.final),'PACKET_ORDER_CHANGED')
        if os.path.lexists(store.final):
            require(s['committed']==store.count and read_local(store.final,{store.plan.ext})==store.last(),
                    'UNEXPECTED_OUTPUT')
        pending=True
    return done


def run_packet(packet,progress,*,notify=None,prior_boundary=None,live_point=None):
    args=packet.args
    results=[]
    reused=[]
    timings={}
    profiles={}
    measurements={'profiles':profiles} if args.timing else {}
    active=None
    retained=None
    with ExitStack() as stack:
        stores,check=acquire(packet,stack,progress)
        try:
            if live_point is not None:
                from packet_watch import safe_prefix,ONCE
                require(args.mode=='resume' and args.recover_editor_once and
                        not os.path.lexists(packet.out/ONCE),'WORKER_RECOVERY_USED')
                safe_prefix(packet,stores,prior_boundary,live_point)
                check()
                publish(packet.out/ONCE,encode(prior_boundary)+b'\n')
            elif prior_boundary is not None:
                from packet_watch import safe_prefix,ONCE
                validate_file(packet.out/ONCE,encode(prior_boundary)+b'\n','WORKER_RECEIPT_CHANGED')
                safe_prefix(packet,stores,prior_boundary)
            if packet.step:
                packet_steps.before(packet,stores,live=live_point is not None)
            results=prior(packet,stores)
            reused=[r['app'] for r in results]
            progress.done=sum(r['positions'] for r in results)
            through=list(stores).index(packet.step)+1 if packet.step else len(stores)
            if packet.step and notify and results and prior_boundary is None and len(results)<through:
                notify.start_step(packet,progress,results)
            for app,store in list(stores.items())[len(results):through]:
                active=app
                require(not packet.step or packet.step==app,'STEP_OUT_OF_ORDER')
                check()
                for record in results:seal(packet.out,stores[record['app']])
                require(args.mode in ('create','resume'),'INCOMPLETE_PACKET')
                started=live_point['started'] if live_point else time.perf_counter_ns()
                worker=argparse.Namespace(mode=args.mode,close_copy=args.close_copy,
                    confirm_close=bool(args.recover_worker_once or packet.step),
                    timing=args.timing,
                    recover_app=args.recover_app,notepad_copy=args.notepad_copy if app=='notepad' else None,
                    events=args.events,started=getattr(args,'started',progress.start))
                window=Span(progress,progress.done,app)
                if live_point is not None:
                    from editor_watch import rescue_store
                    window.stage='editor_verify'
                    report=rescue_store(worker,store,window,live_point)
                    retained=dict(app=app,from_position=report['resumed_at'],pending=report['live_retained'])
                    if report.get('recovered_save'):retained['recovered_save']=report['recovered_save']
                    live_point=None
                else:
                    if notify and args.recover_editor_once:
                        worker.witness=notify.witness
                    report=batch.execute(worker,store,window)
                require(report.get('status')=='verified','INCOMPLETE_DOCUMENT')
                if store.focus_review:measurements.setdefault('focus_review',{})[app]=store.focus_review.copy()
                if packet.step:require(packet_steps.closed(store),'CLOSE_UNCONFIRMED')
                check()
                record=seal(packet.out,store,write=True)
                results.append(record)
                if args.timing:profiles[app]=store.clock.summary()
                progress.done=sum(r['positions'] for r in results)
                timings[app]=round((time.perf_counter_ns()-started)/1000000,2)
                batch.event(worker,store,'verified')
                if notify and not packet.step and len(results)<len(stores):
                    progress.stage='handoff'
                    notify(packet,progress,results,timings[app],profiles.get(app))
            active=None
            check()
            progress.stage='reopen'
            if packet.step and through<len(stores):
                answer=packet_steps.checkpoint(packet,stores,results,reused,timings,check,retained,measurements)
                progress.stage='handoff'
                return answer
            complete=[seal(packet.out,store) for store in stores.values()]
            require(complete==results,'PACKET_RESULT_CHANGED')
            target=packet.out/FINAL
            body=encode(dict(schema=1,key=packet.key,documents=complete))+b'\n'
            if args.mode!='verify' and not os.path.lexists(target):publish(target,body)
            validate_file(target,body,'PACKET_RESULT_CHANGED')
            check()
            progress.stage='complete'
            return dict(status='verified',documents=results,positions=packet.total,**measurements,
                        retained=retained,**(dict(step_app=packet.step,complete=True,verified=True) if packet.step else {}),
                        interruptions={app:s.interruption_counts() for app,s in stores.items() if s.state['lost']},
                        editor_history={app:editor_history(s) for app,s in stores.items()
                                        if s.state.get('editor_handoffs')},
                        record_waits=sum(s.record.waits for s in stores.values()),
                        opening_rechecks=sum(s.opening_rechecks for s in stores.values()),
                        marker_rechecks=sum(s.marker_rechecks for s in stores.values()),
                        reused=reused,app_ms=timings,receipt=digest(body),read_only=args.mode=='verify')
        except Exception as e:
            progress.stage='blocked'
            code=progress.reason or (str(e) if isinstance(e,Problem) else safe_error(e))
            extra=dict(position=e.position) if isinstance(e,Problem) else {}
            if active:
                store=stores[active]
                if store.focus_review:measurements.setdefault('focus_review',{})[active]=store.focus_review.copy()
                extra.update(verified_positions=store.state['committed'],app_stage=store.state['stage'],
                             opening_rechecks=store.opening_rechecks,app_restarts=store.state['restarts'])
            if args.timing and active and stores[active].clock.enabled:
                profiles[active]=stores[active].clock.summary()
            return dict(status='stopped',reason=code,app=active,completed=[r['app'] for r in results],
                        app_ms=timings,automatic_retry=False,**extra,**measurements)


def run(args,cancelled=None,*,notify=None,prior_boundary=None):
    args.started=time.perf_counter()
    require(cancelled is None or not cancelled.is_set(),'REQUEST_CANCELLED')
    packet=Packet(args)
    if args.mode=='plan':return packet.describe()
    writing=args.mode!='verify'
    if writing:require(os.name=='nt','WINDOWS_REQUIRED')
    if args.recover_worker_once and notify is None:
        require(args.mode=='create' or packet.step and args.mode=='resume','NEW_PACKET_REQUIRED')
        from packet_watch import supervised
        return supervised(packet,cancelled)
    with Progress(packet.total,show=writing and not args.headless,timeout=args.timeout,cancelled=cancelled) as progress:
        data=run_packet(packet,progress,notify=notify,prior_boundary=prior_boundary)
    return data|dict(overlay=progress.overlay,ms=round((time.perf_counter()-args.started)*1000,2))


def parse(argv):
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument('mode',choices=MODES)
    p.add_argument('source')
    p.add_argument('--out',required=True)
    p.add_argument('--app',dest='apps',action='append',required=True,choices=list(APPS))
    p.add_argument('--step-app',choices=list(APPS))
    p.add_argument('--reviewed')
    p.add_argument('--notepad-copy')
    p.add_argument('--recover-app',type=int,default=0)
    p.add_argument('--recover-worker-once',action='store_true')
    p.add_argument('--recover-editor-once',action='store_true')
    p.add_argument('--close-copy',action='store_true')
    p.add_argument('--events',action='store_true')
    p.add_argument('--timing',action='store_true')
    p.add_argument('--headless',action='store_true')
    p.add_argument('--timeout',type=int,default=270)
    return p.parse_args(argv)


def from_mcp(data,cancelled=None,*,timing=False):
    require(type(data) is dict and {'mode','source','apps','out'}<=data.keys()<=
            {'mode','source','apps','out','reviewed','recover_app','close_copy','recover_worker_once','recover_editor_once','step_app'}
            and data['mode'] in MODES,'CHECK_PACKET_FIELDS')
    require(all(type(data[k]) is str and Path(data[k]).is_absolute() for k in ('source','out')),
            'ABSOLUTE_BINDINGS_REQUIRED')
    require('reviewed' not in data or type(data['reviewed']) is str and SHA.fullmatch(data['reviewed']),
            'CHECK_PACKET_FIELDS')
    require('step_app' not in data or type(data['step_app']) is str,'CHECK_STEP_APP')
    fields=dict(recover_app=0,close_copy=False,recover_worker_once=False,recover_editor_once=False,step_app=None,
                reviewed=None,timeout=270,notepad_copy=None,
                headless=False,events=False,timing=timing)|data
    return run(argparse.Namespace(**fields),cancelled=cancelled)


if __name__=='__main__':
    try:answer=run(parse(sys.argv[1:]))
    except Problem as e:answer=dict(status='stopped',reason=str(e),position=e.position)
    except Exception as e:answer=dict(status='rejected',reason=safe_error(e))
    sys.stdout.buffer.write(encode(answer)+b'\n')
    sys.exit(0 if answer['status'] in ('verified','planned','checkpoint') else 2)

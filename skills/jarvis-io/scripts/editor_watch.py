"""One supervised handoff to an already-attached editor after verified worker loss."""
from __future__ import annotations

import argparse
from math import ceil
import os
from pathlib import Path
import re
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent/'windows/scripts')]

import batch
from batch_records import Problem,compare,digest
from batch_store import Store
from local_files import checked_path,encode,read_local,require,safe_error
from recovery import can_restart
from run_state import Progress,exclusive
from phase_clock import Phases,intervals
from watch_channel import launch,open_channel,send,signal

FIELDS={'request','source','out','reviewed','close_copy','recover_app','events','headless','timeout','timing','notepad_copy'}
MAX_AGE_NS=5_000_000_000


def settings(args,inputs):
    """Bind the stronger option to this exact new output and the reviewed input."""
    require(args.mode in ('plan','create') and args.out and not args.result
            and type(args.close_copy) is bool and type(args.recover_app) is int and 0<=args.recover_app<=3
            and type(args.timeout) is int and 15<=args.timeout<=300,'CHECK_EDITOR_WATCH')
    dest=checked_path(args.out,directory=True,destination=True)
    key=digest(encode(['editor-watch-v1',inputs.signature,str(dest),args.close_copy,args.recover_app]))
    if args.notepad_copy is not None:
        from batch_window import classic_test_path
        require(inputs.plan.app=='notepad','NOTEPAD_ONLY')
        program=classic_test_path(args.notepad_copy)
        key=digest(encode([key,'local-test-copy',str(program)]))
    if args.mode=='plan':
        require(args.reviewed is None,'PLAN_ONLY')
    else:require(key==args.reviewed,'BATCH_INPUT_CHANGED')
    return key


def validate(ticket,inputs):
    require(type(ticket) is dict,'NO_SAFE_EDITOR_POINT')
    after_save=ticket.get('stage')=='verified_save'
    extra={'saved','next_record'} if after_save else set()
    require(set(ticket)-{'phases','intervals'}==extra|{'generation','committed','attempted','stage',
            'signature','record','pin','time','started','activity'} and ticket['stage'] in ('writing','committed','verified_save')
            and ticket['signature']==inputs.signature and type(ticket['record']) is str
            and re.fullmatch('[0-9a-f]{64}',ticket['record']),'NO_SAFE_EDITOR_POINT')
    a,b=ticket['committed'],ticket['attempted']
    require(all(type(x) is int for x in (a,b,ticket['generation'],ticket['time'],ticket['started'],ticket['activity']))
            and 0<=ticket['activity']<=0xffffffff and 0<=ticket['time']-ticket['started']<=300_000_000_000
            and 0<ticket['generation']<1000 and 0<=a<=b<=len(inputs.plan.items)
            and b>0 and b-a<=inputs.plan.every and (a<b)==(ticket['stage']!='committed'),
            'NO_SAFE_EDITOR_POINT')
    if after_save:
        require(b==min(a+inputs.plan.every,len(inputs.plan.items))
                and all(type(ticket[k]) is str and re.fullmatch('[0-9a-f]{64}',ticket[k]) for k in extra)
                and ticket['record']!=ticket['next_record'],'NO_VERIFIED_SAVE')
    pin=ticket['pin']
    require(type(pin) is dict and set(pin)=={'hwnd','pid','started','focus'} and
            all(type(v) is int and 0<v<2**64 for v in pin.values())
            and pin['pid']<=0xffffffff,'BAD_LIVE_BINDING')
    require(0<=time.perf_counter_ns()-ticket['time']<=MAX_AGE_NS,'LIVE_BINDING_EXPIRED')


def verify_attempt(store,ticket):
    validate(ticket,store.inputs)
    store.record.check()
    s=store.state
    require(ticket['generation']==s['generation'] and ticket['attempted']==s['attempted']
        and not s.get('editor_handoffs') and not s.get('handoff_attempts') and
        not os.path.lexists(store.final),'NO_SAFE_EDITOR_POINT')
    if ticket['stage']=='verified_save':return checked_save(store,ticket)
    require(digest(store.record.previous)==ticket['record'] and ticket['stage']==s['stage']
            and ticket['committed']==s['committed'],'NO_SAFE_EDITOR_POINT')
    last=store.last()
    require(read_local(store.work,{store.plan.ext})==last,'WORKING_FILE_CHANGED')
    return last


def checked_save(store,ticket):
    """Only the exact verified bytes and the two adjacent journal states are admissible."""
    s=store.state
    record=digest(store.record.previous)
    n=ticket['attempted']
    mark=ticket['saved']
    require(s.get('observed')==n and s['writes']>=n,'NO_VERIFIED_SAVE')
    if s['stage']=='saving':
        require(record==ticket['record'] and ticket['committed']==s['committed']
                and store.expected_commit(mark)==ticket['next_record'],'NO_VERIFIED_SAVE')
    else:
        require(s['stage']=='committed' and s['committed']==n and s['sha']==mark
                and record==ticket['next_record'],'NO_VERIFIED_SAVE')
    previous=store.last()
    raw=read_local(store.work,{store.plan.ext})
    require(digest(raw)==mark,'WORKING_FILE_CHANGED')
    if s['stage']=='committed':require(raw==previous,'CHECKPOINT_CHANGED')
    else:
        compare(store.plan,raw,store.inputs.context,minimum=n,maximum=n)
        point=store.checkpoint(n)
        if os.path.lexists(point):
            require(read_local(point,{store.plan.ext})==raw,'CHECKPOINT_CHANGED')
    store.record.check()
    return raw


def rescue(args,inputs,progress,ticket):
    """Continue only if the exact still-live private editor proves the last acknowledged prefix."""
    require(ticket is not None,'NO_SAFE_EDITOR_POINT')
    progress.check()
    inputs.check()
    progress.stage='editor_verify'
    if not args.headless:
        progress.show=True
        progress.overlay='pending'
    with exclusive(args.out,True) as folder:
        store=Store(folder,inputs,resume=True)
        return rescue_store(args,store,progress,ticket)|dict(overlay=progress.overlay)


def rescue_store(args,store,progress,ticket):
    from batch_window import Window
    raw=verify_attempt(store,ticket)
    store.clock=Phases(getattr(args,'timing',False))
    store.clock.restore(ticket.get('phases'),ticket['started'])
    if store.clock.enabled:store.clock.reopens=intervals(ticket.get('intervals'))
    pending=ticket['attempted']-ticket['committed'] if ticket['stage']=='writing' else 0
    ctx=Window(store,progress,notepad_copy=getattr(args,'notepad_copy',None))
    try:
        ctx.adopt(raw,ticket)
        # No launch, window switching, saving an uncertain delivery, or
        # second handoff. edit re-reads filled slots and every remaining blank.
        batch.edit(ctx,store,progress,args)
        progress.check()
        store.clock.mark('publish')
        result=store.finish()
        progress.stage='complete'
        return result|store.plan.dimensions()|store.clock.result()|dict(editor_handoff=True,live_retained=pending,
                resumed_at=ticket['attempted'],record_waits=store.record.waits,
                marker_rechecks=ctx.marker_rechecks)
    finally:ctx.close()


def supervised(args,inputs,cancelled):
    require(os.name=='nt','WINDOWS_REQUIRED')
    ticket=None
    tried=False
    with Progress(len(inputs.plan.items),show=False,timeout=args.timeout,cancelled=cancelled) as progress:
        def accept(data,launcher):
            nonlocal ticket
            require(set(data)=={'point','app','pid'} and data['app']==inputs.plan.app and type(data['pid']) is int and 0<data['pid']<=0xffffffff,
                    'INVALID_WORKER_MESSAGE')
            candidate=data['point']
            validate(candidate,inputs)
            signal(args,'editor_boundary',app=inputs.plan.app,worker=data['pid'],launcher=launcher,
                   committed=candidate['committed'],attempted=candidate['attempted'],phase=candidate['stage'])
            progress.check()
            ticket=candidate
        try:
            config={k:getattr(args,k) for k in FIELDS}
            for key in ('source','request','out'):config[key]=str(Path(config[key]).absolute())
            config['timeout']=min(args.timeout,ceil(progress.deadline-time.perf_counter()))
            require(config['timeout']>=15,'TIMEOUT')
            status,result=launch('editor_watch.py',config,progress,args.events,accept)
            if result is None and can_restart(status,b'',progress.stopped.is_set()):
                progress.check()
                require(ticket is not None,'NO_SAFE_EDITOR_POINT')
                tried=True
                result=rescue(args,inputs,progress,ticket)
            else:
                require(result is not None,'WORKER_EXIT')
                require((status==0)==(result['status']=='verified'),'WORKER_RESULT_UNCERTAIN')
            if result['status']=='verified':
                progress.check()
                inputs.check()
                path=checked_path(args.out,directory=True)/('result'+inputs.plan.ext)
                check=batch.run(batch.parse(['verify',str(inputs.request),str(inputs.source),
                                             '--result',str(path),'--reviewed',inputs.signature]),cancelled=cancelled)
                require(check['status']=='verified' and check['sha256']==result['sha256']
                        and check['positions']==len(inputs.plan.items),'WORKER_RESULT_UNCERTAIN')
                result['formulas_complete']=check['formulas_complete']
                result['formulas']=check['formulas']
                progress.check()
        except Exception as exc:
            reason=progress.reason or (str(exc) if isinstance(exc,Problem) else safe_error(exc))
            result=dict(status='stopped',reason=reason,automatic_retry=False)
            if isinstance(exc,Problem):result['position']=exc.position
    result.setdefault('editor_handoff',False)
    return result|dict(app=inputs.plan.app,handoff_attempted=tried,ms=round((time.perf_counter()-args.started)*1000,2))


def observer(inform):
    def witness(store,ctx,saved=None):
        ctx.check()
        try:activity=ctx.win.activity()[0]
        except ValueError as e:
            if str(e)=='USER_ACTIVE':return
            raise
        s=store.state
        claim=dict(pin=ctx.pin,signature=store.inputs.signature,record=digest(store.record.previous),
                   activity=activity,time=time.perf_counter_ns(),started=store.editor_started,
                   **{k:s[k] for k in ('generation','stage','committed','attempted')})
        if saved is not None:
            require(s['stage']=='saving','NO_VERIFIED_SAVE')
            claim.update(stage='verified_save',saved=saved,next_record=store.expected_commit(saved))
        if store.clock.enabled:
            claim['phases']=store.clock.split()
            claim['intervals']=store.clock.reopens
        inform(dict(point=claim,app=store.plan.app,pid=os.getpid()),ctx.check)
    def saved(store,ctx,mark):witness(store,ctx,mark)
    witness.saved=saved
    return witness


def child():
    data,cancel,inform=open_channel()
    require(type(data) is dict and set(data)==FIELDS and type(data['events']) is bool
            and type(data['headless']) is bool and type(data['timing']) is bool
            and all(type(data[k]) is str and Path(data[k]).is_absolute()
            for k in ('request','source','out')),'INVALID_WORKER_MESSAGE')
    args=argparse.Namespace(**data,mode='create',result=None,recover_editor_once=True)
    args.witness=observer(inform)
    return batch.run(args,cancelled=cancel)


if __name__=='__main__':
    try:result=child()
    except Exception as exc:result=dict(status='rejected',reason=safe_error(exc))
    send(sys.stdout.buffer,dict(answer=result))
    sys.exit(0 if result['status']=='verified' else 2)

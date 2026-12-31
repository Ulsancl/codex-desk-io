"""One opt-in restart at a verified boundary between applications. No process termination."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from math import ceil,isfinite
import os
from pathlib import Path
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent/'windows/scripts')]

from batch_records import digest
from batch_store import STATE,publish
from local_files import encode,require,safe_error
import packet
import packet_steps
from watch_channel import launch,open_channel,send,signal
from recovery import can_restart
from run_state import Progress

ONCE='worker-recovery.json'
FIELDS={'mode','apps','source','out','timeout','close_copy','events','headless','notepad_copy',
        'reviewed','recover_app','recover_worker_once','recover_editor_once','timing','step_app'}


def successful(answer):
    return answer.get('status') in ('verified','checkpoint')


def token(job,results):
    return dict(completed=len(results),proof=digest(encode([job.key,results])))


def safe_prefix(job,stores,boundary,live=None):
    """Require closed prior editors, one optional exact handoff and pristine later work."""
    require(type(boundary) is dict and set(boundary)=={'completed','proof'}
            and type(boundary['completed']) is int and 0<=boundary['completed']<len(stores)
            and (boundary['completed'] or live is not None)
            and not os.path.lexists(job.out/packet.FINAL),'NO_SAFE_WORKER_BOUNDARY')
    prefix=[]
    for index,(app,store) in enumerate(stores.items()):
        store.record.check()
        state=store.state
        if index<boundary['completed']:
            require(state['stage']=='complete' and type(state.get('closed_generation')) is int
                    and state['closed_generation']==state['generation']>0,'NO_SAFE_WORKER_BOUNDARY')
            prefix.append(packet.seal(job.out,store))
        elif index==boundary['completed'] and live is not None:
            from editor_watch import verify_attempt
            require(job.args.recover_editor_once and not os.path.lexists(packet.receipt(job.out,store)),
                    'NO_SAFE_EDITOR_POINT')
            verify_attempt(store,live)
        else:
            require(state['stage']=='ready' and all(state[k]==0 for k in
                    ('generation','committed','attempted','restarts','saves','writes','lost'))
                    and state['sha']==digest(store.inputs.raw) and
                    not os.path.lexists(packet.receipt(job.out,store)) and
                    {entry.name for entry in store.root.iterdir()}=={'.run.lock',STATE},
                    'NO_SAFE_WORKER_BOUNDARY')
    require(boundary==token(job,prefix),'WORKER_RECEIPT_CHANGED')
    return prefix


def validate_handoff(job,boundary):
    """Called while our own worker holds all locks and awaits an acknowledgement."""
    job.check()
    packet.validate_file(job.out/packet.HEADER,job.header,'PACKET_SCOPE_CHANGED')
    stores={a:packet.StudyStore(job.out/a,i,job.model,True) for a,i in job.inputs.items()}
    return safe_prefix(job,stores,boundary)


def authorize_once(job,boundary,progress):
    """Claim this exact saved prefix under all original locks before one restart."""
    resuming=packet.Packet(argparse.Namespace(**(vars(job.args)|dict(mode='resume'))))
    with ExitStack() as stack:
        stores,check=packet.acquire(resuming,stack,progress)
        check()
        safe_prefix(resuming,stores,boundary)
        path=job.out/ONCE
        require(not os.path.lexists(path),'WORKER_RECOVERY_USED')
        check()
        publish(path,encode(boundary)+b'\n')
        check()


def invoke(job,progress,prior=None):
    args=job.args
    progress.check()
    remaining=ceil(progress.deadline-time.perf_counter())
    require(remaining>=15,'TIMEOUT')
    config={k:getattr(args,k) for k in FIELDS if k!='step_app'}
    config.update(mode='resume' if prior else args.mode,step_app=job.step,timeout=min(remaining,args.timeout))
    checkpoint=None
    active=None
    app_ms={}
    profiles={}
    count=0 if prior is None else prior['completed']
    def boundary(data,pid):
        nonlocal count,checkpoint,active
        if set(data)=={'previous_step','pid'}:
            require(job.step and args.mode=='resume' and count==0 and prior is None and active is None
                    and type(data['pid']) is int and 0<data['pid']<=0xffffffff,'INVALID_WORKER_MESSAGE')
            before=data['previous_step']
            require(type(before) is dict and type(before.get('completed')) is int
                    and before['completed']==args.apps.index(job.step)>0,
                    'STEP_OUT_OF_ORDER')
            validate_handoff(job,before)
            progress.check()
            count=before['completed']
            checkpoint=before
            return
        if set(data)=={'point','app','pid'}:
            from editor_watch import validate
            require(args.recover_editor_once and count<len(args.apps) and data['app']==args.apps[count]
                    and (not job.step or data['app']==job.step)
                    and type(data['pid']) is int and 0<data['pid']<=0xffffffff,'INVALID_WORKER_MESSAGE')
            current=data['point']
            validate(current,job.inputs[data['app']])
            signal(args,'editor_boundary',app=data['app'],worker=data['pid'],launcher=pid,
                   committed=current['committed'],attempted=current['attempted'],phase=current['stage'])
            progress.check()
            active=current
            return
        require(not job.step and set(data)=={'boundary','ms','pid','profile'} and type(data['boundary']) is dict
                and data['boundary'].get('completed')==count+1 and count+1<len(args.apps)
                and type(data['pid']) is int and 0<data['pid']<=0xffffffff
                and type(data['ms']) in (float,int) and isfinite(data['ms']) and data['ms']>=0,
                'INVALID_WORKER_MESSAGE')
        count+=1
        app=args.apps[count-1]
        signal(args,'worker_boundary',app=app,completed=count,worker=data['pid'],launcher=pid)
        validate_handoff(job,data['boundary'])
        progress.check()
        app_ms[app]=data['ms']
        if args.timing:
            from phase_clock import safe_summary
            profiles[app]=safe_summary(data['profile'])
        checkpoint=data['boundary']
        active=None
    status,payload=launch('packet_watch.py',dict(config=config,prior=prior),progress,args.events,boundary)
    return status,payload,checkpoint,app_ms,active,profiles


def supervised(job,cancelled):
    """No daemon or scheduled work. The original parent must still be alive."""
    args=job.args
    require(os.name=='nt' and (args.mode=='create' or job.step and args.mode=='resume')
            and args.recover_worker_once,'NEW_PACKET_REQUIRED')
    resumed=False
    attempted=False
    handing_off=False
    saved=[]
    with Progress(job.total,show=False,timeout=args.timeout,cancelled=cancelled) as progress:
        try:
            status,answer,checkpoint,times,active,profiles=invoke(job,progress)
            if answer is None and can_restart(status,b'',progress.stopped.is_set()):
                require(checkpoint is not None or active is not None,'NO_SAFE_WORKER_BOUNDARY')
                progress.check()
                if active is not None:
                    require(args.recover_editor_once,'NO_SAFE_EDITOR_POINT')
                    checkpoint=checkpoint or token(job,[])
                else:authorize_once(job,checkpoint,progress)
                saved=list(job.inputs)[:checkpoint['completed']]
                signal(args,'worker_recover',completed=len(saved))
                progress.check()
                attempted=True
                if active is not None:
                    # Keep the same editor. No second input process is created.
                    handing_off=True
                    resuming=packet.Packet(argparse.Namespace(**(vars(args)|dict(mode='resume'))))
                    if not args.headless:progress.show=True
                    answer=packet.run_packet(resuming,progress,prior_boundary=checkpoint,live_point=active)
                    answer['overlay']=progress.overlay
                    status=0 if successful(answer) else 2
                else:status,answer,_,_,_,_=invoke(job,progress,checkpoint)
                if answer is not None:
                    answer['app_ms']=times|answer.get('app_ms',{})
                    if args.timing:answer['profiles']=profiles|answer.get('profiles',{})
                    resumed=answer.get('reused',[])==saved and successful(answer)
            require(answer is not None,'WORKER_EXIT')
            require((status==0)==successful(answer),'WORKER_RESULT_UNCERTAIN')
            if answer['status']=='checkpoint':
                require(not attempted or resumed,'WORKER_RESULT_UNCERTAIN')
                progress.check()
                packet_steps.verify_checkpoint(job,answer)
                progress.check()
            elif answer['status']=='verified':
                require(not job.step or job.step==args.apps[-1],'UNEXPECTED_CHECKPOINT')
                require(not attempted or resumed,'WORKER_RESULT_UNCERTAIN')
                progress.check()
                check=packet.from_mcp(dict(mode='verify',source=str(job.source),out=str(job.out),
                                           apps=list(job.inputs)),cancelled)
                require(check['status']=='verified' and check['receipt']==answer['receipt']
                        and check['documents']==answer['documents'],'WORKER_RESULT_UNCERTAIN')
        except Exception as exc:
            answer=dict(status='stopped',reason=progress.reason or safe_error(exc),automatic_retry=False)
            resumed=False
    elapsed=round(1000*(time.perf_counter()-args.started),2)
    return answer|dict(worker_restart_attempted=attempted and not handing_off,worker_recovered=resumed,
                       handoff_attempted=handing_off,editor_handoff=handing_off and resumed,
                       last_worker_ms=answer.get('ms'),ms=elapsed,total_ms=elapsed)


def child():
    request,cancel,inform=open_channel()
    require(type(request) is dict and set(request)=={'config','prior'} and
            type(request['config']) is dict and set(request['config'])==FIELDS,'INVALID_WORKER_MESSAGE')
    args=argparse.Namespace(**request['config'])
    expected=('resume',) if request['prior'] is not None else (('create','resume') if args.step_app else ('create',))
    require(args.mode in expected
            and args.recover_worker_once is True and type(args.events) is bool and type(args.headless) is bool,
            'INVALID_WORKER_MESSAGE')
    def start_step(job,progress,results):
        inform(dict(previous_step=token(job,results),pid=os.getpid()),progress.check)
    def boundary(job,progress,results,ms,profile):
        inform(dict(boundary=token(job,results),pid=os.getpid(),ms=ms,profile=profile),progress.check)
    boundary.start_step=start_step
    if args.recover_editor_once:
        from editor_watch import observer
        boundary.witness=observer(inform)
    return packet.run(args,cancel,notify=boundary,prior_boundary=request['prior'])


if __name__=='__main__':
    try:result=child()
    except Exception as exc:result=dict(status='rejected',reason=safe_error(exc))
    send(sys.stdout.buffer,dict(answer=result))
    sys.exit(0 if successful(result) else 2)

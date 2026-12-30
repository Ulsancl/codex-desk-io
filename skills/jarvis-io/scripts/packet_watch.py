"""One opt-in restart at a verified boundary between applications. No process termination."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import errno
from math import ceil,isfinite
import os
from pathlib import Path
from queue import Empty,Queue
import subprocess
import sys
from threading import Event,Thread
import time

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent/'windows/scripts')]

from batch_records import digest
from batch_store import STATE,publish
from local_files import decode,encode,require,safe_error
import packet
from recovery import can_restart
from run_state import Progress

ONCE='worker-recovery.json'
MAX_LINE=65536
FIELDS={'mode','apps','source','out','timeout','close_copy','events','headless','notepad_copy',
        'reviewed','recover_app','recover_worker_once'}


def token(job,results):
    return dict(completed=len(results),proof=digest(encode([job.key,results])))


def safe_prefix(job,stores,boundary):
    """Never recover across an open, partially written or ambiguous app."""
    require(type(boundary) is dict and set(boundary)=={'completed','proof'}
            and type(boundary['completed']) is int and 0<boundary['completed']<len(stores)
            and not os.path.lexists(job.out/packet.FINAL),'NO_SAFE_WORKER_BOUNDARY')
    prefix=[]
    for index,(app,store) in enumerate(stores.items()):
        store.record.check()
        state=store.state
        if index<boundary['completed']:
            require(state['stage']=='complete' and type(state.get('closed_generation')) is int
                    and state['closed_generation']==state['generation']>0,'NO_SAFE_WORKER_BOUNDARY')
            prefix.append(packet.seal(job.out,store))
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


def signal(args,stage,**data):
    if args.events:
        sys.stderr.buffer.write(encode(dict(stage=stage,**data))+b'\n')
        sys.stderr.buffer.flush()


def send(out,body):
    line=encode(body)+b'\n'
    require(len(line)<=MAX_LINE,'WORKER_MESSAGE_TOO_LARGE')
    while line:
        n=out.write(line)
        require(n and n>0,'WORKER_DISCONNECTED')
        line=line[n:]
    out.flush()


def receive(inp,records):
    try:
        while True:
            line=inp.readline(MAX_LINE+1)
            if not line:break
            if len(line)>MAX_LINE or not line.endswith(b'\n'):
                records.put(b'invalid')
                break
            records.put(line)
    finally:records.put(None)


def invoke(job,progress,prior=None):
    args=job.args
    progress.check()
    remaining=ceil(progress.deadline-time.perf_counter())
    require(remaining>=15,'TIMEOUT')
    config={k:getattr(args,k) for k in FIELDS}
    config.update(mode='resume' if prior else 'create',timeout=min(remaining,args.timeout))
    checkpoint=None
    app_ms={}
    payload=None
    error=None
    count=0 if prior is None else prior['completed']
    records=Queue(maxsize=8)
    with subprocess.Popen([sys.executable,'-I','-B','-X','utf8',str(HERE/'packet_watch.py')],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=None if args.events else subprocess.DEVNULL,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),shell=False,close_fds=True,bufsize=0) as proc:
        thread=Thread(target=receive,args=(proc.stdout,records),daemon=True)
        thread.start()
        try:
            send(proc.stdin,dict(config=config,prior=prior))
            while True:
                if not error:
                    try:progress.check()
                    except ValueError as exc:
                        error=safe_error(exc)
                        proc.stdin.close()
                try:line=records.get(timeout=.02)
                except Empty:continue
                if line is None:break
                if error:continue
                try:
                    data=decode(line)
                    require(payload is None and type(data) is dict,'INVALID_WORKER_MESSAGE')
                    if set(data)=={'answer'}:
                        payload=data['answer']
                        require(type(payload) is dict and payload.get('status') in
                                ('rejected','stopped','verified'),'INVALID_WORKER_MESSAGE')
                        continue
                    require(set(data)=={'boundary','ms','pid'} and type(data['boundary']) is dict
                            and data['boundary'].get('completed')==count+1 and count+1<len(args.apps)
                            and type(data['pid']) is int and 0<data['pid']<=0xffffffff
                            and type(data['ms']) in (float,int) and isfinite(data['ms']) and data['ms']>=0,
                            'INVALID_WORKER_MESSAGE')
                    count+=1
                    app=args.apps[count-1]
                    signal(args,'worker_boundary',app=app,completed=count,worker=data['pid'],launcher=proc.pid)
                    validate_handoff(job,data['boundary'])
                    progress.check()
                    app_ms[app]=data['ms']
                    checkpoint=data['boundary']
                    try:
                        require(proc.stdin.write(b'1')==1,'WORKER_DISCONNECTED')
                    except OSError as exc:
                        # A closed Windows anonymous pipe may report EINVAL.
                        # Accept no signal without observing our child exit.
                        if exc.errno not in (errno.EINVAL,errno.EPIPE):raise
                        try:proc.wait(timeout=1)
                        except subprocess.TimeoutExpired:
                            raise ValueError('WORKER_DISCONNECTED') from None
                except Exception as exc:
                    error=safe_error(exc)
                    proc.stdin.close()
        finally:
            if not proc.stdin.closed:proc.stdin.close()
        status=proc.wait()
        thread.join(1)
    if error:raise ValueError(error)
    progress.check()
    return status,payload,checkpoint,app_ms


def supervised(job,cancelled):
    """No daemon or scheduled work. The original parent must still be alive."""
    args=job.args
    require(os.name=='nt' and args.mode=='create' and args.recover_worker_once,'NEW_PACKET_REQUIRED')
    resumed=False
    attempted=False
    saved=[]
    with Progress(job.total,show=False,timeout=args.timeout,cancelled=cancelled) as progress:
        try:
            status,answer,checkpoint,times=invoke(job,progress)
            if answer is None and can_restart(status,b'',progress.stopped.is_set()):
                require(checkpoint is not None,'NO_SAFE_WORKER_BOUNDARY')
                progress.check()
                authorize_once(job,checkpoint,progress)
                saved=list(job.inputs)[:checkpoint['completed']]
                signal(args,'worker_recover',completed=len(saved))
                progress.check()
                attempted=True
                status,answer,_,_=invoke(job,progress,checkpoint)
                if answer is not None:
                    answer['app_ms']=times|answer.get('app_ms',{})
                    resumed=answer.get('reused',[])==saved and answer.get('status')=='verified'
            require(answer is not None,'WORKER_EXIT')
            require((status==0)==(answer['status']=='verified'),'WORKER_RESULT_UNCERTAIN')
            if answer['status']=='verified':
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
    return answer|dict(worker_restart_attempted=attempted,worker_recovered=resumed,
                       last_worker_ms=answer.get('ms'),ms=elapsed,total_ms=elapsed)


def controls(cancel,ack):
    # EOF or any control byte other than an acknowledgement means stop.
    try:
        while os.read(0,1)==b'1':ack.set()
    except OSError:pass
    cancel.set()


def child():
    raw=sys.stdin.buffer.readline(MAX_LINE+1)
    require(len(raw)<=MAX_LINE and raw.endswith(b'\n'),'INVALID_WORKER_MESSAGE')
    request=decode(raw)
    require(type(request) is dict and set(request)=={'config','prior'} and
            type(request['config']) is dict and set(request['config'])==FIELDS,'INVALID_WORKER_MESSAGE')
    args=argparse.Namespace(**request['config'])
    require(args.mode==('resume' if request['prior'] is not None else 'create')
            and args.recover_worker_once is True and type(args.events) is bool and type(args.headless) is bool,
            'INVALID_WORKER_MESSAGE')
    cancel=Event()
    ack=Event()
    Thread(target=controls,args=(cancel,ack),daemon=True).start()
    def boundary(job,progress,results,ms):
        ack.clear()
        send(sys.stdout.buffer,dict(boundary=token(job,results),pid=os.getpid(),ms=ms))
        while not ack.wait(.02):progress.check()
        progress.check()
    return packet.run(args,cancel,notify=boundary,prior_boundary=request['prior'])


if __name__=='__main__':
    try:result=child()
    except Exception as exc:result=dict(status='rejected',reason=safe_error(exc))
    send(sys.stdout.buffer,dict(answer=result))
    sys.exit(0 if result['status']=='verified' else 2)

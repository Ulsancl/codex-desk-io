"""A bounded, explicit application step within a reviewed study. No launch or retry logic."""
from __future__ import annotations
import os

from batch_records import digest
from batch_store import STATE
from local_files import encode,require


def review(full,app):
    return digest(encode(['jarvis-one-app-v1',full,app])) if app is not None else full


def closed(store):
    s=store.state
    return s.get('closed_generation')==s['generation']>0


def pristine(store):
    s=store.state
    require(s['stage']=='ready' and all(s[k]==0 for k in
            ('generation','committed','attempted','restarts','saves','writes','lost'))
            and s['sha']==digest(store.inputs.raw) and
            {p.name for p in store.root.iterdir()}=={'.run.lock',STATE},'STEP_NOT_PRISTINE')


def before(job,stores,*,live=False):
    """Do not allow a later step to drive an earlier app, or an old call to advance."""
    from packet import FINAL,receipt,seal
    target=job.step
    if target is None:return
    index=list(stores).index(target)
    if index+1<len(stores):require(not os.path.lexists(job.out/FINAL),'STEP_ALREADY_PASSED')
    for i,store in enumerate(stores.values()):
        s=store.state
        store.record.check()
        if i<index:
            require(s['stage']=='complete' and closed(store),'STEP_OUT_OF_ORDER')
            seal(job.out,store)
        elif i>index:
            require(not os.path.lexists(receipt(job.out,store)),'STEP_ALREADY_PASSED')
            pristine(store)
        elif s['committed']==store.count:
            require(closed(store),'CLOSE_UNCONFIRMED')
        elif job.args.recover_worker_once and not live:
            # A fresh supervised step must not start on an unknown active editor.
            pristine(store)


def checkpoint(job,stores,records,reused,metrics,check,retained,measurements):
    """Return only a closed, sealed prefix with untouched later app folders."""
    from packet_watch import safe_prefix,token
    check()
    start=list(stores).index(job.step)
    end=start+1
    require(len(records)==end<len(stores),'STEP_OUT_OF_ORDER')
    boundary=token(job,records)
    require(safe_prefix(job,stores,boundary)==records,'PACKET_RECEIPT_CHANGED')
    check()
    return dict(status='checkpoint',complete=False,verified=False,step_app=job.step,
                completed=list(stores)[:end],next_app=list(stores)[end],documents=records,
                positions=sum(r['positions'] for r in records),total=job.total,
                retained=retained,reused=reused,app_ms=metrics,checkpoint=boundary['proof'],
                **measurements)


def verify_checkpoint(job,answer):
    """Recreate all facts after the worker has released the folder."""
    from packet_watch import token,validate_handoff
    require(job.step is not None,'UNEXPECTED_CHECKPOINT')
    names=list(job.inputs)
    end=names.index(job.step)+1
    require(end<len(names) and answer.get('step_app')==job.step and answer.get('completed')==names[:end]
            and answer.get('next_app')==names[end] and answer.get('verified') is False
            and answer.get('complete') is False and type(answer.get('documents')) is list
            and len(answer['documents'])==end,'UNEXPECTED_CHECKPOINT')
    boundary=token(job,answer['documents'])
    require(type(answer.get('positions')) is int and type(answer.get('total')) is int
            and answer.get('checkpoint')==boundary['proof'] and answer.get('total')==job.total
            and answer.get('positions')==sum(job.counts[k] for k in names[:end]),'WORKER_RECEIPT_CHANGED')
    require(validate_handoff(job,boundary)==answer['documents'],'WORKER_RECEIPT_CHANGED')

"""Offline reconciliation of one interrupted batch or an ordered study set. No edits."""
from __future__ import annotations
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent/'windows/scripts')]

from batch_records import APPS,Problem,compare,digest
from batch_store import Input,Store,STATE
from local_files import MIB,checked_path,read_local,encode,require,safe_error
from run_state import Progress,exclusive

ADVICE={
    'INVALID_CHECKPOINT':'작업 횟수나 저장 순서가 맞지 않습니다. 이전 기록을 보존하고 마지막으로 대조한 파일을 확인하세요.',
    'UNEXPECTED_DISK_CHANGE':'확인한 사본과 다른 변경이 있습니다. 기존 파일을 덮어쓰지 않고 중단했습니다.',
    'FINAL_CHANGED':'결과 파일이 마지막으로 확인한 저장본과 다릅니다. 두 파일을 보존했습니다.',
    'PARTIAL_SAVE_REVIEW':'저장 요청 중 일부만 확인됐습니다. 현재 파일과 마지막으로 확인한 사본을 비교하세요.',
    'interrupted_save_held':'앱이 저장 중 종료됐습니다. 마지막 정상 저장 지점은 확인했으며 중단된 사본은 복구본과 분리합니다.',
}


def contents(file):
    return read_local(file,{file.suffix},8192 if file.suffix=='.json' else 32*MIB)


def missing(path):
    try:path.lstat()
    except FileNotFoundError:return True
    return False


class Reads:
    """Pin every file used in a decision. No globbing outside the selected run."""
    def __init__(self,progress):
        self.progress=progress
        self.watched={}

    def read(self,file,*,optional=False):
        self.progress.check()
        require(file not in self.watched,'INCONSISTENT_RECORD')
        if optional and missing(file):
            self.watched[file]=None
            return None
        info=checked_path(file).stat()
        raw=contents(file)
        require(os.path.samestat(info,file.lstat()),'PROGRESS_CHANGED')
        self.watched[file]=(info,digest(raw))
        return raw

    def check(self):
        for path,entry in self.watched.items():
            self.progress.check()
            if entry is None:
                require(missing(path),'PROGRESS_CHANGED')
                continue
            info,mark=entry
            require(os.path.samestat(info,checked_path(path).stat()) and info.st_mtime_ns==path.stat().st_mtime_ns
                    and digest(contents(path))==mark,
                    'PROGRESS_CHANGED')


def current(store,reads):
    """Report only durable evidence, never infer what is in an open editor."""
    store.record.check()
    s=store.state
    a,b=s['committed'],s['attempted']
    n=store.count
    stage=s['stage']
    require(0<=a<=b<=n and b-a<=store.plan.every,'INVALID_CHECKPOINT')
    confirmed=None
    if a:
        confirmed=reads.read(store.checkpoint(a))
        require(digest(confirmed)==s['sha'],'CHECKPOINT_CHANGED')
    else:
        require(s['sha']==digest(store.inputs.raw),'CHECKPOINT_CHANGED')
    if not s['generation']:
        require(stage=='ready' and all(s[k]==0 for k in ('committed','attempted','writes','saves','lost','restarts'))
                and {p.name for p in store.root.iterdir()}=={'.run.lock',STATE},'INVALID_CHECKPOINT')
    else:require(stage!='ready','INVALID_CHECKPOINT')

    saved=a
    extra=None
    formulas={}
    state='waiting' if stage=='ready' else 'inspect_editor'
    publication=reads.read(store.final,optional=True)
    if publication is not None:
        require(a==n and publication==confirmed,'FINAL_CHANGED')
    if stage=='complete':
        require(publication is not None,'MISSING_VERIFIED_OUTPUT')
        state='complete'
    elif a==n:state='check_publication'
    elif s['generation']:
        work=reads.read(store.work,optional=True)
        if 'abandoned_copy' in s:
            store.confirm_abandoned(work)
            state='interrupted_save_held'
        elif work is None:
            require(stage=='opening','MISSING_WORKING_FILE')
            state='opening_unconfirmed'
        elif digest(work)!=s['sha']:
            require(stage=='saving' and b>a,'UNEXPECTED_DISK_CHANGE')
            saved=compare(store.plan,work,store.inputs.context,minimum=a,maximum=b,formula_report=formulas)
            require(saved==b,'PARTIAL_SAVE_REVIEW')
            if hasattr(store,'model'):
                import packet_guard
                packet_guard.validate(store.model,store.plan,work)
            extra=work
            state='saved_unrecorded'
        elif stage=='saving':
            require(b>a,'INVALID_CHECKPOINT')
            state='save_unconfirmed'
        if stage=='saving':
            snap=reads.read(store.checkpoint(b),optional=True)
            require(snap is None or snap==extra,'CHECKPOINT_CHANGED')

    # Validate the current bytes. Reuse a complete formula audit only for the
    # exact same bytes and input in this one request, never for a pending save.
    if extra is None and confirmed is not None and store.plan.app=='excel':
        if a==n:formulas=store.audit_final(confirmed)
        else:compare(store.plan,confirmed,store.inputs.context,minimum=saved,maximum=saved,formula_report=formulas)
    missing=formulas.get('unsupported',0)+formulas.get('no_cache',0)
    detail=dict(app=store.plan.app,state=state,stage=stage,planned=n,recorded=a,matched_on_disk=saved,
                attempted_through=b,observed_through=s.get('observed',a),unrecorded=saved-a,
                remaining=n-saved,first_unverified=saved+1 if saved<n else None,
                published=publication is not None,formulas=formulas,app_restarts=s['restarts'],
                earlier_interruption=store.interruption_counts(),opening_rechecks=store.opening_rechecks,
                recovered_save=s.get('recovered_save',0),retained=s.get('retained',0))
    detail['record_counts']=dict(write_intents=s['writes'],through=b,earlier_uncommitted=s['lost'],
                                 save_points=s['saves'],work_copy_generation=s['generation'],
                                 abandoned_saves=s.get('abandoned_saves',0),transfers=s.get('transfers'))
    if 'abandoned_copy' in s:
        detail['interrupted_copy']='missing' if s['abandoned_copy']=='missing' else 'incomplete'
    if missing:detail['formula_review_required']=True
    return detail


def inspect_locked(stores,progress,group=None):
    if group:import packet
    reads=Reads(progress)
    full=reads.read(group.out/packet.FINAL,optional=True) if group else None
    docs=[]
    records=[]
    touched=None
    for app,store in stores.items():
        progress.check()
        try:report=current(store,reads)
        except (OSError,ValueError) as exc:
            reason=str(exc) if isinstance(exc,Problem) else safe_error(exc)
            if reason not in ('UNEXPECTED_DISK_CHANGE','PARTIAL_SAVE_REVIEW','MISSING_WORKING_FILE',
                              'VALUE_CONFLICT','NONCONTIGUOUS_SAVE','UNEXPECTED_SAVE_BOUNDARY',
                              'FINAL_CHANGED','MISSING_VERIFIED_OUTPUT'):raise
            # Only expose counts from the independently rechecked checkpoint.
            # Never interpret an unconfirmed or externally changed work file as a save.
            store.record.check()
            store.inputs.check()
            store.last()
            reads.check()
            progress.check()
            return dict(status='stopped',reason=reason,app=app,stage=store.state['stage'],
                        verified_checkpoint=store.state['committed'],planned_in_app=store.count,
                        matched_on_disk=None,remaining=None)
        docs.append(report)
        if not group:continue
        if touched:require(report['state']=='waiting','PACKET_ORDER_CHANGED')
        receipt=reads.read(packet.receipt(group.out,store),optional=True)
        if report['state']=='complete':
            require(not report.get('formula_review_required'),'INCOMPLETE_FORMULA_CHECK')
            row=packet.receipt_fields(store,report['formulas'])
            if receipt is None:
                require(full is None,'PACKET_RECEIPT_CHANGED')
                report['state']='check_app_receipt'
                touched=app
            else:
                require(receipt==encode(row)+b'\n','PACKET_RECEIPT_CHANGED')
                records.append(row)
        else:
            require(receipt is None and full is None,'PACKET_RECEIPT_CHANGED')
            touched=touched or app

    if full is not None:
        expected=encode(dict(schema=1,key=group.key,documents=records))+b'\n'
        require(full==expected,'PACKET_RESULT_CHANGED')
    for store in stores.values():
        store.root_ok()
        store.inputs.check()
        store.record.check()
    reads.check()
    progress.check()
    pending=next((r for r in docs if r['state']!='complete'),None)
    if pending:state=pending['state']
    elif group and full is None:state='check_set_receipt'
    else:state='complete'
    formula_review=any(d.get('formula_review_required') for d in docs)
    return dict(status='inspected',state=state,set_receipt=digest(full) if full else None,
                pending_app=pending['app'] if pending else None,
                complete=state=='complete',formula_review_required=formula_review,
                **{k:sum(d[k] for d in docs) for k in ('planned','recorded','matched_on_disk','unrecorded','remaining')},
                documents=docs)


def inspect(data,cancelled=None):
    require(type(data) is dict and set(data) in ({'source','out','request'},{'source','out','apps'}),
            'CHECK_PROGRESS_FIELDS')
    group='apps' in data
    if group:
        require(type(data['apps']) is list and 1<=len(data['apps'])<=3 and
                all(type(app) is str and app in APPS for app in data['apps']) and
                len(data['apps'])==len(set(data['apps'])),'SELECT_APPS')
    require(not cancelled or not cancelled.is_set(),'REQUEST_CANCELLED')
    out=checked_path(data['out'],directory=True)
    control=Progress(1,show=False,cancelled=cancelled)
    if group:
        import packet
        config=argparse.Namespace(mode='verify',apps=data['apps'],source=data['source'],out=out,
                close_copy=False,recover_app=0,recover_worker_once=False,recover_editor_once=False,
                timeout=180,notepad_copy=None,headless=True,events=False,timing=False,reviewed=None)
        job=packet.Packet(config)
        with ExitStack() as stack:
            stores,check=packet.acquire(job,stack,control)
            result=inspect_locked(stores,control,job)
            check()
            return result
    source=Input(data['request'],data['source'])
    require(not source.request.is_relative_to(out) and not source.source.is_relative_to(out),'SEPARATE_BATCH_FOLDER')
    with exclusive(out,True) as folder:
        store=Store(folder,source,resume=True)
        return inspect_locked({store.plan.app:store},control)


def run(data,cancelled=None):
    begin=time.perf_counter()
    try:result=inspect(data,cancelled)
    except Exception as exc:
        reason=str(exc) if isinstance(exc,Problem) else safe_error(exc)
        result=dict(status='stopped',reason=reason)
    code=result.get('reason') or result.get('state')
    if code in ADVICE:result['advice']=ADVICE[code]
    return result|dict(read_only=True,opens_app=False,opens_browser=False,live_checked=False,
                       automatic_retry=False,ms=round((time.perf_counter()-begin)*1000,3))


def from_mcp(data,cancelled=None):
    require(type(data) is dict and set(data) in ({'source','out','request'},{'source','out','apps'}),
            'CHECK_PROGRESS_FIELDS')
    require(all(type(data[k]) is str and Path(data[k]).is_absolute() for k in data if k!='apps'),
            'ABSOLUTE_BINDINGS_REQUIRED')
    return run(data,cancelled)


def parse(argv):
    cli=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    cli.add_argument('source')
    cli.add_argument('--out',required=True)
    group=cli.add_mutually_exclusive_group(required=True)
    group.add_argument('--request')
    group.add_argument('--app',action='append',dest='apps',choices=list(APPS))
    return {k:v for k,v in vars(cli.parse_args(argv)).items() if v is not None}


if __name__=='__main__':
    result=run(parse(sys.argv[1:]))
    sys.stdout.buffer.write(encode(result)+b'\n')
    sys.exit(0 if result['status']=='inspected' else 2)

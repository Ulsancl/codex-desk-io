"""One authorized analysis worker. No browser, no editor, no restart after a decision or cancellation."""
from __future__ import annotations
import argparse
from math import ceil
import os
from pathlib import Path
import sys
import time
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent/'windows/scripts')]

import research
import analysis_delivery as delivery
from batch_records import digest
from local_files import checked_path,require,safe_error
from recovery import can_restart
from run_state import Progress
from watch_channel import launch,open_channel,send

FIELDS={'request','questions','capture','out'}
POINTS=('input','payload','partial','draft','report','complete')
LABELS=('review_capture','compose','report_files','review_report','publish','verify_receipt')



def payload(args):
    return dict(paths={name:str(Path(getattr(args,name)).absolute()) for name in FIELDS},timing=args.timing,
                timeout=args.timeout)


def options(data):
    require(type(data) is dict and set(data)=={'paths','timeout','timing'} and type(data['paths']) is dict
            and set(data['paths'])==FIELDS and type(data['timing']) is bool and type(data['timeout']) is int
            and 15<=data['timeout']<=300 and all(type(p) is str and Path(p).is_absolute()
            for p in data['paths'].values()),'INVALID_WORKER_MESSAGE')
    return argparse.Namespace(**data['paths'],timing=data['timing'],timeout=data['timeout'],events=False,
                              reviewed=None,mode='analyze',headless=True)


class Points:
    def __init__(self,folder,progress,check):
        self.folder=Path(folder)
        self.check=check
        self.progress=progress
        self.number=0
        self.identity=None
        self.intent=None
        self.scope=None
        self.worker=None

    def validate(self):
        self.check()
        self.progress.check()
        require(self.number>0,'NO_VERIFIED_ANALYSIS_POINT')
        root=checked_path(self.folder,directory=True)
        require(os.path.samestat(self.identity,root.stat()) and
                os.path.samestat(self.intent,checked_path(root/delivery.INTENT).stat()) and
                digest(delivery.read(root/delivery.INTENT))==self.scope,'ANALYSIS_SCOPE_CHANGED')

    def accept(self,data,launch_pid):
        require(type(data) is dict and set(data)=={'phase','scope','pid'} and type(data['pid']) is int
                and 0<data['pid']<=0xffffffff and type(launch_pid) is int and launch_pid>0
                and self.number<len(POINTS) and data['phase']==POINTS[self.number]
                and type(data['scope']) is str and research.HEX.fullmatch(data['scope']),'INVALID_WORKER_MESSAGE')
        # Some Python environments use a launcher with a different PID. Only the
        # private pipe and our own verified folder matter. Never open a supplied PID.
        if self.number==0:
            self.identity=checked_path(self.folder,directory=True).stat()
            self.intent=checked_path(self.folder/delivery.INTENT).stat()
            self.scope=data['scope']
            self.worker=(launch_pid,data['pid'])
        require(self.worker==(launch_pid,data['pid']),'INVALID_WORKER_MESSAGE')
        require(self.scope==data['scope'],'ANALYSIS_SCOPE_CHANGED')
        self.number+=1
        self.validate()
        self.progress.stage=LABELS[self.number-1]
        self.progress.done=self.number
        self.progress.check()


def supervisor(args,cancelled,check):
    require(args.mode=='analyze' and args.capture and args.questions and args.reviewed is None,
            'OFFLINE_ANALYSIS_REQUIRED')
    started=time.perf_counter()
    request=payload(args)
    options(request)
    tried=False
    recovered=False
    with Progress(len(POINTS),show=not args.headless,timeout=args.timeout,cancelled=cancelled) as progress:
        points=Points(args.out,progress,check)
        try:
            check()
            progress.check()
            status,answer=launch('analysis_watch.py',request,progress,False,points.accept)
            progress.check()
            check()
            require(type(status) is int and (answer is None or type(answer) is dict),'WORKER_RESULT_UNCERTAIN')
            if answer is None and can_restart(status,b'',progress.stopped.is_set()):
                points.validate()
                progress.stage='recover_analysis'
                remaining=ceil(progress.deadline-time.perf_counter())
                require(remaining>=15,'TIMEOUT')
                # The caller gated the original paths and options. This operation
                # can only resume a complete or partially staged local analysis.
                cfg=options(request)
                cfg.timeout=min(cfg.timeout,remaining)
                cfg.mode='resume-analysis'
                tried=True
                answer=research.run(cfg,progress.stopped)
                recovered=answer.get('status')=='verified'
            else:
                require(answer is not None,'WORKER_EXIT')
                require(answer.get('status') in ('verified','stopped','rejected'),'WORKER_RESULT_UNCERTAIN')
                require((status==0)==(answer['status']=='verified'),'WORKER_RESULT_UNCERTAIN')
                if status==0:require(points.number==len(POINTS),'WORKER_RESULT_UNCERTAIN')
            if answer['status']=='verified':
                points.validate()
                require(answer['opens_browser'] is False and answer['opens_app'] is False
                        and type(answer['collected']) is int and answer['collected']==0
                        and digest(delivery.read(points.folder/delivery.FINAL))==answer['receipt'],
                        'ANALYSIS_CHANGED')
                progress.done=progress.total
                progress.stage='complete'
            else:progress.stage='blocked'
        except Exception as exc:
            progress.stage='blocked'
            answer=dict(status='stopped',reason=progress.reason or safe_error(exc),automatic_retry=False,
                        opens_browser=False,opens_app=False,collected=0)
            recovered=False
        return answer|dict(prepare_recovery=dict(attempted=tried,recovered=recovered,
                           last_point=POINTS[points.number-1] if points.number else None,
                           elapsed_ms=round(1000*(time.perf_counter()-started),3)))


def child():
    message,cancel,inform=open_channel()
    args=options(message)
    def boundary(phase,scope,check):
        inform(dict(phase=phase,scope=scope,pid=os.getpid()),check)
    args.analysis_boundary=boundary
    return research.run(args,cancel)


if __name__=='__main__':
    try:result=child()
    except Exception as exc:result=dict(status='rejected',reason=safe_error(exc))
    send(sys.stdout.buffer,dict(answer=result))
    sys.exit(0 if result['status']=='verified' else 2)

"""Jarvis IO goal runner. File snapshots, a serial desktop lane, checkpoints and verified replay."""
from __future__ import annotations

import argparse
from concurrent.futures import FIRST_COMPLETED,ThreadPoolExecutor,wait
from dataclasses import dataclass,field
import os
from pathlib import Path
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
sys.path.insert(1,str(HERE.parent/'windows/scripts'))
from local_files import MIB,decode,encode,read_local,require,safe_error
from goal_graph import Inputs,compile_goals
from run_state import Journal,Progress,exclusive
import run_tasks


@dataclass
class Context:
    inputs:Inputs
    progress:Progress
    journal:Journal
    resume:bool
    focus:set=field(default_factory=set)
    opening:dict=field(default_factory=dict)
    reads:dict=field(default_factory=dict)
    partial:dict=field(default_factory=dict)
    details:bool=False
    goals:dict=field(default_factory=dict)

    def check(self):
        self.progress.check()
        self.journal.check_root()
        self.inputs.check()


def bind(plan,goals,args):
    windows={k:g.spec['target'] for k,g in goals.items() if g.kind=='window'}
    desktop=dict(args.desktop)
    require(len(desktop)==len(args.desktop) and desktop.keys()==windows.keys(),'BIND_DESKTOP_SEPARATELY')
    require(len(set(windows.values()))==len(windows) and
            not set(windows.values()).intersection(a for g in goals.values() if g.kind!='window' for a in g.inputs),
            'ISOLATE_TARGETS')
    focus=set(args.focus)
    opens=dict(args.open)
    require(len(focus)==len(args.focus) and focus<=windows.keys() and len(opens)==len(args.open)
            and opens.keys()<=focus,'CHECK_DESKTOP_GRANTS')
    require(not args.resume or not (focus or opens),'NO_FOCUS_OR_OPEN_ON_RESUME')
    bindings=args.input+[(windows[k],value) for k,value in desktop.items()]
    inputs=Inputs(plan,goals,bindings)
    opening={}
    for key,goal in goals.items():
        spec=goal.spec
        if goal.kind=='window':
            import desktop_goal
            target=desktop_goal.validate(inputs.json(spec['target'],65536),key in focus)
            if key in opens:opening[key]=desktop_goal.local_document(opens[key],target)
        elif goal.kind=='web':
            from page_bridge import page_data
            page_data(inputs.json(spec['page'],MIB),spec['url'])
        elif goal.kind in ('scene','percentages'):
            import visual,picture,percent_labels
            (visual if goal.kind=='scene' else percent_labels).validate(inputs.json(spec['plan']))
            for field in ('image','previous'):
                if field in spec:require(inputs.paths[spec[field]].suffix.lower() in picture.FORMATS,'CHECK_IMAGE')
        elif goal.kind=='confirm':
            import confirm
            confirm.validate(inputs.json(spec['plan']))
        elif goal.kind=='find':
            import search_scope
            search_scope.validate(inputs.json(spec['plan'],131072),run_tasks.sources(spec,inputs))
        elif goal.kind=='study':
            import study
            study.validate(inputs.json(spec['plan'],MIB),{k:goals[v].spec['url'] for k,v in spec['pages'].items()})
        else:
            request=inputs.json(spec['plan'])
            require(type(request) is dict and type(request.get('sources')) is list,'CHECK_REPORT')
            require({e['id'] for e in request['sources'] if 'select' in e}==spec.get('sources',{}).keys(),
                    'BIND_TABLE_SOURCES')
            require({e['id'] for e in request['sources'] if 'select' not in e and 'table' not in e}
                    ==spec.get('pages',{}).keys(),'BIND_WEB_SOURCES')
            for item in spec.get('figures',[]):
                scene=goals[item['scene']].spec
                areas=inputs.json(scene['plan'])['regions']
                require(any(area.get('preview') is True and 'crop' not in area for area in areas),
                        'WHOLE_SCENE_PREVIEW_REQUIRED')
    return inputs,focus,opening


def handoff(reason):
    if reason in ('ESC_STOPPED','CANCELLED','REQUEST_CANCELLED'):return 'wait_for_user'
    if reason in ('FILE_ACCESS_DENIED','ACCESS_DENIED'):return 'permission_required'
    if reason in ('REVIEW_REQUIRED','SEARCH_REVIEW_REQUIRED','DOCUMENT_MISMATCH','PERCENT_REVIEW_REQUIRED'):return 'review_evidence'
    if reason in ('TARGET_CHANGED','TARGET_NOT_FOREGROUND','FOREGROUND_CHANGED','CHANGE_NOT_CONFIRMED',
                  'OPEN_UNCONFIRMED','CONTROL_MISMATCH','CONTROL_CHANGED'):return 'check_target'
    if reason in ('REPORT_OR_SOURCE_CHANGED','INCOMPLETE_OUTPUT','NOTE_CHANGED','RUN_OR_INPUT_CHANGED',
                  'INPUT_CHANGED','MISSING_VERIFIED_OUTPUT'):return 'inspect_files'
    return 'inspect_failure'


def schedule(goals,ctx,jobs,executor=run_tasks.execute):
    ctx.goals=goals
    pending=dict(goals)
    active={}
    finished={}
    failure=None
    peak=0
    progress=ctx.progress
    # Limit memory-intensive jobs independently of the total worker count.
    def lane(goal):
        if goal.kind=='window':return 'desktop'
        if goal.kind in ('report','study'):return 'writer'
        if goal.kind in ('scene','percentages'):return 'vision'
        return None

    def one(goal):
        t0=time.perf_counter()
        key=goal.key
        try:
            ctx.check()
            ctx.journal.record(key,'running')
            value,details=executor(goal,ctx)
            ctx.check()
            if goal.kind=='web' or ctx.details:
                ctx.reads[key]=details
            ms=round((time.perf_counter()-t0)*1000,3)
            ctx.journal.record(key,'verified',ms,published=goal.kind in ('report','study'))
            progress.emit(key,'done')
            return dict(status='verified',ms=ms,**value)
        except Exception as exc:
            code=safe_error(exc)
            progress.cancel(code)
            ms=round((time.perf_counter()-t0)*1000,3)
            ctx.journal.record(key,'stopped',ms,code)
            return dict(status='stopped',error=code,ms=ms,**ctx.partial.get(key,{}))

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        while pending or active:
            if not progress.stopped.is_set():
                occupied={lane(g) for g in active.values()}
                for k,goal in list(pending.items()):
                    if len(active)>=jobs or progress.stopped.is_set():break
                    slot=lane(goal)
                    if slot and slot in occupied:continue
                    if not all(finished.get(dep,{}).get('status')=='verified' for dep in goal.needs):continue
                    active[pool.submit(one,goal)]=pending.pop(k)
                    occupied.add(slot)
                    peak=max(peak,len(active))
            if not active:break
            done,_=wait(active,return_when=FIRST_COMPLETED)
            for item in done:
                goal=active.pop(item)
                try:result=item.result()
                except Exception as exc:
                    progress.cancel(safe_error(exc))
                    result=dict(status='stopped',error=safe_error(exc))
                finished[goal.key]=result
                if result['status']!='verified':failure=failure or result['error']
    if pending and not progress.reason:progress.cancel('UNMET_DEPENDENCY')
    for key in pending:finished[key]=dict(status='not_started')
    failure=progress.reason or failure
    status='stopped' if failure else 'verified'
    ctx.journal.write(status)
    progress.emit(None,'blocked' if failure else 'complete')
    return dict(status=status,**({'reason':failure,'handoff':handoff(failure)} if failure else {}),
                attempt=ctx.journal.attempt,peak_scheduled=peak,goals={k:finished[k] for k in goals})


def run(args,events=None,*,inline=None,cancelled=None):
    start=time.perf_counter()
    plan=decode(read_local(args.file,{'.json'},256*1024)) if inline is None else inline
    goals=compile_goals(plan)
    if args.plan:
        require(not (args.resume or args.out or args.input or args.desktop or args.open or args.focus),
                'PLAN_ONLY')
        return dict(status='planned',goals=[goal.describe() for goal in goals.values()])
    require(args.out and 1<=args.jobs<=4 and 1<=args.timeout<=900,'CHECK_RUN_ARGUMENTS')
    with Progress(len(goals),show=args.show,events=events,timeout=args.timeout,cancelled=cancelled) as progress:
        progress.emit(None,'start')
        progress.check()
        inputs,focus,opening=bind(plan,goals,args)
        progress.check()
        with exclusive(args.out,args.resume) as root:
            journal=Journal(root,inputs.signature,args.resume)
            ctx=Context(inputs,progress,journal,args.resume,focus,opening,details=args.details)
            outcome=schedule(goals,ctx,args.jobs)
            if args.details:outcome['details']={k:v for k,v in ctx.reads.items() if v is not None}
    outcome.update(overlay=progress.overlay,unique_inputs=len(inputs.data),ms=round(1000*(time.perf_counter()-start),3))
    return outcome


def from_mcp(method,request,cancelled=None):
    """Only listed absolute file bindings. The MCP runner has no desktop grant options."""
    preview=method=='plan_goals'
    require(type(request) is dict and 'plan' in request and
            (set(request)=={'plan'} if preview else
             {'plan','inputs','out'}<=request.keys()<={'plan','inputs','out','resume','jobs'}),'CHECK_RUN_ARGUMENTS')
    args=parser().parse_args(['inline'])
    args.plan=preview
    if not preview:
        items=request['inputs']
        require(type(items) is list and 1<=len(items)<=64 and
                all(type(i) is dict and set(i)=={'id','path'} and type(i['path']) is str and
                    Path(i['path']).is_absolute() for i in items) and
                type(request['out']) is str and Path(request['out']).is_absolute(),'ABSOLUTE_BINDINGS_REQUIRED')
        args.input=[(i['id'],i['path']) for i in items]
        args.out=request['out']
        args.resume=request.get('resume',False)
        args.jobs=request.get('jobs',3)
        require(type(args.resume) is bool and type(args.jobs) is int,'CHECK_RUN_ARGUMENTS')
        require(all(g.kind!='window' for g in compile_goals(request['plan']).values()),'USE_DESKTOP_TOOLS')
    require(type(request['plan']) is dict,'CHECK_GOALS')
    return run(args,inline=request['plan'],cancelled=cancelled)


def parser():
    cli=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    cli.add_argument('file')
    for flag in ('input','open','desktop'):cli.add_argument('--'+flag,nargs=2,action='append',default=[])
    cli.add_argument('--focus',action='append',default=[])
    cli.add_argument('--out')
    cli.add_argument('--recover-once',action='store_true')
    cli.add_argument('--jobs',type=int,default=3)
    cli.add_argument('--timeout',type=int,default=180)
    visibility=cli.add_mutually_exclusive_group()
    visibility.add_argument('--show',action='store_true',default=os.name=='nt')
    visibility.add_argument('--headless',action='store_false',dest='show')
    for flag in ('plan','resume','details','events'):cli.add_argument('--'+flag,action='store_true')
    return cli


def main():
    args=parser().parse_args()
    def send(event):
        sys.stderr.buffer.write(encode(event)+b'\n')
        sys.stderr.buffer.flush()
    try:
        if args.recover_once:
            from recovery import supervise
            code,result=supervise(args,sys.argv[1:],send)
            sys.stdout.buffer.write(encode(result)+b'\n')
            return code
        result=run(args,send if args.events else None)
        sys.stdout.buffer.write(encode(result)+b'\n')
        return 2 if result['status']=='stopped' else 0
    except Exception as exc:
        reason=safe_error(exc)
        sys.stdout.buffer.write(encode(dict(status='rejected',reason=reason,handoff=handoff(reason)))+b'\n')
        return 1


if __name__=='__main__':sys.exit(main())

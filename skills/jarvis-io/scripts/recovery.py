"""One opt-in restart after loss of a local file worker. Never replay a desktop operation."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import time
from local_files import MIB,checked_path,decode,encode,read_local,require
from run_state import STATE


def eligible(record):
    if not isinstance(record,dict) or record.get('status')!='running' or record.get('attempt')!=1:
        return False
    goals=record.get('goals')
    return (isinstance(goals,dict) and bool(goals) and
            all(isinstance(item,dict) and item.get('status') in ('running','verified') for item in goals.values())
            and any(v['status']=='verified' for v in goals.values()))


def stopped():
    if os.name!='nt':return False
    from ctypes import windll
    return bool(windll.user32.GetAsyncKeyState(0x1b)&0x8000)


def worker(argv,*,script='engine.py'):
    require(script in ('engine.py','entry_once.py'),'UNKNOWN_WORKER')
    program=Path(__file__).resolve().with_name(script)
    with subprocess.Popen([sys.executable,'-I','-B','-X','utf8',str(program),*argv],
                          stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,shell=False,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
        cancelled=False
        while True:
            cancelled=cancelled or stopped()
            try:
                raw,_=proc.communicate(timeout=.04)
                return proc.returncode,raw,cancelled
            except subprocess.TimeoutExpired:pass


def can_restart(code,payload,cancelled):
    # A decision, App exit, Esc, client cancellation or Ctrl+C is final.
    return (not cancelled and not payload and
            (code in (1,134,139) or (code & 0xffffffff) in (0xc0000005,0xc0000374,0xc0000409)
             or code in (-6,-11)))


def supervise(args,argv,send):
    import engine
    from goal_graph import compile_goals
    require(not (args.desktop or args.focus or args.open or args.resume or args.plan) and args.out
            and argv.count('--recover-once')==1,'RECOVERY_FILES_ONLY')
    raw=read_local(args.file,{'.json'},256*1024)
    plan=decode(raw)
    goals=compile_goals(plan)
    require(all(g.kind!='window' for g in goals.values()),'RECOVERY_FILES_ONLY')
    dest=checked_path(args.out,directory=True,destination=True)
    cmd=[v for v in argv if v!='--recover-once']
    started=time.perf_counter()
    code,payload,cancelled=worker(cmd)
    again=False
    if can_restart(code,payload,cancelled):
        journal=decode(read_local(dest/STATE,{'.json'},MIB))
        require(eligible(journal) and not stopped(),'NO_SAFE_CHECKPOINT')
        require(read_local(args.file,{'.json'},256*1024)==raw,'RUN_OR_INPUT_CHANGED')
        inputs,_,_=engine.bind(plan,goals,args)
        require(inputs.signature==journal.get('signature'),'RUN_OR_INPUT_CHANGED')
        del inputs
        require(not stopped(),'CANCELLED')
        if args.events:send(dict(stage='recover',attempt=2,reason='WORKER_EXIT'))
        code,payload,cancelled=worker(cmd+['--resume'])
        again=True
    if not payload:
        reason='CANCELLED' if cancelled or code in (-2,130,3221225786) else 'WORKER_EXIT'
        return 2,dict(status='stopped',reason=reason,handoff=engine.handoff(reason),restarted=again)
    result=decode(payload)
    result.update(restarted=again,total_ms=round(1000*(time.perf_counter()-started),3))
    return code,result

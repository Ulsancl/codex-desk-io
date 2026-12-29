"""Sustained synthetic desktop exercise. No UI, keyboard, files, network or capture."""
from __future__ import annotations
import argparse
import gc
import json
import sys
import threading
import time
import tracemalloc
from collections import Counter
from pathlib import Path
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'tests'),str(ROOT/'skills/jarvis-io/windows/scripts')]
from test_interaction import Live
from test_jarvis_mcp import rpc,tool
from jarvis_mcp import Session,VERSION

def ensure(test,msg):
    if not test:raise RuntimeError(msg)

def exercise(win,s,turn,counts):
    # No sample identifiers, images or user text are retained.
    win.frame=Image.new('RGB',(250,100),'#1b2738')
    win.paint.states.clear()
    win.esc=False
    win.clock+=1000
    win.intervention=(turn+200,15,26)
    n=turn%8
    before=win.calls
    view=dict(app='notepad',document='bench.txt',editor_only=True,preview=True,prepare=n!=7)
    if win.control.stopped.is_set():
        view['resume_after_escape']=True
        counts['resume']+=1
    report=s.call('observe',view)
    counts['observed']+=1
    if n==7:
        ensure('ticket' not in report and s.pending is None,'read left pending input')
        return
    key=report['ticket']
    args=dict(ticket=key,preview=True,action={'op':'type','text':'샘플'})
    if n==1:win.intervention=(turn+201,20,75)
    if n==2:win.esc=True
    if n==3:win.frame.putpixel((41,52),(1,2,3))
    if n==4:
        s.request(rpc('notifications/cancelled',{'requestId':turn},i=None))
    if n==5:win.clock+=45001
    if n==6:args['prepare_next']=True
    result=s.request(tool('act',**args))['result']
    data=json.loads(result['content'][0]['text'])
    sent=n in (0,1,6)
    if sent:
        ensure(not result['isError'] and data['dispatched'] is True,'missing dispatch')
        if n==1:ensure(data['rechecks']>=1,'no revalidation')
        if n==6:ensure(data.get('ticket') and data['ticket']!=key,'missing new observation')
        counts['delivered']+=1
    else:
        code=data.get('error',data.get('reason'))
        expected={2:'ESC_STOPPED',3:'SCENE_CHANGED',4:'EXPIRED_OR_USED',5:'EXPIRED'}[n]
        ensure(code==expected,'unexpected outcome '+str(code))
        counts[expected]+=1
    ensure(win.calls==before+int(sent),'unexpected dispatch count')
    win.esc=False
    replay=s.request(tool('act',**args))['result']
    ensure(replay['isError'] and win.calls==before+int(sent),'replay succeeded')
    counts['replaysBlocked']+=1

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--seconds',type=float,default=5)
    p.add_argument('--interval',type=float,default=.02,help='simulated interval between interactions in seconds')
    p.add_argument('--report',type=int,default=60)
    args=p.parse_args()
    if not (0<args.seconds<=86400 and .002<=args.interval<=5 and 1<=args.report<=3600):
        p.error('Expected a bounded duration, interval and report period')
    win=Live()
    s=Session(win)
    s.request(rpc('initialize'))
    s.request(rpc('notifications/initialized',i=None))
    samples=[]
    counts=Counter()
    wall=time.perf_counter
    start=wall()
    end=start+args.seconds
    due=start+args.report
    start_threads=threading.active_count()
    tracemalloc.start(1)
    def report(final):
        gc.collect()
        current,peak=tracemalloc.get_traced_memory()
        values=sorted(samples)
        def percentile(f):
            return round(values[int((len(values)-1)*f)],3) if values else None
        info=dict(version=VERSION,synthetic=True,complete=final,seconds=round(wall()-start,2),
                  rounds=counts['observed'],counts=dict(counts),extraThreads=threading.active_count()-start_threads,
                  tracedKiB=round(current/1024,1),peakKiB=round(peak/1024,1),
                  intervalP50ms=percentile(.5),intervalP95ms=percentile(.95),
                  intervalMaxMs=percentile(1))
        print(json.dumps(info,sort_keys=True),flush=True)
        samples.clear()
    try:
        while wall()<end:
            t=wall()
            exercise(win,s,counts['observed'],counts)
            now=wall()
            samples.append((now-t)*1000)
            if now>=due:
                report(False)
                due=now+args.report
            # Pace the input stream rather than saturating a user's CPU.
            slack=min(end-now,t+args.interval-now)
            if slack>0:time.sleep(slack)
    finally:
        s.close()
    ensure(s.pending is None,'ticket at shutdown')
    report(True)

if __name__=='__main__':main()

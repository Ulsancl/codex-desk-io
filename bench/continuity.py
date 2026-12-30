"""A bounded, paced desktop, image and document simulation. No UI or user files."""
from __future__ import annotations

import argparse
from collections import Counter
import gc
import json
from pathlib import Path
import random
import sys
import threading
import time
import tracemalloc

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import endurance
import visual_endurance
import mixed_endurance
from jarvis_mcp import Session,VERSION
import local_ocr


class Continuity:
    """Inspect both clocks at every work boundary. A final sleep never counts as work."""
    def __init__(self,first,maximum):
        self.initial=self.last=first
        self.maximum=maximum
        self.longest=0
        self.gaps=0
        self.observations=0
        self.seconds=0

    def sample(self,now):
        tick,utc=(current-prev for current,prev in zip(now,self.last))
        self.last=now
        self.observations+=1
        self.longest=max(self.longest,tick,utc)
        if tick<0 or utc<-.25 or max(tick,utc)>self.maximum or abs(tick-utc)>1:
            self.gaps+=1
        self.seconds=max(0,now[0]-self.initial[0])
        return not self.gaps

    def summary(self):
        return dict(gaps=self.gaps,checks=self.observations,
                    limit_s=self.maximum,max_gap_s=round(self.longest,4))


def reading():
    return time.perf_counter(),time.time()


def run(seconds,interval,report,maximum,seed):
    metrics={k:Counter() for k in ('desktop','visual','documents')}
    rng=random.Random(seed)
    masters=list(mixed_endurance.templates())
    a=endurance.Live()
    b=visual_endurance.Surface()
    s=Session(a)
    s.request(endurance.rpc('initialize'))
    s.request(endurance.rpc('notifications/initialized',i=None))
    images=Session(b)
    old=local_ocr.read
    local_ocr.read=visual_endurance.simulated_ocr
    threads=threading.active_count()
    tracemalloc.start(1)
    watch=Continuity(reading(),maximum)
    next_due=report
    rounds=0

    def emit(final):
        gc.collect()
        current,peak=tracemalloc.get_traced_memory()
        watch.sample(reading())
        valid=not watch.gaps
        finished=valid and final and watch.seconds>=seconds and rounds>0
        data=dict(synthetic=True,version=VERSION,seed=seed,finished=final,complete=finished,
                  seconds=round(watch.seconds,3),requested_s=seconds,interval_s=interval,
                  cycles=rounds,continuity=watch.summary(),counts=metrics,
                  traced_kib=round(current/1024,1),peak_kib=round(peak/1024,1))
        if final:data['additional_threads']=threading.active_count()-threads
        print(json.dumps(data,separators=(',',':')),flush=True)
        return finished

    try:
        while True:
            start=reading()
            if not watch.sample(start) or watch.seconds>=seconds:break
            endurance.exercise(a,s,rounds,metrics['desktop'])
            visual_endurance.exercise(images,b,rounds,metrics['visual'])
            if rounds%8==0:
                docs=metrics['documents']
                mixed_endurance.exercise(rng,docs['iterations'],masters,docs)
            rounds+=1
            if not watch.sample(reading()):break
            if watch.seconds>=next_due:
                emit(False)
                if watch.gaps:break
                next_due=watch.seconds+report
            delay=min(start[0]+interval,watch.initial[0]+seconds)-time.perf_counter()
            if delay>0:time.sleep(delay)
    finally:
        local_ocr.read=old
        s.close()
        images.close()
    endurance.ensure(not (s.pending or s.baseline or images.pending or images.baseline),'retained state')
    done=emit(True)
    tracemalloc.stop()
    return 0 if done else 2


def main():
    p=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    p.add_argument('--seconds',type=float,default=60)
    p.add_argument('--interval',type=float,default=.5)
    p.add_argument('--report',type=float,default=60)
    p.add_argument('--max-gap',type=float,default=5)
    p.add_argument('--seed',type=int,default=9173)
    a=p.parse_args()
    if not (.1<=a.seconds<=86400 and .01<=a.interval<=2 and 1<=a.report<=3600 and
            max(.1,2*a.interval)<=a.max_gap<=10):
        p.error('check time bounds')
    return run(a.seconds,a.interval,a.report,a.max_gap,a.seed)


if __name__=='__main__':sys.exit(main())

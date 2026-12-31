"""Content-free elapsed durations. No wall times, target identifiers, document data or disk logs."""
from __future__ import annotations
import time
import math

PHASES=frozenset({'prepare','open_editor','inspect','write','record','pre_save','save','read_back',
                  'checkpoint','reconcile','recover_editor','close_copy','publish','handoff_gap',
                  'reopen','connect','capture','verify_capture','validate','compare','compose','catalog',
                  'review_report','review_catalog','verify_receipt','await_foreground','focus_review'})


class Phases:
    def __init__(self,enabled=False,*,now=None):
        self.now=now or time.perf_counter_ns
        self.enabled=enabled is True
        self.elapsed={}
        self.current=None
        self.since=None
        self.partial=False
        self.exited=None
        self.reopens=[]
        if self.enabled:self.mark('prepare')

    def mark(self,phase):
        if not self.enabled:return
        if phase is not None and phase not in PHASES:
            self.partial=True
            return
        at=self.now()
        if self.current:
            self.elapsed[self.current]=self.elapsed.get(self.current,0)+max(0,at-self.since)
        self.since=at
        self.current=phase

    def split(self):
        """Non-destructive checkpoint for a private parent process."""
        if not self.enabled:return None
        self.mark(self.current)
        return dict(self.elapsed)

    def event(self,stage):
        if not self.enabled:return
        if stage=='app_exit':self.exited=self.now()
        if stage=='app_ready' and self.exited is not None:
            self.reopens.append(round(max(0,self.now()-self.exited)/1_000_000,3))
            self.exited=None

    @staticmethod
    def valid(data):
        return (type(data) is dict and data.keys()<=PHASES and
                all(type(x) is int and 0<=x<=900*10**9 for x in data.values()) and sum(data.values())<=900*10**9)

    def restore(self,data,started):
        if not self.enabled:return
        at=self.now()
        if self.valid(data) and 0<=sum(data.values())<=at-started:
            self.elapsed=data.copy()
        else:
            self.partial=True
            self.elapsed={}
        gap=max(0,at-started-sum(self.elapsed.values()))
        # This includes inter-process transport and the time to recognize a
        # lost worker. It cannot be classified as a user approval delay.
        self.elapsed['handoff_gap']=self.elapsed.get('handoff_gap',0)+gap
        self.since=at
        self.current='recover_editor'

    def summary(self):
        if not self.enabled:return None
        self.mark(None)
        parts={k:round(v/1_000_000,3) for k,v in self.elapsed.items()}
        longest=max(self.elapsed,key=self.elapsed.get,default=None)
        return dict(stages_ms=parts,measured_ms=round(sum(self.elapsed.values())/1_000_000,3),
                    longest=longest,partial=self.partial,approval_wait_ms=None,
                    exit_to_ready_ms=list(self.reopens))

    def result(self):
        return dict(profile=self.summary()) if self.enabled else {}


def intervals(values):
    if type(values) is list and len(values)<=3 and all(type(x) in (float,int)
            and 0<=x<=900000 and math.isfinite(x) for x in values):return values.copy()
    return []


def safe_summary(value):
    """Carry only the fixed, numeric stage vocabulary between workers."""
    if type(value) is not dict or type(value.get('stages_ms')) is not dict:return None
    parts=value['stages_ms']
    if not parts or not parts.keys()<=PHASES or not all(type(ms) in (float,int) and
               0<=ms<=900_000 and math.isfinite(ms) for ms in parts.values()):return None
    if sum(parts.values())>900_000:return None
    return dict(stages_ms=parts,measured_ms=round(sum(parts.values()),3),longest=max(parts,key=parts.get),
                partial=value.get('partial') is not False,approval_wait_ms=None,
                exit_to_ready_ms=intervals(value.get('exit_to_ready_ms')))

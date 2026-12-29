"""Per-call timings only. No wall-clock times, input, window data, identifiers or logs."""
from contextvars import ContextVar
from time import perf_counter_ns

_active=ContextVar('jarvis_request_metrics',default=None)


def _ms(ns):
    return round(ns/1_000_000,3)


class Metrics:
    def __init__(self,enabled,received_ns=None):
        self.enabled=enabled
        self.delivery='not_sent'
        self.started=self.since=perf_counter_ns()
        self.received=self.started if received_ns is None else received_ns
        self.last='setup'
        self.stages={}
        self.gap=None
        self.result=None

    def __enter__(self):
        self.token=_active.set(self)
        return self

    def split(self,name):
        now=perf_counter_ns()
        self.stages[self.last]=self.stages.get(self.last,0)+now-self.since
        self.since=now
        self.last=name

    def reviewed(self,ready_ns):
        # Never infer human approval time from the interval between calls.
        if self.received>=ready_ns:self.gap=self.received-ready_ns

    def __exit__(self,*_):
        _active.reset(self.token)
        if self.enabled:
            self.split(None)
            self.result=dict(queue_ms=_ms(self.started-self.received),server_ms=_ms(self.since-self.started),
                             stages_ms={key:_ms(value) for key,value in self.stages.items()})
            if self.gap is not None:self.result['review_gap_ms']=_ms(self.gap)


def phase(name,delivery=None):
    metrics=_active.get()
    if metrics is not None:
        if delivery is not None:metrics.delivery=delivery
        if metrics.enabled:metrics.split(name)

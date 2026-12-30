"""Gate an authorized action again at dispatch without extending its lifetime."""
from contextlib import contextmanager
from contextvars import ContextVar
import time

from window_frame import require

TTL_MS=45_000
_active=ContextVar('jarvis_dispatch_deadline',default=None)


def stamp(win):
    return {'tick':win.tick64(),'wall_ms':time.time_ns()//1_000_000}


def remaining(win,proof):
    # Both readings must be usable. Use the older age, so a wall clock
    # correction, suspend or a reset of one counter cannot grant extra time.
    require(type(proof.get('tick')) is int and type(proof.get('wall_ms')) is int,'EXPIRED')
    now=stamp(win)
    ticks=now['tick']-proof['tick']
    wall=now['wall_ms']-proof['wall_ms']
    require(0<=ticks<TTL_MS and -2000<wall<TTL_MS,'EXPIRED')
    require(abs(ticks-wall)<2000,'CLOCK_CHANGED')
    return TTL_MS-max(ticks,wall)


@contextmanager
def during_dispatch(win,proof):
    remaining(win,proof)
    token=_active.set((win,proof))
    try:yield
    finally:_active.reset(token)


def last_check(hit=None):
    state=_active.get()
    if state is not None:
        remaining(*state)
        if 'guard_hit' in state[1]:require(hit and hit==state[1]['guard_hit'],'HIT_CHANGED')

"""Read-only recovery gates for a single reviewed Windows goal. No input or activation."""
from __future__ import annotations
from time import sleep
from window_frame import require

TRANSIENT=frozenset(('FOREGROUND_CHANGED','USER_ACTIVE','GUI_BUSY'))


def restored_scene(driver,deadline,now,pause,note):
    """The foreground window can return before it receives keyboard focus."""
    for delay in (.016,.024,.04,.06,.08,.10,.14,.18,.22,.26,None):
        try:return driver.read(full=True)
        except ValueError as exc:
            if (type(exc) is not ValueError or str(exc) not in ('FOCUS_UNKNOWN','GUI_BUSY')
                    or delay is None or now()+delay>=deadline):raise
            note['focus_checks']=note.get('focus_checks',0)+1
            pause(delay)
            if now()>=deadline:raise


class ReturnGate:
    """Resume observation only. The caller must independently decide if anything remains to do."""
    def __init__(self,driver,clock,cutoff,pause=sleep):
        self.driver=driver
        self.pause=pause
        self.now=clock
        self.cutoff=cutoff
        self.ms=getattr(driver,'return_wait_ms',0)
        self.waited=0.
        self.events=[]

    def restore(self,error,stage):
        if type(error) is not ValueError or str(error) not in TRANSIENT or self.ms==0:raise error
        require(stage in ('start','before','after','final'),'CHECK_RETURN_PHASE')
        start=self.now()
        available=min(self.ms/1000,6.-self.waited,self.cutoff-start)
        require(available>0 and len(self.events)<3,'RETURN_BUDGET_USED')
        note=dict(stage=stage,reason=str(error),restored=False)
        self.events.append(note)
        try:
            self.driver.wait_for_return(available)
            require(self.now()<=start+available,'TARGET_NOT_FOREGROUND')
            restored=restored_scene(self.driver,start+available,self.now,self.pause,note)
            require(self.now()<self.cutoff,'GOAL_TIMEOUT')
            note['restored']=True
            return restored
        finally:
            elapsed=max(0,self.now()-start)
            self.waited+=elapsed
            note['ms']=round(1000*elapsed,3)

    def read(self,stage,*,full=False):
        try:return self.driver.read(full=full)
        except ValueError as exc:return self.restore(exc,stage)


def wait_for_return(driver,seconds):
    """Only the original process and exact foreground window can satisfy this wait."""
    import time
    import native
    from batch_window import Owner
    from freshness import remaining
    w=driver.win
    control=getattr(w,'control',None)
    require(control and 0<seconds<=3,'TARGET_NOT_FOREGROUND')
    h,pid,started,app,kind,title,_=driver.identity
    def guard():
        native.check(w)
        if driver.deadline:remaining(w,driver.deadline)
        require(w.valid(h) and w.enabled(h) and w.root(h,3)==h and
                w.owner(h)[0]==pid,'TARGET_CHANGED')
    guard()
    process=Owner(w,pid,started)
    try:
        require(process.exit_code() is None,'TARGET_CHANGED')
        control.settle(h,time.monotonic()+seconds)
        guard()
        require(process.exit_code() is None and w.active()==h,'TARGET_CHANGED')
        info=w.inspect(h,app,title)
        require(info.pid==pid and info.kind==kind and info.title_digest==title,'TARGET_CHANGED')
    finally:process.close()

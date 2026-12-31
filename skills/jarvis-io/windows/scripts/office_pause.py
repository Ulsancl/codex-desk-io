"""In-request Office foreground recovery. Never activate a window or re-send an issued command."""
from __future__ import annotations
from contextvars import ContextVar
from contextlib import contextmanager
from hashlib import sha256
import time
from local_files import require

_IN_FLIGHT=ContextVar('office_command',default=None)
_TRANSIENT=frozenset(('FOREGROUND_CHANGED','GUI_BUSY','FOCUS_UNKNOWN','USER_ACTIVE'))
_VALUES=frozenset(('InsertBefore','Value2','Text'))
_LIMIT=4.0
_BUDGET=9.0


class Delivery:
    """This object is deliberately never serialized or reconstructed from a file."""
    def __init__(self,operation):
        require(operation in ('write','save'),'UNSUPPORTED_BATCH_OPERATION')
        self.operation=operation
        self.state='before'

    def __enter__(self):
        require(_IN_FLIGHT.get() is None and self.state=='before','NESTED_OFFICE_COMMAND')
        self.token=_IN_FLIGHT.set(self)
        return self

    def __exit__(self,*args):
        _IN_FLIGHT.reset(self.token)
        self.token=None

    def sent(self):
        # A COM error does not establish whether an action took effect.
        # A format-only change is not a completed value write, either.
        require(self.state in ('before','returned'),'OFFICE_DELIVERY_UNCERTAIN')
        return self.state=='returned'


@contextmanager
def dispatch(op):
    action=_IN_FLIGHT.get()
    if action is None or op=='Item':
        yield
        return
    formatting=op=='NumberFormat'
    if action.operation=='write':
        require((formatting and action.state=='before') or
                (op in _VALUES and action.state in ('before','formatted')),'OFFICE_DELIVERY_UNCERTAIN')
    else:require(op=='Save' and action.state=='before','OFFICE_DELIVERY_UNCERTAIN')
    action.state='dispatching'
    yield
    action.state='formatted' if formatting else 'returned'


class Recovery:
    """Bound to one live request, process, window, editor and document. Observation only."""
    def __init__(self,ctx,editor,*,now=time.monotonic,delay=time.sleep):
        self.ctx,self.editor=ctx,editor
        self.now,self.delay=now,delay
        self.pin=dict(ctx.pin)
        self.process=ctx.proc
        self.owner=ctx.owner
        self.title=ctx.opened_title
        self.path=ctx.path
        self.waited=0
        self.attempts=0
        self.stats=ctx.store.focus_review

    def note(self,key):
        self.stats[key]=self.stats.get(key,0)+1

    def identity(self):
        c=self.ctx
        c.check()
        require(c.proc is self.process and self.process is not None and c.handoff is None and
                c.owner is self.owner and c.pin==self.pin and c.path==self.path==c.store.work and
                c.plan.app in ('excel','word') and c.store.state['stage'] in
                ('active','writing','saving','committed'),'TARGET_CHANGED')
        require(self.owner.exit_code() is None,'APP_EXITED')
        w=c.win
        h=self.pin['hwnd']
        w.visible_root(h)
        require(w.owner(h)[0]==self.pin['pid'] and
                sha256(w.caption(h).encode('utf-8')).hexdigest()==self.title,'TARGET_CHANGED')
        require(w.enabled(h) and w.root(h,3)==h,'MODAL_OR_OWNED_WINDOW')

    def files(self,saved):
        s=self.ctx.store
        s.inputs.check()
        s.root_ok()
        s.record.check()
        if not saved:
            raw=s.work_bytes()
            require(raw is not None and sha256(raw).hexdigest()==s.state['sha'],'WORKING_FILE_CHANGED')

    def live(self,prefix,saved):
        c=self.ctx
        e=self.editor
        c.binding()
        self.files(saved)
        if getattr(e,'inspected_tables',None):e.inspected_tables.clear()
        with e.document() as (doc,_):
            expected=saved or prefix==c.store.state['committed']
            require(e.client.scalar(doc,'Saved') is expected,'OFFICE_SAVE_STATE_CHANGED')
        e.verify(0,prefix)
        e.verify(prefix,c.store.count,empty=True)
        self.files(saved)
        self.identity()
        c.binding()

    def restore(self,error,prefix,stage,*,saved=False):
        if type(error) is not ValueError or str(error) not in _TRANSIENT:raise error
        c=self.ctx
        s=c.store
        require(type(prefix) is int and s.state['committed']<=prefix<=s.state['attempted']<=s.count
                and (not saved or s.state['stage']=='saving' and prefix==s.state['attempted']),
                'SAVE_BOUNDARY_CHANGED')
        start=self.now()
        until=start+min(_LIMIT,_BUDGET-self.waited)
        require(start<until and self.attempts<3,'OFFICE_FOCUS_TIMEOUT')
        self.attempts+=1
        self.note('checks')
        w=c.win
        old=c.progress.stage.rsplit('/',1)[-1]
        c.progress.stage='batch_return'
        s.clock.mark('focus_review')
        try:
            while True:
                self.identity()
                require(self.now()<until,'OFFICE_FOCUS_TIMEOUT')
                if w.active()==self.pin['hwnd'] and w.observation_ready():
                    try:
                        quiet=w.activity()
                        self.live(prefix,saved)
                        require(w.active()==self.pin['hwnd'],'FOREGROUND_CHANGED')
                        require(w.activity()==quiet and w.observation_ready(),'USER_ACTIVE')
                        require(self.now()<until,'OFFICE_FOCUS_TIMEOUT')
                    except ValueError as exc:
                        if type(exc) is not ValueError or str(exc) not in _TRANSIENT:raise
                    else:
                        self.note('restored')
                        return
                self.delay(.032)
        finally:
            self.waited+=max(0,self.now()-start)
            c.progress.stage=old
            s.clock.mark(stage)

    def read(self,command,prefix,stage):
        try:return command()
        except ValueError as error:
            self.restore(error,prefix,stage)
            return command()

    def save(self,end):
        ticket=Delivery('save')
        try:
            with ticket:self.editor.save()
            require(ticket.sent(),'OFFICE_DELIVERY_UNCERTAIN')
        except ValueError as error:
            if type(error) is not ValueError or str(error) not in _TRANSIENT:raise
            sent=ticket.sent()
            self.restore(error,end,'save',saved=sent)
            if sent:
                self.editor.confirm_saved()
                self.note('saved_before_return')
                return
            # Only a failed preflight, before the very first save dispatch.
            self.note('save_preflight')
            with Delivery('save') as first:self.editor.save()
            require(first.sent(),'OFFICE_DELIVERY_UNCERTAIN')

    def interval(self,start,end,intent,acknowledge):
        """An interrupted dispatch exits the old COM scope before any inspection.

        Only the initial pre-dispatch path can be resumed. A command that returned
        is acknowledged only after rereading the exact prefix and all remaining blanks.
        """
        cursor=start
        pending=None
        command=None
        recording=False
        while cursor<end:
            try:
                with self.editor.writing(cursor,end) as write:
                    for item,run in self.editor.groups(cursor,end):
                        self.ctx.check()
                        size=len(run.items) if run else 1
                        after=cursor+size
                        require(after<=end and tuple(run.items if run else (item,))==
                                tuple(self.ctx.plan.items[cursor:after]),'SAVE_BOUNDARY_CHANGED')
                        if pending is None:
                            recording=True
                            intent(item,run,after)
                            pending=after
                            recording=False
                        else:require(after==pending,'SAVE_BOUNDARY_CHANGED')
                        command=Delivery('write')
                        with command:
                            if run:write(item,run)
                            else:write(item)
                        require(command.sent(),'OFFICE_DELIVERY_UNCERTAIN')
                        recording=True
                        acknowledge(after,size)
                        cursor=after
                        pending=command=None
                        recording=False
                require(cursor==end and pending is None,'MISSING_LOCATIONS')
            except ValueError as error:
                if recording or type(error) is not ValueError or str(error) not in _TRANSIENT:raise
                sent=pending is not None and command.sent()
                self.restore(error,pending if sent else cursor,'write')
                if sent:
                    self.note('written_before_return')
                    acknowledge(pending,pending-cursor)
                    cursor=pending
                    pending=command=None
                elif pending is not None:self.note('write_preflight')

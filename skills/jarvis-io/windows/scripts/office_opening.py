"""Wait for one newly created Office window. No keyboard or mouse input, no repeated activation."""
from __future__ import annotations
from hashlib import sha256
import time
from local_files import read_local,require
import native


def acquire(ctx,hwnd,*,now=time.monotonic,pause=time.sleep):
    """Only the fresh Excel process or Word automation window before its first edit.

    A transient foreground change never grants authority over another window. At most one
    normal activation is offered, and only from the original foreground. After a change,
    watch passively for the exact target to return. Abort on replacement, protection,
    a dialog, input file changes, Escape, cancellation or loss of access.
    """
    from document_focus import focus,request_focus
    win=ctx.win
    app=ctx.plan.app
    proc=ctx.proc
    store=ctx.store
    require(app in ('word','excel') and proc is not None and ctx.handoff is None and
            ctx.pin is None and ctx.owner is None and store.state['stage']=='opening' and
            store.state['attempted']==store.state['committed'] and store.work==ctx.path,
            'NEW_WINDOW_REQUIRED')
    ctx.check()
    deadline=now()+4.0
    identity=win.owner(hwnd)
    require(identity[0]==proc.pid,'OFFICE_NOT_ISOLATED')
    native.validate_owner(app,*identity[1:])
    if app=='word':require(proc.hwnd==hwnd,'WORD_NOT_ISOLATED')
    caption=win.caption(hwnd)
    require(native.document_title(app,ctx.path.name,caption),'CHECK_DOCUMENT_TITLE')
    title=sha256(caption.encode('utf-8')).hexdigest()
    first=win.active()
    may_request=bool(first and first!=hwnd)
    waiting=False
    reason='TARGET_NOT_FOREGROUND'

    def guard():
        ctx.check()
        require(store.state['stage']=='opening' and ctx.proc is proc and ctx.handoff is None,
                'TARGET_CHANGED')
        if app=='excel':require(proc.poll() is None,'APP_EXITED')
        win.visible_root(hwnd)
        require(win.owner(hwnd)==identity and win.caption(hwnd)==caption,'TARGET_CHANGED')
        require(win.enabled(hwnd) and win.root(hwnd,3)==hwnd,'MODAL_OR_OWNED_WINDOW')

    def files():
        store.inputs.check()
        store.root_ok()
        store.record.check()
        require(read_local(ctx.path,{ctx.plan.ext})==ctx.initial,'WORKING_FILE_CHANGED')

    def request(client,target,pid,recheck):
        require(client is win and target==hwnd and pid==proc.pid,'TARGET_CHANGED')
        def still_current():
            guard()
            require(now()<deadline,'OPEN_UNCONFIRMED')
            require(win.active() in (first,hwnd),'FOREGROUND_CHANGED')
            recheck()
        still_current()
        request_focus(client,target,pid,still_current)

    def postpone():
        nonlocal waiting
        if not waiting:
            ctx.progress.stage='batch_focus'
            store.clock.mark('await_foreground')
            waiting=True
        require(now()<deadline,reason)
        pause(.035)

    try:
        while True:
            guard()
            require(now()<deadline,reason)
            active=win.active()
            if active!=first:may_request=False
            if active!=hwnd:
                reason='TARGET_NOT_FOREGROUND'
                if may_request:
                    if not win.observation_ready():
                        reason='USER_ACTIVE'
                    else:
                        files()
                        guard()
                        may_request=False
                        if win.active()==first:
                            try:focus(win,dict(**ctx.spec,hwnd=hwnd),provider=request)
                            except ValueError as error:
                                # The provider may already have acted. Only observe from here.
                                if str(error) not in ('USER_ACTIVE','FOREGROUND_CHANGED','TARGET_NOT_FOREGROUND'):
                                    raise
                                reason=str(error)
                            continue
                postpone()
                continue
            may_request=False
            if not win.observation_ready():
                reason='USER_ACTIVE'
                postpone()
                continue
            try:
                _,current=native.named_target(win,app,ctx.path.name,hwnd)
                require(current==title,'TARGET_CHANGED')
                binding=native.exact_binding(win,hwnd,app,title)
                require(binding.target.pid==proc.pid,'TARGET_CHANGED')
                if app=='word':require(binding.process_start>=proc.since,'WORD_NOT_ISOLATED')
                require(binding.focus_class==('excel7' if app=='excel' else '_wwg'),'WAIT_EDITOR')
                guard()
                if waiting:files()
                require(win.active()==hwnd,'FOREGROUND_CHANGED')
                require(win.observation_ready(),'USER_ACTIVE')
                require(now()<deadline,'OPEN_UNCONFIRMED')
                return binding
            except ValueError as error:
                if str(error) not in ('FOREGROUND_CHANGED','GUI_BUSY','FOCUS_UNKNOWN','WAIT_EDITOR','USER_ACTIVE'):
                    raise
                reason=str(error)
            postpone()
    finally:
        if waiting:
            store.clock.mark('open_editor')
            ctx.progress.stage='batch_open'

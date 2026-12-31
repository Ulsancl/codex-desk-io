"""Multi-location editing on disposable copies. Observe and recover real app exits only."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import os
from pathlib import Path
import sys
import time
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent/'windows/scripts')]

from local_files import encode,read_local,require,safe_error
from batch_records import Problem,compare,digest
from batch_store import Input,Store
from run_state import Progress,exclusive
from phase_clock import Phases

NO_RESTART={'CANCELLED','ESC_STOPPED','REQUEST_CANCELLED','TIMEOUT','USER_ACTIVE','OTHER_OPERATOR',
            'ACCESS_DENIED','FILE_ACCESS_DENIED','APPROVAL_REQUIRED','UNEXPECTED_DISK_CHANGE',
            'BATCH_INPUT_CHANGED','WORKING_FILE_CHANGED','VALUE_CONFLICT','LIVE_BATCH_MISMATCH',
            'TITLE_CHANGED','TARGET_CHANGED','CHECK_DOCUMENT_TITLE','PARAGRAPH_STYLE_CHANGED',
            'PARAGRAPH_STRUCTURE_CHANGED','PARAGRAPH_COUNT_CHANGED','WORD_RANGE_CHANGED',
            'PROGRESS_CHANGED','PENDING_RECORD_CHANGED','PROGRESS_BUSY',
            'OTHER_CONTENT_CHANGED','TARGET_NOT_EMPTY','SHARED_OFFICE_PROCESS',
            'SHARED_OFFICE_WINDOW','OFFICE_NOT_ISOLATED','WORD_NOT_EDITABLE','PROTECTED_FIELD',
            'REVISION_COUNT_UNAVAILABLE','WORD_REVISIONS_CHANGED','WORD_SCOPE_CHANGED','COMPLEX_WORD_TARGET',
            'NOTEPAD_NOT_ISOLATED','NOTEPAD_BINARY_CHANGED','CHECK_NOTEPAD_COPY','NOTEPAD_TEST_FOLDER_REQUIRED'}


def abnormal(code):
    return type(code) is int and code not in (0,130,0xc000013a,0x40010004)


def event(args,store,stage,**extra):
    store.clock.event(stage)
    if not args.events:return
    s=store.state
    info=dict(stage=stage,app=store.plan.app,generation=s['generation'],committed=s['committed'],
              attempted=s['attempted'],observed=store.observed,ms=round((time.perf_counter()-args.started)*1000,2))
    sys.stderr.buffer.write(encode(info|extra)+b'\n')
    sys.stderr.buffer.flush()


def verify_written(ctx,store,n):
    end=time.monotonic()+7
    while True:
        ctx.check()
        # The app can die after accepting the Save shortcut and before
        # flushing it. Return to the supervisor without resending the shortcut.
        require(ctx.owner.exit_code() is None,'APP_EXITED')
        try:
            data=read_local(store.work,{store.plan.ext})
            if digest(data)!=store.state['sha']:
                compare(store.plan,data,store.inputs.context,minimum=n,maximum=n)
                return data
        except (PermissionError,FileNotFoundError):pass
        except ValueError as e:
            if str(e) not in ('FILE_CHANGED','INCOMPLETE_ARCHIVE'):raise
        require(time.monotonic()<end,'SAVE_UNCONFIRMED')
        time.sleep(.04)


def between(store,progress):
    store.inputs.check()
    store.root_ok()
    progress.check()
    require(digest(read_local(store.work,{store.plan.ext}))==store.state['sha'],'WORKING_FILE_CHANGED')


def observe_point(args,store,ctx):
    witness=getattr(args,'witness',None)
    if witness:witness(store,ctx)


def confirm_saved_editor(args,store,ctx,editor,handoff,progress):
    """Reconcile the worker's verified bytes. Never issue a second Save or a replacement edit."""
    from editor_watch import verify_attempt
    ctx.check_handoff()
    editor.confirm_saved()
    raw=verify_attempt(store,handoff)
    require(raw==ctx.initial,'WORKING_FILE_CHANGED')
    ctx.check_handoff()
    n=handoff['attempted']
    if store.state['stage']=='saving':
        store.clock.mark('checkpoint')
        store.advance(raw,n)
    require(digest(store.record.previous)==handoff['next_record'],'NO_VERIFIED_SAVE')
    between(store,progress)
    editor.confirm_saved()
    ctx.check_handoff()
    count=n-handoff['committed']
    store.write('active',handoff_attempts=1,editor_handoffs=1,retained=0,recovered_save=count)
    ctx.handoff=None
    progress.done=n
    event(args,store,'save_reconciled',locations=count)


def write_interval(ctx,store,progress,args,editor,start,end,recovery):
    plan=store.plan
    profile=store.clock
    s=store.state
    def intent(item,run,offset):
        ctx.check()
        require(offset<=end,'SAVE_BOUNDARY_CHANGED')
        require(ctx.owner.exit_code() is None,'APP_EXITED')
        profile.mark('record')
        amount=len(run.items) if run else 1
        store.write('writing',attempted=offset,writes=s['writes']+amount,
                    transfers=s.get('transfers',s['writes'])+1)
        profile.mark('write')
        locate(item)

    location={}
    def locate(item):
        location.clear()
        if plan.word_cells:
            if type(item.position) is str:
                from word_cells import parse_position
                table,row,col=parse_position(item.position)
                progress.stage=f'word_grid_{table}_{row}_{col}'
                location.update(table=table,row=row,column=col)
            else:
                progress.stage='batch_write'
                location.update(paragraph=item.position)
        if plan.sheets:
            ordinal=plan.sheets.index(item.worksheet)+1
            progress.stage=f'sheet_write_{ordinal}_{len(plan.sheets)}'
            location.update(sheet_index=ordinal)

    def acknowledge(offset,amount):
        store.acknowledged(offset)
        progress.done=offset
        event(args,store,'live_match',locations=amount,**location)
        observe_point(args,store,ctx)

    profile.mark('write')
    if recovery is not None:
        recovery.interval(start,end,intent,acknowledge)
        return
    offset=start
    group=editor.writing(start,end) if plan.app=='word' else nullcontext(editor.write)
    with group as write:
        for item,run in editor.groups(start,end):
            amount=len(run.items) if run else 1
            offset+=amount
            intent(item,run,offset)
            if run:write(item,run)
            else:write(item)
            acknowledge(offset,amount)
    require(offset==end,'MISSING_LOCATIONS')


def edit(ctx,store,progress,args):
    import native
    s=store.state
    win=ctx.win
    plan=store.plan
    profile=store.clock
    profile.mark('inspect')
    with native.active_request(win),win.exclusive():
        with ctx.adapter() as editor:
            handoff=ctx.handoff
            initial=handoff['attempted'] if handoff else s['committed']
            if initial==store.count or not getattr(editor,'whole',False):editor.verify(0,initial)
            editor.verify(initial,store.count,empty=True)
            confirmed=bool(handoff and handoff['stage']=='verified_save')
            if not confirmed:between(store,progress)
            if confirmed:
                profile.mark('recover_editor')
                confirm_saved_editor(args,store,ctx,editor,handoff,progress)
            elif handoff:
                profile.mark('recover_editor')
                from editor_watch import verify_attempt
                verify_attempt(store,handoff)
                ctx.check_handoff()
                retained=initial-s['committed']
                store.observed=initial
                store.write(s['stage'],handoff_attempts=1)
                if initial>s['committed']:
                    # The lost worker acknowledged these exact values, with
                    # no save intent. Preserve them once, without reinsertion.
                    progress.stage='batch_save'
                    ctx.check_handoff()
                    store.write('saving')
                    profile.mark('save')
                    editor.save()
                    profile.mark('read_back')
                    saved=verify_written(ctx,store,initial)
                    profile.mark('checkpoint')
                    store.advance(saved,initial)
                store.write('active',editor_handoffs=1,retained=retained)
                ctx.handoff=None
                progress.done=initial
                event(args,store,'editor_retained',locations=s['retained'])
            else:store.write('active')
            progress.stage='batch_write'
            event(args,store,'app_ready',**ctx.pin)
            recovery=None
            if plan.app in ('word','excel') and getattr(ctx,'proc',None) is not None and ctx.handoff is None:
                from office_pause import Recovery
                recovery=Recovery(ctx,editor)
            while s['committed']<store.count:
                profile.mark('prepare')
                start=s['committed']
                end=min(store.count,start+plan.every)
                between(store,progress)
                progress.stage='batch_write'
                bound=recovery.read(ctx.binding,start,'prepare') if recovery else ctx.binding()
                native.indicate(win,bound,'act')
                write_interval(ctx,store,progress,args,editor,start,end,recovery)
                profile.mark('pre_save')
                if recovery:recovery.read(lambda:editor.verify(start,end),end,'pre_save')
                else:editor.verify(start,end)
                between(store,progress)
                store.write('saving')
                event(args,store,'before_save')
                progress.stage='batch_save'
                profile.mark('save')
                if recovery:recovery.save(end)
                else:editor.save()
                profile.mark('read_back')
                data=verify_written(ctx,store,end)
                # Publish an in-memory proof only after the actual save has
                # returned and the work file independently passed read-back.
                on_saved=getattr(getattr(args,'witness',None),'saved',None)
                if on_saved:on_saved(store,ctx,digest(data))
                profile.mark('checkpoint')
                store.advance(data,end)
                event(args,store,'checkpoint')
                observe_point(args,store,ctx)
            if args.close_copy:
                profile.mark('close_copy')
                between(store,progress)
                editor.close_copy()
            win.control.finish()
    if args.close_copy:ctx.dismiss_empty_frame()
    if getattr(args,'confirm_close',False):
        require(args.close_copy,'CLOSE_UNCONFIRMED')
        ctx.confirm_departure()
        store.write('committed',closed_generation=s['generation'])


def execute(args,store,progress):
    from batch_window import Window
    store.editor_started=time.perf_counter_ns()
    store.clock=Phases(getattr(args,'timing',False))
    plan=store.plan
    s=store.state
    if s['committed']==store.count:
        store.clock.mark('reopen')
        return store.finish()
    require(not os.path.lexists(store.final),'UNEXPECTED_OUTPUT')
    if args.mode=='resume':
        # Automatic app exit recovery happens in the supervising process. A
        # manually resumed job must first be checked for any working window.
        if s['generation']:
            import native
            win=native.Desktop()
            try:
                with native.active_request(win):
                    try:native.locate(win,dict(app=plan.app,document=store.work.name,op='locate'))
                    except ValueError as e:
                        if str(e)!='TARGET_NOT_FOUND':raise
                    else:raise ValueError('WORKING_WINDOW_STILL_OPEN')
            finally:win.control.close()
        store.reconcile(crash=False)
    left=args.recover_app
    while s['committed']<store.count:
        progress.check()
        progress.done=s['committed']
        progress.stage='batch_open'
        store.clock.mark('prepare')
        raw=store.begin()
        event(args,store,'opening')
        ctx=Window(store,progress,notepad_copy=args.notepad_copy)
        try:
            store.clock.mark('open_editor')
            ctx.attach(raw)
            edit(ctx,store,progress,args)
        except Exception as error:
            reason=safe_error(error)
            progress.check()
            if not left or not ctx.owner or reason in NO_RESTART:raise
            code=ctx.owner.exit_code(650)
            if not abnormal(code):raise
            progress.check()
            left-=1
            store.clock.mark('reconcile')
            progress.stage='batch_recover'
            event(args,store,'app_exit',exit_code=code)
            store.reconcile(crash=True)
            if getattr(args,'confirm_close',False) and s['committed']==store.count:
                store.write(s['stage'],closed_generation=s['generation'])
            event(args,store,'reconciled')
        finally:
            store.marker_rechecks+=getattr(ctx,'marker_rechecks',0)
            ctx.close()
    progress.check()
    store.clock.mark('publish')
    return store.finish()


def run(args,*,cancelled=None):
    try:return _run(args,cancelled=cancelled)
    except Problem as e:
        return dict(status='stopped',reason=str(e),position=e.position,automatic_retry=False)


def _run(args,*,cancelled=None):
    args.started=time.perf_counter()
    require(cancelled is None or not cancelled.is_set(),'REQUEST_CANCELLED')
    inputs=Input(args.request,args.source)
    plan=inputs.plan
    if getattr(args,'recover_editor_once',False):
        from editor_watch import settings,supervised
        reviewed=settings(args,inputs)
        if args.mode=='plan':
            return dict(status='planned',app=plan.app,positions=len(plan.items),**plan.dimensions(),
                        save_every=plan.every,opens_app=False,template_unchanged=True,reviewed=reviewed,
                        recover_editor_once=True,close_copy=args.close_copy,recover_app=args.recover_app)
        require(os.name=='nt','WINDOWS_REQUIRED')
        if not getattr(args,'witness',None):return supervised(args,inputs,cancelled)
        args.reviewed=inputs.signature
    if args.notepad_copy:
        require(plan.app=='notepad' and args.mode in ('create','resume') and
                Path(args.notepad_copy).is_absolute(),'NOTEPAD_ONLY')
    if args.reviewed is not None:require(args.reviewed==inputs.signature,'BATCH_INPUT_CHANGED')
    if args.mode=='verify':
        require(args.result and not (args.out or args.close_copy or args.recover_app),'CHECK_VERIFY_ARGUMENTS')
        result=read_local(args.result,{plan.ext})
        formulas={}
        n=compare(plan,result,inputs.context,minimum=len(plan.items),formula_report=formulas)
        inputs.check()
        return dict(status='verified',app=plan.app,read_only=True,positions=n,formulas=formulas,**plan.dimensions(),
                    formulas_complete=not (formulas.get('unsupported') or formulas.get('no_cache')),
                    sha256=digest(result),ms=round(1000*(time.perf_counter()-args.started),2))
    require(not args.result,'VERIFY_ONLY')
    if args.mode=='plan':
        require(not args.out and not args.close_copy and not args.recover_app,'PLAN_ONLY')
        return dict(status='planned',app=plan.app,positions=len(plan.items),**plan.dimensions(),
                    save_every=plan.every,opens_app=False,template_unchanged=True,reviewed=inputs.signature)
    require(args.out and 0<=args.recover_app<=3 and 15<=args.timeout<=900,'CHECK_BATCH_OPTIONS')
    require(os.name=='nt','WINDOWS_REQUIRED')
    store=None
    with exclusive(args.out,args.mode=='resume') as folder:
        store=Store(folder,inputs,resume=args.mode=='resume')
        with Progress(len(plan.items),show=not args.headless,timeout=args.timeout,cancelled=cancelled) as progress:
            try:
                result=execute(args,store,progress)
                progress.stage='complete'
                event(args,store,'verified')
            except Exception as e:
                progress.stage='blocked'
                reason=progress.reason or (str(e) if isinstance(e,Problem) else safe_error(e))
                event(args,store,'stopped',reason=reason)
                position={'position':e.position} if isinstance(e,Problem) else {}
                return dict(status='stopped',app=plan.app,reason=reason,stage=store.state['stage'],**position,
                            **store.clock.result(),
                            verified_positions=store.state['committed'],restart_count=store.state['restarts'],
                            opening_rechecks=store.opening_rechecks,
                            **(dict(focus_review=store.focus_review.copy()) if store.focus_review else {}),
                            automatic_retry=False,ms=round(1000*(time.perf_counter()-args.started),2))
    formulas=result['formulas']
    return result|plan.dimensions()|store.clock.result()|dict(formulas_complete=not (formulas.get('unsupported') or formulas.get('no_cache')),
                       overlay=progress.overlay,marker_rechecks=store.marker_rechecks,record_waits=store.record.waits,
                       ms=round(1000*(time.perf_counter()-args.started),2))


def parse(argv):
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument('mode',choices=['plan','create','resume','verify'])
    p.add_argument('request')
    p.add_argument('source')
    p.add_argument('--out')
    p.add_argument('--result')
    p.add_argument('--reviewed')
    p.add_argument('--notepad-copy')
    p.add_argument('--recover-app',type=int,default=0)
    p.add_argument('--recover-editor-once',action='store_true')
    p.add_argument('--close-copy',action='store_true')
    p.add_argument('--events',action='store_true')
    p.add_argument('--timing',action='store_true')
    p.add_argument('--headless',action='store_true')
    p.add_argument('--timeout',type=int,default=240)
    return p.parse_args(argv)


def from_mcp(data,cancelled=None,*,timing=False):
    require(type(data) is dict and {'mode','request','source'}<=data.keys()<=
            {'mode','request','source','out','recover_app','close_copy','reviewed','result','recover_editor_once'}
            and data['mode'] in ('plan','create','resume','verify'),'CHECK_BATCH_FIELDS')
    write=data['mode'] in ('create','resume')
    require(not write or (type(data.get('reviewed')) is str and len(data['reviewed'])==64
                          and 'out' in data),'BATCH_PLAN_REQUIRED')
    watch=data.get('recover_editor_once',False)
    if watch is False and 'recover_editor_once' in data:
        data={k:v for k,v in data.items() if k!='recover_editor_once'}
    require(type(watch) is bool and (not watch or data['mode'] in ('plan','create') and 'out' in data
                and 'result' not in data),'CHECK_EDITOR_WATCH')
    require(write or watch or set(data)==({'mode','request','source','result'} if data['mode']=='verify' else
                                 {'mode','request','source'}),'PLAN_ONLY')
    require(all(type(data[k]) is str and Path(data[k]).is_absolute()
                for k in ('request','source','out','result') if k in data),'ABSOLUTE_BINDINGS_REQUIRED')
    require(type(data.get('recover_app',0)) is int and type(data.get('close_copy',False)) is bool,
            'CHECK_BATCH_OPTIONS')
    args=argparse.Namespace(mode=data['mode'],request=data['request'],source=data['source'],
                            out=data.get('out'),recover_app=data.get('recover_app',0),
                            close_copy=data.get('close_copy',False),reviewed=data.get('reviewed'),
                            result=data.get('result'),notepad_copy=None,headless=False,events=False,timeout=240,
                            recover_editor_once=watch,timing=timing)
    return run(args,cancelled=cancelled)


def main():
    try:result=run(parse(sys.argv[1:]))
    except Exception as e:result=dict(status='rejected',reason=safe_error(e))
    sys.stdout.buffer.write(encode(result)+b'\n')
    return 0 if result['status'] in ('verified','planned') else 2


if __name__=='__main__':sys.exit(main())

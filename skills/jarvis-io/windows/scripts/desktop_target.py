"""Review one exact Office file, then attempt one open or one normal window activation."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as t
from dataclasses import dataclass
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

from desktop_control import safe_code
from freshness import remaining,stamp
from window_frame import require
import native

LIB=str(Path(__file__).resolve().parents[2]/'scripts')
if LIB not in sys.path:sys.path.insert(1,LIB)
from local_files import checked_path
from desktop_goal import local_document,installed_editor
from document_focus import focus
from office_visible import PointReader
from batch_window import launch_command

EXTENSIONS={'word':'.docx','excel':'.xlsx'}
EDITORS={'word':'_wwg','excel':'excel7'}


def parse(args):
    require(type(args) is dict and args.get('intent') in ('open','focus'),'CHECK_TARGET_INTENT')
    activate=args['intent']=='focus'
    required={'app','intent','file'}|({'hwnd'} if activate else set())
    require(args.keys()==required,'CHECK_TARGET_FIELDS')
    if activate:require(type(args['hwnd']) is int and 0<args['hwnd']<=0xffffffff,'EXACT_DOCUMENT_REQUIRED')
    app=args['app']
    require(type(app) is str and app in EXTENSIONS,'DOCUMENT_TYPE_NOT_SUPPORTED')
    raw=args['file']
    require(type(raw) is str and 0<len(raw)<=2048 and Path(raw).is_absolute() and
            Path(raw).suffix.lower()==EXTENSIONS[app],'CHECK_LOCAL_DOCUMENT')
    spec=dict(app=app,document=Path(raw).name)
    native.parse(dict(op='locate',**spec),False)
    return spec


def reviewed_file(raw,spec):
    try:
        file=checked_path(raw)
        earlier=file.lstat()
        item=local_document(file,spec)
        later=file.lstat()
    except FileNotFoundError:raise ValueError('DOCUMENT_NOT_FOUND') from None
    except PermissionError:raise ValueError('DOCUMENT_ACCESS_DENIED') from None
    require(os.path.samestat(earlier,later) and earlier.st_size==later.st_size and
            earlier.st_mtime_ns==later.st_mtime_ns,'INPUT_CHANGED')
    return item,later


def created(win,pid):
    handle=win.open(0x1000,False,pid)
    require(handle,'OWNER_UNAVAILABLE')
    try:
        dates=[t.FILETIME() for _ in range(4)]
        require(win.times(handle,*(c.byref(x) for x in dates)),'OWNER_UNAVAILABLE')
        return dates[0].dwLowDateTime+(dates[0].dwHighDateTime<<32)
    finally:win.close(handle)


@dataclass(frozen=True)
class Target:
    handle:int
    pid:int
    birth:int
    process:str
    kind:str
    digest:str


def lookup(win,spec):
    try:result,identity=native.locate(win,dict(op='locate',**spec),with_identity=True)
    except ValueError as exc:
        if str(exc)=='TARGET_NOT_FOUND':return None
        raise
    h=result['hwnd']
    pid,process,kind,title=identity
    started=created(win,pid)
    require(win.owner(h)==(pid,process,kind),'TARGET_CHANGED')
    return Target(h,pid,started,process,kind,title)


def verified(win,spec,path,expected):
    """Require the exact active editor and actual local full name. No body or screenshot."""
    h=expected.handle
    native.check(win)
    require(win.active()==h,'TARGET_NOT_FOREGROUND')
    _,actual=native.named_target(win,spec['app'],spec['document'],h)
    require(actual==expected.digest,'TARGET_CHANGED')
    b=native.exact_binding(win,h,spec['app'],expected.digest)
    require(b.target.pid==expected.pid and b.process_start==expected.birth and
            b.target.kind==expected.kind,'TARGET_CHANGED')
    require(b.focus_class==EDITORS[spec['app']],'OFFICE_EDITOR_REQUIRED')
    with PointReader(b.focus) as client:
        actual,_=client.identity(spec['app'],h,path.name)
    require(Path(actual)==path,'OFFICE_DOCUMENT_CHANGED')
    native.check(win)
    require(win.active()==h and native.exact_binding(win,h,spec['app'],expected.digest)==b,'TARGET_CHANGED')
    return b


def outcome(pin,**extra):
    return dict(status='verified',verified=True,hwnd=pin.handle,foreground=True,file_verified=True,
                input_ready=False,automatic_retry=False,**extra)


class Request:
    def __init__(self,win,args):
        self.win=win
        self.spec=parse(args)
        self.intent=args['intent']
        self.document,self.initial=reviewed_file(args['file'],self.spec)
        self.path=self.document[0]
        self.pin=lookup(win,self.spec)
        if self.intent=='focus':
            require(self.pin and self.pin.handle==args['hwnd'],'TARGET_CHANGED')
        self.opened=None
        self.attempted=False
        self.focus_attempted=False
        self.deadline=stamp(win)

    def check(self):
        native.check(self.win)
        remaining(self.win,self.deadline)

    def unchanged(self):
        self.check()
        snapshot,current=reviewed_file(self.path,self.spec)
        require(snapshot==self.document and os.path.samestat(self.initial,current) and
                self.initial.st_mtime_ns==current.st_mtime_ns,'INPUT_CHANGED')
        self.check()

    def offer(self):
        pin=self.pin
        if pin:
            if self.win.active()==pin.handle:
                verified(self.win,self.spec,self.path,pin)
                self.unchanged()
                return None,outcome(pin,read_only=True,already_met=True,opened=False)
            if self.intent=='open':
                # A title match in the background is not evidence of a full path.
                return None,dict(status='existing_window',hwnd=pin.handle,foreground=False,file_verified=False,
                                 verified=False,input_ready=False,read_only=True,automatic_retry=False)
        else:installed_editor(self.spec['app'])
        token=secrets.token_hex(16)
        status=dict(status='planned',intent=self.intent,app=self.spec['app'],read_only=True,
                    plan_id=token,ttl_ms=remaining(self.win,self.deadline),input_ready=False,
                    will_open=self.intent=='open',may_focus=True)
        if pin:status['hwnd']=pin.handle
        return (token,self),status

    def launch(self,program):
        self.check()
        require(self.intent=='open' and self.pin is None and not self.attempted,'EXPIRED_OR_USED')
        self.attempted=True
        self.since=time.time_ns()//100+116444736000000000
        if self.spec['app']=='word':
            from word_instance import IsolatedWord
            self.opened=IsolatedWord()
            self.opened.start(self.win,self.path,self.check)
        else:
            command=launch_command('excel',self.path)
            require(Path(command[0])==program and command[1:]==['/x',str(self.path)],'CHECK_EDITOR_PATH')
            self.opened=subprocess.Popen(command,cwd=program.parent,close_fds=True,shell=False,
                                         stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL)

    def find_opened(self,program):
        from batch_window import Owner
        until=time.monotonic()+11
        while True:
            self.check()
            if self.spec['app']=='excel':require(self.opened.poll() is None,'APP_EXITED')
            pin=lookup(self.win,self.spec)
            if pin:
                require(pin.pid==self.opened.pid and pin.birth>=self.since,'WRONG_OFFICE_INSTANCE')
                if self.spec['app']=='word':
                    require(self.opened.hwnd==pin.handle,'WRONG_OFFICE_INSTANCE')
                owner=Owner(self.win,pin.pid,pin.birth)
                try:
                    require(owner.exit_code() is None and owner.program()==program,'WRONG_OFFICE_INSTANCE')
                finally:owner.close()
                return pin
            require(time.monotonic()<until,'OPEN_UNCONFIRMED')
            time.sleep(.055)

    def activate(self,prior,epoch):
        """Only an unchanged original foreground may be asked to yield once."""
        win=self.win
        pin=self.pin
        h=pin.handle
        until=time.monotonic()+3.0
        reason='TARGET_NOT_FOREGROUND'
        offered=False
        while True:
            self.check()
            require(time.monotonic()<until,reason)
            require(lookup(win,self.spec)==pin,'TARGET_CHANGED')
            active=win.active()
            if active==h:
                offered=True
                if win.observation_ready():
                    try:
                        return verified(win,self.spec,self.path,pin)
                    except ValueError as exc:
                        if str(exc) not in ('GUI_BUSY','FOCUS_UNKNOWN','TARGET_NOT_FOREGROUND',
                                            'FOREGROUND_CHANGED','OFFICE_EDITOR_REQUIRED'):raise
                        reason=str(exc)
                else:reason='USER_ACTIVE'
            elif not offered and active==prior and win.observation_ready():
                offered=True
                if win.activity()==epoch:
                    self.focus_attempted=True
                    try:focus(win,dict(**self.spec,hwnd=h))
                    except ValueError as exc:
                        if str(exc) not in ('USER_ACTIVE','FOREGROUND_CHANGED','TARGET_NOT_FOREGROUND'):raise
                        reason=str(exc)
                    # A focus call can finish while Windows is still switching.
                    # Do not invoke it a second time. Verify the original live pin.
                    continue
                reason='USER_ACTIVE'
            elif active and active!=prior:
                offered=True
                reason='FOREGROUND_CHANGED'
            time.sleep(.035)

    def perform(self):
        win=self.win
        self.check()
        require(win.observation_ready(),'USER_ACTIVE')
        prior,epoch=win.active(),win.activity()
        require(prior,'FOREGROUND_CHANGED')
        with win.exclusive():
            self.unchanged()
            require(lookup(win,self.spec)==self.pin,'TARGET_CHANGED')
            require(win.active()==prior and win.activity()==epoch,'USER_ACTIVE')
            if self.intent=='open':
                require(self.pin is None,'EXISTING_DOCUMENT')
                program=installed_editor(self.spec['app'])
                self.launch(program)
                self.pin=self.find_opened(program)
            else:require(self.pin is not None,'TARGET_CHANGED')
        b=self.activate(prior,epoch)
        native.indicate(win,b,'observe')
        self.unchanged()
        require(lookup(win,self.spec)==self.pin and
                verified(win,self.spec,self.path,self.pin)==b,'TARGET_CHANGED')
        return outcome(self.pin,opened=self.attempted,already_met=False)

    def settle_return(self,cause):
        """The OS may restore the intended window while another application closes.
        Observe an already-completed switch. Never launch or request activation here.
        """
        if (self.intent!='focus' or self.attempted or self.focus_attempted or self.pin is None or
                type(cause) is not ValueError or str(cause) not in ('USER_ACTIVE','FOREGROUND_CHANGED',
                    'TARGET_NOT_FOREGROUND','GUI_BUSY','FOCUS_UNKNOWN')):raise cause
        win=self.win
        until=time.monotonic()+1.6
        while time.monotonic()<until:
            self.check()
            if win.active()==self.pin.handle and win.observation_ready():
                marker=win.activity()
                self.unchanged()
                require(lookup(win,self.spec)==self.pin,'TARGET_CHANGED')
                b=verified(win,self.spec,self.path,self.pin)
                require(win.activity()==marker,'USER_ACTIVE')
                native.indicate(win,b,'observe')
                return outcome(self.pin,opened=False,already_met=True,returned_during_review=True)
            time.sleep(.025)
        raise cause

    def execute(self):
        require(not getattr(self,'consumed',False),'EXPIRED_OR_USED')
        self.consumed=True
        begin=time.perf_counter()
        try:
            try:
                try:report=self.perform()
                except ValueError as error:report=self.settle_return(error)
            finally:
                if self.opened is not None:
                    if self.spec['app']=='word':self.opened.close()
                    else:self.opened.poll()
            # Release automation references. Never close or terminate an application.
            self.check()
            require(lookup(self.win,self.spec)==self.pin and self.win.active()==self.pin.handle,
                    'TARGET_CHANGED')
        except Exception as exc:
            report=dict(status='stopped',verified=False,reason=safe_code(exc),automatic_retry=False,
                        input_ready=False,needs_recheck=bool(self.attempted or self.focus_attempted))
        report.update(intent=self.intent,app=self.spec['app'],launch_attempted=self.attempted,
                      focus_requested=self.focus_attempted,ms=round((time.perf_counter()-begin)*1000,3))
        return report


def plan(win,args):
    return Request(win,args).offer()


def acquire(win,args,pending):
    require(type(args) is dict and args.keys()=={'plan_id'} and type(args['plan_id']) is str
            and args['plan_id'].isascii() and pending and
            secrets.compare_digest(args['plan_id'],pending[0]),'EXPIRED_OR_USED')
    request=pending[1]
    require(win is request.win,'TARGET_CHANGED')
    return request.execute()

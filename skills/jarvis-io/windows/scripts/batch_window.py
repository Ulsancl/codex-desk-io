"""A bounded, observable lifetime for one app editing a run-specific working file."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as t
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import time

import desktop_goal
from window_frame import api,require
import native
from local_files import checked_path,read_local


def checked_notepad_copy(directory,system):
    """Optional for a test when the default application shares existing tabs.
    Accept only an exact local copy of this machine's Notepad and its resources.
    Never install, modify, sign, download or search for a program.
    """
    folder=checked_path(directory,directory=True)
    require(folder.is_relative_to(checked_path(Path(os.environ['LOCALAPPDATA'])/'JarvisIO',directory=True)),
            'NOTEPAD_TEST_FOLDER_REQUIRED')
    exe=folder/'notepad.exe'
    require(system.name.lower()=='notepad.exe' and read_local(exe,{'.exe'},8*1024*1024)==system.read_bytes(),
            'NOTEPAD_BINARY_CHANGED')
    languages=0
    for p in folder.iterdir():
        if p==exe:continue
        require(re.fullmatch('[a-zA-Z]{2,3}-[a-zA-Z]{2,4}',p.name),'CHECK_NOTEPAD_COPY')
        checked_path(p,directory=True)
        mui=p/'notepad.exe.mui'
        reference=system.parent/p.name/mui.name
        require(list(p.iterdir())==[mui] and reference.is_file() and
                read_local(mui,{'.mui'},2*1024*1024)==reference.read_bytes(),'CHECK_NOTEPAD_COPY')
        languages+=1
    require(1<=languages<=8,'CHECK_NOTEPAD_COPY')
    return exe


def launch_command(app,path,notepad_copy=None):
    executable=desktop_goal.installed_editor(app)
    if notepad_copy:
        require(app=='notepad','NOTEPAD_ONLY')
        executable=checked_notepad_copy(notepad_copy,executable)
    switches={'excel':['/x'],'notepad':[]}
    return [str(executable),*switches[app],str(path)]


def classic_test_path(folder):
    """Local CLI isolation test only. Never accept an external program or a partial match."""
    require(type(folder) is str and Path(folder).is_absolute(),'NOTEPAD_TEST_FOLDER_REQUIRED')
    return checked_notepad_copy(folder,desktop_goal.installed_editor('notepad'))


class Owner:
    """Wait on the verified process object, never its name. No termination rights."""
    def __init__(self,win,pid,expected_start):
        self.win=win
        self.pid=pid
        k=c.WinDLL('kernel32',use_last_error=True)
        self.wait=api(k,'WaitForSingleObject',t.DWORD,t.HANDLE,t.DWORD)
        self.status=api(k,'GetExitCodeProcess',t.BOOL,t.HANDLE,c.POINTER(t.DWORD))
        self.handle=win.open(0x1000|0x100000,False,pid)
        require(self.handle,'CANNOT_OBSERVE_APP_LIFETIME')
        try:
            times=[t.FILETIME() for _ in range(4)]
            require(win.times(self.handle,*(c.byref(v) for v in times))
                    and times[0].dwLowDateTime+(times[0].dwHighDateTime<<32)==expected_start,
                    'APP_REPLACED')
        except BaseException:
            self.close()
            raise

    def exit_code(self,ms=0):
        result=self.wait(self.handle,ms)
        if result==258:return None
        code=t.DWORD()
        require(result==0 and self.status(self.handle,c.byref(code)),'APP_STATE_UNAVAILABLE')
        return code.value

    def close(self):
        if self.handle:
            self.win.close(self.handle)
            self.handle=None

    def program(self):
        require(self.handle and self.exit_code() is None,'APP_EXITED')
        buf=c.create_unicode_buffer(32768)
        length=t.DWORD(len(buf))
        require(self.win.name(self.handle,0,buf,c.byref(length)) and
                0<length.value<len(buf) and self.exit_code() is None,'CANNOT_OBSERVE_APP_LIFETIME')
        return Path(buf.value)


def marker_change(document,old,current):
    """Only the literal dirty asterisk can differ on the same Notepad caption."""
    clean=current[1:] if current.startswith('*') else current
    if not clean.startswith(document+' - ') or not native.document_title('notepad',document,clean):
        return False
    other=clean if current.startswith('*') else '*'+clean
    return sha256(other.encode('utf-8')).hexdigest()==old


def observe_opening(ctx,hwnd,digest):
    """A freshly launched editor can still be arranging its window after first focus.
    Observe the same pin only, before any write or handoff. Never request focus twice.
    """
    try:return native.exact_binding(ctx.win,hwnd,ctx.plan.app,digest)
    except ValueError as exc:
        store=getattr(ctx,'store',None)
        if (str(exc) not in ('GUI_BUSY','FOCUS_UNKNOWN') or not getattr(ctx,'proc',None)
                or getattr(ctx,'handoff',None) is not None
                or getattr(store,'state',{}).get('stage')!='opening'):raise
        reason=str(exc)
    for delay in (.016,.024,.04,.06,.08,.10,.14,.18,.22,.26):
        ctx.check()
        require(getattr(ctx,'busy_observations',0)<10,reason)
        require(ctx.owner.exit_code() is None,'APP_EXITED')
        require(ctx.win.active()==hwnd and ctx.win.owner(hwnd)[0]==ctx.pin['pid'],'TARGET_CHANGED')
        time.sleep(delay)
        ctx.check()
        require(ctx.owner.exit_code() is None,'APP_EXITED')
        require(ctx.win.active()==hwnd and ctx.win.owner(hwnd)[0]==ctx.pin['pid'],'TARGET_CHANGED')
        _,current=native.named_target(ctx.win,ctx.plan.app,ctx.path.name,hwnd)
        require(current==digest,'TARGET_CHANGED')
        ctx.busy_observations=getattr(ctx,'busy_observations',0)+1
        store.opening_rechecks+=1
        try:return native.exact_binding(ctx.win,hwnd,ctx.plan.app,digest)
        except ValueError as exc:
            if str(exc) not in ('GUI_BUSY','FOCUS_UNKNOWN'):raise
            reason=str(exc)
    raise ValueError(reason)


class Window:
    def __init__(self,store,progress,*,notepad_copy=None):
        self.store=store
        self.plan=store.plan
        self.path=store.work
        self.progress=progress
        self.spec=dict(app=self.plan.app,document=self.path.name)
        self.win=native.Desktop()
        self.win.control.cancelled=progress.stopped
        self.owner=None
        self.proc=None
        self.pin=None
        self.initial=None
        self.opened_title=None
        self.notepad_copy=notepad_copy
        self.marker_rechecks=0
        self.busy_observations=0
        self.handoff=None

    def check(self):
        self.progress.check()
        native.check(self.win)

    def binding(self):
        self.check()
        require(self.owner is not None and self.owner.exit_code() is None,'APP_EXITED')
        hwnd=self.pin['hwnd']
        _,title=native.named_target(self.win,self.plan.app,self.path.name,hwnd)
        try:b=observe_opening(self,hwnd,title)
        except ValueError as exc:
            # RichEdit can change the caption between named_target and inspect.
            # Re-observe identity once. Never retry a message or shortcut.
            if self.plan.app!='notepad' or str(exc)!='Window title mismatch':raise
            self.check()
            current=self.win.caption(hwnd)
            require(marker_change(self.path.name,title,current),'TARGET_CHANGED')
            b=native.exact_binding(self.win,hwnd,'notepad',sha256(current.encode('utf-8')).hexdigest())
            self.marker_rechecks+=1
        require(b.target.pid==self.pin['pid'] and b.process_start==self.pin['started']
                and b.focus==self.pin['focus'],'TARGET_CHANGED')
        return b

    def check_handoff(self):
        """No activation or input while proving identity across a short worker loss."""
        require(self.handoff is not None and 0<=time.perf_counter_ns()-self.handoff['time']<=5_000_000_000,
                'LIVE_BINDING_EXPIRED')
        self.binding()
        require(self.win.activity()[0]==self.handoff['activity'],'EDITOR_INTERACTION_CHANGED')

    def adopt(self,raw,ticket):
        require(self.owner is None and self.pin is None and self.proc is None,
                'BAD_LIVE_BINDING')
        self.handoff=ticket
        self.initial=raw
        self.pin=ticket['pin'].copy()
        self.check()
        self.owner=Owner(self.win,self.pin['pid'],self.pin['started'])
        self.check_handoff()
        if self.notepad_copy:self.confirm_classic()

    def confirm_classic(self):
        require(self.notepad_copy and self.plan.app=='notepad' and self.owner and self.pin,
                'NOTEPAD_NOT_ISOLATED')
        program=classic_test_path(self.notepad_copy)
        require(self.owner.pid==self.pin['pid'] and self.owner.program()==program
                and (self.proc is None or self.proc.pid==self.owner.pid and self.proc.poll() is None),
                'NOTEPAD_NOT_ISOLATED')
        b=self.binding()
        require(b.focus_class=='edit' and self.win.owner(b.target.hwnd)[2]=='Notepad','NOTEPAD_NOT_ISOLATED')
        return b

    def launch(self,spec,opening):
        require(self.proc is None and self.path==opening[0],'ALREADY_OPENED')
        require(desktop_goal.local_document(self.path,spec)==opening,'INPUT_CHANGED')
        if self.plan.app=='word':
            from word_instance import IsolatedWord
            desktop_goal.installed_editor('word')
            self.proc=IsolatedWord()
            self.proc.start(self.win,self.path,self.check)
            return
        cmd=launch_command(self.plan.app,self.path,self.notepad_copy)
        self.proc=subprocess.Popen(cmd,cwd=os.path.dirname(cmd[0]),shell=False,close_fds=True,
                                  stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

    def attach(self,raw):
        self.initial=raw
        from batch_records import digest
        win=self.win
        desktop_goal.validate(self.spec,True)
        opening=desktop_goal.local_document(self.path,self.spec)
        require(digest(raw)==opening[1],'WORKING_FILE_CHANGED')
        with native.active_request(win):
            office=self.plan.app in ('excel','word')
            t=desktop_goal.ensure_window(win,self.spec,self.check,opening=opening,focus=not office,launcher=self.launch,timeout=25)
            require(self.proc is not None and t['launched'],'NEW_WINDOW_REQUIRED')
            hwnd=t['hwnd']
            if office:
                from office_opening import acquire
                b=acquire(self,hwnd)
            else:
                until=time.monotonic()+3
                while True:
                    self.check()
                    try:
                        _,title=native.named_target(win,self.plan.app,self.path.name,hwnd)
                        b=native.exact_binding(win,hwnd,self.plan.app,title)
                        require(b.focus_class in native.EDITORS[self.plan.app],'WAIT_EDITOR')
                        break
                    except ValueError as error:
                        if str(error) not in ('GUI_BUSY','FOCUS_UNKNOWN','WAIT_EDITOR') or time.monotonic()>=until:raise
                        time.sleep(.05)
            if self.plan.app=='word':
                require(b.target.pid==self.proc.pid and hwnd==self.proc.hwnd and b.process_start>=self.proc.since,
                        'WORD_NOT_ISOLATED')
            if self.notepad_copy:
                require(self.proc.pid==b.target.pid and self.proc.poll() is None
                        and b.focus_class=='edit','NOTEPAD_NOT_ISOLATED')
            if self.plan.app=='excel':
                require(b.target.pid==self.proc.pid and self.proc.poll() is None,'OFFICE_NOT_ISOLATED')
            self.opened_title=b.target.title_digest
            self.owner=Owner(win,b.target.pid,b.process_start)
            self.pin=dict(hwnd=hwnd,pid=b.target.pid,started=b.process_start,focus=b.focus)
            self.binding()
            if self.notepad_copy:self.confirm_classic()
            win.control.finish()
        return self.pin

    def adapter(self):
        if self.plan.app=='notepad':
            from batch_note import Adapter
        else:
            from batch_office import Adapter
        return Adapter(self)

    def dismiss_empty_frame(self):
        """After a clean Close, request normal closure of this launch's empty frame only."""
        if self.plan.app=='notepad' or not self.owner or not self.pin:return
        win=self.win
        hwnd=self.pin['hwnd']
        expected={'excel':('Excel','Microsoft Excel'),'word':('Word','Microsoft Word')}[self.plan.app]
        try:
            if self.owner.exit_code(70) is not None or not win.valid(hwnd):return
            if win.owner(hwnd)[0]!=self.pin['pid'] or not win.enabled(hwnd):return
            if win.caption(hwnd) not in expected or win.root(hwnd,3)!=hwnd:return
            self.check()
            post=api(c.windll.user32,'PostMessageW',t.BOOL,t.HWND,t.UINT,t.WPARAM,t.LPARAM)
            if win.caption(hwnd) in expected and win.owner(hwnd)[0]==self.pin['pid']:
                post(hwnd,0x0010,0,0)  # WM_CLOSE. No discard, force or process termination.
        except (OSError,ValueError):
            self.progress.check()

    def confirm_departure(self):
        """Require the temporary editor to leave before an automatic handoff.

        A shared Notepad process can stay alive. Only check for the precise
        scratch document, never enumerate other windows or issue another Close.
        """
        limit=time.monotonic()+2
        absent=False
        with native.active_request(self.win):
            while True:
                self.check()
                if self.owner and self.owner.exit_code() is not None:return
                try:
                    native.locate(self.win,dict(op='locate',**self.spec))
                    absent=False
                except ValueError as exc:
                    if str(exc)!='TARGET_NOT_FOUND':raise
                    if absent and not self.notepad_copy:return
                    absent=True
                require(time.monotonic()<limit,'CLOSE_UNCONFIRMED')
                time.sleep(.04)

    def close(self):
        if self.owner:self.owner.close()
        self.win.control.close()
        if self.proc is not None:
            if self.plan.app=='word':self.proc.close()
            else:self.proc.poll()

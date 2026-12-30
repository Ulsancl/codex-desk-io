"""Serial lane. No generic executable, synthetic keystrokes or authority in the goal file."""
from __future__ import annotations

import os
from pathlib import Path
import stat
import subprocess
import time

from local_files import checked_path,read_local,require
from goal_graph import digest

EDITORS={'notepad':('notepad.exe','.txt'),'word':('WINWORD.EXE','.docx'),'excel':('EXCEL.EXE','.xlsx')}


def validate(target,focus=False):
    import native
    require(type(target) is dict and 'app' in target and set(target)<=
            {'app','document','folder','controls','regions','masks','wait_for_change_ms'},'CHECK_TARGET')
    require('masks' not in target or 'regions' in target,'REGIONS_REQUIRED')
    spec={k:v for k,v in target.items() if k in ('app','document','folder')}
    native.parse(dict(op='locate',**spec),False)
    require(not focus or spec['app'] in EDITORS,'FOCUS_UNAVAILABLE')
    for plan in observations(target,1):
        native.parse(plan,False)
    if 'wait_for_change_ms' in target:
        from region_delta import Comparison
        delay=target['wait_for_change_ms']
        require(type(delay) is int and 120<=delay<=2500 and 'regions' in target,'CHANGE_WAIT_SCOPE')
        Comparison('start',list(observations(target,1))[-1],None,False)
    return spec


def observations(target,hwnd):
    base=dict(op='view',hwnd=hwnd,**{k:v for k,v in target.items() if k in ('app','document','folder')})
    if 'controls' in target:yield dict(base,controls=target['controls'])
    if 'regions' in target:yield base|{k:target[k] for k in ('regions','masks') if k in target}


def local_document(raw,spec):
    path=checked_path(raw)
    app=spec['app']
    require(app in EDITORS and spec['document']==path.name,'CHECK_OPEN_TARGET')
    data=read_local(path,{EDITORS[app][1]})
    check_document(app,data)
    return path,digest(data)


def check_document(app,data):
    from package_io import Package
    require(app in EDITORS,'CHECK_OPEN_TARGET')
    if app=='notepad':
        require(b'\0' not in data,'TEXT_REQUIRED')
        data.decode('utf-8-sig')
    else:
        package=Package(data)
        try:
            part='xl/workbook.xml' if app=='excel' else 'word/document.xml'
            require(part in package.paths and '[Content_Types].xml' in package.paths,'WRONG_DOCUMENT_TYPE')
            require(b'macroenabled' not in package.get('[Content_Types].xml').lower(),'ACTIVE_CONTENT_UNSUPPORTED')
            for p in package.paths:
                require(not any(s in p.lower() for s in ('embeddings/','activex/','vbaproject',
                            'macrosheets/','externallinks/','connections.xml','querytables/')),'ACTIVE_CONTENT_UNSUPPORTED')
                if p.endswith('.rels'):
                    for rel in package.xml(p):
                        if rel.get('TargetMode','').lower()=='external':
                            require(rel.get('Type','').endswith('/hyperlink') and
                                    rel.get('Target','').startswith('https://'),'EXTERNAL_LINK_UNSUPPORTED')
        finally:package.close()


def installed_editor(app):
    """Only Windows-known install folders, not PATH, environment overrides or user input."""
    import ctypes as c
    require(os.name=='nt' and app in EDITORS,'EDITOR_UNAVAILABLE')
    # CSIDL_SYSTEM / CSIDL_PROGRAM_FILES / CSIDL_PROGRAM_FILESX86
    for csidl in ((0x25,) if app=='notepad' else (0x26,0x2a)):
        directory=c.create_unicode_buffer(260)
        if c.windll.shell32.SHGetFolderPathW(None,csidl,None,0,directory)!=0:continue
        base=Path(directory.value)
        require(base.is_absolute() and not base.drive.startswith('\\') and
                c.windll.kernel32.GetDriveTypeW(base.anchor)==3,'EDITOR_UNAVAILABLE')
        if app!='notepad':base=base/'Microsoft Office'/'root'/'Office16'
        program=base/EDITORS[app][0]
        if not program.is_file():continue
        # System binaries may have component-store hardlinks and the Windows EA bit.
        # This exception is restricted to the three fixed binaries, never to input files.
        for part in (*reversed(program.parents),program):
            info=part.lstat()
            require(not info.st_file_attributes&(0x400|0x1000|0x400000) and
                    (stat.S_ISREG(info.st_mode) if part==program else stat.S_ISDIR(info.st_mode)),
                    'CHECK_EDITOR_PATH')
        return program
    raise ValueError('EDITOR_UNAVAILABLE')


def launch(spec,document):
    path,expected=document
    program=installed_editor(spec['app'])
    require(local_document(path,spec)[1]==expected,'INPUT_CHANGED')
    # Only an explicitly granted interactive launch. Never use file associations or a shell.
    return subprocess.Popen([str(program),str(path)],shell=False,cwd=program.parent,close_fds=True)


def wait_ready(win,check,*,allowed=None,seconds=2.5):
    """Bounded read-only wait. No input or repeated activation during handoff."""
    end=time.monotonic()+seconds
    while True:
        check()
        if allowed is not None:require(win.active() in allowed,'FOREGROUND_CHANGED')
        if win.observation_ready():return
        require(time.monotonic()<end,'USER_ACTIVE')
        time.sleep(.024)


def ensure_window(win,spec,check,*,opening=None,focus=False,launcher=launch,timeout=10):
    import native
    from document_focus import focus as activate
    query=dict(op='locate',**spec)
    check()
    opened=False
    try:found=native.locate(win,query)
    except ValueError as exc:
        if str(exc)!='TARGET_NOT_FOUND' or not opening:raise
        check()
        wait_ready(win,check)
        # The user could have opened the same file while the pointer was active.
        try:native.locate(win,query)
        except ValueError as error:
            if str(error)!='TARGET_NOT_FOUND':raise
        else:raise ValueError('CLOSE_OR_SELECT_EXISTING_TARGET')
        # Exactly one opening attempt. Only observation is retried.
        launcher(spec,opening)
        opened=True
        until=time.monotonic()+timeout
        while True:
            check()
            try:
                found=native.locate(win,query)
                break
            except ValueError as error:
                if str(error)!='TARGET_NOT_FOUND':raise
                require(time.monotonic()<until,'OPEN_UNCONFIRMED')
                time.sleep(.08)
    else:
        # A matching caption alone does not establish identity of a file on disk.
        require(not opening,'CLOSE_OR_SELECT_EXISTING_TARGET')
    check()
    if focus:
        target=found['hwnd']
        identity=win.owner(target)
        start=win.active()
        wait_ready(win,check,allowed={start,target})
        require(win.owner(target)==identity,'TARGET_CHANGED')
        if win.active()!=target:
            try:activate(win,dict(**spec,hwnd=target))
            except ValueError as exc:
                # Activation changes the last-input stamp on some Office versions.
                # Only re-observe if the exact requested window already has focus.
                if str(exc)!='USER_ACTIVE' or win.active()!=target:raise
        wait_ready(win,check,allowed={target})
        require(win.owner(target)==identity,'TARGET_CHANGED')
    check()
    final=native.locate(win,query)
    require(final['hwnd']==found['hwnd'],'TARGET_CHANGED')
    require(not focus or final['foreground'],'TARGET_NOT_FOREGROUND')
    return dict(final,launched=opened)


def read_current(win,request,delay,check):
    import native
    if not delay or 'regions' not in request:return native.view_plan(win,request)[1]
    from region_delta import Comparison
    initial=Comparison('start',request,None,False)
    _,first=native.view_plan(win,request,comparison=initial)
    baseline=initial.finish(win.tick64(),first)
    require(baseline is not None,'BASELINE_UNAVAILABLE')
    check()
    compare=Comparison(baseline.token,request,baseline,False)
    _,last=native.view_plan(win,request,comparison=compare,change_wait=delay)
    require(last.get('change_wait',{}).get('status')=='settled' and
            last.get('comparison')=='changed','CHANGE_NOT_CONFIRMED')
    return last


def observe(target,focus,opening,progress,on_bound=lambda:None):
    import native
    spec=validate(target,focus)
    require(os.name=='nt','WINDOWS_REQUIRED')
    win=native.Desktop()
    win.control.cancelled=progress.stopped
    try:
        with native.active_request(win):
            bound=ensure_window(win,spec,progress.check,opening=opening,focus=focus)
            on_bound()
            data={}
            hwnd=bound['hwnd']
            owner=win.owner(hwnd)
            control_request=None
            for request in observations(target,hwnd):
                progress.check()
                native.parse(request,False)
                read=read_current(win,request,target.get('wait_for_change_ms'),progress.check)
                require(win.owner(hwnd)==owner,'TARGET_CHANGED')
                if 'controls' in request:
                    control_request=request
                    require(all(item['status']=='observed' and item.get('role_matches',True) and
                                item.get('name_matches',True) for item in read['controls']),'CONTROL_MISMATCH')
                    data['controls']=read['controls']
                else:
                    data['visual']=read
            # A moving pointer alone does not cancel a read. Check the same controls
            # again after visual processing instead of treating activity as a verdict.
            if control_request and 'visual' in data:
                progress.check()
                _,again=native.view_plan(win,control_request)
                require(again['controls']==data['controls'],'CONTROL_CHANGED')
            progress.check()
            final=native.locate(win,dict(op='locate',**spec))
            require(final['hwnd']==hwnd and win.owner(hwnd)==owner and
                    final['size']==bound['size'] and final['foreground']==bound['foreground'],'TARGET_CHANGED')
            win.control.finish()
            return dict(app=spec['app'],foreground=bound['foreground'],launched=bound['launched'],
                        input_ready=False,**data)
    finally:win.control.close()

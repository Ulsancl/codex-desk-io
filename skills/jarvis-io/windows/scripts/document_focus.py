"""Bring a user-requested, already visible document to the foreground. No typing."""
import ctypes as c
from ctypes import wintypes as t
import time
import sys
import json
from pathlib import Path
if __package__ in ('',None):sys.path.insert(0,str(Path(__file__).resolve().parent))
from window_frame import require,no_duplicates
from uia_point import Automation,PV,V,_invoke,_release
import native


def request_focus(win,handle,pid,recheck):
    # Only a top-level, named document window. Do not inspect descendants.
    with Automation() as client:
        deadline=time.monotonic()+1.2
        while True:
            recheck()
            if win.active()==handle:return
            item=V()
            try:
                try:
                    _invoke(client.client,10,(t.HWND,V,PV),handle,client.cache,c.byref(item))
                    control=client.read(item,pid)
                except ValueError as exc:
                    if str(exc)!='UIA_UNAVAILABLE' or time.monotonic()>=deadline:raise
                    time.sleep(.06)
                    continue
                require(control.native_hwnd==handle and control.enabled,'CHECK_FOREGROUND_WINDOW')
                recheck()
                if win.active()!=handle:_invoke(item,3,())  # IUIAutomationElement::SetFocus once.
                return
            finally:_release(item)


def focus(win,plan,*,provider=request_focus):
    require(type(plan) is dict and set(plan)=={'app','document','hwnd'} and
            plan['app'] in ('word','notepad','excel') and type(plan['hwnd']) is int and
            0<plan['hwnd']<=0xffffffff,'EXACT_DOCUMENT_REQUIRED')
    target=plan['hwnd']
    spec=dict(op='locate',app=plan['app'],document=plan['document'])
    native.parse(spec,False)
    with win.exclusive():
        native.check(win)
        require(win.observation_ready(),'USER_ACTIVE')
        pre=win.active()
        activity=win.activity()
        found=native.locate(win,spec)
        require(found['hwnd']==target,'TARGET_CHANGED')
        identity=win.owner(target)
        pid=identity[0]
        caption=win.caption(target)
        def check():
            native.check(win)
            require(win.owner(target)==identity and win.caption(target)==caption and
                    win.enabled(target) and win.visible(target) and win.root(target,3)==target,
                    'TARGET_CHANGED')
            require(win.activity()==activity,'USER_ACTIVE')
            require(win.active() in (pre,target),'FOREGROUND_CHANGED')
        check()
        if win.active()!=target:
            provider(win,target,pid,check)
        until=time.monotonic()+1
        while True:
            check()
            if win.active()==target:break
            require(time.monotonic()<until,'TARGET_NOT_FOREGROUND')
            time.sleep(.02)
        require(native.locate(win,spec)['hwnd']==target and win.active()==target,'TARGET_CHANGED')
        return dict(app=plan['app'],hwnd=target,foreground=True,input_ready=False,already_active=pre==target)


if __name__=='__main__':
    require(sys.argv[1:]==['--activate'],'ACTIVATION_REQUIRED')
    raw=sys.stdin.buffer.read(4097)
    require(len(raw)<=4096,'BAD_REQUEST')
    win=native.Desktop()
    try:
        with native.active_request(win):
            print(json.dumps(focus(win,json.loads(raw.decode('utf-8-sig'),object_pairs_hook=no_duplicates))))
    except (ValueError,OSError) as exc:
        reason=str(exc)
        print(json.dumps(dict(error=reason if reason.isascii() and reason.replace('_','').isalpha()
                              else 'CHECK_ACTIVATION',retry=False)))
        sys.exit(1)
    finally:win.control.close()

"""Explicit, short-lived Windows UIA check with locally owned standard controls.

Run only on an idle test desktop. Never selects another window or sends input.
"""
from __future__ import annotations

import argparse
import ctypes as c
from ctypes import wintypes as t
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from statistics import median
import sys
from time import monotonic,perf_counter,sleep

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/windows/scripts'))
from window_frame import api
from uia_point import Automation,_invoke,_release,PV,V as Pointer


def ensure(ok,code):
    if not ok:raise RuntimeError(code)


def rejection_checks():
    """Test negative cases only, using blank controls created by this process."""
    ensure(os.name=='nt','WINDOWS_REQUIRED')
    u=c.WinDLL('user32',use_last_error=True)
    create=api(u,'CreateWindowExW',t.HWND,t.DWORD,t.LPCWSTR,t.LPCWSTR,t.DWORD,c.c_int,c.c_int,
               c.c_int,c.c_int,t.HWND,t.HMENU,t.HINSTANCE,t.LPVOID)
    own=api(u,'GetWindowThreadProcessId',t.DWORD,t.HWND,c.POINTER(t.DWORD))
    visible=api(u,'IsWindowVisible',t.BOOL,t.HWND)
    destroy=api(u,'DestroyWindow',t.BOOL,t.HWND)
    peek=api(u,'PeekMessageW',t.BOOL,c.POINTER(t.MSG),t.HWND,t.UINT,t.UINT,t.UINT)
    dispatch=api(u,'DispatchMessageW',c.c_ssize_t,c.POINTER(t.MSG))
    def refused(hwnd):
        pid=t.DWORD()
        ensure(own(hwnd,c.byref(pid)) and pid.value==os.getpid() and not visible(hwnd),'NOT_HIDDEN_FIXTURE')
        with Automation() as client:
            obj=Pointer()
            try:
                # This fixture checks only our own local object. The product
                # never accepts arbitrary control handles as a lookup mode.
                _invoke(client.client,10,(t.HWND,Pointer,PV),hwnd,client.cache,c.byref(obj))
                try:client.read(obj,pid.value)
                except ValueError as exc:return str(exc)
                raise RuntimeError('HIDDEN_CONTROL_ACCEPTED')
            finally:_release(obj)
    results=[]
    for kind,style,reason in [('BUTTON',0,'CONTROL_OFFSCREEN'),('EDIT',0x20,'CONTROL_PROTECTED')]:
        hwnd=create(0,kind,'',style,50,60,120,90,None,None,None,None)
        ensure(hwnd and not visible(hwnd),'HIDDEN_FIXTURE_FAILED')
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                job=pool.submit(refused,hwnd)
                end=monotonic()+5
                msg=t.MSG()
                while not job.done() and monotonic()<end:
                    while peek(c.byref(msg),None,0,0,1):dispatch(c.byref(msg))
                    sleep(.001)
                ensure(job.result(timeout=1)==reason,'WRONG_REFUSAL')
                results.append(reason)
        finally:destroy(hwnd)
    return dict(refused=results,visible=False,input=False)


class Individual(Automation):
    def refresh(self,item,owner):
        return self.read(item,owner,current=True)


def run(compare=False):
    ensure(os.name=='nt','WINDOWS_REQUIRED')
    u=c.WinDLL('user32',use_last_error=True)
    V=t.HANDLE
    api(u,'SetThreadDpiAwarenessContext',V,V)(V(-4))
    create=api(u,'CreateWindowExW',t.HWND,t.DWORD,t.LPCWSTR,t.LPCWSTR,t.DWORD,c.c_int,c.c_int,
               c.c_int,c.c_int,t.HWND,t.HMENU,t.HINSTANCE,V)
    visible=api(u,'IsWindowVisible',t.BOOL,t.HWND)
    active=api(u,'GetForegroundWindow',t.HWND)
    root=api(u,'GetAncestor',t.HWND,t.HWND,t.UINT)
    at_point=api(u,'WindowFromPoint',t.HWND,t.POINT)
    windowrect=api(u,'GetWindowRect',t.BOOL,t.HWND,c.POINTER(t.RECT))
    get_pid=api(u,'GetWindowThreadProcessId',t.DWORD,t.HWND,c.POINTER(t.DWORD))
    destroy=api(u,'DestroyWindow',t.BOOL,t.HWND)
    peek=api(u,'PeekMessageW',t.BOOL,c.POINTER(t.MSG),t.HWND,t.UINT,t.UINT,t.UINT)
    dispatch=api(u,'DispatchMessageW',c.c_ssize_t,c.POINTER(t.MSG))
    window=create(0,'STATIC','Jarvis IO',0x00cf0000,180,164,482,302,None,None,None,None)
    ensure(window,'CREATE_FAILED')
    objects=[]
    def add(kind,title,style,x,y):
        item=create(0,kind,title,0x50000000|style,x,y,190,46,window,201+len(objects),None,None)
        ensure(item,'CONTROL_FAILED')
        objects.append(item)
    try:
        add('BUTTON','Check',0,22,38)
        add('BUTTON','Disabled',0x08000000,240,38)
        add('BUTTON','Option',3,22,112)
        add('BUTTON','Choice',4,240,112)
        add('EDIT','',0x00800020,22,184)
        api(u,'ShowWindow',t.BOOL,t.HWND,c.c_int)(window,1)
        api(u,'UpdateWindow',t.BOOL,t.HWND)(window)

        def own(handle):
            pid=t.DWORD()
            if not (handle and get_pid(handle,c.byref(pid)) and pid.value==os.getpid()):return False
            return root(handle,2)==window

        def observe(client,index):
            ensure(active()==window and own(window) and visible(window),'NO_FOREGROUND')
            rect=t.RECT()
            ctrl=objects[index]
            ensure(own(ctrl) and windowrect(ctrl,c.byref(rect)),'CONTROL_CHANGED')
            x=(rect.left+rect.right)//2;y=(rect.top+rect.bottom)//2
            hit=at_point(t.POINT(x,y))
            ensure(own(hit),'OCCLUDED')
            with client.element(x,y) as element:
                record=client.read(element,os.getpid())
                ensure(record.bounds[0]<=x<record.bounds[2] and record.bounds[1]<=y<record.bounds[3],
                       'NOT_INSIDE')
                if index==0:
                    ensure(client.matches(element,record,'Check'),'NAME_MISMATCH')
                    ensure(not client.matches(element,record,'Wrong'),'FALSE_POSITIVE')
                ensure(active()==window and at_point(t.POINT(x,y))==hit,'TARGET_CHANGED')
                return record.role,record.enabled

        def exercise():
            expected=[('button',True),('button',False),('checkbox',True),('radio',True)]
            if active()!=window:return dict(ownWindow=True,skipped='NO_FOREGROUND',input=False)
            with Automation() as client:
                states=[observe(client,k) for k in range(4)]
                print(json.dumps({'observed':states,'matched':expected==states}),flush=True)
                ensure(states==expected,'ROLES')
                try:observe(client,4)
                except ValueError as exc:ensure(str(exc)=='CONTROL_PROTECTED','WRONG_REFUSAL')
                else:raise RuntimeError('PASSWORD_ALLOWED')
            samples={'updated':[]}
            if compare:samples['individual']=[]
            for i in range(6):
                for mode in (list(samples) if i%2 else reversed(samples)):
                    t0=perf_counter()
                    with (Individual if mode=='individual' else Automation)() as client:
                        ensure([observe(client,k) for k in range(4)]==expected,'ROLES')
                    samples[mode].append(round((perf_counter()-t0)*1e3,3))
            result=dict(ownWindow=True,role_checks=4+24*len(samples),protectedRefused=True,
                        medianMs=median(samples['updated']),calls=samples['updated'],input=False)
            if compare:result.update(individualMedianMs=median(samples['individual']),
                                     individualCalls=samples['individual'])
            return result
        end=monotonic()+10
        msg=t.MSG()
        with ThreadPoolExecutor(max_workers=1) as pool:
            job=pool.submit(exercise)
            while not job.done() and monotonic()<end:
                while peek(c.byref(msg),None,0,0,1):dispatch(c.byref(msg))
                sleep(.001)
            ensure(job.done(),'TIMEOUT')
            return job.result()
    finally:destroy(window)


if __name__=='__main__':
    p=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    options=p.add_mutually_exclusive_group(required=True)
    options.add_argument('--show-test',action='store_true')
    options.add_argument('--negative-test',action='store_true')
    options.add_argument('--compare',action='store_true',help='Show one fixture and alternate the two read paths.')
    a=p.parse_args()
    result=rejection_checks() if a.negative_test else run(a.compare)
    print(json.dumps(result))
    if result.get('skipped'):sys.exit(2)

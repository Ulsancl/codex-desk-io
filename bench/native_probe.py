"""Opt-in Windows test. Opens one disposable local window. Never targets an existing app."""
from __future__ import annotations

import argparse
import base64
import ctypes as c
from ctypes import wintypes as w
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import sys
import threading
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills'/'jarvis-io'/'windows'/'scripts'))
from native_api import Desktop, api, require
from native import observe, apply_once, KEYS
import local_ocr


def millis():
    return time.perf_counter()*1000


def wait(condition,seconds=1.2):
    until=time.monotonic()+seconds
    while not condition():
        if time.monotonic()>=until:
            raise RuntimeError('Expected local test state was not confirmed')
        time.sleep(.01)


class Lab(Desktop):
    def __init__(self):
        super().__init__()
        self.user=c.WinDLL('user32',use_last_error=True)
        self.tag='Jarvis IO - Local test '+secrets.token_hex(4)
        self.sha=hashlib.sha256(self.tag.encode()).hexdigest()
        self.ready=threading.Event()
        self.done=threading.Event()
        self.hwnd=None
        self.error=None
        self.thread=threading.Thread(target=self.pump,daemon=True)

    def check_owner(self,hwnd,pid,app,process,title,kind,expected):
        require(app=='lab' and pid==os.getpid() and hwnd==self.hwnd and title==self.tag and
                kind.lower()=='static' and expected==self.sha and self.active()==hwnd,'NOT_TEST_WINDOW')
        return self.sha

    def pump(self):
        u=self.user
        api(u,'SetThreadDpiAwarenessContext',w.HANDLE,w.HANDLE)(w.HANDLE(-4))
        create=api(u,'CreateWindowExW',w.HWND,w.DWORD,w.LPCWSTR,w.LPCWSTR,w.DWORD,
                   c.c_int,c.c_int,c.c_int,c.c_int,w.HWND,w.HMENU,w.HINSTANCE,w.LPVOID)
        send=api(u,'SendMessageW',c.c_ssize_t,w.HWND,w.UINT,c.c_size_t,c.c_ssize_t)
        self.getcheck=lambda: send(self.checkbox,0x00F0,0,0)
        font=api(self.g,'CreateFontW',w.HANDLE,*([c.c_int]*5+[w.DWORD]*8+[w.LPCWSTR]))(
            -34,0,0,0,500,0,0,0,1,0,0,5,0,'Malgun Gothic')
        try:
            self.hwnd=create(0,'STATIC',self.tag,0x00ca0000|6,
                             max((self.metric(0)-640)//2,0),max((self.metric(1)-330)//2,0),
                             640,330,0,0,0,None)
            require(self.hwnd,'LAB_CREATE')
            def add(kind,label,extra,y,h,i):
                child=create(0,kind,label,0x50000000|extra,28,y,555,h,self.hwnd,i,0,None)
                require(child,'LAB_CONTROL')
                send(child,0x0030,font,1)
                return child
            add('STATIC','Jarvis IO    /    Input test',0,16,52,10)
            self.edit=add('EDIT','',0x00800080,88,56,11)
            self.checkbox=add('BUTTON','Mouse   583',3,170,65,12)
            show=api(u,'ShowWindow',w.BOOL,w.HWND,c.c_int)
            show(self.hwnd,5)
            if not self.visible(self.hwnd):
                show(self.hwnd,5)
            api(u,'UpdateWindow',w.BOOL,w.HWND)(self.hwnd)
            if self.active()!=self.hwnd:
                api(u,'SetForegroundWindow',w.BOOL,w.HWND)(self.hwnd)
            api(u,'SetFocus',w.HWND,w.HWND)(self.checkbox)
            self.ready.set()
            msg=w.MSG()
            get=api(u,'GetMessageW',c.c_int,c.POINTER(w.MSG),w.HWND,w.UINT,w.UINT)
            translate=api(u,'TranslateMessage',w.BOOL,c.POINTER(w.MSG))
            dispatch=api(u,'DispatchMessageW',c.c_ssize_t,c.POINTER(w.MSG))
            while not self.done.is_set() and self.valid(self.hwnd):
                if get(c.byref(msg),0,0,0)<=0:
                    break
                translate(c.byref(msg))
                dispatch(c.byref(msg))
        except BaseException as exc:
            self.error=exc
        finally:
            self.ready.set()
            if self.hwnd and self.valid(self.hwnd):
                api(u,'DestroyWindow',w.BOOL,w.HWND)(self.hwnd)
            if font:
                api(self.g,'DeleteObject',w.BOOL,w.HANDLE)(font)

    def value(self):
        # Read back only the owned fixture element, never an unrelated window.
        require(self.valid(self.edit) and self.root(self.edit,2)==self.hwnd,'LAB_GONE')
        buf=c.create_unicode_buffer(256)
        self.title(self.edit,buf,len(buf))
        return buf.value

    def stop(self):
        self.done.set()
        if self.hwnd and self.valid(self.hwnd):
            api(self.user,'PostMessageW',w.BOOL,w.HWND,w.UINT,c.c_size_t,c.c_ssize_t)(self.hwnd,0,0,0)
        self.thread.join(1.5)


def run(count,live,preview,seconds=2):
    lab=Lab()
    lab.thread.start()
    try:
        require(lab.ready.wait(5),'LAB_TIMEOUT')
        if lab.error:
            raise lab.error
        try:
            wait(lambda:lab.active()==lab.hwnd,seconds)
            wait(lambda:not any(lab.get_key(k)&0x8000 for k in (1,2,4)),1)
            initial=lab.activity()
            time.sleep(.20)
            require(lab.activity()==initial,'Input interrupted')
        except RuntimeError:
            raise RuntimeError(f'Fixture did not receive focus (visible={bool(lab.visible(lab.hwnd))}). No input.') from None
        began=millis()
        def view():
            return observe(lab,'lab',lab.sha,lab.hwnd)
        first,img=view()
        cold=millis()-began
        b=lab.binding(lab.hwnd,'lab',lab.sha)
        cx=b.client[0]-b.target.bounds[0]
        cy=b.client[1]-b.target.bounds[1]
        zone=[cx+30,cy+90,540,50]
        boxpoint=[cx+70,cy+200]
        fieldpoint=[cx+55,cy+111]
        require(lab.hit(w.POINT(b.client[0]+70,b.client[1]+200))==lab.checkbox,'LAB_HIT')
        require(lab.hit(w.POINT(b.client[0]+55,b.client[1]+111))==lab.edit,'LAB_HIT')
        result={'size':img.size,'firstMs':round(cold,3),'viewMs':[]}
        if preview:
            buf=BytesIO()
            img.save(buf,format='PNG',compress_level=1)
            result['png']=base64.b64encode(buf.getvalue()).decode()
        if not live:
            return result
        KEYS['lab']={'edit'}
        for _ in range(count):
            a=millis()
            view()
            result['viewMs'].append(round(millis()-a,3))
        # Never focus another app. Fail without retry whenever a click or key is uncertain.
        require(lab.getcheck()==0 and lab.value()=='','LAB_NOT_EMPTY')
        result['beforeResample']=0
        def step(op,verify,recognize=None):
            # Isolate adjacent trials from the fixture's hover and check animation.
            time.sleep(.28)
            a=millis()
            proof,before=view()
            for i in range(5):
                try:
                    outcome,after=apply_once(lab,proof,op,timeout=1200,verify=recognize)
                    break
                except ValueError as e:
                    # Only a known pre-dispatch veto on this synthetic UI. Never retry an event.
                    if str(e)!='SCENE_CHANGED' or i==4:
                        raise
                    old=proof
                    proof,before=view()
                    require(proof['activity']==old['activity'] and proof['window']==old['window'],
                            'Fixture interrupted')
                    result['beforeResample']+=1
            wait(verify)
            require(outcome['dispatched'] and after is not None,'LAB_UNCERTAIN '+outcome.get('reason',''))
            if recognize:
                require(outcome['verified'],'Unconfirmed text after one dispatch')
            return round(millis()-a,3)
        result['clickMs']=[]
        for i in range(count):
            goal=1-(i%2)
            result['clickMs'].append(step({'op':'click','point':boxpoint},lambda:lab.getcheck()==goal))
        result['focusMs']=step({'op':'click','point':fieldpoint},
                              lambda:lab.binding(lab.hwnd,'lab',lab.sha).focus==lab.edit)
        value='입력 확인 583'
        def match_text(frame):
            lines=local_ocr.read(frame,zone,lang='ko')
            return len(lines)==1 and lines[0]['text']==value
        result['typeMs']=step({'op':'type','text':value},lambda:lab.value()==value,match_text)
        result['exactBytes']=lab.value().encode('utf8')==value.encode('utf8')
        result['clickCount']=count
        result['ocrMs']=[]
        result['ocrCorrect']=0
        result['loopMs']=[]
        for i in range(count):
            a=millis()
            _,img=view()
            t=millis()
            read=local_ocr.read(img,zone,lang='ko')
            end=millis()
            result['ocrMs'].append(round(end-t,3))
            result['loopMs'].append(round(end-a,3))
            result['ocrCorrect']+=int(len(read)==1 and read[0]['text']==value)
            if i==0:
                result['recognized']=read[0]['text'] if read and len(read)==1 else 'inconclusive'
        if preview:
            buf=BytesIO()
            img.save(buf,format='PNG',compress_level=1)
            result['png']=base64.b64encode(buf.getvalue()).decode()
        return result
    finally:
        lab.stop()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument('--live',action='store_true',help='Move the pointer and type into this new local test window only')
    parser.add_argument('--preview',action='store_true')
    parser.add_argument('--count',type=int,choices=range(1,21),default=6)
    parser.add_argument('--wait',type=int,choices=range(1,181),default=2,help='Seconds to accept manual focus on this test window')
    a=parser.parse_args()
    timer=threading.Timer(25+a.wait,os._exit,args=(124,))
    timer.daemon=True
    timer.start()
    try:
        print(json.dumps(run(a.count,a.live,a.preview,a.wait),ensure_ascii=True))
    finally:
        timer.cancel()

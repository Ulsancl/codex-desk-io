"""First-party Notepad text adapter, scoped to a newly opened private UTF-8 work copy."""
from __future__ import annotations
import ctypes as c
from ctypes import wintypes as t
import time

from window_frame import api,require
from native_api import EDITORS,Event,Key,Payload
from caret_guard import notepad_offset
from batch_records import note_lines


def _units(string):
    return len(string.encode('utf-16-le'))//2


def _normalize(value):
    return value.replace('\r\n','\n').replace('\r','\n')


class Adapter:
    def __init__(self,ctx):
        self.ctx=ctx
        self.lines=note_lines(ctx.initial)
        self.msg=api(c.WinDLL('user32',use_last_error=True),'SendMessageTimeoutW',
                     t.LPARAM,t.HWND,t.UINT,t.WPARAM,t.LPARAM,t.UINT,t.UINT,c.POINTER(c.c_size_t))

    def __enter__(self):
        b=self.ctx.binding()
        require(b.focus_class in EDITORS['notepad'],'NOTE_EDITOR_REQUIRED')
        self.newline='\r\n' if b.focus_class=='edit' else '\r'
        self.check()
        return self

    def __exit__(self,*_):pass

    def send(self,message,wparam=0,lparam=0):
        require(message in (0x000d,0x000e,0x00b1,0x00c2),'INVALID_NOTE_OPERATION')
        hwnd=self.ctx.binding().focus
        result=c.c_size_t()
        require(self.msg(hwnd,message,wparam,lparam,0x22,1000,c.byref(result)),
                'NOTE_OPERATION_UNCONFIRMED')
        self.ctx.binding()
        return result.value

    def contents(self):
        n=self.send(0x000e)  # WM_GETTEXTLENGTH
        require(0<=n<=480000,'NOTE_LENGTH_CHANGED')
        buf=c.create_unicode_buffer(n+4)
        length=self.send(0x000d,n+4,c.addressof(buf))
        require(length<n+3,'NOTE_LENGTH_CHANGED')
        return _normalize(c.wstring_at(buf,length)).split('\n')

    def check(self):
        require(self.contents()==self.lines,'NOTE_CONTENT_CHANGED')

    def verify(self,start,end,*,empty=False):
        self.check()
        for item in self.ctx.plan.items[start:end]:
            require(self.lines[item.position-1]==('' if empty else item.value),'LIVE_BATCH_MISMATCH')

    def write(self,item):
        self.check()
        i=item.position-1
        require(self.lines[i]=='','TARGET_NOT_EMPTY')
        offset=sum(_units(v)+len(self.newline) for v in self.lines[:i])
        self.send(0x00b1,offset,offset)  # EM_SETSEL
        self.check()
        require(notepad_offset(self.ctx.pin['focus'])==offset,'CARET_POSITION_CHANGED')
        literal=c.create_unicode_buffer(item.value)
        self.lines[i]=item.value
        # RichEdit may finish a change just as its window reports busy.
        # Observe the exact expected buffer. Never send the insertion twice.
        try:self.send(0x00c2,1,c.addressof(literal))  # EM_REPLACESEL, undo enabled
        except ValueError as error:
            if str(error) not in ('NOTE_OPERATION_UNCONFIRMED','GUI_BUSY','Cannot verify window',
                                  'TITLE_UNAVAILABLE','FOCUS_UNKNOWN'):raise
        deadline=time.monotonic()+1
        while True:
            self.ctx.check()
            try:
                if self.contents()==self.lines:return
            except ValueError as error:
                if str(error) not in ('GUI_BUSY','FOCUS_UNKNOWN','TITLE_UNAVAILABLE',
                                      'NOTE_OPERATION_UNCONFIRMED','Cannot verify window'):raise
            require(time.monotonic()<deadline,'NOTE_CONTENT_CHANGED')
            time.sleep(.025)

    def _shortcut(self,key):
        # Only the current, already revalidated tab can receive Save or Close.
        require(key in (0x53,0x57),'INVALID_NOTE_OPERATION')
        b=self.ctx.binding()
        win=self.ctx.win
        before=win.activity()
        self.check()
        data=(Event*4)(*(Event(1,Payload(key=Key(v,0,flag,0,0))) for v,flag in
                         ((17,0),(key,0),(key,2),(17,2))))
        require(self.ctx.binding()==b and win.activity()==before and win.active()==b.target.hwnd,
                'NOTE_FOCUS_CHANGED')
        require(win.send(4,data,c.sizeof(Event))==4,'NOTE_DELIVERY_UNCERTAIN')

    def save(self):
        self._shortcut(0x53)

    def close_copy(self):
        deadline=time.monotonic()+1
        while True:
            b=self.ctx.binding()
            if self.ctx.win.caption(b.target.hwnd).startswith(self.ctx.path.name+' - '):break
            require(time.monotonic()<deadline,'UNSAVED_WORK_COPY')
            time.sleep(.04)
        if self.ctx.notepad_copy:
            self.check()
            b=self.ctx.binding()
            require(b.focus_class=='edit' and self.ctx.proc.pid==b.target.pid,'NOTEPAD_NOT_ISOLATED')
            close=api(c.windll.user32,'PostMessageW',t.BOOL,t.HWND,t.UINT,t.WPARAM,t.LPARAM)
            require(close(b.target.hwnd,0x0010,0,0),'CLOSE_UNCONFIRMED')
        else:self._shortcut(0x57)

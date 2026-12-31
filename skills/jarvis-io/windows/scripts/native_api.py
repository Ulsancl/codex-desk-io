"""Foreground Windows desktop adapter. Does not activate windows or intercept input."""
from __future__ import annotations
import ctypes as c
from ctypes import wintypes as t
from contextlib import contextmanager
from typing import NamedTuple

from window_frame import Win, api, informative, require, NAV_KEYS
from interaction import Interaction, check
from request_metrics import phase
from freshness import last_check
import drag


class InputRace(ValueError):
    """Raised exclusively before SendInput, never after possible delivery."""


EDITORS={'word':{'_wwg'},'excel':{'excel6','excel7'},
         'notepad':{'edit','richeditd2dpt','richedit50w','richedit20w'},
         'hwp':{'hwpmaineditwnd'},'hword':{'chwordviewux'},'hcell':{'hnxlview'}}


class Mouse(c.Structure):
    _fields_ = [('dx', t.LONG), ('dy', t.LONG), ('data', t.DWORD),
                ('flags', t.DWORD), ('time', t.DWORD), ('extra', c.c_size_t)]


class Key(c.Structure):
    _fields_ = [('vk', t.WORD), ('scan', t.WORD), ('flags', t.DWORD),
                ('time', t.DWORD), ('extra', c.c_size_t)]


class Payload(c.Union):
    _fields_ = [('mouse', Mouse), ('key', Key)]


class Event(c.Structure):
    _fields_ = [('kind', t.DWORD), ('payload', Payload)]


class Gui(c.Structure):
    _fields_ = [('size', t.DWORD), ('flags', t.DWORD),
                ('active', t.HWND), ('focus', t.HWND), ('capture', t.HWND),
                ('menu', t.HWND), ('move', t.HWND), ('caret', t.HWND), ('rect', t.RECT)]


class LastInput(c.Structure):
    _fields_ = [('size', t.UINT), ('tick', t.DWORD)]


class Binding(NamedTuple):
    target: tuple
    process_start: int
    focus: int
    focus_class: str
    client: tuple
    dpi: int
    calculator_content: tuple=()


def calculator_content(win,target,focus):
    """Bind the packaged Calculator's focused CoreWindow inside its Windows frame."""
    if target.app!='calculator' or target.kind!='ApplicationFrameWindow':return ()
    host,exe,kind=win.owner(target.hwnd)
    require(host==target.pid and exe.casefold()=='applicationframehost.exe' and kind==target.kind,
            'CONTROL_OWNER_CHANGED')
    require(focus and win.parent(focus)==target.hwnd and win.root(focus,2)==target.hwnd
            and win.visible(focus) and win.enabled(focus),'CONTROL_OWNER_CHANGED')
    pid,exe,kind=win.owner(focus)
    require(pid and pid!=host and exe.casefold()=='calculatorapp.exe'
            and kind=='Windows.UI.Core.CoreWindow','CONTROL_OWNER_CHANGED')
    family,app_id,started=win.package_identity(pid)
    require(family=='Microsoft.WindowsCalculator_8wekyb3d8bbwe' and app_id==family+'!App'
            and started>0,'CALCULATOR_PACKAGE_REQUIRED')
    require(win.owner(focus)==(pid,exe,kind) and win.parent(focus)==target.hwnd,'CONTROL_OWNER_CHANGED')
    return (focus,pid,started)


def normalized(point, origin, span):
    require(0 < span <= 65536 and origin <= point < origin+span, "OUTSIDE_DESKTOP")
    return ((point-origin)*65536+32768)//span


def unicode_pairs(text):
    data = text.encode('utf-16-le')
    for i in range(0, len(data), 2):
        unit = data[i] + 256*data[i+1]
        for flag in (4, 6):  # KEYEVENTF_UNICODE, with paired keyup
            yield Event(1, Payload(key=Key(0, unit, flag, 0, 0)))


def navigation_keys(app,destination):
    """One fixed navigation gesture. No arbitrary key codes or repeats."""
    require(type(destination) is str and destination in NAV_KEYS,'BAD_DESTINATION_KEY')
    require(app in ('notepad','word','hwp'),'ACTION_UNAVAILABLE_FOR_APP')
    vk=NAV_KEYS[destination]
    if app=='hwp':
        # HWP uses Ctrl+Page Up/Down for the document edges. Ctrl+Home
        # would move only to the top of the viewport.
        vk={'document_start':0x21,'document_end':0x22}.get(destination,vk)
    pairs=[(vk,1),(vk,3)]  # extended key down and key up
    if destination in ('document_start','document_end'):
        pairs=[(0x11,0),*pairs,(0x11,2)]
    return [Event(1,Payload(key=Key(key,0,flags,0,0))) for key,flags in pairs]


class Desktop(Win):
    def __init__(self):
        super().__init__()
        require(c.sizeof(Event) == (40 if c.sizeof(c.c_void_p) == 8 else 28), "INPUT_ABI")
        u = c.WinDLL('user32', use_last_error=True)
        k = c.WinDLL('kernel32', use_last_error=True)
        self.get_gui = api(u, 'GetGUIThreadInfo', t.BOOL, t.DWORD, c.POINTER(Gui))
        self.parent = api(u,'GetParent',t.HWND,t.HWND)
        self.find_exact = api(u,'FindWindowExW',t.HWND,t.HWND,t.HWND,t.LPCWSTR,t.LPCWSTR)
        self.get_client = api(u, 'GetClientRect', t.BOOL, t.HWND, c.POINTER(t.RECT))
        self.to_screen = api(u, 'ClientToScreen', t.BOOL, t.HWND, c.POINTER(t.POINT))
        self.get_key = api(u, 'GetAsyncKeyState', c.c_short, c.c_int)
        self.last = api(u, 'GetLastInputInfo', t.BOOL, c.POINTER(LastInput))
        self.metric = api(u, 'GetSystemMetrics', c.c_int, c.c_int)
        self.hit = api(u, 'WindowFromPoint', t.HWND, t.POINT)
        self.enabled = api(u, 'IsWindowEnabled', t.BOOL, t.HWND)
        self.dpi = api(u, 'GetDpiForWindow', t.UINT, t.HWND)
        self.tick64 = api(k, 'GetTickCount64', c.c_ulonglong)
        self.style = api(u, 'GetWindowLongW', t.LONG, t.HWND, c.c_int)
        self.times = api(k, 'GetProcessTimes', t.BOOL, t.HANDLE, *([c.POINTER(t.FILETIME)]*4))
        self.send = api(u, 'SendInput', t.UINT, t.UINT, c.POINTER(Event), c.c_int)
        self.cursor = api(u, 'GetCursorPos', t.BOOL, c.POINTER(t.POINT))
        self.clip = api(u, 'GetClipCursor', t.BOOL, c.POINTER(t.RECT))
        self.mutex = api(k,'CreateMutexW',t.HANDLE,t.LPVOID,t.BOOL,t.LPCWSTR)
        self.release = api(k,'ReleaseMutex',t.BOOL,t.HANDLE)
        self.control=Interaction(self)

    @contextmanager
    def exclusive(self):
        # Non-blocking. Never enqueue a stale action behind another controller.
        c.set_last_error(0)
        # Preserve the lock name across versions so older sessions cannot race us.
        handle=self.mutex(None,True,r'Local\DeskIO.Foreground.v5')
        require(handle,'LOCK_UNAVAILABLE')
        if c.get_last_error()==183:
            self.close(handle)
            raise ValueError('OTHER_OPERATOR')
        try:
            yield
        finally:
            self.release(handle)
            self.close(handle)

    def observation_ready(self):
        # Only before an explicitly requested observation. A click used to bring
        # this window forward must have ended before we sample the first image.
        check(self)
        require(not (self.get_key(0x1B) & 0x8000),'USER_ACTIVE')
        if any(self.get_key(vk) & 0x8000 for vk in (0x10,0x11,0x12,0x5B,0x5C,1,2,4,5,6)):
            return False
        last=LastInput(c.sizeof(LastInput),0)
        require(self.last(c.byref(last)),'INPUT_STATE_UNKNOWN')
        age=(self.tick64()-last.tick)&0xffffffff
        return 250<=age<0x80000000

    def last_input_tick(self):
        """Invalidation signal for read results only. Never a permit to send input."""
        check(self)
        last=LastInput(c.sizeof(LastInput),0)
        require(self.last(c.byref(last)), "INPUT_STATE_UNKNOWN")
        return last.tick

    def activity(self):
        check(self)
        # Query only escape, modifiers and mouse buttons. No input hook or key history.
        require(not any(self.get_key(vk) & 0x8000 for vk in
                        (0x1B,0x10,0x11,0x12,0x5B,0x5C,1,2,4,5,6)), "USER_ACTIVE")
        last = LastInput(c.sizeof(LastInput),0)
        pos = t.POINT()
        require(self.last(c.byref(last)) and self.cursor(c.byref(pos)), "INPUT_STATE_UNKNOWN")
        return last.tick, pos.x, pos.y

    def caption(self,hwnd):
        value=c.create_unicode_buffer(1024)
        require(0<self.title(hwnd,value,len(value))<len(value)-1,'TITLE_UNAVAILABLE')
        return value.value

    def window_size(self,hwnd):
        rect=t.RECT()
        require(self.bounds(hwnd,c.byref(rect)),'GEOMETRY')
        size=[rect.right-rect.left,rect.bottom-rect.top]
        require(0<size[0]<=65536 and 0<size[1]<=65536,'GEOMETRY')
        return size

    def package_identity(self,pid):
        """Read the OS package family, exact application ID and process creation time."""
        k=c.WinDLL('kernel32',use_last_error=True)
        handle=self.open(0x1000,False,pid)
        require(handle,'OWNER_UNAVAILABLE')
        try:
            def field(name):
                value=c.create_unicode_buffer(256)
                length=t.DWORD(len(value))
                fn=api(k,name,t.LONG,t.HANDLE,c.POINTER(t.DWORD),t.LPWSTR)
                require(fn(handle,c.byref(length),value)==0 and 1<length.value<=len(value),
                        'CALCULATOR_PACKAGE_REQUIRED')
                return value.value
            times=[t.FILETIME() for _ in range(4)]
            require(self.times(handle,*(c.byref(v) for v in times)),'OWNER_UNAVAILABLE')
            started=times[0].dwLowDateTime+(times[0].dwHighDateTime<<32)
            return field('GetPackageFamilyName'),field('GetApplicationUserModelId'),started
        finally:self.close(handle)

    def binding(self, hwnd, app, expected):
        require(hwnd and self.active() == hwnd, "FOREGROUND_CHANGED")
        target = self.inspect(hwnd, app, expected)
        require(self.enabled(hwnd) and self.root(hwnd,3)==hwnd, "MODAL_OR_OWNED_WINDOW")
        info = Gui()
        info.size = c.sizeof(info)
        require(self.get_gui(0,c.byref(info)) and info.active==hwnd and
                not (info.capture or info.menu or info.move or info.flags & 0x1e), "GUI_BUSY")
        require(info.focus and self.root(info.focus,2)==hwnd and self.enabled(info.focus), "FOCUS_UNKNOWN")
        klass = c.create_unicode_buffer(256)
        require(self.kind(info.focus,klass,len(klass)), "FOCUS_UNKNOWN")
        lower = klass.value.lower()
        if lower == 'edit' or lower.startswith('richedit'):
            require(not (self.style(info.focus,-16)&0x20), "PROTECTED_FIELD")
        rect, origin = t.RECT(),t.POINT()
        require(self.get_client(hwnd,c.byref(rect)) and self.to_screen(hwnd,c.byref(origin)), "GEOMETRY")
        handle = self.open(0x1000,False,target.pid)
        require(handle, "OWNER_UNAVAILABLE")
        try:
            values=[t.FILETIME() for _ in range(4)]
            require(self.times(handle,*(c.byref(v) for v in values)), "OWNER_UNAVAILABLE")
            started=values[0].dwLowDateTime+(values[0].dwHighDateTime<<32)
        finally:
            self.close(handle)
        content=calculator_content(self,target,info.focus)
        dpi=self.dpi(hwnd)
        require(dpi and self.active()==hwnd, "FOREGROUND_CHANGED")
        return Binding(target,started,info.focus,lower,
            (origin.x,origin.y,origin.x+rect.right,origin.y+rect.bottom),dpi,content)

    def editor(self,b):
        """Visible document viewport in window coordinates, plus exact system caret."""
        t0=b.target
        require(b.focus_class in EDITORS.get(t0.app,set()),'UNVERIFIED_EDIT_FIELD')
        info=Gui()
        info.size=c.sizeof(info)
        require(self.get_gui(0,c.byref(info)) and info.active==t0.hwnd and
                info.focus==b.focus and not (info.menu or info.move or info.capture),'FOCUS_CHANGED')
        control=info.focus
        if t0.app=='excel':
            host=self.parent(control)
            cl=c.create_unicode_buffer(128)
            require(host and self.root(host,2)==t0.hwnd and
                    self.kind(host,cl,len(cl)) and cl.value.lower()=='xldesk','CHECK_EXCEL_SURFACE')
            control=host
        require(self.visible(control) and self.enabled(control),'NOT_VISIBLE')
        r=t.RECT()
        require(self.bounds(control,c.byref(r)),'GEOMETRY')
        x,y,right,bottom=t0.bounds
        l,top=max(x,r.left),max(y,r.top)
        rr,bb=min(right,r.right),min(bottom,r.bottom)
        require(rr-l>=32 and bb-top>=16,'NO_EDIT_AREA')
        caret=[]
        if info.caret:
            require(self.root(info.caret,2)==t0.hwnd,'CARET_CHANGED')
            pt=t.POINT(info.rect.left,info.rect.top)
            require(self.to_screen(info.caret,c.byref(pt)),'CARET_UNAVAILABLE')
            caret=[pt.x-x,pt.y-y,info.rect.right-info.rect.left,info.rect.bottom-info.rect.top]
        return [[l-x,top-y,rr-x,bb-y],caret]

    def pixels(self,binding):
        return self.pixels_in(binding,None)

    def pixels_in(self,binding,box):
        l,top,r,b=binding.target.bounds
        w,h=r-l,b-top
        require(w>0 and h>0 and w*h<=16777216, "INVALID_SIZE")
        frame=self.frame_in(binding.target,w,h,box) if box is not None else self.frame(binding.target,w,h)
        require(frame.size==(w,h) and informative(frame), "BAD_FRAME")
        return frame

    def point_events(self,binding,action):
        hwnd=binding.target.hwnd
        x,y=action['point']
        x+=binding.target.bounds[0]
        y+=binding.target.bounds[1]
        l,top,r,b=binding.client
        require(l<=x<r and top<=y<b, "OUTSIDE_CLIENT")
        limit=t.RECT()
        require(self.clip(c.byref(limit)) and limit.left<=x<limit.right and
                limit.top<=y<limit.bottom, "POINTER_CONSTRAINED")
        child=self.hit(t.POINT(x,y))
        require(child and self.root(child,2)==hwnd and self.enabled(child), "OCCLUDED")
        if binding.calculator_content:
            require(child==binding.calculator_content[0]==binding.focus,'CONTROL_OWNER_CHANGED')
        dx=normalized(x,self.metric(76),self.metric(78))
        dy=normalized(y,self.metric(77),self.metric(79))
        events=[Event(0,Payload(mouse=Mouse(dx,dy,0,0xC001,0,0)))]
        if action['op']=='click':
            events.extend(Event(0,Payload(mouse=Mouse(0,0,0,f,0,0))) for f in (2,4))
        elif action['op']=='scroll':
            events.append(Event(0,Payload(mouse=Mouse(0,0,120*action['steps'],0x800,0,0))))
        return events,child

    def drag_events(self,binding,path):
        """Preflight the full stroke before constructing one balanced input batch."""
        t0=binding.target
        require(drag.available(t0.app),'ACTION_UNAVAILABLE_FOR_APP')
        require(not self.metric(23),'SWAPPED_BUTTONS')  # SM_SWAPBUTTON
        vx,vy,vw,vh=(self.metric(i) for i in (76,77,78,79))
        limit=t.RECT()
        require(self.clip(c.byref(limit)),'POINTER_CONSTRAINED')
        left,top,right,bottom=binding.client
        ox,oy,wr,wb=t0.bounds
        child=None
        events=[]
        for i,(px,py,emit) in enumerate(drag.pixels(path)):
            if i%32==0:
                check(self)
                require(self.active()==t0.hwnd,'FOREGROUND_CHANGED')
            x,y=px+ox,py+oy
            require(left<=x<min(right,wr) and top<=y<min(bottom,wb),'OUTSIDE_CLIENT')
            require(limit.left<=x<limit.right and limit.top<=y<limit.bottom,'POINTER_CONSTRAINED')
            hit=self.hit(t.POINT(x,y))
            if not i:
                require(hit and self.root(hit,2)==t0.hwnd and self.enabled(hit),'OCCLUDED')
                child=hit
            require(hit==child,'DRAG_SURFACE_CHANGED')
            if emit:
                # Absolute virtual desktop, preserving individual move messages.
                dx,dy=normalized(x,vx,vw),normalized(y,vy,vh)
                events.append(Event(0,Payload(mouse=Mouse(dx,dy,0,0xE001,0,0))))
                if not i:events.append(Event(0,Payload(mouse=Mouse(0,0,0,2,0,0))))
        check(self)
        require(self.root(child,2)==t0.hwnd and self.enabled(child),'DRAG_SURFACE_CHANGED')
        require((vx,vy,vw,vh)==tuple(self.metric(i) for i in (76,77,78,79)) and
                not self.metric(23),'DESKTOP_CHANGED')
        final=t.RECT()
        require(self.clip(c.byref(final)) and bytes(limit)==bytes(final),'POINTER_CONSTRAINED')
        events.append(Event(0,Payload(mouse=Mouse(0,0,0,4,0,0))))
        return events,child

    def dispatch(self,binding,action,activity):
        phase('dispatch','not_sent')
        op=action['op']
        if op in ('click','scroll','move'):
            events,child=self.point_events(binding,action)
        elif op=='drag':
            events,child=self.drag_events(binding,action['path'])
        elif op=='type':
            events=list(unicode_pairs(action['text']))
        elif op=='digit':
            key=ord(action['digit'])
            events=[Event(1,Payload(key=Key(key,0,flag,0,0))) for flag in (0,2)]
        elif op=='commit_cell':
            events=[Event(1,Payload(key=Key(9,0,flag,0,0))) for flag in (0,2)]
        elif op=='navigate':
            require(binding.target.app in ('hwp','word','notepad') and
                    binding.focus_class in EDITORS[binding.target.app],'UNVERIFIED_EDIT_FIELD')
            events=navigation_keys(binding.target.app,action['to'])
        elif op=='save':
            events=[Event(1,Payload(key=Key(vk,0,flag,0,0))) for vk,flag in
                    ((0x11,0),(0x53,0),(0x53,2),(0x11,2))]
        else:
            raise ValueError('UNSUPPORTED_OPERATION')
        buf=(Event*len(events))(*events)
        t0=binding.target
        require(self.binding(t0.hwnd,t0.app,t0.title_digest)==binding, "TARGET_CHANGED")
        if op in ('click','scroll','move'):
            require(child==self.point_events(binding,action)[1],"HIT_CHANGED")
        elif op=='drag':
            final,hit=self.drag_events(binding,action['path'])
            require(child==hit and bytes(buf)==bytes((Event*len(final))(*final)),'HIT_CHANGED')
            require(self.binding(t0.hwnd,t0.app,t0.title_digest)==binding,'TARGET_CHANGED')
        try:
            unchanged=self.activity()==activity and self.active()==t0.hwnd
        except ValueError as exc:
            if str(exc)!='USER_ACTIVE':raise
            raise InputRace('USER_ACTIVE') from exc
        if not unchanged:raise InputRace('USER_ACTIVE')
        check(self)
        last_check(child if op in ('click','scroll','move','drag') else None)
        phase('dispatch','unknown')
        sent=self.send(len(events),buf,c.sizeof(Event))
        if sent!=len(events):
            if op=='drag' and 2<=sent<len(events):
                # The reported prefix includes our DOWN but not its UP. Only
                # release, even if the scene changed. Never replay a stroke.
                released=self.send(1,(Event*1)(events[-1]),c.sizeof(Event))
                if released!=1:raise RuntimeError('DRAG_RELEASE_UNCONFIRMED')
                raise RuntimeError('DRAG_PARTIAL_RELEASE_SENT')
            raise RuntimeError(f'DELIVERY_UNKNOWN {sent}/{len(events)}; inspect before any subsequent action')
        return sent

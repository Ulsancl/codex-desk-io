"""Resolve a live Office ribbon host within an explicitly approved upper band."""
from __future__ import annotations
from ctypes import byref
from ctypes.wintypes import RECT
from dataclasses import dataclass

from controls import _contains,_hit
from interaction import check
from window_frame import require

# These two adapters were verified against the Windows desktop versions.
APPS={'word':('OpusApp','winword.exe'),'excel':('XLMAIN','excel.exe')}


def upper(b):
    from control_map import area
    return area(b,{'band':'top'})


def relative(b):
    l,t,r,d=upper(b)
    x,y,_,_=b.target.bounds
    return [l-x,t-y,r-l,d-t]


def eligible(b,roles):
    t=b.target
    return (t.app in APPS and getattr(t,'kind',None)==APPS[t.app][0] and
            list(roles)==['tab_item'] and not b.calculator_content)


def box(win,handle):
    rect=RECT()
    require(win.bounds(handle,byref(rect)),'GEOMETRY')
    return rect.left,rect.top,rect.right,rect.bottom


def probes(win,b,area):
    left,top,right,low=area
    for v in (50,64,80,35):
        for u in (15,30,50,70,85):
            yield _hit(win,b,left+(right-left)*u//100,top+(low-top)*v//100)


@dataclass(frozen=True)
class Host:
    hwnd:int
    bounds:tuple
    owner:tuple
    area:tuple

    def check(self,win,b):
        check(win)
        t=b.target
        require(win.active()==t.hwnd,'FOREGROUND_CHANGED')
        require(win.valid(self.hwnd) and win.visible(self.hwnd) and win.enabled(self.hwnd) and
                win.root(self.hwnd,2)==t.hwnd and win.owner(self.hwnd)==self.owner,'CONTROL_OWNER_CHANGED')
        require(box(win,self.hwnd)==self.bounds and all(hit==self.hwnd for hit in probes(win,b,self.area)),
                'RIBBON_CHANGED')

    def hit(self,handle):
        require(self.hwnd==handle,'RIBBON_CHANGED')


def select(win,b,area,roles):
    """Use the ordinary scoped query when the visible app has a different layout.
    A mismatched owner or occlusion is a stop, never a route to a wider search.
    """
    if not eligible(b,roles):return None
    check(win)
    t=b.target
    require(win.active()==t.hwnd,'FOREGROUND_CHANGED')
    require(upper(b)==area,'RIBBON_AREA_CHANGED')
    handles=set(probes(win,b,area))
    if len(handles)!=1 or t.hwnd in handles:return None
    h=next(iter(handles))
    pid,exe,kind=owner=win.owner(h)
    require(pid==t.pid and exe.casefold()==APPS[t.app][1],'CONTROL_OWNER_CHANGED')
    if kind!='NetUIHWND':return None
    rect=box(win,h)
    if not (_contains(b.client,rect) and _contains(rect,area) and
            rect[3]-rect[1]<=min((b.client[3]-b.client[1])//2,round(250*b.dpi/96))):return None
    host=Host(h,rect,owner,area)
    host.check(win,b)
    return host


def resolve(win,b,specs):
    if not specs or any(row['role']!='tab_item' or 'within' not in row for row in specs):return None
    if not eligible(b,['tab_item']):return None
    desired=relative(b)
    if any(row['within']!=desired for row in specs):return None
    return select(win,b,upper(b),['tab_item'])

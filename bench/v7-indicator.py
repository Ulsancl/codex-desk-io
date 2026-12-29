"""Opt-in Windows visual smoke test. Only displays and inspects this demo's own windows."""
import sys
from pathlib import Path
import ctypes as c
from ctypes import wintypes as t
import time
import json
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills'/'jarvis-io'/'windows'/'scripts'))


def main():
    manual=sys.argv[1:]==['--until-escape']
    if sys.platform!='win32' or not (manual or sys.argv[1:]==['--show']):
        raise SystemExit('Run python bench/v7-indicator.py --show on Windows to show a brief sample.')
    from native_api import Desktop
    from window_frame import api
    import tkinter as tk
    win=Desktop()
    root=tk.Tk()
    root.title('Jarvis IO  •  표시 효과 확인')
    root.configure(bg='#f7f9fe')
    root.resizable(False,False)
    u=c.WinDLL('user32',use_last_error=True)
    root.update_idletasks()
    hwnd=win.root(root.winfo_id(),2)
    scale=max(1,win.dpi(hwnd)/96)
    w,h=round(520*scale),round(245*scale)
    root.geometry(f'{w}x{h}+{max(0,(root.winfo_screenwidth()-w)//2)}+{max(0,(root.winfo_screenheight()-h)//2)}')
    cv=tk.Canvas(root,bg='#f7f9fe',width=w,height=h,highlightthickness=0)
    cv.pack(fill='both',expand=True)
    def label(y,text,sz,color,weight='normal'):
        cv.create_text(w/2,round(y*scale),text=text,font=('Malgun Gothic',-round(sz*scale),weight),fill=color)
    label(75,'Jarvis IO',25,'#163061','bold')
    label(112,'마우스를 움직여 보고 Esc를 눌러 주세요.' if manual else '작업 중에는 대상 창에만 표시됩니다.',15,'#33547d')
    label(142,'Esc를 누르면 표시가 멈추고 이 창이 닫힙니다.' if manual else '입력 없이 잠시 후 닫힙니다.  Esc로 중지할 수 있습니다.',12,'#527098')
    cv.create_oval(w//2-5,190*scale-5,w//2+5,190*scale+5,fill='#4064e0',outline='')
    root.update()
    control=win.control
    def pump(seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            root.update()
            control.check()
            time.sleep(.009)
    callback=c.WINFUNCTYPE(t.BOOL,t.HWND,t.LPARAM)
    enum=api(u,'EnumThreadWindows',t.BOOL,t.DWORD,callback,t.LPARAM)
    stats={'overlay':False,'ring':False,'click_through':False,'focus':False}
    try:
        control.start()
        deadline=time.monotonic()+(20 if manual else 7)
        while win.active()!=hwnd and time.monotonic()<deadline:pump(.04)
        if win.active()!=hwnd:raise ValueError('TARGET_NOT_FOREGROUND')
        pump(.18)
        r=t.RECT()
        assert win.bounds(hwnd,c.byref(r))
        bounds=r.left,r.top,r.right,r.bottom
        b=SimpleNamespace(target=SimpleNamespace(hwnd=hwnd,bounds=bounds))
        pos=(cv.winfo_rootx()+w//2,cv.winfo_rooty()+round(190*scale))
        point=(pos[0]-r.left,pos[1]-r.top)
        def visible():
            visible_hwnds=[]
            @callback
            def add(handle,_):
                if win.visible(handle):
                    visible_hwnds.append(handle)
                return True
            enum(control.effects._thread.native_id,add,0)
            return visible_hwnds
        for phase,delay in [('observe',.78),('ready',.75),('act',.65),('wait',.75)]:
            if win.active()!=hwnd:raise ValueError('TARGET_LEFT')
            control.show(b,phase,point if phase=='act' else None)
            pump(.22)
            if not control.effects.available:raise ValueError('INDICATOR_UNAVAILABLE')
            layers=visible()
            if win.active()!=hwnd:raise ValueError('TARGET_LEFT')
            if len(layers)<5:raise ValueError('INDICATOR_MISSING')
            assert all(win.style(handle,-20)&0x08000020==0x08000020 for handle in layers)
            stats['overlay']=True
            if phase=='act':
                stats['ring']=len(layers)==6
                stats['click_through']=win.root(win.hit(t.POINT(*pos)),2)==hwnd
            pump(delay-.22)
        if manual:
            control.show(b,'ready')
            control.finish(45000)
            end=time.monotonic()+44
            while time.monotonic()<end and win.active()==hwnd:
                pump(.025)
            raise ValueError('NO_ESCAPE_OBSERVED')
        control.finish()
        pump(.45)
        stats['focus']=win.active()==hwnd
        control.hide()
        pump(.12)
        stats['removed']=not visible()
        if not all(stats.values()):raise ValueError('VISUAL_CHECK_FAILED')
    except (ValueError,tk.TclError) as exc:
        stats['stop']=str(exc) if isinstance(exc,ValueError) else 'WINDOW_CLOSED'
        if manual and stats['stop']=='ESC_STOPPED':
            stats['escape_latched']=control.stopped.is_set()
            end=time.monotonic()+.55
            while time.monotonic()<end:
                root.update()
                time.sleep(.012)
    finally:
        control.close()
        try:root.destroy()
        except tk.TclError:pass
    print(json.dumps(stats))
    return int('stop' in stats and not stats.get('escape_latched'))


if __name__=='__main__':
    sys.exit(main())

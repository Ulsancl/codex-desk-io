"""Opt-in, one-shot Windows window image. Never enumerates, activates or sends input."""
import argparse
import base64
import ctypes as c
from ctypes import wintypes as t
import hashlib
import io
import json
import os
from pathlib import PureWindowsPath
import re
import sys
import time
import threading
from typing import NamedTuple

def require(condition, message):
    if not condition:
        raise ValueError(message)

def no_duplicates(pairs):
    require(len(pairs)==len(dict(pairs)),'DUPLICATE_FIELDS')
    return dict(pairs)

class Target(NamedTuple):
    hwnd: int
    pid: int
    app: str
    title_digest: str
    kind: str
    bounds: tuple

class AppSpec(NamedTuple):
    processes: tuple
    classes: tuple
    suffixes: tuple
    extensions: tuple
    actions: tuple


POINTER=('move','click','scroll')
DOCUMENT=POINTER+('type','save')
NAVIGABLE=DOCUMENT+('navigate',)
NAV_KEYS={'left':0x25,'up':0x26,'right':0x27,'down':0x28,
          'line_start':0x24,'line_end':0x23,'page_up':0x21,'page_down':0x22,
          'document_start':0x24,'document_end':0x23}
HANCOM=frozenset(('hwp','hcell','hshow','hword','hpdf'))
LIBREOFFICE=frozenset(('lo_writer','lo_calc','lo_impress','lo_draw'))
PROFILES={
    'calculator':AppSpec(('applicationframehost.exe','calculatorapp.exe','calculator.exe'),
        ('ApplicationFrameWindow','Windows.UI.Core.CoreWindow','CalcFrame'),(),(),POINTER+('digit',)),
    'word':AppSpec(('winword.exe',),('OpusApp',),('Word','Microsoft Word'),('.docx',),NAVIGABLE+('drag',)),
    'excel':AppSpec(('excel.exe',),('XLMAIN',),('Excel','Microsoft Excel'),('.xlsx',),DOCUMENT+('commit_cell','drag')),
    'notepad':AppSpec(('notepad.exe',),('Notepad',),('Notepad','메모장','Windows Notepad','Windows 메모장'),('.txt',),NAVIGABLE+('drag',)),
    'powerpoint':AppSpec(('powerpnt.exe',),('PPTFrameClass',),('PowerPoint','Microsoft PowerPoint'),('.pptx',),POINTER+('drag',)),
    'paint':AppSpec(('mspaint.exe',),('MSPaintApp',),('Paint','그림판','Microsoft Paint'),
        ('.png','.jpg','.jpeg','.bmp','.tif','.tiff','.webp'),POINTER+('drag',)),
    'notepadpp':AppSpec(('notepad++.exe',),('Notepad++',),('Notepad++',),('.md','.txt','.csv'),POINTER),
    'vscode':AppSpec(('code.exe',),('Chrome_WidgetWin_1',),('Visual Studio Code',),('.md','.txt','.csv'),()),
    'hwp':AppSpec(('hwp.exe',),(),('한글',),('.hwpx','.hwp'),NAVIGABLE),
    'hcell':AppSpec(('hcell.exe',),(),('한셀',),('.xlsx','.cell'),POINTER),
    'hshow':AppSpec(('hshow.exe',),(),('한쇼',),('.pptx','.show'),POINTER),
    'hword':AppSpec(('hword.exe',),(),('한워드',),('.docx',),POINTER),
    'hpdf':AppSpec(('hpdf.exe',),(),('한PDF',),('.pdf',),('scroll',)),
    'sumatra':AppSpec(('sumatrapdf.exe','sumatrapdf64.exe'),('SUMATRA_PDF_FRAME',),('SumatraPDF',),('.pdf',),('scroll',)),
    'acrobat':AppSpec(('acrobat.exe','acrord32.exe'),('AcrobatSDIWindow',),
        ('Adobe Acrobat','Adobe Acrobat Reader','Adobe Acrobat Reader DC','Adobe Acrobat Pro'),('.pdf',),('scroll',)),
    # The applications share an executable and frame class. Both the document
    # type and exact product suffix are also required. Never edit a document.
    'lo_writer':AppSpec(('soffice.bin',),('SALFRAME',),('LibreOffice Writer',),('.odt','.docx'),POINTER),
    'lo_calc':AppSpec(('soffice.bin',),('SALFRAME',),('LibreOffice Calc',),('.ods','.xlsx'),POINTER),
    'lo_impress':AppSpec(('soffice.bin',),('SALFRAME',),('LibreOffice Impress',),('.odp','.pptx'),POINTER),
    'lo_draw':AppSpec(('soffice.bin',),('SALFRAME',),('LibreOffice Draw',),('.odg','.pdf'),POINTER)
}
APPS={name:frozenset(profile.processes) for name,profile in PROFILES.items()}


def validate_owner(app,process,kind):
    require(app in APPS and process.lower() in APPS[app], "Application mismatch")
    if app in HANCOM:
        require(re.fullmatch(r'HwndWrapper\['+re.escape(process)+
                r';;[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\]',kind,re.I|re.ASCII),
                'CHECK_WINDOW_CLASS')
    else:
        require(kind.casefold() in {k.casefold() for k in PROFILES[app].classes},"CHECK_WINDOW_CLASS")

def validate_identity(app, process, title, kind, active, expected):
    validate_owner(app,process,kind)
    if app == "calculator":
        require(title in ("Calculator","계산기"),"Expected a calculator window")
    else:
        require(active, "Not the foreground window")
        require(bool(expected), "Expected window title digest required")
    if app in LIBREOFFICE:
        profile=PROFILES[app]
        pattern=(r'\*?([^\\/:*?"<>|\x00-\x1f]+) [-–—] '+re.escape(profile.suffixes[0]))
        m=re.fullmatch(pattern,title)
        require(m and any(m[1].casefold().endswith(s) and len(m[1])>len(s)
                          for s in profile.extensions),'CHECK_DOCUMENT_TITLE')
    digest=hashlib.sha256(title.encode("utf-8")).hexdigest()
    require(title and (not expected or digest==expected.lower()), "Window title mismatch")
    return digest

def api(dll, name, result, *args):
    fn=getattr(dll,name)
    fn.restype=result
    fn.argtypes=args
    return fn

def checked_box(width,height,box):
    require(isinstance(box,(tuple,list)) and len(box)==4 and all(type(v) is int for v in box),
            'BAD_REGION')
    l,t,r,b=box
    require(0<=l<r<=width and 0<=t<b<=height,'BAD_REGION')
    return l,t,r,b


class WindowSlice:
    """Read-only subset with original coordinates. Out-of-scope reads fail."""
    __slots__=('size','width','height','_box','_pixels','_contrast')
    mode='RGB'

    def __init__(self,size,box,pixels):
        self.size=size
        self.width,self.height=size
        self._box=checked_box(*size,box)
        l,t,r,b=self._box
        require(pixels.mode=='RGB' and pixels.size==(r-l,b-t),'BAD_FRAME')
        self._pixels=pixels
        self._contrast=None

    def crop(self,box):
        l,t,r,b=checked_box(*self.size,box)
        x,y,u,v=self._box
        require(x<=l and y<=t and r<=u and b<=v,'OUTSIDE_DECODED_FRAME')
        # Each caller can apply independent privacy masks.
        return self._pixels.crop((l-x,t-y,r-x,b-y))

    def viewport(self,box):
        l,t,r,b=checked_box(*self.size,box)
        x,y,u,v=self._box
        require(l<=x and t<=y and u<=r and v<=b,'BAD_EDITOR')
        if self._box==(l,t,r,b):
            return self._pixels
        return WindowSlice((r-l,b-t),(x-l,y-t,u-l,v-t),self._pixels)


def rgb_from_dib(bits,width,height,box=None):
    """Decode selected rows and columns before GDI frees the top-down DIB."""
    from PIL import Image
    require(bits and bits.value and type(width) is int and type(height) is int and
            width>0 and height>0 and width*height<=16_777_216,
            "Invalid pixel buffer")
    if box is not None:l,t,r,b=checked_box(width,height,box)
    raw=(c.c_ubyte*(width*height*4)).from_address(bits.value)
    # frombytes copies decoded RGB. Never let the view of the DIB escape.
    with memoryview(raw).cast('B') as view:
        if box is not None:
            start=4*(width*t+l)
            return Image.frombytes("RGB",(r-l,b-t),view[start:],"raw","BGRX",width*4)
        return Image.frombytes("RGB",(width,height),view,"raw","BGRX")


def informative(image):
    """A nearest-neighbor sample can prove contrast, but cannot prove blankness."""
    if isinstance(image,WindowSlice):
        if image._contrast is None:
            image._contrast=informative(image._pixels)
        return image._contrast
    if image.width*image.height>=16384 and image.mode=="RGB":
        from PIL import Image
        small=image.resize((64,64),Image.Resampling.NEAREST)
        if any(hi-lo>12 for lo,hi in small.getextrema()):
            return True
    return any(hi-lo>12 for lo,hi in image.getextrema())


def decode_frame(bits,width,height,box=None):
    """A uniform patch needs the original full-frame blankness check."""
    if box is not None:
        l,t,r,b=checked_box(width,height,box)
        if 2*(r-l)*(b-t)<width*height:
            part=WindowSlice((width,height),box,rgb_from_dib(bits,width,height,box))
            if informative(part):return part
    return rgb_from_dib(bits,width,height)


class Win:
    def __init__(self):
        require(sys.platform=="win32","Windows only")
        u=c.WinDLL("user32",use_last_error=True)
        k=c.WinDLL("kernel32",use_last_error=True)
        self.g=c.WinDLL("gdi32",use_last_error=True)
        api(u,"SetThreadDpiAwarenessContext",t.HANDLE,t.HANDLE)(t.HANDLE(-4))
        self.valid=api(u,"IsWindow",t.BOOL,t.HWND)
        self.visible=api(u,"IsWindowVisible",t.BOOL,t.HWND)
        self.minimized=api(u,"IsIconic",t.BOOL,t.HWND)
        self.active=api(u,"GetForegroundWindow",t.HWND)
        self.root=api(u,"GetAncestor",t.HWND,t.HWND,t.UINT)
        self.process=api(u,"GetWindowThreadProcessId",t.DWORD,t.HWND,c.POINTER(t.DWORD))
        self.affinity=api(u,"GetWindowDisplayAffinity",t.BOOL,t.HWND,c.POINTER(t.DWORD))
        self.title=api(u,"GetWindowTextW",c.c_int,t.HWND,t.LPWSTR,c.c_int)
        self.kind=api(u,"GetClassNameW",c.c_int,t.HWND,t.LPWSTR,c.c_int)
        self.bounds=api(u,"GetWindowRect",t.BOOL,t.HWND,c.POINTER(t.RECT))
        self.cloaked=api(c.WinDLL("dwmapi"),"DwmGetWindowAttribute",c.c_long,t.HWND,t.DWORD,t.LPVOID,t.DWORD)
        self.open=api(k,"OpenProcess",t.HANDLE,t.DWORD,t.BOOL,t.DWORD)
        self.name=api(k,"QueryFullProcessImageNameW",t.BOOL,t.HANDLE,t.DWORD,t.LPWSTR,c.POINTER(t.DWORD))
        self.close=api(k,"CloseHandle",t.BOOL,t.HANDLE)
        self.print_window=api(u,"PrintWindow",t.BOOL,t.HWND,t.HDC,t.UINT)

    def owner(self,hwnd):
        pid=t.DWORD()
        require(self.process(hwnd,c.byref(pid)) and pid.value,"Missing process")
        p=self.open(0x1000,False,pid.value) # limited query access
        require(p,"Cannot verify process")
        try:
            path=c.create_unicode_buffer(4096)
            n=t.DWORD(len(path))
            require(self.name(p,0,path,c.byref(n)),"Cannot verify owner")
        finally:
            self.close(p)
        kind=c.create_unicode_buffer(256)
        require(self.kind(hwnd,kind,len(kind)),"Cannot verify window")
        return pid.value,PureWindowsPath(path.value).name,kind.value

    def visible_root(self,hwnd):
        require(0<hwnd<=0xffffffff and self.valid(hwnd) and self.root(hwnd,2)==hwnd,"Invalid window")
        require(self.visible(hwnd) and not self.minimized(hwnd),"Window is not visible")
        hidden=t.DWORD()
        require(self.cloaked(hwnd,14,c.byref(hidden),4)==0 and not hidden.value,"Cloaked or unavailable")
        policy=t.DWORD()
        require(self.affinity(hwnd,c.byref(policy)) and not policy.value,"Protected or unavailable")

    def inspect(self,hwnd,app,expected):
        self.visible_root(hwnd)
        pid,process,kind=self.owner(hwnd)
        title=c.create_unicode_buffer(1024)
        require(0<self.title(hwnd,title,len(title))<len(title)-1,"Cannot verify window")
        digest=self.check_owner(hwnd,pid,app,process,title.value,kind,expected)
        rect=t.RECT()
        require(self.bounds(hwnd,c.byref(rect)),"Cannot read window size")
        return Target(hwnd,pid,app,digest,kind,(rect.left,rect.top,rect.right,rect.bottom))

    def check_owner(self,hwnd,pid,app,process,title,kind,expected):
        return validate_identity(app,process,title,kind,self.active()==hwnd,expected)

    def frame(self,target,width,height):
        return self.frame_in(target,width,height,None)

    def frame_in(self,target,width,height,box):
        import struct
        require(width>0 and height>0 and width*height<=16_777_216,'Invalid window size')
        if box is not None:checked_box(width,height,box)
        g=self.g
        dc=api(g,"CreateCompatibleDC",t.HDC,t.HDC)(None)
        require(dc,"Memory DC creation failed")
        select=api(g,"SelectObject",t.HANDLE,t.HDC,t.HANDLE)
        bitmap=old=None
        try:
            bits=t.LPVOID()
            header=struct.pack("<IiiHHIIiiII",40,width,-height,1,32,0,0,0,0,0,0)
            create=api(g,"CreateDIBSection",t.HBITMAP,t.HDC,t.LPVOID,t.UINT,c.POINTER(t.LPVOID),t.HANDLE,t.DWORD)
            bitmap=create(dc,header,0,c.byref(bits),None,0)
            require(bitmap and bits,"Buffer allocation failed")
            old=select(dc,bitmap)
            require(old and old!=t.HANDLE(-1).value,"Cannot select bitmap")
            require(self.print_window(target.hwnd,dc,2),"Window rendering unavailable")
            api(g,"GdiFlush",t.BOOL)()
            return decode_frame(bits,width,height,box)
        finally:
            if old: select(dc,old)
            if bitmap: api(g,"DeleteObject",t.BOOL,t.HANDLE)(bitmap)
            api(g,"DeleteDC",t.BOOL,t.HDC)(dc)

def capture(win,hwnd,pid,app,expected,crop=None):
    before=win.inspect(hwnd,app,expected)
    require(pid>0 and before.pid==pid,"Process changed")
    l,t0,r,b=before.bounds
    w,h=r-l,b-t0
    require(w>0 and h>0 and w*h<=16_777_216,"Invalid window size")
    if crop:
        x,y,cw,ch=crop
        require(0<=x<x+cw<=w and 0<=y<y+ch<=h,"Outside window")
    image=(win.frame_in(before,w,h,(x,y,x+cw,y+ch)) if crop and hasattr(win,'frame_in')
           else win.frame(before,w,h))
    require(win.inspect(hwnd,app,expected)==before,"Window changed")
    require(image.size==(w,h),"Frame size changed")
    if crop: image=image.crop((x,y,x+cw,y+ch))
    require(informative(image),"Blank or uninformative image")
    return image

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["identify","read"])
    parser.add_argument("--hwnd",type=int,required=True)
    parser.add_argument("--app",choices=sorted(APPS),required=True)
    parser.add_argument("--title-sha256")
    parser.add_argument("--pid",type=int)
    parser.add_argument("--crop",nargs=4,type=int)
    args=parser.parse_args()
    start=time.perf_counter()
    api_win=Win()
    if args.action=="identify":
        target=api_win.inspect(args.hwnd,args.app,args.title_sha256)
        print(json.dumps({"pid":target.pid,"app":args.app}))
        return
    require(args.pid is not None,"PID required")
    image=capture(api_win,args.hwnd,args.pid,args.app,args.title_sha256,args.crop)
    buf=io.BytesIO()
    image.save(buf,format="PNG",compress_level=2)
    print(json.dumps({"ms":round(1000*(time.perf_counter()-start),3),"size":image.size,
                      "png":base64.b64encode(buf.getvalue()).decode("ascii")}))

if __name__=="__main__":
    # PrintWindow is synchronous. Bound the lifetime of this one-shot reader,
    # never the captured application. A truncated response is not a valid frame.
    watchdog=threading.Timer(6.0,os._exit,args=(124,))
    watchdog.daemon=True
    watchdog.start()
    try:
        main()
    except Exception as exc:
        print(json.dumps({"error":str(exc)}),file=sys.stderr)
        sys.exit(1)
    finally:
        watchdog.cancel()

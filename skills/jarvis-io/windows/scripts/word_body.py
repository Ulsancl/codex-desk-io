"""Leave a header/footer in one newly opened, clean and verified Word document."""
from __future__ import annotations
import ctypes as c
from ctypes import wintypes as t
import ntpath
import time

from entry_readback import Paragraph
from office_window import _Params,_Variant,_call
from uia_point import Guid,V
from window_frame import require
import native


class BodyView(Paragraph):
    properties=Paragraph.properties|{'View','SeekView'}

    def to_body(self,view,check):
        # No general setter. This single Word navigation does not change text.
        null=Guid()
        member=c.c_long()
        prop=t.LPWSTR('SeekView')
        _call(view,5,(c.POINTER(Guid),c.POINTER(t.LPWSTR),t.UINT,t.DWORD,c.POINTER(c.c_long)),
              c.byref(null),c.byref(prop),1,0x0409,c.byref(member))
        arg=_Variant()
        arg.vt=3
        arg.value.number=0  # wdSeekMainDocument
        named=c.c_long(-3)  # DISPID_PROPERTYPUT
        params=_Params(c.cast(c.byref(arg),V),c.cast(c.byref(named),V),1,1)
        check()
        _call(view,6,(c.c_long,c.POINTER(Guid),t.DWORD,t.WORD,c.POINTER(_Params),V,V,V),
              member.value,c.byref(null),0x0409,4,c.byref(params),None,None,None)


def location(client,hwnd,path):
    root=client.obj
    require(client.scalar(root,'Hwnd')&0xffffffff==hwnd,'TARGET_CHANGED')
    with client.child(root,'Document') as doc:
        require(ntpath.normcase(client.scalar(doc,'FullName'))==ntpath.normcase(str(path)),
                'WORD_DOCUMENT_CHANGED')
        require(client.scalar(doc,'ReadOnly') is False and client.scalar(doc,'Saved') is True
                and client.scalar(doc,'ProtectionType')==-1 and not client.scalar(doc,'TrackRevisions'),
                'WORD_NOT_EDITABLE')
    with client.child(root,'Selection') as selection:
        story=client.scalar(selection,'StoryType')
        require(client.scalar(selection,'Type')==1 and
                client.scalar(selection,'Start')==client.scalar(selection,'End'),'SELECTED_TEXT_PRESENT')
    require(story in (1,6,7,8,9,10,11),'MAIN_TEXT_REQUIRED')
    return story


def restore(win,path,pin):
    with native.active_request(win),win.exclusive():
        hwnd=pin['hwnd']
        _,title=native.named_target(win,'word',path.name,hwnd)
        binding=native.exact_binding(win,hwnd,'word',title)
        require(binding.target.pid==pin['pid'] and binding.process_start==pin['started']
                and binding.focus_class in native.EDITORS['word']
                and binding.focus==pin['focus'],'TARGET_CHANGED')
        before=win.activity()
        deadline=time.monotonic()+2
        def check():
            native.check(win)
            require(time.monotonic()<deadline and win.active()==hwnd and win.activity()==before
                    and native.exact_binding(win,hwnd,'word',title)==binding,'TARGET_CHANGED')
        check()
        with BodyView(binding.focus) as client:
            story=location(client,hwnd,path)
            if story==1:
                win.control.finish()
                return False
            with client.child(client.obj,'View') as view:
                require(client.scalar(view,'Type')==3 and client.scalar(view,'SeekView') in (1,2,3,4,5,6,9,10),
                        'HEADER_VIEW_REQUIRED')
                require(location(client,hwnd,path)==story,'TARGET_CHANGED')
                native.indicate(win,binding,'observe')
                client.to_body(view,check)
            native.check(win)
            require(win.active()==hwnd and location(client,hwnd,path)==1,'MAIN_TEXT_REQUIRED')
        win.control.finish()
        return True

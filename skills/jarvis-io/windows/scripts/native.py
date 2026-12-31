#!/usr/bin/env python3
"""Jarvis IO standalone foreground operator. No daemon, remote commands or background input."""
from __future__ import annotations
import argparse
import base64
import hashlib
import io
import json
import os
import stat
from pathlib import Path
import re
import secrets
import sys
import threading
import time
import unicodedata

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from window_frame import APPS, PROFILES, HANCOM, LIBREOFFICE, NAV_KEYS, WindowSlice, require, no_duplicates, validate_owner
from native_api import Desktop, EDITORS, InputRace
from interaction import active_request, check, indicate
from local_ocr import read, unique, region
from request_metrics import phase
from frame_digest import rgb_digest
import drag
from freshness import TTL_MS,during_dispatch,remaining,stamp

KEYS={app:EDITORS[app] for app in ('notepad','word','hwp')}
KEYS['excel']={'excel7'}
MOUSE={'click','move','scroll'}
DOC_EXT={name:p.extensions for name,p in PROFILES.items() if p.extensions}


def document_name(app,name):
    if app=='paint' and name in drag.UNTITLED:return name
    ext=DOC_EXT.get(app)
    require(ext and isinstance(name,str) and 1<=len(name)<=200 and
            any(name.casefold().endswith(e) and len(name)>len(e) for e in ext) and
            name.strip()==name and not name.startswith(('●','•')) and
            not re.search(r'[\x00-\x1f<>:"/\\|?*\ud800-\udfff]',name) and
            not any(unicodedata.category(ch)=='Cf' for ch in name),
            'CHECK_DOCUMENT_NAME')
    return name


def folder_name(app,folder):
    """Only compare a known folder caption. This function does not open paths."""
    if app not in HANCOM:
        require(folder is None,'UNEXPECTED_FOLDER')
        return None
    require(type(folder) is str and 3<=len(folder)<=740 and
            not re.search(r'[\x00-\x1f<>"|?*\ud800-\udfff]',folder) and
            not any(unicodedata.category(ch)=='Cf' for ch in folder),'DOCUMENT_FOLDER_REQUIRED')
    folder=folder.replace('/','\\')
    require(re.fullmatch(r'[a-zA-Z]:\\[^:]*',folder) and '\\\\' not in folder,'LOCAL_FOLDER_REQUIRED')
    base=folder.rstrip('\\')
    for part in base[3:].split('\\') if len(base)>2 else ():
        require(part and not part.endswith((' ','.')) and part not in ('.','..'),'LOCAL_FOLDER_REQUIRED')
    return base if len(base)>2 else folder[:3]


def document_title(app,name,title,folder=None):
    """Match the complete visible file name, including a possible dirty marker."""
    document_name(app,name)
    if app in LIBREOFFICE:return title in _captions(app,name,folder)
    if app in HANCOM:
        return any(title.lower()==candidate.lower() for candidate in _captions(app,name,folder))
    suffixes=PROFILES[app].suffixes
    clean=title.strip().lstrip('\u200e\u200f* ').strip()
    if clean[:len(name)].casefold()!=name.casefold():
        return False
    suffix=' '.join(clean[len(name):].split()).replace('–','-').replace('—','-')
    if app=='word':
        for mode in ('호환성 모드','Compatibility Mode'):
            for prefix in (f'- {mode} ',f'[{mode}] '):
                if suffix.startswith(prefix):
                    suffix=suffix[len(prefix):]
    return any(suffix.casefold()==('- '+s).casefold() for s in suffixes)


def named_target(win,app,name,hwnd=None,folder=None):
    document_name(app,name)
    h=win.active()
    require(h and (hwnd is None or h==hwnd),'FOREGROUND_CHANGED')
    title=win.caption(h)
    require(document_title(app,name,title,folder),'CHECK_DOCUMENT_TITLE')
    return h,hashlib.sha256(title.encode('utf-8')).hexdigest()


def _captions(app,name,folder=None):
    """A finite set of exact document captions. Never scan titles by substring."""
    if app=='calculator':
        yield from ('Calculator','계산기')
        return
    document_name(app,name)
    if app in LIBREOFFICE:
        require(folder is None,'UNEXPECTED_FOLDER')
        for separator in ('-','–','—'):
            for mark in ('','*'):
                yield f'{mark}{name} {separator} {PROFILES[app].suffixes[0]}'
        return
    if app in HANCOM:
        base=folder_name(app,folder)
        for path in dict.fromkeys((base,base.rstrip('\\')+'\\')):
            for suffix in PROFILES[app].suffixes:
                yield f'{name} [{path}] - {suffix}'
        return
    for suffix in PROFILES[app].suffixes:
        for marker in ('','*'):
            yield f'{marker}{name} - {suffix}'
        if app=='word':
            for mode in ('호환성 모드','Compatibility Mode'):
                yield f'{name}  -  {mode} - {suffix}'
                yield f'{name} - {mode} - {suffix}'
                yield f'{name} [{mode}] - {suffix}'


def locate(win,plan,*,with_identity=False):
    app=plan['app']
    found=set()
    for title in _captions(app,plan.get('document'),plan.get('folder')):
        check(win)
        # Hancom uses a per-process WPF class identifier. Match the complete
        # caption first and verify the dynamic class against its exact owner.
        for cls in (PROFILES[app].classes or (None,)):
            after=None
            for _ in range(4):
                handle=win.find_exact(None,after,cls,title)
                if not handle:break
                require(handle!=after,'WINDOW_LIST_CHANGED')
                after=handle
                if win.visible(handle):
                    found.add(handle)
                    require(len(found)==1,'AMBIGUOUS_TARGET')
            else:raise ValueError('AMBIGUOUS_TARGET')
    require(found,'TARGET_NOT_FOUND')
    hwnd=next(iter(found))
    win.visible_root(hwnd)
    pid,process,kind=win.owner(hwnd)
    validate_owner(app,process,kind)
    actual=win.caption(hwnd)
    require((actual in ('Calculator','계산기') if app=='calculator'
             else document_title(app,plan['document'],actual,plan.get('folder'))),'CHECK_DOCUMENT_TITLE')
    require(win.enabled(hwnd) and win.root(hwnd,3)==hwnd,'MODAL_OR_OWNED_WINDOW')
    dimensions=win.window_size(hwnd)
    require(win.owner(hwnd)==(pid,process,kind) and win.caption(hwnd)==actual,'TARGET_CHANGED')
    check(win)
    result={'app':app,'hwnd':hwnd,'foreground':win.active()==hwnd,'size':dimensions,
            'read_only':True,'captured':False,'input_ready':False}
    # One exact, visible caption is sufficient for a foreground request.
    # Do not create an input binding or expose process details to callers.
    if with_identity:
        return result,(pid,process,kind,hashlib.sha256(actual.encode('utf-8')).hexdigest())
    return result


def digest(obj):
    return hashlib.sha256(json.dumps(obj,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()


def framehash(image):
    return rgb_digest(image).hex()


def output_path(value):
    require(type(value) is str and value and not value.startswith(('//','\\\\')) and
            not any(k in value for k in ('\r','\n','\0')),'BAD_DESTINATION')
    path=Path(value).absolute()
    require(path.suffix.lower()=='.png' and ':' not in str(path)[len(path.drive):]
            and not path.is_reserved() and '..' not in path.parts,'BAD_DESTINATION')
    for folder in path.parents:
        require(folder.is_dir() and not folder.is_symlink() and
                not getattr(folder,'is_junction',lambda:False)(),'BAD_DESTINATION')
    require(not path.exists() and not path.is_symlink(),'DESTINATION_EXISTS')
    return path


def validate(action):
    require(type(action) is dict and type(action.get('op')) is str,'ACTION_REQUIRED')
    op=action['op']
    if op in MOUSE:
        fields={'op','point'}
        pt=action.get('point')
        require(isinstance(pt,list) and len(pt)==2 and
                all(type(v) is int and 0<=v<65536 for v in pt),'BAD_POINT')
        if op=='scroll':
            fields.add('steps')
            v=action.get('steps')
            require(type(v) is int and 1<=abs(v)<=5,'BAD_WHEEL')
    elif op=='drag':
        fields={'op','path','document'}
        require(type(action.get('document')) is str and action['document'],'DOCUMENT_REQUIRED')
        drag.validate(action.get('path'))
    elif op=='type':
        fields={'op','text'}
        value=action.get('text')
        require(type(value) is str and 0<len(value)<=160 and
                not any(unicodedata.category(ch) in ('Cc','Cs','Cf','Zl','Zp') for ch in value),
                'SINGLE_LINE_TEXT_ONLY')
    elif op=='digit':
        fields={'op','digit'}
        require(type(action.get('digit')) is str and re.fullmatch('[0-9]',action['digit']),'BAD_DIGIT')
    elif op in ('save','commit_cell','navigate'):
        fields={'op','document'}
        require(type(action.get('document')) is str and action['document'],'DOCUMENT_REQUIRED')
        if op=='navigate':
            require(type(action.get('to')) is str and action['to'] in NAV_KEYS,'BAD_DESTINATION_KEY')
            fields.add('to')
        if op in ('save','navigate') and 'folder' in action:
            folder_name('hwp',action['folder'])
            fields.add('folder')
    else:
        raise ValueError('UNSUPPORTED_OPERATION')
    require(set(action)==fields,'UNEXPECTED_FIELDS')


def check_action(binding,action):
    validate(action)
    t=binding.target
    if t.app in PROFILES and t.app not in ('word','excel','notepad','calculator'):
        require(action['op'] in PROFILES[t.app].actions,'ACTION_UNAVAILABLE_FOR_APP')
    if action['op'] in MOUSE:
        x,y=action['point']
        l,top,r,b=binding.client
        require(l<=t.bounds[0]+x<r and top<=t.bounds[1]+y<b,'OUTSIDE_CLIENT')
    elif action['op']=='drag':
        require(drag.available(t.app),'ACTION_UNAVAILABLE_FOR_APP')
        document_name(t.app,action['document'])
        for x,y in action['path']:
            l,top,r,b=binding.client
            require(l<=t.bounds[0]+x<r and top<=t.bounds[1]+y<b,'OUTSIDE_CLIENT')
    elif action['op']=='type':
        require(binding.focus_class in KEYS.get(t.app,set()) or
                t.app=='scoped_window' and binding.focus_class=='edit','UNVERIFIED_EDIT_FIELD')
        if t.app=='excel':
            require(not action['text'].lstrip().startswith(('=','+','-','@')),'FORMULA_BLOCKED')
    elif action['op'] in ('save','commit_cell','navigate'):
        if action['op']=='navigate':
            require(t.app in ('notepad','word','hwp'),'ACTION_UNAVAILABLE_FOR_APP')
        document_name(t.app,action['document'])
        if t.app=='hwp':
            require(action['document'].lower().endswith('.hwpx'),'HWPX_EDIT_REQUIRED')
            folder_name(t.app,action.get('folder'))
        else:require('folder' not in action,'UNEXPECTED_FOLDER')
        if action['op']=='commit_cell':
            require(t.app=='excel' and binding.focus_class=='excel6','UNVERIFIED_CELL')
        else:
            require(binding.focus_class in KEYS.get(t.app,set()),'UNVERIFIED_EDIT_FIELD')
    else:
        require(t.app=='calculator','DIGITS_REQUIRE_CALCULATOR')


def exact_binding(win,handle,app,expected):
    b=win.binding(handle,app,expected)
    require(b.target.hwnd==handle and b.target.app==app,'TARGET_CHANGED')
    return b


def stable_frame(win,b,box=None):
    image=win.pixels_in(b,box) if box is not None and hasattr(win,'pixels_in') else win.pixels(b)
    t=b.target
    end=exact_binding(win,t.hwnd,t.app,t.title_digest)
    require(end.target==t and end.process_start==b.process_start and
            end.dpi==b.dpi and end.client==b.client, 'TARGET_CHANGED')
    require(end.focus==b.focus and end.focus_class==b.focus_class and
            end.calculator_content==b.calculator_content,'FOCUS_CHANGED')
    return image


def ticket(win,b,image,activity,scope=None,*,at=None):
    return {'v':1,'app':b.target.app,'hwnd':b.target.hwnd,'title':b.target.title_digest,
            'window':digest(b),'image':None if scope else framehash(image),'activity':list(activity),
            **(stamp(win) if at is None else at)}


def same_editor(b,first,second):
    if first==second:
        return True
    if b.target.app!='word' or first[0]!=second[0] or not first[1] or not second[1]:
        return False
    x,y,width,height=first[1]
    xx,yy,ww,hh=second[1]
    return x==xx and width==ww==1 and 5<=height==hh<=160 and abs(y-yy)<=1


def editor_hash(image,scope,app=None):
    # Only a narrow OS-reported insertion caret may blink. Never omit a selected cell.
    (l,t,r,b),caret=scope
    require(0<=l<r<=image.width and 0<=t<b<=image.height,'BAD_EDITOR')
    mask=None
    if caret:
        x,y,width,height=caret
        if 1<=width<=3 and 5<=height<=160 and l<=x<x+width<=r and t<=y<y+height<=b:
            # Word's highlighted caret can render a few pixels above rcCaret.
            # Limit this to one column, with exact column, height and x checks.
            extra=min(12,height//5) if app=='word' and width==1 else 0
            mask=(x,max(t,y-extra),x+width,min(b,y+height+extra))
    return rgb_digest(image,(l,t,r,b),mask).hex()


def bind_editor(proof,image,scope):
    proof.update(editor=scope,content=editor_hash(image,scope,proof['app']))
    return proof


def anchored_hwpx(scope):
    require(scope and scope[1],'HWP_CARET_REQUIRED')
    (l,t,r,b),(x,y,width,height)=scope
    require(1<=width<=4 and 1<=height<=160 and l<=x<x+width<=r and t<=y<y+height<=b,
            'HWP_CARET_REQUIRED')


def caret_box(scope):
    """Relative to a complete editor preview only. Never a click target."""
    (left,top,right,bottom),caret=scope
    if caret:
        x,y,w,h=caret
        if left<=x<x+w<=right and top<=y<y+h<=bottom:
            return [x-left,y-top,w,h]
    return None


def selected_box(binding,scope,plan):
    """Smallest rectangle covering all source pixels needed by a read."""
    l,t,r,b=binding.target.bounds
    w,h=r-l,b-t
    ox,oy,u,v=scope[0] if scope else (0,0,w,h)
    size=(u-ox,v-oy)
    if 'regions' in plan:
        boxes=[region(size,a.get('crop')) for a in plan['regions']]
        x0=min(z[0] for z in boxes)
        y0=min(z[1] for z in boxes)
        x1=max(z[2] for z in boxes)
        y1=max(z[3] for z in boxes)
    else:
        x0,y0,x1,y1=region(size,plan.get('crop'))
    box=(x0+ox,y0+oy,x1+ox,y1+oy)
    return None if box==(0,0,w,h) else box


def _editor(win,binding,guarded):
    scope=win.editor(binding)
    if guarded and not scope[1] and binding.target.app=='notepad' and binding.focus_class=='richeditd2dpt':
        from caret_guard import active_rectangle
        return [scope[0],active_rectangle(win,binding,scope[0])]
    return scope


def observe(win,app,expected=None,hwnd=None,*,prepare=True,editor=False,read_plan=None,compare=False,
            wait_for_input=True,clip_editor=False):
    require(not compare or not prepare,'REGIONS_READ_ONLY')
    if clip_editor:
        require(prepare and editor and not read_plan and app in ('excel','word'),'CHECK_SCROLL_SURFACE')
    active=win.active()
    require(active and (hwnd is None or hwnd==active),'FOREGROUND_CHANGED')
    control=getattr(win,'control',None)
    deadline=time.monotonic()+4
    while True:
        phase('capture')
        check(win)
        try:
            activity=win.activity()
            b=exact_binding(win,active,app,expected)
            indicate(win,b,'observe')
            scope=_editor(win,b,bool(read_plan and 'caret_guard' in read_plan)) if editor else None
            if compare:
                compare.check_target(digest((b,scope[0] if scope else None)),win.tick64())
            box=selected_box(b,scope,read_plan) if not prepare and read_plan else None
            if clip_editor:box=tuple(scope[0])
            at=stamp(win) if prepare else None
            image=stable_frame(win,b,box)
            check(win)
            if prepare:
                require(activity==win.activity(),'USER_ACTIVE')
            break
        except ValueError as exc:
            if not wait_for_input or not control or str(exc) not in ('USER_ACTIVE','GUI_BUSY','FOREGROUND_CHANGED'):
                raise
            phase('settle')
            control.settle(active,deadline)
    if not prepare:
        if editor:
            require(same_editor(b,scope,_editor(win,b,bool(read_plan and 'caret_guard' in read_plan))),'CARET_CHANGED')
        proof={'editor':scope} if editor else {}
        if read_plan and 'wait_for_caret_ms' in read_plan:
            from caret_read import select
            def fresh():
                check(win)
                require(exact_binding(win,active,app,expected)==b,'TARGET_CHANGED')
                require(scope==_editor(win,b,bool(read_plan and 'caret_guard' in read_plan)),'CARET_CHANGED')
                next_frame=stable_frame(win,b,box)
                require(scope==_editor(win,b,bool(read_plan and 'caret_guard' in read_plan)),'CARET_CHANGED')
                return next_frame
            image,proof['caret_read']=select(image,read_plan,scope,fresh,lambda:check(win))
        if compare:
            proof.update(identity=digest((b,scope[0] if scope else None)),tick=win.tick64())
        return proof,image
    proof=ticket(win,b,image,activity,scope,at=at)
    remaining(win,proof)
    if editor:
        require(same_editor(b,scope,_editor(win,b,bool(read_plan and 'caret_guard' in read_plan))),'CARET_CHANGED')
        bind_editor(proof,image,scope)
    return proof,image


def _guard_digest(guard,*,semantic=False):
    from controls import click_spec
    click_spec(guard,semantic=semantic)
    return digest([guard[k] for k in ('role','point','box','name_is')])


def _cell_digest(options):
    import excel_cell
    return digest(excel_cell.validate(options))


def _caret_digest(guard):
    import caret_guard
    app,path=caret_guard.validate(guard,known=True)
    return digest([app,path,guard['offset']])


def _caret_anchor(scope):
    require(scope and caret_box(scope) and 1<=scope[1][2]<=4 and 5<=scope[1][3]<=160,
            'VISIBLE_INSERTION_POINT_REQUIRED')


def apply_once(win,proof,action,timeout=700,verify=None,*,handoff=None,click_guard=None,cell_guard=None,
               caret_request=None,drag_offer=None,finish_offer=None):
    """One input dispatch only. A verified result requires a separate semantic oracle."""
    require(type(proof) is dict and proof.pop('v',None)==1,'INVALID_TICKET')
    require('paint_repeat' not in proof,'PAINT_REPEAT_ONLY')
    require('paint_live' not in proof,'PAINT_DRAWING_ONLY')
    if 'empty_field' in proof or 'entry_digest' in proof:
        require(proof.get('app')=='scoped_window' and 'empty_field' in proof and proof.get('image') and
                'editor' not in proof and 'guard' not in proof and type(action) is dict and
                action.get('op')=='type' and proof.get('entry_digest')==digest(action) and
                all(x is None for x in (verify,handoff,click_guard,cell_guard,caret_request,drag_offer,finish_offer)),
                'CHECK_EMPTY_FIELD')
    elif proof.get('app')=='scoped_window':
        require(click_guard is not None and 'control_state' in proof and 'guard_hit' in proof
                and 'guard' in proof and 'image' in proof and handoff is None and verify is None,
                'GUARDED_CLICK_REQUIRED')
    if 'viewport_guard' in proof:
        require(proof.get('editor') and proof.get('guard_hit') and proof.get('app') in ('word','excel')
                and type(action) is dict and action.get('op')=='scroll' and
                all(x is None for x in (verify,handoff,click_guard,cell_guard,caret_request,drag_offer,finish_offer)),
                'CHECK_SCROLL_SURFACE')
    if finish_offer is not None:
        require(callable(finish_offer) and not any((handoff,drag_offer,verify,click_guard))
                and type(action) is dict and action.get('op')=='type' and
                ((cell_guard is not None and proof.get('app')=='excel') or
                 (caret_request is not None and proof.get('app') in ('word','notepad'))),
                'GUARDED_TYPE_REQUIRED')
    if 'finish_only' in proof:
        op='commit_cell' if proof.get('app')=='excel' else 'save'
        require(proof.get('app') in ('word','notepad','excel') and proof.get('editor')
                and type(action) is dict and action.get('op')==op and
                secrets.compare_digest(proof['finish_only'],digest([op,action.get('document')]))
                and (not handoff or op=='commit_cell'),'FINISH_ONLY_TICKET')
    if drag_offer is not None:
        require('drag_area' in proof and proof.get('app')=='paint' and not handoff and callable(drag_offer),
                'PAINT_DRAG_ONLY')
    if 'drag_area' in proof or (type(action) is dict and action.get('op')=='drag'):
        require('drag_area' in proof and drag.available(proof.get('app')) and not handoff and
                not verify and type(action) is dict and action.get('op')=='drag','DRAG_TICKET_REQUIRED')
        validate(action)
        drag.validate(action['path'],proof['drag_area'])
        require(secrets.compare_digest(digest(action['document']),proof['drag_document']),
                'DRAG_DOCUMENT_CHANGED')
    if proof.get('app') in LIBREOFFICE and type(action) is dict and action.get('op')=='click':
        require('guard' in proof and click_guard is not None,'GUARDED_CLICK_REQUIRED')
    if 'only_save' in proof:
        require(not handoff and proof.get('app')=='excel' and proof.get('editor') and
                type(action) is dict and action.get('op')=='save' and
                secrets.compare_digest(proof['only_save'],digest(action.get('document'))),
                'SAVE_ONLY_TICKET')
    if 'guard' in proof or click_guard is not None:
        require(click_guard is not None and 'guard' in proof and not handoff and
                secrets.compare_digest(_guard_digest(click_guard,semantic='control_state' in proof),proof['guard']) and
                action=={'op':'click','point':click_guard['point']},'GUARDED_CLICK_REQUIRED')
    if 'cell_guard' in proof or cell_guard is not None:
        require(cell_guard is not None and 'cell_guard' in proof and proof.get('editor') and not handoff
                and click_guard is None and proof.get('app')=='excel' and type(action) is dict and
                action.get('op')=='type' and secrets.compare_digest(_cell_digest(cell_guard),proof['cell_guard']),
                'GUARDED_CELL_REQUIRED')
    if 'caret_guard' in proof or caret_request is not None:
        require(caret_request is not None and 'caret_guard' in proof and proof.get('editor') and
                not handoff and click_guard is None and cell_guard is None and
                proof.get('app') in ('word','notepad') and type(action) is dict and action.get('op')=='type'
                and secrets.compare_digest(_caret_digest(caret_request),proof['caret_guard']),
                'GUARDED_CARET_REQUIRED')
    with win.exclusive():
        return _act(win,proof,action,timeout,verify,handoff,click_guard,cell_guard,caret_request,drag_offer,finish_offer)


def _preflight(win,proof,action,verify,baseline,click_guard=None,cell_guard=None,caret_request=None,*,return_image=False):
    def valid():
        check(win)
        remaining(win,proof)
        require(win.active()==proof['hwnd'],'FOREGROUND_CHANGED')
        require(win.activity()==baseline,'USER_ACTIVE')
    valid()
    b=exact_binding(win,proof['hwnd'],proof['app'],proof['title'])
    require(digest(b)==proof['window'],'TARGET_CHANGED')
    check_action(b,action)
    def verify_control():
        from controls import confirm_click
        phase('controls')
        hit=confirm_click(win,b,click_guard,**({'semantic':True} if 'control_state' in proof else {}))
        require(hit==proof['guard_hit'],'HIT_CHANGED')
        if 'control_state' in proof:
            from semantic_controls import confirm_state
            confirm_state(win,b,click_guard,proof['control_state'])
        phase('preflight')
        valid()
    if click_guard is not None:verify_control()
    if action['op']=='drag':
        drag.rectangle(proof['drag_area'],b)
        indicate(win,b,'drag',action['path'][0])
    else:indicate(win,b,'act',action.get('point'))
    scope=proof.get('editor')
    if action['op']=='navigate':
        require(scope and caret_box(scope) and 1<=scope[1][2]<=4 and scope[1][3]<=160,
                'NAVIGATION_CARET_REQUIRED')
    if b.target.app=='hwp' and action['op'] in ('type','save','navigate'):
        require(proof.get('hwpx_edit') is True,'HWPX_EDIT_REQUIRED')
        anchored_hwpx(scope)
    if scope:
        if 'viewport_guard' in proof:
            from desktop_seek import verify_wheel
            verify_wheel(win,b,scope,proof,action)
        else:require(action['op'] in ('save','commit_cell','type','navigate'),'EDITOR_ONLY')
        require(same_editor(b,scope,_editor(win,b,caret_request is not None or 'finish_only' in proof)),'CARET_CHANGED')
    if cell_guard is not None:
        import excel_cell
        phase('cell_check')
        excel_cell.verify(win,b,cell_guard)
        phase('preflight')
        valid()
    if caret_request is not None:
        import caret_guard
        _caret_anchor(scope)
        phase('caret_check')
        caret_guard.verify(win,b,caret_request)
        phase('preflight')
        valid()
    if 'document' in action:
        _,sha=named_target(win,b.target.app,action['document'],b.target.hwnd,action.get('folder'))
        require(sha==proof['title'],'TARGET_CHANGED')
    # A caret or Office status indicator can blink between observations.
    # A full-frame ticket requires exact equality. A named editor ticket covers
    # its full document surface except for the pinned, narrow insertion caret.
    def confirm_frame():
        # A Word caret can remain lit for a whole blink cycle. Keep checking
        # the same content, offset, window, activity and original deadline.
        word_review='finish_only' in proof and b.target.app=='word'
        word_scroll='viewport_guard' in proof and b.target.app=='word'
        semantic=click_guard is not None and 'control_state' in proof
        deadline=time.perf_counter()+(.46 if semantic else 1.2 if word_review else .72 if word_scroll else .75 if b.target.app=='hwp' else .48)
        refreshed=False
        previous_mismatch=None
        while True:
            valid()
            current=stable_frame(win,b,tuple(scope[0])) if 'viewport_guard' in proof else stable_frame(win,b)
            if scope:
                require(same_editor(b,scope,_editor(win,b,caret_request is not None or 'finish_only' in proof)),'CARET_CHANGED')
                if editor_hash(current,scope,b.target.app)!=proof['content']:
                    # Wait for the exact previously reviewed pixels. A late
                    # redraw must not silently change the approved selection.
                    if (b.target.app=='hwp' or 'finish_only' in proof or word_scroll) and time.perf_counter()<deadline:
                        # The caret in this app can be reported as a single
                        # pixel. Wait for an exact match, never widen the mask.
                        time.sleep(.03)
                        continue
                    raise ValueError('SCENE_CHANGED')
                return current
            latest=framehash(current)
            if latest==proof['image']:
                if refreshed:verify_control()
                return current
            if semantic and time.perf_counter()<deadline:
                # Two equal, different frames suggest the new scene has settled.
                # Return without dispatch so the planner can inspect it anew.
                if previous_mismatch==latest:raise ValueError('SCENE_CHANGED')
                previous_mismatch=latest
                # A ribbon or caret can repaint outside the control. Wait only for
                # the exact original pixels and repeat all semantic and hit checks.
                refreshed=True
                time.sleep(.018)
                continue
            if (b.target.app not in DOC_EXT or action['op'] not in ('save','commit_cell','type')
                    or time.perf_counter()>=deadline):
                raise ValueError('SCENE_CHANGED')
            time.sleep(.025)
    before=confirm_frame()
    if 'empty_field' in proof:
        from scene_field import verify_empty
        verify_empty(win,b,proof['empty_field'])
        valid()
    if (b.target.app in HANCOM or b.target.app in LIBREOFFICE) and action['op'] in MOUSE:
        # Some WPF controls are not drawn by PrintWindow. A stable black area
        # is not evidence that the real control beneath it is safe to click.
        x,y=action['point']
        require(0<=x<before.width and 0<=y<before.height,'OUTSIDE_CLIENT')
        patch=before.crop((max(0,x-10),max(0,y-10),min(before.width,x+11),min(before.height,y+11)))
        require(patch.getbbox() is not None,'UNRENDERED_TARGET')
    if verify is not None:
        require(verify(before) is False,'ALREADY_PRESENT_OR_AMBIGUOUS')
        confirm_frame()
    valid()
    if scope:
        require(same_editor(b,scope,_editor(win,b,caret_request is not None or 'finish_only' in proof)),'CARET_CHANGED')
    return (b,scope,before) if return_image else (b,scope)


def dispatch_reviewed(win,b,action,baseline,proof):
    """Send one preflighted gesture under the caller's exclusive lock."""
    check(win)
    control=getattr(win,'control',None)
    try:
        with during_dispatch(win,proof):
            phase('dispatch','unknown')
            count=win.dispatch(b,action,baseline)
        phase('verify','sent')
        if control:control.delivery='sent'
        return count
    except InputRace:
        phase('settle','not_sent')
        raise
    except Exception:
        if control:control.delivery='unknown'
        raise


def _act(win,proof,action,timeout,verify,handoff,click_guard=None,cell_guard=None,caret_request=None,drag_offer=None,finish_offer=None):
    validate(action)
    require(type(timeout) is int and 0<=timeout<=2000,'BAD_TIMEOUT')
    control=getattr(win,'control',None)
    deadline=time.monotonic()+5
    baseline=tuple(proof['activity'])
    caret_deadline=None
    while True:
        phase('preflight')
        try:
            b,scope=_preflight(win,proof,action,verify,baseline,click_guard,cell_guard,caret_request)
        except ValueError as exc:
            # Word may briefly remove or reposition the caret on modifier
            # release. Do not adopt the new position or replay a dispatch.
            # Only re-run the original preflight with the same activity token.
            if (control and proof['app']=='word' and proof.get('editor') and
                    str(exc)=='CARET_CHANGED' and control.rechecks and
                    tuple(proof['activity'])!=baseline):
                now=time.monotonic()
                if caret_deadline is None:
                    caret_deadline=min(now+.25,deadline)
                if now<caret_deadline:
                    check(win)
                    phase('settle')
                    control.stopped.wait(min(.04,caret_deadline-now))
                    continue
            # A semantic plan owns the whole pause budget. Drop this proof
            # and let it read a new layout, even for a pre-dispatch race.
            if 'empty_field' in proof or 'control_state' in proof or 'viewport_guard' in proof or not control or str(exc) not in ('USER_ACTIVE','FOREGROUND_CHANGED','GUI_BUSY'):
                raise
        else:
            try:
                count=dispatch_reviewed(win,b,action,baseline,proof)
                break
            except InputRace:
                if 'empty_field' in proof or 'control_state' in proof or 'viewport_guard' in proof:raise ValueError('USER_ACTIVE') from None
                if not control:raise
        # Only the known pre-dispatch branch can arrive here. A fresh frame must
        # still match the reviewed frame, process, editor, selection and caret.
        phase('settle')
        baseline=control.settle(proof['hwnd'],deadline)
    # Once dispatched, any error is an unknown outcome. Never send again.
    result={'dispatched':True,'events':count,'changed':False,'verified':False}
    if 'viewport_guard' in proof:
        # A just-sent wheel has no verified outcome yet. The viewport reader
        # observes a stable pair and independently proves text displacement.
        result.update(status='AWAITING_VIEWPORT',changed=None)
        return result,None
    dragging=action['op']=='drag'
    if dragging:
        result.update(vertices=len(action['path']),release_sent=True,drag_area_changed=None)
    if click_guard is not None:result['guarded_click']=True
    if cell_guard is not None:result['guarded_cell']=True
    if caret_request is not None:result['guarded_caret']=True
    deadline=time.perf_counter()+timeout/1000
    t=b.target
    navigation=(not scope and (t.app in ('powerpoint','sumatra','acrobat','hshow','hpdf') or
                t.app in LIBREOFFICE) and
                action['op'] in ('click','scroll') and verify is None)
    cell_transition=bool(scope and t.app=='excel' and action['op']=='commit_cell' and handoff)
    caret_transition=caret_request is not None
    if caret_transition:
        import caret_guard
        expected_offset=caret_request['offset']+len(action['text'].encode('utf-16le'))//2
        location={k:v for k,v in caret_request.items() if k!='offset'}
    first_activity=None
    candidate=None
    since=0.
    transition_limit=None
    while True:
        try:
            check(win)
            expected=t
            note_save=t.app=='notepad' and action['op']=='save'
            if (dragging and t.app=='paint') or (finish_offer and t.app=='notepad') or note_save:
                # Only after dispatch can an application prefix the exact
                # reviewed title with its unsaved marker.
                require(win.active()==t.hwnd,'FOREGROUND_CHANGED')
                label=win.caption(t.hwnd)
                current=hashlib.sha256(label.encode('utf-8')).hexdigest()
                if current!=t.title_digest:
                    markers=('*',) if t.app=='paint' else ('*','●','•')
                    if note_save:
                        require(document_title('notepad',action['document'],label) and any(
                            hashlib.sha256((m+gap+label).encode('utf-8')).hexdigest()==t.title_digest
                            for m in markers for gap in ('',' ')),'CHECK_DOCUMENT_TITLE')
                    else:
                        require(label.startswith(markers) and
                                hashlib.sha256(label[1:].lstrip(' ').encode('utf-8')).hexdigest()==t.title_digest,
                                'CHECK_DOCUMENT_TITLE')
                    expected=t._replace(title_digest=current)
            new=exact_binding(win,t.hwnd,t.app,expected.title_digest)
            if (new.target!=expected or new.process_start!=b.process_start or new.dpi!=b.dpi or
                    new.calculator_content!=b.calculator_content):
                raise ValueError('TARGET_CHANGED')
            if dragging:require(new.client==b.client,'TARGET_CHANGED')
            activity=win.activity() if handoff or caret_transition or drag_offer or finish_offer else None
            post_scope=_editor(win,new,caret_transition) if scope else None
            captured=stamp(win) if handoff or drag_offer or finish_offer else None
            after=stable_frame(win,new)
            if action['op']=='move' or dragging:
                _,x,y=win.activity()
                point=action['path'][-1] if dragging else action['point']
                result['pointer_at_target']=(x-t.bounds[0],y-t.bounds[1])==tuple(point)
            if scope and not same_editor(new,post_scope,_editor(win,new,caret_transition)):
                raise ValueError('FOCUS_CHANGED')
            if caret_transition:
                _caret_anchor(post_scope)
                result['offset_reached']=caret_guard.verify(win,new,location)==expected_offset
                if not same_editor(new,post_scope,_editor(win,new,caret_transition)):raise ValueError('FOCUS_CHANGED')
        except (ValueError,OSError) as err:
            name_transition=((finish_offer or action['op']=='save') and t.app=='notepad'
                             and str(err)=='Window title mismatch')
            if ((str(err) in ('GUI_BUSY','FOCUS_UNKNOWN','FOCUS_CHANGED') or name_transition) and win.active()==t.hwnd
                    and time.perf_counter()<deadline):
                if cell_transition or caret_transition or finish_offer:candidate=None
                time.sleep(.012)
                continue
            result['status']='CHECK_TARGET_AGAIN'
            result['reason']=str(err) if isinstance(err,ValueError) else 'WINDOW_UNAVAILABLE'
            result.pop('editor_box',None)
            result.pop('editor_caret',None)
            return result,None
        if dragging:
            # Toolbar and title changes outside the region do not count.
            # A brush preview inside it can still change the image.
            crop=rgb_digest(after,drag.rectangle(proof['drag_area'],new)).hex()
            area_changed=crop!=proof['drag_image']
            now=time.perf_counter()
            state=(crop,new,activity)
            if candidate!=state:
                candidate=state
                since=now
            settled=area_changed and now-since>=.06
            if settled or now>=deadline:
                observed=framehash(after)
                result.update(changed=observed!=proof['image'],drag_area_changed=area_changed,settled=settled,
                              status='CHECK_DRAG_RESULT' if settled else 'DRAG_UNCONFIRMED')
                if drag_offer and settled and result['pointer_at_target'] and new==b and activity==win.activity():
                    remaining(win,proof)
                    remaining(win,captured)
                    check(win)
                    next_proof={'v':1,'app':'paint','hwnd':t.hwnd,'title':t.title_digest,
                                'window':proof['window'],'image':observed,'activity':list(activity),
                                'drag_area':list(proof['drag_area']),'drag_document':proof['drag_document'],
                                'drag_image':crop,**captured}
                    drag_offer(next_proof)
                    result.update(next_action='drag',drag_area=list(proof['drag_area']))
                return result,after
            time.sleep(.02)
            continue
        observed=None if scope else framehash(after)
        changed=observed!=proof['image'] if not scope else False
        if navigation:
            # A thumbnail can update before the actual slide or page. Require
            # a matching pair over an interval. Never synthesize another input.
            now=time.perf_counter()
            if not changed:
                candidate=None
            elif candidate!=(observed,new):
                candidate=(observed,new)
                since=now
                if transition_limit is None:transition_limit=min(now+.45,deadline)
            if transition_limit is not None:
                result['settled']=bool(changed and now-since>=.075)
                if not result['settled']:
                    if now>=transition_limit:
                        result.update(status='CHECK_TRANSITION',changed=changed)
                        return result,after
                    time.sleep(min(.035,transition_limit-now))
                    continue
        if scope:
            changed=(not same_editor(new,scope,post_scope) or
                     editor_hash(after,scope,new.target.app)!=proof['content'])
            result['editor_box']=post_scope[0]
            result['editor_caret']=caret_box(post_scope)
            if cell_transition or caret_transition or finish_offer:
                # The insertion point can advance before the last glyph is
                # painted. A selection border may move. Never replay a key.
                if first_activity is None:first_activity=activity
                field='grid_frames' if cell_transition or cell_guard else 'caret_frames'
                result[field]=result.get(field,0)+1
                result['settled']=False
                if activity!=first_activity or win.activity()!=activity:
                    result.update(status='CHECK_TRANSITION',changed=changed,handoff_stopped='USER_ACTIVE')
                    return result,after
                now=time.perf_counter()
                eligible=changed and scope[0]==post_scope[0] and (
                    new.focus_class=='excel7' if cell_transition else
                    new.focus_class=='excel6' if cell_guard else
                    result['offset_reached'])
                if eligible:
                    if cell_transition:
                        state=(new,post_scope,rgb_digest(after,tuple(post_scope[0])))
                    else:
                        state=(new,post_scope,editor_hash(after,post_scope,new.target.app))
                    if candidate!=state:
                        candidate=state
                        since=now
                    elif now-since>=.075:
                        result['settled']=True
                else:candidate=None
                if now>=deadline or result[field]>=20:
                    result.update(status='CHECK_TRANSITION',settled=False,changed=changed,
                                  handoff_stopped='GRID_NOT_SETTLED' if cell_transition else 'CARET_NOT_SETTLED')
                    return result,after
                if not result['settled']:
                    time.sleep(min(.025,deadline-now))
                    continue
                if finish_offer:
                    require(new.client==b.client and win.activity()==activity,'USER_ACTIVE')
                    remaining(win,proof)
                    remaining(win,captured)
                    check(win)
                    op='commit_cell' if cell_guard else 'save'
                    document=(cell_guard or caret_request)['document']
                    new_proof=ticket(win,new,after,activity,post_scope,at=captured)
                    new_proof['finish_only']=digest([op,document])
                    finish_offer(bind_editor(new_proof,after,post_scope))
                    result.update(changed=True,status='REVIEW_TYPED_TEXT',next_action=op)
                    return result,after
            if action['op']=='navigate':
                # A moving caret can be observed, but a key delivery alone
                # cannot prove that it arrived at the requested semantic place.
                moved=bool(result['editor_caret'] and scope[0]==post_scope[0] and
                           scope[1][:2]!=post_scope[1][:2] and not same_editor(new,scope,post_scope))
                if moved or time.perf_counter()>=deadline:
                    result.update(caret_moved=moved,changed=changed,status='CHECK_NAVIGATION')
                    return result,after
                time.sleep(.028)
                continue
        def offer():
            # Never issue a fresh action from a result interrupted by a long pause.
            try:
                remaining(win,proof)
                remaining(win,captured)
            except ValueError as exc:
                result['handoff_stopped']=str(exc)
                return
            new_proof=ticket(win,new,after,activity,post_scope,at=captured)
            if proof.get('hwpx_edit'):
                try:anchored_hwpx(post_scope)
                except ValueError:
                    result['reason']='HWP_CARET_REQUIRED'
                    return
                new_proof['hwpx_edit']=True
            handoff(bind_editor(new_proof,after,post_scope) if scope else new_proof)
        if changed and verify is None:
            result.update(changed=True,status='CHECK_RESULT')
            if handoff and win.activity()==activity:
                offer()
            return result,after
        if changed and verify is not None and verify(after) is True:
            result.update(changed=True,verified=True,status='EXPECTED_TEXT_OBSERVED')
            if handoff and win.activity()==activity:
                offer()
            return result,after
        if time.perf_counter()>=deadline or action['op'] in ('move','save'):
            result.update(changed=changed,status='NO_CONFIRMED_CHANGE')
            return result,after
        time.sleep(.012)


def store_dir():
    base=Path(os.environ['LOCALAPPDATA'])/'JarvisIO'/'pending-v8'
    base.mkdir(mode=0o700,parents=True,exist_ok=True)
    for p in (base,base.parent):
        require(not p.is_symlink() and not getattr(p,'is_junction',lambda:False)(),'INVALID_STORE')
    return base


def save_proof(proof):
    root=store_dir()
    for old in root.iterdir():
        if re.fullmatch('[0-9a-f]{32}[.](json|claim)',old.name) and not old.is_symlink():
            try:
                if old.is_file() and time.time()-old.stat().st_mtime>90:
                    old.unlink()
            except OSError:
                pass
    key=secrets.token_hex(16)
    # Only a digest, window metadata and timestamps are persisted. Expire on use.
    path=root/(key+'.json')
    data=json.dumps(proof,ensure_ascii=True).encode()
    with path.open('xb') as f:
        f.write(data)
    return key


def consume(key):
    require(type(key) is str and re.fullmatch('[a-f0-9]{32}',key),'INVALID_TICKET')
    path=store_dir()/(key+'.json')
    claim=path.with_suffix('.claim')
    try:
        with claim.open('xb'):
            pass
    except (FileExistsError,PermissionError):
        raise ValueError('EXPIRED_OR_USED') from None
    try:
        try:
            info=path.lstat()
        except FileNotFoundError:
            raise ValueError('EXPIRED_OR_USED') from None
        require(stat.S_ISREG(info.st_mode) and info.st_size<=2048,'INVALID_TICKET')
        content=path.read_bytes()
        path.unlink()
        return json.loads(content,object_pairs_hook=no_duplicates)
    finally:
        claim.unlink(missing_ok=True)


def details(image,plan):
    if image is None:
        return {}
    out={'size':list(image.size)}
    box=region(image.size,plan.get('crop'))
    if 'expect_digit' in plan:
        from numerals import digit
        seen=digit(image,plan['crop'])
        out['verified']=seen==plan['expect_digit']
        if seen is None:
            out['reason']='INCONCLUSIVE_DIGIT'
    if plan.get('ocr'):
        lines=read(image,plan.get('crop'),plan.get('lang'),plan.get('scale',1))
        if 'expect' in plan:
            try:
                out['box']=unique(lines,plan['expect'])
                out['verified']=True
            except ValueError as e:
                out.update(verified=False,reason=str(e))
        else:
            out['lines']=lines[:80]
            out['truncated']=len(lines)>80
    if plan.get('preview'):
        data=io.BytesIO()
        preview=image if box==(0,0,*image.size) else image.crop(box)
        preview.save(data,format='PNG',compress_level=2)
        out['png']=base64.b64encode(data.getvalue()).decode('ascii')
    return out


def parse(plan,execute):
    require(type(plan) is dict,'INVALID_REQUEST')
    if plan.get('op')=='locate':
        app=plan.get('app')
        require(not execute and type(app) is str and app in APPS,'SPECIFY_APP')
        allowed={'op','app'}
        if app!='calculator':allowed.add('document')
        if app in HANCOM:allowed.add('folder')
        require(set(plan)==allowed,'EXACT_LOOKUP_REQUIRED')
        folder_name(app,plan.get('folder'))
        if app!='calculator':document_name(app,plan['document'])
        return
    keys={'op','preview','crop','expect','ocr','scale','lang','expect_digit','click_guard','cell_guard','caret_guard'}
    if 'caret_guard' in plan:
        import caret_guard
        spec=plan['caret_guard']
        app,_=caret_guard.validate(spec,known=execute)
        require(plan.get('preview') is True and not set(plan).intersection(
                ('crop','ocr','lang','expect','scale','expect_digit','controls','regions','masks',
                 'click_guard','cell_guard','wait_for_caret_ms')),'CARET_REQUIRES_EDITOR_REVIEW')
        if execute:
            require(type(plan.get('action')) is dict and plan['action'].get('op')=='type',
                    'GUARDED_CARET_REQUIRED')
        else:
            require(plan.get('app')==app and plan.get('editor_only') is True and 'hwnd' in plan and
                    plan.get('document')==spec['document'],'CARET_REQUIRES_EDITOR_REVIEW')
    if 'cell_guard' in plan:
        guard=plan['cell_guard']
        _cell_digest(guard)
        require(plan.get('preview') is True and not set(plan).intersection(
                ('crop','ocr','lang','expect','scale','expect_digit','controls','regions','masks','click_guard')),
                'CELL_REQUIRES_EDITOR_REVIEW')
        if execute:
            require(type(plan.get('action')) is dict and plan['action'].get('op')=='type',
                    'GUARDED_CELL_REQUIRED')
        else:
            require(plan.get('app')=='excel' and plan.get('editor_only') is True and 'hwnd' in plan and
                    plan.get('document')==guard['document'],'CELL_REQUIRES_EDITOR_REVIEW')
    if 'click_guard' in plan:
        _guard_digest(plan['click_guard'])
        require(plan.get('preview') is True and not set(plan).intersection(
                ('crop','ocr','lang','expect','scale','expect_digit','editor_only','controls','regions','masks')),
                'GUARD_REQUIRES_FULL_PREVIEW')
        if execute:
            require(plan.get('action')==dict(op='click',point=plan['click_guard']['point']),
                    'GUARDED_CLICK_REQUIRED')
        else:
            app=plan.get('app')
            require(type(app) is str and app in PROFILES and 'click' in PROFILES[app].actions and
                    'hwnd' in plan and (app=='calculator' or 'document' in plan) and
                    plan.get('prepare') is True,'GUARD_REQUIRES_NAMED_TARGET')
    for k in ('preview','ocr'):
        if k in plan:
            require(type(plan[k]) is bool,'BAD_ARGUMENT')
    if 'expect' in plan:
        require(plan.get('ocr') and type(plan['expect']) is str and plan['expect'].strip(),'EXPECTED_TEXT_REQUIRED')
    if 'expect_digit' in plan:
        require(not plan.get('ocr') and plan.get('crop') and
                type(plan['expect_digit']) is str and re.fullmatch('[0-9]',plan['expect_digit']),
                'DIGIT_REGION_REQUIRED')
    if 'scale' in plan or 'lang' in plan:
        require(plan.get('ocr') and type(plan.get('scale',1)) is int and 1<=plan.get('scale',1)<=3 and
                re.fullmatch(r'[a-zA-Z0-9-]{2,35}',plan.get('lang','ko')),'BAD_OCR_OPTIONS')
    if 'crop' in plan:
        require(isinstance(plan['crop'],list),'BAD_REGION')
        region((65536,65536),plan['crop'])
    if plan.get('op')=='view':
        if plan.get('app')=='vscode':
            require('controls' in plan and 'hwnd' in plan and 'document' in plan,'CONTROL_PROBE_ONLY')
        if 'drag_area' in plan:
            keys.add('drag_area')
            require(type(plan.get('app')) is str and drag.available(plan['app']) and
                    set(plan)<={'op','app','hwnd','document','preview','prepare','drag_area','wait_for_target_ms'}
                    and 'hwnd' in plan and 'document' in plan and plan.get('prepare') is True
                    and plan.get('preview') is True,'DRAG_REQUIRES_FULL_PREVIEW')
            drag.rectangle(plan['drag_area'])
        if plan.get('app')=='paint' and plan.get('document') in drag.UNTITLED:
            require('hwnd' in plan,'EXACT_WINDOW_REQUIRED')
        keys.update({'app','hwnd','title_sha256','prepare','document','folder','editor_only','wait_for_target_ms',
                     'regions','masks','wait_for_caret_ms','controls'})
        batch='regions' in plan
        controls='controls' in plan
        if controls:
            from controls import validate as validate_controls
            require('hwnd' in plan and (plan.get('app')=='calculator' or 'document' in plan) and
                    set(plan)<={'op','app','document','folder','hwnd','controls','wait_for_target_ms'},
                    'CONTROLS_READ_ONLY')
            validate_controls(plan['controls'])
        if batch:
            from visual import validate as validate_regions
            require(not plan.get('prepare') and not set(plan).intersection(
                ('preview','crop','ocr','expect','expect_digit','lang','scale')),'REGIONS_READ_ONLY')
            validate_regions({k:plan[k] for k in ('regions','masks') if k in plan})
        else:
            require('masks' not in plan,'REGIONS_REQUIRED')
        editor=plan.get('editor_only',False)
        require(type(editor) is bool and (not editor or ('document' in plan and
                 not plan.get('crop') and (batch or plan.get('preview') is True))),'EDITOR_REQUIRES_NAMED_DOCUMENT')
        require(not execute and type(plan.get('app')) is str and plan.get('app') in APPS,'SPECIFY_APP')
        if plan['app'] in LIBREOFFICE:
            require('document' in plan and 'hwnd' in plan,'EXACT_WINDOW_REQUIRED')
        require(not editor or plan['app'] in EDITORS,'EDITOR_UNAVAILABLE_FOR_APP')
        require(type(plan.get('prepare',False)) is bool,'BAD_PREPARE')
        if 'wait_for_caret_ms' in plan:
            limit=plan['wait_for_caret_ms']
            require(editor and not plan.get('prepare') and plan['app'] in ('hwp','word','notepad')
                    and 'hwnd' in plan and type(limit) is int and 80<=limit<=1200,'CARET_READ_ONLY')
        require(type(plan.get('hwnd',1)) is int and plan.get('hwnd',1)>0,'BAD_HANDLE')
        if 'wait_for_target_ms' in plan:
            delay=plan['wait_for_target_ms']
            require('document' in plan and 'hwnd' in plan and plan['hwnd']<=0xffffffff
                    and type(delay) is int and 1<=delay<=4000,'WAIT_REQUIRES_EXACT_TARGET')
        if 'document' in plan:
            require('title_sha256' not in plan,'CONFLICTING_TARGET')
            document_name(plan['app'],plan['document'])
            if plan['app'] not in HANCOM:require('folder' not in plan,'UNEXPECTED_FOLDER')
            folder_name(plan['app'],plan.get('folder'))
        elif plan.get('app')!='calculator' or 'title_sha256' in plan:
            require(type(plan.get('title_sha256')) is str and
                    re.fullmatch('[a-f0-9]{64}',plan['title_sha256']),'TITLE_REQUIRED')
        if 'document' not in plan:require('folder' not in plan,'UNEXPECTED_FOLDER')
        require(controls or batch or plan.get('preview') or plan.get('ocr') or 'expect_digit' in plan,
                'OBSERVATION_REQUIRED')
        if plan.get('prepare'):
            if editor and plan['app'] in HANCOM:
                require(plan['app']=='hwp' and plan['document'].lower().endswith('.hwpx'),
                        'HWPX_EDIT_REQUIRED')
            require(plan['app'] in ('word','excel','notepad','calculator') or 'document' in plan,
                    'NAMED_ACTION_REQUIRED')
            require(plan.get('preview') and not plan.get('crop'),'FULL_TARGET_REVIEW_REQUIRED')
    elif plan.get('op')=='act':
        keys.update({'ticket','action','prepare_drag','prepare_finish'})
        require(execute,'EXECUTE_REQUIRED')
        require(plan.get('preview') or 'expect' in plan or 'expect_digit' in plan,'RESULT_CHECK_REQUIRED')
        validate(plan.get('action'))
        if 'prepare_finish' in plan:
            require(plan['prepare_finish'] is True and plan['action']['op']=='type' and
                    ('cell_guard' in plan or 'caret_guard' in plan) and 'prepare_drag' not in plan,
                    'GUARDED_TYPE_REQUIRED')
        if 'prepare_drag' in plan:
            require(type(plan['prepare_drag']) is bool and plan['action']['op']=='drag','PAINT_DRAG_ONLY')
        if plan['action']['op']=='drag':
            require(plan.get('preview') is True and set(plan)<={'op','preview','action','ticket','prepare_drag'},
                    'DRAG_REQUIRES_FULL_PREVIEW')
    else:
        raise ValueError('INVALID_REQUEST')
    require(set(plan)<=keys,'UNEXPECTED_FIELDS')


def await_target(win,hwnd,timeout_ms):
    """Wait for an already identified document to be in front. Do not activate it."""
    start=time.monotonic()
    deadline=start+timeout_ms/1000
    arrived=False
    while True:
        check(win)
        require(win.valid(hwnd),'TARGET_GONE')
        front=win.active()
        now=time.monotonic()
        require(now<=deadline,'USER_ACTIVE' if arrived else 'TARGET_NOT_FOREGROUND')
        if front==hwnd:
            arrived=True
            if win.observation_ready():
                return round((now-start)*1000,3)
        elif arrived:
            raise ValueError('FOREGROUND_CHANGED')
        time.sleep(min(.025,deadline-now))


def view_plan(win,plan,*,comparison=None,change_wait=None):
    if 'expect_digit' in plan:
        require(plan['app']=='calculator','DIGITS_REQUIRE_CALCULATOR')
    hwnd,title=plan.get('hwnd'),plan.get('title_sha256')
    if 'wait_for_target_ms' in plan:phase('wait_target')
    waited=await_target(win,hwnd,plan['wait_for_target_ms']) if 'wait_for_target_ms' in plan else None
    phase('target')
    if 'document' in plan:
        hwnd,title=named_target(win,plan['app'],plan['document'],hwnd,plan.get('folder'))
    if 'controls' in plan:
        from controls import inspect
        require(comparison is None and not plan.get('prepare'),'CONTROLS_READ_ONLY')
        binding=exact_binding(win,hwnd,plan['app'],title)
        phase('controls')
        result=inspect(win,binding,plan['controls'])
        if waited is not None:result['waited_ms']=waited
        return {},result
    editor=plan.get('editor_only',False)
    proof,image=observe(win,plan['app'],title,hwnd,prepare=plan.get('prepare',False),
                        editor=editor,read_plan=plan,compare=comparison)
    if 'drag_area' in plan:
        binding=exact_binding(win,hwnd,plan['app'],title)
        require(digest(binding)==proof['window'],'TARGET_CHANGED')
        area=list(plan['drag_area'])
        box=drag.rectangle(area,binding)
        proof.update(drag_area=area,drag_document=digest(plan['document']),
                     drag_image=rgb_digest(image,box).hex())
        require(tuple(proof['activity'])==win.activity(),'USER_ACTIVE')
        remaining(win,proof)
    if 'click_guard' in plan:
        from controls import confirm_click
        phase('controls')
        binding=exact_binding(win,hwnd,plan['app'],proof['title'])
        require(digest(binding)==proof['window'],'TARGET_CHANGED')
        hit=confirm_click(win,binding,plan['click_guard'])
        require(tuple(proof['activity'])==win.activity(),'USER_ACTIVE')
        remaining(win,proof)
        proof['guard']=_guard_digest(plan['click_guard'])
        proof['guard_hit']=hit
    if 'cell_guard' in plan:
        import excel_cell
        phase('cell_check')
        binding=exact_binding(win,hwnd,plan['app'],title)
        require(same_editor(binding,proof['editor'],_editor(win,binding,'caret_guard' in plan)),'CARET_CHANGED')
        if plan.get('prepare'):require(digest(binding)==proof['window'],'TARGET_CHANGED')
        excel_cell.verify(win,binding,plan['cell_guard'])
        if plan.get('prepare'):
            require(tuple(proof['activity'])==win.activity(),'USER_ACTIVE')
            remaining(win,proof)
            proof['cell_guard']=_cell_digest(plan['cell_guard'])
    if 'caret_guard' in plan:
        import caret_guard
        phase('caret_check')
        _caret_anchor(proof['editor'])
        binding=exact_binding(win,hwnd,plan['app'],title)
        require(same_editor(binding,proof['editor'],_editor(win,binding,'caret_guard' in plan)),'CARET_CHANGED')
        if plan.get('prepare'):require(digest(binding)==proof['window'],'TARGET_CHANGED')
        offset=caret_guard.verify(win,binding,plan['caret_guard'])
        require(same_editor(binding,proof['editor'],_editor(win,binding,'caret_guard' in plan)),'CARET_CHANGED')
        if plan.get('prepare'):
            require(tuple(proof['activity'])==win.activity(),'USER_ACTIVE')
            remaining(win,proof)
            proof['caret_guard']=_caret_digest(plan['caret_guard']|dict(offset=offset))
    phase('analyze')
    if editor:
        if plan['app']=='hwp' and plan.get('prepare'):
            anchored_hwpx(proof['editor'])
            proof.update(hwpx_edit=True)
        box=proof['editor'][0]
        image=image.viewport(box) if isinstance(image,WindowSlice) else image.crop(box)
    if 'regions' in plan:
        from visual import analyze
        options={k:plan[k] for k in ('regions','masks') if k in plan}
        if comparison is None:
            result=analyze(image,options,check=lambda:check(win))
        elif change_wait is not None:
            phase('change_wait')
            def refresh():
                check(win)
                require(win.active()==hwnd,'FOREGROUND_CHANGED')
                b=exact_binding(win,hwnd,plan['app'],title)
                scope=win.editor(b) if editor else None
                identity=digest((b,scope[0] if scope else None))
                require(identity==proof['identity'],'COMPARISON_TARGET_CHANGED')
                comparison.check_target(identity,win.tick64())
                frame=stable_frame(win,b,selected_box(b,scope,plan))
                if editor:
                    require(same_editor(b,scope,win.editor(b)),'CARET_CHANGED')
                    frame=frame.viewport(scope[0]) if isinstance(frame,WindowSlice) else frame.crop(scope[0])
                check(win)
                return frame,identity,win.tick64()
            result=comparison.wait(image,options,proof['identity'],proof['tick'],lambda:check(win),refresh,change_wait)
        else:
            result=comparison.analyze(image,options,proof['identity'],proof['tick'],lambda:check(win))
    else:
        result=details(image,plan)
    if waited is not None:
        result['waited_ms']=waited
    if 'click_guard' in plan:result['guarded_click']=True
    if 'drag_area' in plan:result['drag_area']=list(plan['drag_area'])
    if 'cell_guard' in plan:result['guarded_cell']=True
    if 'caret_guard' in plan:result.update(guarded_caret=True,offset=offset)
    if editor:
        result['editor_only']=True
        if 'caret_read' in proof:result['caret_read']=proof['caret_read']
        if 'regions' not in plan and plan.get('preview'):
            result['editor_caret']=caret_box(proof['editor'])
    if plan['app'] in HANCOM:
        result['render_note']='Document surface only. Some application controls may be absent.'
    return proof,result


def act_plan(win,proof,plan,handoff=None):
    if 'expect_digit' in plan:
        require(proof['app']=='calculator','DIGITS_REQUIRE_CALCULATOR')
    if 'editor' in proof:
        require(plan.get('preview') and not any(k in plan for k in ('crop','expect','expect_digit','ocr')),
                'REVIEW_EDITOR_RESULT')
    def verify(image):
        result=details(image,{**plan,'preview':False})
        return None if result.get('reason') in ('AMBIGUOUS_TEXT','INCONCLUSIVE_DIGIT') else result.get('verified')
    expect='expect' in plan or 'expect_digit' in plan
    preparing_drag=plan.get('prepare_drag',False)
    finishing=plan.get('prepare_finish',False)
    require(not (preparing_drag or finishing) or handoff is not None,'HANDOFF_REQUIRED')
    outcome,image=apply_once(win,proof,plan['action'],timeout=1200,
                             verify=verify if expect else None,handoff=None if preparing_drag or finishing else handoff,
                             finish_offer=handoff if finishing else None,
                             drag_offer=handoff if preparing_drag else None,click_guard=plan.get('click_guard'),
                             cell_guard=plan.get('cell_guard'),caret_request=plan.get('caret_guard'))
    phase('analyze')
    if 'editor' in proof and image is not None:
        require('editor_box' in outcome,'EDITOR_NOT_CONFIRMED')
        image=image.crop(outcome.pop('editor_box'))
        outcome['editor_only']=True
    display={k:v for k,v in plan.items() if k not in ('ocr','expect','expect_digit')} if expect else plan
    outcome.update(details(image,display))
    if plan['action']['op']=='save':
        outcome['status']='SAVE_SENT_CHECK_FILE'
        outcome['verified']=False
    return outcome


def main():
    p=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    p.add_argument('--execute',action='store_true',help='Consume one reviewed ticket. Reads JSON on stdin.')
    group=p.add_mutually_exclusive_group()
    group.add_argument('--image-out',help='New local PNG path for an explicitly requested preview.')
    group.add_argument('--inline',action='store_true',help='Return base64 to an image-aware local caller.')
    require(sys.argv.count('--execute')<=1 and sys.argv.count('--inline')<=1 and
            sum(a.split('=',1)[0]=='--image-out' for a in sys.argv)<=1,'DUPLICATE_ARGUMENT')
    args=p.parse_args()
    data=sys.stdin.buffer.read(16385)
    require(len(data)<=16384,'REQUEST_TOO_LARGE')
    plan=json.loads(data.decode('utf-8-sig'),object_pairs_hook=no_duplicates)
    parse(plan,args.execute)
    if 'regions' in plan:
        needs_inline=any(area.get('preview') for area in plan['regions'])
        require(not args.image_out and args.inline==needs_inline,'REGION_PREVIEWS_REQUIRE_INLINE')
    else:
        require(bool(args.image_out or args.inline)==plan.get('preview',False),'SELECT_PREVIEW_DESTINATION')
    out=output_path(args.image_out) if args.image_out else None
    start=time.perf_counter()
    win=Desktop()
    control=getattr(win,'control',None)
    try:
        with active_request(win):
            run_cli(win,args,plan,out,start)
    finally:
        if control:
            control.close()


def run_cli(win,args,plan,out,start):
    if plan['op']=='locate':
        result=locate(win,plan)
        result['ms']=round((time.perf_counter()-start)*1000,3)
        if getattr(win,'control',None):win.control.finish()
        print(json.dumps(result,ensure_ascii=True))
        return
    if plan.get('ocr'):
        from local_ocr import engine
        engine(plan.get('lang'))
    next_drag=[]
    if args.execute:
        proof=consume(plan['ticket'])
        outcome=act_plan(win,proof,plan,next_drag.append if plan.get('prepare_drag') or plan.get('prepare_finish') else None)
    else:
        proof,outcome=view_plan(win,plan)
    check(win)
    if out and 'png' in outcome:
        with out.open('xb') as file:
            file.write(base64.b64decode(outcome.pop('png'),validate=True))
        outcome['image_written']=True
    check(win)
    if next_drag:proof=next_drag[0]
    if next_drag or (not args.execute and plan.get('prepare')):
        left=remaining(win,proof)
        outcome.update(ticket=save_proof(proof),ttl_ms=left)
    control=getattr(win,'control',None)
    if control:
        outcome['rechecks']=control.rechecks
        control.finish()
    outcome['ms']=round((time.perf_counter()-start)*1000,3)
    print(json.dumps(outcome,ensure_ascii=True))


if __name__=='__main__':
    timer=threading.Timer(10,os._exit,args=(124,))
    timer.daemon=True
    timer.start()
    try:
        main()
    except Exception as e:
        msg=str(e)
        if len(msg)>110 or not re.fullmatch(r'[a-zA-Z0-9 _./;:-]+',msg):
            msg=type(e).__name__
        print(json.dumps({'error':msg,'retry':False}),file=sys.stderr)
        sys.exit(1)
    finally:
        timer.cancel()

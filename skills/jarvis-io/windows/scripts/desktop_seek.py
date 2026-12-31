"""Find a phrase in one approved document viewport with a bounded physical mouse wheel."""
from __future__ import annotations
from dataclasses import dataclass
from hashlib import sha256
import re
import secrets
import time

from control_model import label
from controls import _contains,_hit
from desktop_control import owner,safe_code,select_binding
from control_return import ReturnGate,TRANSIENT,wait_for_return
from freshness import remaining,stamp
from viewport_words import agree,canonical,decode_pair,locate,markers,movement,padded,row_count
from window_frame import require
import native

EDITORS={'word':'_wwg','excel':'excel7'}


def parse(args):
    fields={'app','document','hwnd','text','direction'}
    require(type(args) is dict and fields<=args.keys()<=fields|{'max_scrolls','wheel_steps','lang','preview','within','return_wait_ms'},
            'CHECK_VIEWPORT_REQUEST')
    app=args['app']
    require(type(app) is str and app in EDITORS,'DOCUMENT_VIEW_UNAVAILABLE')
    target=dict(app=app,document=args['document'])
    native.parse(dict(op='locate',**target),False)
    require(type(args['hwnd']) is int and 0<args['hwnd']<=0xffffffff,'EXACT_DOCUMENT_REQUIRED')
    label(args['text'])
    require(2<=len(canonical(args['text']))<=96,'CHECK_VIEWPORT_TEXT')
    require(args['direction'] in ('up','down'),'CHECK_SCROLL_DIRECTION')
    count=args.get('max_scrolls',4)
    delay=args.get('return_wait_ms',2000)
    require(type(delay) is int and 0<=delay<=3000,'CHECK_RETURN_WAIT')
    wheel=args.get('wheel_steps',1)
    require(type(wheel) is int and wheel in (1,2),'CHECK_WHEEL_SIZE')
    require(type(count) is int and 1<=count<=8 and type(args.get('preview',False)) is bool,
            'CHECK_SCROLL_LIMIT')
    if 'lang' in args:
        require(type(args['lang']) is str and re.fullmatch('[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8}){0,2}',args['lang']),
                'BAD_OCR_LANG')
    if 'within' in args:
        box=args['within']
        require(type(box) is list and len(box)==4 and all(type(v) is int and 0<=v<=65536 for v in box)
                and box[2]>=100 and box[3]>=120,'BAD_REGION')
    return target


def viewport(win,b,within):
    t=b.target
    require(t.app in EDITORS and b.focus_class==EDITORS[t.app] and b.focus!=t.hwnd,
            'OFFICE_EDITOR_REQUIRED')
    x,y,_,_=t.bounds
    cl,ct,cr,cb=b.client
    (l,u,r,d),caret=win.editor(b)
    gap=max(12,round(18*b.dpi/96))
    rect=(max(l,cl-x)+gap,max(u,ct-y)+gap,min(r,cr-x)-gap,min(d,cb-y)-gap)
    if within is not None:
        a,v,w,h=within
        selected=a,v,a+w,v+h
        require(_contains(rect,selected),'OUTSIDE_EDITOR')
        rect=selected
    l,u,r,d=rect
    require(100<=r-l<=7200 and 120<=d-u<=5000 and (r-l)*(d-u)<=10000000,
            'CHECK_DOCUMENT_VIEW')
    px,py=(l+r)//2,(u+d)//2
    child=_hit(win,b,x+px,y+py)
    require(child==b.focus and win.visible(child) and win.enabled(child) and
            win.owner(child)[0]==t.pid,'CHECK_SCROLL_SURFACE')
    return rect,caret


def verify_wheel(win,b,scope,proof,action):
    require(b.target.app in EDITORS and b.focus_class==EDITORS[b.target.app] and
            b.focus==proof.get('guard_hit') and action.get('op')=='scroll' and
            type(action.get('steps')) is int and 1<=abs(action['steps'])<=2,'CHECK_SCROLL_SURFACE')
    x,y=action['point']
    rect,_=viewport(win,b,None)
    require(rect[0]<=x<rect[2] and rect[1]<=y<rect[3] and
            _hit(win,b,b.target.bounds[0]+x,b.target.bounds[1]+y)==b.focus and
            proof['viewport_guard']==native.digest([b.focus,scope,action]),'CHECK_SCROLL_SURFACE')


@dataclass
class Scene:
    digest:str
    rows:dict
    box:tuple|None=None
    image:object=None
    activity:object=None
    frame:object=None
    proof:dict|None=None


@dataclass(frozen=True)
class Review:
    digest:str
    raw:str
    caret:tuple


def starting_scene(driver,gate,review,pause):
    """Accommodate a blinking cursor only through exact pixel matches.
    Keep fingerprints across review, never a document bitmap or an input ticket.
    """
    current=gate.read('start',full=True)
    expected=review.digest if isinstance(review,Review) else review
    if current.digest==expected:return current,'editor'
    require(isinstance(review,Review) and driver.binding.target.app=='word','VIEW_CHANGED')
    for attempt in range(3):
        if current.digest==expected:return current,'editor'
        if native.framehash(current.frame)==review.raw:return current,'pixels'
        if review.caret:
            x,y,w,h=review.caret
            x-=driver.area[0]
            y-=driver.area[1]
            bounds=(0,0,*current.frame.size)
            if w==1 and 5<=h<=160 and _contains(bounds,(x,y,x+w,y+h)):
                digest=native.editor_hash(current.frame,[bounds,[x,y,w,h]],'word')
                if digest==expected:return current,'reviewed_caret'
        if attempt<2:
            require(current.activity==driver.win.activity(),'USER_ACTIVE')
            pause(.05)
            fresh=gate.read('start',full=True)
            require(fresh.activity==current.activity,'USER_ACTIVE')
            current=fresh
    raise ValueError('VIEW_CHANGED')


def same_observation(driver,first,current,history):
    """A redraw may justify a fresh plan, never the use of the failed ticket."""
    if current.activity!=first.activity or current.box or first.box:return False
    if current.digest==first.digest:return True
    if first.frame is None or current.frame is None or first.frame.size!=current.frame.size:return False
    from PIL import ImageChops
    delta=ImageChops.difference(first.frame,current.frame).getbbox()
    if not delta:return True
    caret=getattr(driver,'origin_caret',None)
    if not caret or driver.binding.target.app!='word' or not history:return False
    if any(not row['verified'] for row in history):return False
    x,y,width,height=caret
    # Word may still report the last pre-scroll caret while the actual cursor
    # blinks at the top edge. Only the measured text displacement can explain it.
    if width!=1 or not 5<=height<=160 or delta[2]-delta[0]!=1:return False
    movement=sum(row['shift_px'] for row in history)
    predicted=y-driver.area[1]+(movement if driver.direction=='up' else -movement)
    if delta[0]!=x-driver.area[0] or not (predicted-13<=delta[1]<delta[3]<=predicted+height+13):
        return False
    if delta[3]-delta[1]>height:return False
    # Re-recognition must place unchanged text on the same lines.
    if first.rows!=current.rows or len(first.rows)<2:return False
    driver.caret_replans+=1
    return True


def analyze(first,second,text,lang):
    """Neither recognized strings nor unrequested image data leave this call."""
    require(first.size==second.size,'VIEW_CHANGED')
    a,b=decode_pair(first,second,lang)
    one=locate(a,text)
    two=locate(b,text)
    hit=agree(one,two) if one or two else None
    if hit:hit=padded(hit,first.size,a+b)
    before,after=markers(a),markers(b)
    rows={}
    for key in before.keys()&after.keys():
        box=before[key]
        if all(abs(x-y)<=max(5,box[3]//4) for x,y in zip(box,after[key])):
            rows[sha256(key.encode('utf-8')).digest()]=box
    return rows,hit


class Viewer:
    viewport_search=True
    wait_for_return=wait_for_return
    def __init__(self,win,b,args):
        self.win=win
        self.binding=b
        self.identity=owner(b)
        self.return_wait_ms=args.get('return_wait_ms',2000)
        self.within=args.get('within')
        self.area=viewport(win,b,self.within)[0]
        self.text=args['text']
        self.direction=args['direction']
        self.maximum=args.get('max_scrolls',4)
        self.wheel=args.get('wheel_steps',1)
        self.lang=args.get('lang')
        self.preview=args.get('preview',False)
        self.delivery='not_sent'
        self.deadline=stamp(win)
        self.samples=0
        self.ocr_ms=0.
        self.repaints=0
        self.caret=None
        self.origin_caret=None
        self.caret_replans=0
        self.preparing=False
        self.captures=0

    def current(self):
        win=self.win
        t=self.binding.target
        native.check(win)
        remaining(win,self.deadline)
        require(win.active()==t.hwnd,'FOREGROUND_CHANGED')
        b=native.exact_binding(win,t.hwnd,t.app,t.title_digest)
        require(b==self.binding,'TARGET_CHANGED')
        rect,caret=viewport(win,b,self.within)
        require(self.area==rect,'VIEW_CHANGED')
        if b.target.app=='word' and self.caret and native.same_editor(b,[rect,self.caret],[rect,caret]):
            return self.caret
        self.caret=caret
        return caret

    def pixels(self,*,prepare=False):
        caret=self.current()
        b=self.binding
        self.captures+=1
        proof=None
        if prepare:
            t=b.target
            try:
                proof,frame=native.observe(self.win,t.app,t.title_digest,t.hwnd,prepare=True,editor=True,
                                           wait_for_input=False,clip_editor=True)
            except ValueError as error:
                if str(error)=='CARET_CHANGED':raise ValueError('VIEW_MOVING') from None
                raise
            require(native.digest(b)==proof['window'],'TARGET_CHANGED')
        else:
            frame=native.stable_frame(self.win,b,self.area)
        require(self.current()==caret,'VIEW_MOVING')
        return frame.crop(self.area),native.editor_hash(frame,[self.area,caret],b.target.app),proof

    def read(self,*,full=False):
        activity=self.win.activity()
        for attempt in range(4):
            try:return self.stable_scene()
            except ValueError as exc:
                if str(exc)!='VIEW_MOVING' or attempt>=3:raise
                require(self.win.activity()==activity,'USER_ACTIVE')
                self.repaints+=1
                time.sleep(.025)

    def stable_scene(self):
        w=self.win
        native.indicate(w,self.binding,'observe')
        before=w.activity()
        first,digest,_=self.pixels()
        # Keep the newest sample for the following pair during scrolling.
        # Only the second member of a matching pair can supply a one-use proof.
        for attempt in range(3):
            time.sleep(.035)
            second,check,proof=self.pixels(prepare=self.preparing)
            if check==digest:break
            self.repaints+=1
            require(w.activity()==before,'USER_ACTIVE')
            first,digest=second,check
        else:raise ValueError('VIEW_MOVING')
        start=time.perf_counter()
        rows,box=analyze(first,second,self.text,self.lang)
        self.ocr_ms+=(time.perf_counter()-start)*1000
        self.samples+=1
        self.current()
        require(w.activity()==before,'USER_ACTIVE')
        preview=None
        if box:
            x,y,width,height=box
            require(0<x and 0<y and x+width<first.width and y+height<first.height,'PARTIAL_TEXT')
            cut=(x,y,x+width,y+height)
            original=first.crop(cut)
            require(native.framehash(original)==native.framehash(second.crop(cut)),'VIEW_MOVING')
            if self.preview:
                require(width*height<=180000,'CONTROL_PREVIEW_TOO_LARGE')
                preview=original
        return Scene(digest,rows,box,preview,before,second,proof if box is None else None)

    def scroll(self,scene):
        w=self.win
        b=self.binding
        t=b.target
        self.delivery='not_sent'
        self.current()
        require(scene.box is None and w.activity()==scene.activity,'USER_ACTIVE')
        proof,scene.proof=scene.proof,None
        require(self.preparing and proof and proof.get('editor') and proof.get('v')==1,'FRESH_VIEW_REQUIRED')
        caret=self.current()
        require(native.digest(b)==proof['window'],'TARGET_CHANGED')
        require(native.same_editor(b,proof['editor'],w.editor(b)),'SCENE_CHANGED')
        require(tuple(proof['activity'])==scene.activity==w.activity(),'USER_ACTIVE')
        x,y,r,d=self.area
        action=dict(op='scroll',steps=-self.wheel if self.direction=='down' else self.wheel,
                    point=[(x+r)//2,(y+d)//2])
        proof.update(self.deadline)
        proof.update(guard_hit=b.focus,viewport_guard=native.digest([b.focus,proof['editor'],action]))
        if self.origin_caret is None:self.origin_caret=list(caret)
        self.delivery='unknown'
        w.control.delivery='not_sent'
        try:
            result,_=native.apply_once(w,proof,action,timeout=85)
            require(result.get('dispatched') is True and result.get('events')==2 and
                    result.get('status')=='AWAITING_VIEWPORT','UNKNOWN_SCROLL_RESULT')
        finally:self.delivery=w.control.delivery
        require(self.delivery=='sent','UNKNOWN_SCROLL_RESULT')

def result(driver,history,scene,elapsed,**levels):
    x,y,r,d=driver.area
    complete=bool(scene and scene.box and 'reason' not in levels)
    report=dict(status='verified' if complete else 'stopped',verified=complete,scrolls=history,
                sent=sum(s['delivery']=='sent' for s in history),confirmed=sum(s['verified'] for s in history),
                area=[x,y,r-x,d-y],automatic_retry=False,direction=driver.direction,
                max_scrolls=driver.maximum,observations=driver.samples,ocr_ms=round(driver.ocr_ms,3),
                repaints=getattr(driver,'repaints',0),
                observation_captures=getattr(driver,'captures',0),
                caret_replans=getattr(driver,'caret_replans',0),
                wheel_steps=getattr(driver,'wheel',1),
                ms=round(elapsed*1000,3),**levels)
    if complete:
        a,b,w,h=scene.box
        report['box']=[a+x,b+y,w,h]
        if scene.image is not None:
            report['png']=native.details(scene.image,{'preview':True})['png']
    else:
        report['needs_recheck']=bool(history and not history[-1]['verified'] and
                                     history[-1]['delivery']!='not_sent')
    return report


def execute(driver,expected,*,now=time.monotonic,pause=time.sleep):
    start=now()
    deadline=start+18
    gate=ReturnGate(driver,now,deadline,pause)
    driver.samples=driver.repaints=0
    driver.captures=0
    driver.preparing=True
    driver.ocr_ms=0.
    history=[]
    refreshed=0
    screen=None
    seen=set()
    try:
        screen,basis=starting_scene(driver,gate,expected,pause)
        while True:
            require(now()<deadline,'SEARCH_TIMEOUT')
            if screen.box:
                return result(driver,history,screen,now()-start,preflight_refreshes=refreshed,start_match=basis,
                              interruptions=gate.events,return_ms=round(gate.waited*1000,3))
            require(len(history)<driver.maximum,'SCROLL_LIMIT')
            require(row_count(screen.rows.values())>=(6 if getattr(driver,'wheel',1)==2 else 2),'INSUFFICIENT_TEXT_ANCHORS')
            require(screen.digest not in seen,'REPEATED_VIEW')
            event=dict(verified=False,delivery='unknown')
            history.append(event)
            start_step=now()
            try:
                try:driver.scroll(screen)
                finally:event['delivery']=driver.delivery
            except ValueError as exc:
                if event['delivery']=='not_sent' and type(exc) is ValueError and str(exc) in TRANSIENT:
                    history.pop()
                    fresh=gate.restore(exc,'before')
                    require(fresh.digest==screen.digest and fresh.rows==screen.rows,'VIEW_CHANGED')
                    screen=fresh
                    continue
                if str(exc)!='SCENE_CHANGED' or event['delivery']!='not_sent' or refreshed>=2:raise
                # This physical input never occurred. A fresh view and separate ticket
                # are mandatory. A manual scroll in the meantime ends this operation.
                history.pop()
                refreshed+=1
                fresh=gate.read('before',full=True)
                if not same_observation(driver,screen,fresh,history):
                    # Word can clear and then expose the native insertion bar.
                    # A second full read is useful only with the same activity
                    # and the very same registered anchor positions.
                    require(getattr(driver,'binding',None) and driver.binding.target.app=='word' and
                            fresh.activity==screen.activity and fresh.rows==screen.rows and not fresh.box,
                            'VIEW_CHANGED')
                    pause(.07)
                    fresh=gate.read('before',full=True)
                    require(fresh.digest==screen.digest and fresh.activity==screen.activity and not fresh.box,
                            'VIEW_CHANGED')
                screen=fresh
                continue
            require(event['delivery']=='sent','UNKNOWN_SCROLL_RESULT')
            seen.add(screen.digest)
            for lag in (.12,.08,.12):
                pause(lag)
                require(now()<deadline,'SEARCH_TIMEOUT')
                try:after=gate.read('after',full=True)
                except ValueError as exc:
                    if str(exc)=='VIEW_MOVING':continue
                    raise
                if after.digest==screen.digest:continue
                require(after.digest not in seen,'REPEATED_VIEW')
                change=movement(screen.rows,after.rows,driver.direction,driver.area[3]-driver.area[1])
                require(change is not None,'SCROLL_UNCONFIRMED')
                event.update(change,verified=True,ms=round((now()-start_step)*1000,3))
                screen=after
                break
            else:raise ValueError('NO_VISIBLE_PROGRESS')
    except Exception as exc:
        return result(driver,history,screen,now()-start,reason=safe_code(exc),preflight_refreshes=refreshed,
                      interruptions=gate.events,return_ms=round(gate.waited*1000,3))


def plan(win,args):
    start=time.monotonic()
    target=parse(args)
    viewer=Viewer(win,select_binding(win,args,target),args)
    scene=viewer.read()
    if scene.box:
        return None,result(viewer,[],scene,time.monotonic()-start,read_only=True,already_met=True)
    if row_count(scene.rows.values())<(6 if viewer.wheel==2 else 2):
        return None,result(viewer,[],scene,time.monotonic()-start,read_only=True,reason='INSUFFICIENT_TEXT_ANCHORS')
    token=secrets.token_hex(16)
    x,y,r,d=viewer.area
    review=Review(scene.digest,native.framehash(scene.frame) if target['app']=='word' else '',tuple(viewer.caret or ()))
    return (token,viewer,review),dict(status='planned',read_only=True,already_met=False,plan_id=token,
            ttl_ms=remaining(win,viewer.deadline),direction=viewer.direction,max_scrolls=viewer.maximum,
            return_wait_ms=viewer.return_wait_ms,
            area=[x,y,r-x,d-y],anchor_count=row_count(scene.rows.values()),wheel_steps=viewer.wheel,
            ocr_ms=round(viewer.ocr_ms,3),ms=round(1000*(time.monotonic()-start),3))

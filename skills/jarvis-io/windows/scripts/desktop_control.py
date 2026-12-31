"""Closed-loop control for one foreground window. The only action is a reviewed, guarded click."""
from __future__ import annotations

from copy import deepcopy
import re
import time

from control_model import Model,delta,satisfies,values
from control_return import ReturnGate,TRANSIENT
from freshness import remaining,stamp
from window_frame import require,PROFILES
import native
import semantic_controls


def safe_code(error):
    return str(error) if type(error) is ValueError and re.fullmatch('[A-Z_]{2,68}',str(error)) else 'CONTROL_UNAVAILABLE'


def parse(args):
    required={'app','hwnd','selectors'}
    require(type(args) is dict and required<=args.keys()<=required|{'document','folder','goal','actions','max_steps','settle_ms','preview','use_scan','return_wait_ms','checkpoint','band','via','recover_once','resume_from'},
            'CHECK_DESKTOP_GOAL')
    if 'checkpoint' in args:
        from desktop_progress import checkpoint
        require(args.get('goal'),'GOAL_REQUIRED')
        checkpoint(args['checkpoint'])
    wait=args.get('return_wait_ms',2000)
    require(type(wait) is int and 0<=wait<=3000,'CHECK_RETURN_WAIT')
    require(type(args.get('use_scan',False)) is bool,'BAD_ARGUMENT')
    require(type(args.get('preview',False)) is bool,'BAD_ARGUMENT')
    target={k:args[k] for k in ('app','document','folder') if k in args}
    require(type(target['app']) is str and target['app'] in PROFILES and
            'click' in PROFILES[target['app']].actions,'ACTION_UNAVAILABLE_FOR_APP')
    native.parse(dict(op='locate',**target),False)
    require(type(args['hwnd']) is int and 0<args['hwnd']<=0xffffffff,'EXACT_DOCUMENT_REQUIRED')
    for field in ('goal','actions','via'):
        require(field not in args or args[field] is not None,'CHECK_DESKTOP_GOAL')
    model=Model(args['selectors'],args.get('goal'),args.get('actions'),args.get('max_steps',6),
                args.get('settle_ms',2200),via=args.get('via'))
    if 'band' in args:
        from ribbon_scope import APPS
        require(args['band']=='top' and target['app'] in APPS and not args.get('use_scan') and
                all(v['role']=='tab_item' and 'within' not in v for v in model.targets.values()),
                'CHECK_RIBBON_SCOPE')
        model.band='top'
    if 'recover_once' in args or 'resume_from' in args:
        from desktop_resume import policy
        policy(args,model)
    return target,model


def owner(b):
    t=b.target
    return t.hwnd,t.pid,b.process_start,t.app,t.kind,t.title_digest,b.calculator_content


class Desktop:
    """A Windows adapter. No provider actions, clipboard, activation or arbitrary key sequences."""
    def __init__(self,win,b,model):
        self.win=win
        self.identity=owner(b)
        self.model=model
        self.targets=model.targets
        self.band=None
        if getattr(model,'band',None)=='top':
            from ribbon_scope import relative
            self.band=relative(b)
            self.targets={k:dict(v,within=self.band.copy()) for k,v in model.targets.items()}
        self.delivery='not_sent'
        self.deadline=None
        self.final_step=False
        self.sent_button=None
        self.read_only_end=False
        self.stats={'searches':0,'point_checks':0,'rediscoveries':0}
        self.previous=None
        self.source=None
        self.chosen=None
        self.return_wait_ms=2000

    def wait_for_return(self,seconds):
        from control_return import wait_for_return
        wait_for_return(self,seconds)

    def current(self):
        w=self.win
        native.check(w)
        if self.deadline:remaining(w,self.deadline)
        h,_,_,app,_,title,_=self.identity
        require(w.active()==h,'FOREGROUND_CHANGED')
        b=native.exact_binding(w,h,app,title)
        require(owner(b)==self.identity,'TARGET_CHANGED')
        if self.band is not None:
            from ribbon_scope import relative
            require(relative(b)==self.band,'RIBBON_AREA_CHANGED')
        return b

    def read(self,*,full=False):
        try:b=self.current()
        except ValueError as exc:
            if str(exc)!='FOCUS_UNKNOWN' or self.delivery!='sent' or not self.sent_button or not self.final_step:raise
            return self.terminal_result()
        native.indicate(self.win,b,'observe')
        if self.source is not None:
            current=self.source.verify(self.win,b,self.model,self.chosen)
            self.stats['verified_from_scan']=self.stats.get('verified_from_scan',0)+1
            self.previous=current
            return current
        if self.previous and not full:
            current=semantic_controls.refresh(self.win,b,self.targets,self.previous)
            if current is not None:
                self.stats['point_checks']+=1
                self.previous=current
                return current
            self.stats['rediscoveries']+=1
        self.stats['searches']+=1
        screen=semantic_controls.search(self.win,b,list(self.targets.values()),stats=self.stats)
        self.previous=screen
        return screen

    def terminal_result(self):
        """A just-clicked Win32 button can disable itself. Never create a new input binding here."""
        import ctypes as c
        from native_api import Gui
        from batch_window import Owner
        self.read_only_end=True
        b,hit,key,box=self.sent_button
        t=b.target
        w=self.win
        require(hit!=t.hwnd and not b.calculator_content,'FOCUS_UNKNOWN')
        pin=Owner(w,t.pid,b.process_start)
        def check():
            native.check(w)
            if self.deadline:remaining(w,self.deadline)
            require(pin.exit_code() is None and w.active()==t.hwnd and w.enabled(t.hwnd)
                    and w.root(t.hwnd,3)==t.hwnd and w.inspect(t.hwnd,t.app,t.title_digest)==t,
                    'TARGET_CHANGED')
            require(w.valid(hit) and w.visible(hit) and not w.enabled(hit) and w.root(hit,2)==t.hwnd,
                    'FOCUS_UNKNOWN')
            pid,_,kind=w.owner(hit)
            require(pid==t.pid and kind.casefold()=='button','CONTROL_OWNER_CHANGED')
            gui=Gui()
            gui.size=c.sizeof(gui)
            require(w.get_gui(0,c.byref(gui)) and gui.active==t.hwnd and gui.focus in (None,0,hit)
                    and not (gui.capture or gui.menu or gui.move or gui.flags & 0x1e),'FOCUS_UNKNOWN')
        try:
            screen=semantic_controls.search(w,b,list(self.model.targets.values()),terminal_check=check)
            current=screen.get(key)
            require(current and current['role']=='button' and not current['enabled'] and current['box']==box,
                    'CONTROL_CHANGED')
            return screen
        finally:pin.close()

    def settle(self):
        # The next input must still pass two identical full frames. Collecting
        # extra frames first can align each attempt with a blinking Word caret.
        self.current()
        time.sleep(.02)
        return self.read()

    def prepare(self,action,screen):
        from controls import confirm_click
        require(not self.read_only_end,'FINAL_READ_ONLY')
        self.sent_button=None
        self.delivery='not_sent'
        b=self.current()
        w=self.win
        target=self.model.targets[action.press]
        info=screen[action.press]
        require(info['role']==target['role'] and info['enabled'] and
                info['state']!='unknown','CHECK_CONTROL_STATE')
        # Resolve the complete state before taking the short-lived visual proof.
        # A different layout must produce a fresh plan, never a previous point.
        activity=w.activity()
        actual=self.read()
        if actual!=screen:return None,actual
        guard=dict(name_is=target['name_is'],role=target['role'],point=info['point'],box=info['box'])
        hit=confirm_click(w,b,guard,semantic=True)
        require(w.activity()==activity and self.current()==b,'USER_ACTIVE')
        proof,image=native.observe(w,b.target.app,b.target.title_digest,b.target.hwnd,
                                   prepare=True,wait_for_input=False)
        require(native.digest(b)==proof['window'] and self.current()==b,'TARGET_CHANGED')
        x,y,width,height=info['box']
        require(width>=5 and height>=5 and image.crop((x,y,x+width,y+height)).getbbox() is not None,
                'UNRENDERED_TARGET')
        require(tuple(proof['activity'])==w.activity()==activity and self.current()==b,'USER_ACTIVE')
        proof.update(guard=native._guard_digest(guard,semantic=True),guard_hit=hit,control_state=info['state'])
        if self.deadline:
            # A fresh frame must not extend the lifetime of the approved plan.
            remaining(w,self.deadline)
            proof.update(self.deadline)
        remaining(w,proof)
        if info['role']=='button':self.sent_button=(b,hit,action.press,info['box'])
        return (proof,guard),screen

    def dispatch(self,prepared):
        require(not self.read_only_end,'FINAL_READ_ONLY')
        proof,guard=prepared
        self.current()
        self.delivery='unknown'
        ctrl=getattr(self.win,'control',None)
        if ctrl:ctrl.delivery='not_sent'
        try:
            result,after=native.apply_once(self.win,proof,dict(op='click',point=guard['point']),
                                       timeout=90,click_guard=guard)
            require(result.get('dispatched') is True and result.get('guarded_click') is True,
                    'UNKNOWN_CLICK_RESULT')
        except Exception:
            if ctrl:self.delivery=ctrl.delivery
            raise
        self.delivery='sent'
        self.source=self.chosen=None
        return bool(result.get('changed')) if after is not None else None


def confirm(gate,model,effects,cutoff,now,pause):
    until=min(cutoff,now()+model.settle/1000)
    first=None
    while True:
        require(now()<until,'EFFECT_UNCONFIRMED')
        reviews=len(gate.events)
        current=gate.read('after')
        if len(gate.events)>reviews:
            # A pre-interruption sample cannot confirm a later screen.
            first=None
            until=min(cutoff,now()+model.settle/1000)
        if satisfies(values(current),effects):
            if first==current and now()<until:return current
            first=current
        else:first=None
        pause(.03)


def execute(model,driver,*,proposed=(),now=time.monotonic,pause=time.sleep):
    """Only trust observed states. The search predicts a route, never the outcome."""
    require(model.goals,'GOAL_REQUIRED')
    started=now()
    cutoff=started+18
    gate=ReturnGate(driver,now,cutoff,pause)
    journal=getattr(driver,'journal',None)
    previous=getattr(driver,'source_record',None)
    used=set(previous.spent) if previous else set()
    history=[]
    witnessed=[dict(id=name,after_clicks=None,inherited=True)
               for name,_ in model.via[:previous.reached]] if previous else []
    images=[]
    def remember(count,scene):
        if count>len(witnessed) and model.previews:
            from control_images import collect
            images.extend(collect(driver,model,scene,len(witnessed),count,sum(len(v['png']) for v in images)))
        for index in range(len(witnessed),count):
            witnessed.append(dict(id=model.via[index][0],after_clicks=len(history)))
        if journal is not None and model.via:journal.reached=len(witnessed)
    predictions=list(proposed)
    replans=0
    reorganized=0
    consecutive=0
    recheck_until=None
    screen={}
    def result(status,**fields):
        if previous:fields['continuation']=previous.summary()
        if model.via:fields.update(observed_via=witnessed,required_via=len(model.via))
        if journal is not None:
            try:journal.save(history,status)
            except ValueError:
                status='stopped'
                fields.setdefault('reason','DESKTOP_RECORD_UNAVAILABLE')
                fields['needs_recheck']=True
            fields['checkpoint']=journal.summary()
        if images and status=='verified':
            fields.update(previews=images,preview_ids=[v['id'] for v in images])
        return dict(status=status,verified=status=='verified',state=values(screen),
                    confirmed=sum(1 for event in history if event['verified']),steps=history,
                    clicks=sum(1 for event in history if event['delivery']=='sent'),
                    replans=replans,layout_rechecks=reorganized,automatic_retry=False,
                    terminal_read_only=bool(getattr(driver,'read_only_end',False)),
                    perception=dict(getattr(driver,'stats',{})),
                    interruptions=gate.events,return_ms=round(1000*gate.waited,3),
                    ms=round((now()-started)*1000,3),**fields)
    try:
        if journal is not None:journal.save(history)
        screen=gate.read('start',full=True)
        while True:
            require(now()<cutoff,'GOAL_TIMEOUT')
            if previous and not history:require(screen==previous.snapshot,'SCENE_CHANGED')
            if len(witnessed)<len(model.via):
                count=model.advance(values(screen),len(witnessed))
                if count>len(witnessed):
                    # No prediction counts as evidence. A newly observed
                    # intermediate state must survive a second observation.
                    pauses=len(gate.events)
                    pause(.03)
                    current=gate.read('before',full=True)
                    if len(gate.events)!=pauses:
                        screen=current
                        continue
                    require(now()<cutoff,'GOAL_TIMEOUT')
                    require(screen==current,'INTERMEDIATE_GOAL_CHANGED')
                    remember(count,current)
                    if journal is not None:journal.save(history)
            route=model.route(screen,used,reached=len(witnessed))
            require(route is not None,'NO_VERIFIED_ROUTE')
            ids=[x.name for x in route]
            if ids!=predictions:replans+=1
            predictions=ids
            if not route:
                final=gate.read('final',full=True)
                require(final==screen and model.complete(values(final),len(witnessed)),'GOAL_CHANGED')
                return result('verified')
            action=route[0]
            driver.final_step=len(route)==1
            require(action.press not in used and len(used)<model.limit,'GOAL_SEARCH_LIMIT')
            try:proof,observed=driver.prepare(action,screen)
            except ValueError as error:
                screen=gate.restore(error,'before')
                continue
            if proof is None:
                reorganized+=1
                consecutive+=1
                if recheck_until is None:recheck_until=now()+2.8
                require(consecutive<=5 and now()<recheck_until,'UNSTABLE_LAYOUT')
                screen=observed
                continue
            require(now()<cutoff,'GOAL_TIMEOUT')
            event=dict(action=action.name,target=action.press,verified=False,delivery='unknown')
            if journal is not None:
                # If the controller exits at any subsequent instruction, the
                # previous controller's input cannot be assumed safe to retry.
                journal.save(history+[event])
                require(now()<cutoff,'GOAL_TIMEOUT')
            history.append(event)
            sent_at=now()
            try:
                try:event['frame_changed']=driver.dispatch(proof)
                finally:event['delivery']=driver.delivery
            except ValueError as error:
                if type(error) is ValueError and str(error) in TRANSIENT and event['delivery']=='not_sent':
                    history.pop()
                    if journal is not None:journal.save(history)
                    screen=gate.restore(error,'before')
                    continue
                # A preflight may see the tail of a window animation. Never skip
                # the pixel comparison or reuse the old ticket or hit point.
                if str(error)!='SCENE_CHANGED' or event['delivery']!='not_sent':raise
                history.pop()
                if journal is not None:journal.save(history)
                reorganized+=1
                consecutive+=1
                if recheck_until is None:recheck_until=now()+2.8
                require(consecutive<=5 and now()<recheck_until,'UNSTABLE_LAYOUT')
                try:screen=driver.settle()
                except ValueError as error:screen=gate.restore(error,'before')
                continue
            require(event['delivery']=='sent','UNKNOWN_CLICK_RESULT')
            if journal is not None:journal.save(history)
            used.add(action.press)
            after=confirm(gate,model,action.expect,cutoff,now,pause)
            event.update(verified=True,ms=round(1000*(now()-sent_at),3),**delta(screen,after))
            # confirm() has already seen the same scene twice since delivery.
            if model.via:remember(model.advance(values(after),len(witnessed)),after)
            if journal is not None:journal.save(history)
            # A newly exposed duplicate must not inherit an earlier action.
            # The next decision starts from a complete query of the declared controls.
            screen=after if model.complete(values(after),len(witnessed)) else gate.read('before',full=True)
            consecutive=0
            recheck_until=None
            predictions=predictions[1:]
    except Exception as error:
        return result('stopped',reason=safe_code(error),
                      needs_recheck=bool(history and not history[-1]['verified'] and
                                         history[-1]['delivery']!='not_sent'))


def select_binding(win,args,target):
    selected=native.locate(win,dict(op='locate',**target))
    require(selected['hwnd']==args['hwnd'] and selected['foreground'],'TARGET_NOT_FOREGROUND')
    h=args['hwnd']
    title=None
    if target['app']!='calculator':
        _,title=native.named_target(win,target['app'],target['document'],h,target.get('folder'))
    return native.exact_binding(win,h,target['app'],title)


def bind(win,args,target,model):
    b=select_binding(win,args,target)
    driver=Desktop(win,b,model)
    driver.return_wait_ms=args.get('return_wait_ms',2000)
    return driver


def plan(win,args,scope=None):
    from secrets import token_hex
    target,model=parse(deepcopy(args))
    previous=None
    if 'resume_from' in args:
        from desktop_resume import Source,planning
        previous=Source(args['resume_from'],target,model,args.get('return_wait_ms',2000))
        with planning(win,previous):
            driver=bind(win,args,target,model)
            screen=previous.observe(driver)
    else:driver=bind(win,args,target,model)
    if args.get('use_scan'):
        require(scope is not None,'FRESH_SCAN_REQUIRED')
        driver.chosen=scope.select(model)
        driver.source=scope
    if previous:
        route=model.route(screen,previous.spent,reached=previous.reached)
    else:
        screen=driver.read()
        route=model.route(screen)
    if model.via and route==[]:
        time.sleep(.03)
        require(driver.read(full=True)==screen,'INTERMEDIATE_GOAL_CHANGED')
    result=dict(status='observed' if not model.goals else 'planned',read_only=True,
                controls=screen,unresolved=sorted(model.targets.keys()-screen.keys()),
                predicted=[] if not route else [step.name for step in route],
                already_met=bool(model.goals and route==[]),max_steps=model.limit,
                used_scan=driver.source is not None,return_wait_ms=driver.return_wait_ms,
                perception=dict(getattr(driver,'stats',{})))
    if getattr(driver,'band',None) is not None:result['area']=driver.band.copy()
    if previous:
        result['continuation']=previous.summary()
        result['action_order']=[a.name for a in model.actions]
    if model.via:
        result['via_ids']=[name for name,_ in model.via]
        if route==[]:result['observed_via']=[dict(id=name,after_clicks=0) for name,_ in model.via]
        if previous and route==[]:
            for row in result['observed_via'][:previous.reached]:row.update(after_clicks=None,inherited=True)
    if model.previews:
        result['requested_previews']=[name+'.'+key for name,_ in model.via for key in model.previews.get(name,())]
    if args.get('preview') and screen:
        b=driver.current()
        frame=native.stable_frame(win,b)
        require(driver.read()==screen and driver.current()==b,'SCENE_CHANGED')
        images=[]
        for key,record in screen.items():
            box=record['box']
            require(box[2]*box[3]<=180000,'CONTROL_PREVIEW_TOO_LARGE')
            images.append(dict(id=key,png=native.details(frame,dict(crop=box,preview=True))['png']))
        require(sum(len(im['png']) for im in images)<=6*1024*1024,'IMAGE_TOO_LARGE')
        result.update(preview_ids=list(screen),previews=images)
    if route is None:
        result.update(status='stopped',reason='NO_VERIFIED_ROUTE',automatic_retry=False)
        return None,result
    if not route:
        if model.previews:
            from control_images import collect
            previews=result.setdefault('previews',[])
            previews.extend(collect(driver,model,screen,0,len(model.via),sum(len(v['png']) for v in previews)))
            result['preview_ids']=[v['id'] for v in previews]
        return None,result
    if previous or args.get('recover_once'):
        from desktop_resume import arm
        arm(driver,args.get('checkpoint'),target,previous)
        result.update(receipt_key=driver.journal.key.hex(),recovery_opt_in=not previous)
    elif 'checkpoint' in args:
        from desktop_progress import Journal
        driver.journal=Journal(args['checkpoint'],target,driver)
        result['receipt_key']=driver.journal.key.hex()
        if driver.source is not None:result['checkpoint_within']=list(driver.source.area)
    token=token_hex(16)
    driver.deadline=driver.source.created if driver.source is not None else stamp(win)
    result.update(plan_id=token,ttl_ms=remaining(win,driver.deadline),
                  allowed_actions=[a.name for a in model.actions if not previous or a.press not in previous.spent])
    return (token,driver,tuple(result['predicted'])),result


def run(win,args,pending):
    from secrets import compare_digest
    require(type(args) is dict and set(args)=={'plan_id'} and type(args['plan_id']) is str and
            args['plan_id'].isascii() and pending and compare_digest(args['plan_id'],pending[0]),'EXPIRED_OR_USED')
    _,driver,proposed=pending
    require(win is driver.win,'TARGET_CHANGED')
    remaining(win,driver.deadline)
    if getattr(driver,'viewport_search',False):
        from desktop_seek import execute as seek
        return seek(driver,proposed)
    if getattr(driver,'recovery_guard',None):
        from desktop_resume import running
        with running(driver):
            remaining(win,driver.deadline)
            return execute(driver.model,driver,proposed=proposed)
    return execute(driver.model,driver,proposed=proposed)

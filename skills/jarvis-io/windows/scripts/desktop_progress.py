"""Opt-in, numeric checkpoints for one desktop run. A record can never authorize input."""
from __future__ import annotations
from dataclasses import asdict
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sys
import time

from window_frame import no_duplicates,require
from control_model import satisfies,values
import native

LIB=str(Path(__file__).resolve().parents[2]/'scripts')
if LIB not in sys.path:sys.path.insert(1,LIB)
from local_files import checked_path,read_local
from state_write import Record

FILE='desktop-state.json'
RESUME='desktop-resume.json'
LIMIT=4096
HEX=re.compile('[a-f0-9]{64}')


def checkpoint(raw,names=(FILE,)):
    require(type(raw) is str and len(raw)<=2048 and Path(raw).is_absolute()
            and Path(raw).name in names,'DESKTOP_RECORD_PATH')
    return raw


def compact(obj):
    return json.dumps(obj,separators=(',',':'),sort_keys=True,ensure_ascii=True,allow_nan=False).encode('ascii')


def tag(key,role,payload):
    return hmac.digest(key,b'jarvis/desktop/v1/'+role+b'\0'+compact(payload),'sha256').hex()


def scope(target,model):
    # Bind ordered actions, not just an unordered set of labels. Dict order is
    # intentionally immaterial except where it changes an inferred action list.
    settings={'band':'top'} if getattr(model,'band',None)=='top' else {}
    if model.via:settings['via']=model.via
    if model.previews:settings['preview_controls']=model.previews
    return dict(target=target,controls=model.targets,goals=model.goals,limit=model.limit,**settings,
                settle=model.settle,actions=[asdict(item) for item in model.actions])


def validate(data):
    require(type(data) is dict and type(data.get('schema')) is int and data['schema'] in (1,2,3,4),
            'BAD_DESKTOP_RECORD')
    columns={'schema','scope','owner','count','state','confirmed','pending','delivery'}
    if data['schema']>=2:
        columns.update(('required_via','reached'))
        total,seen=data.get('required_via'),data.get('reached')
        minimum=1 if data['schema']==2 else 0
        require(type(total) is int and type(seen) is int and minimum<=total<=5 and 0<=seen<=total and
                (data.get('state')!='verified' or seen==total),'BAD_DESKTOP_RECORD')
    if data['schema']==3:
        columns.add('guard')
        require(type(data.get('guard')) is str and HEX.fullmatch(data['guard']),'BAD_DESKTOP_RECORD')
    if data['schema']==4:columns.update(('excluded','prior_pending'))
    require(data.keys()==columns,'BAD_DESKTOP_RECORD')
    for key in ('scope','owner'):
        require(type(data[key]) is str and HEX.fullmatch(data[key]),'BAD_DESKTOP_RECORD')
    count=data['count']
    done=data['confirmed']
    pending=data['pending']
    phase=data['state']
    delivery=data['delivery']
    require(type(count) is int and 1<=count<=12 and type(done) is list and len(done)<=8
            and all(type(n) is int and 1<=n<=count for n in done) and len(set(done))==len(done)
            and phase in ('active','verified','stopped'),'BAD_DESKTOP_RECORD')
    require((pending is None and delivery=='none') or
            (type(pending) is int and 1<=pending<=count and pending not in done and
             len(done)<8 and delivery in ('sent','unknown') and phase!='verified'),'BAD_DESKTOP_RECORD')
    if data['schema']==4:
        excluded=data['excluded']
        prior=data['prior_pending']
        require(type(excluded) is list and 1<=len(excluded)<=8 and
                all(type(n) is int and 1<=n<=count for n in excluded) and len(set(excluded))==len(excluded)
                and not set(done)&set(excluded) and pending not in excluded and
                len(done)+len(excluded)+int(pending is not None)<=8 and
                (prior is None or type(prior) is int and prior==excluded[-1]),'BAD_DESKTOP_RECORD')


class Journal:
    """Construction does not create a file. Only an accepted run may call save()."""
    def __init__(self,raw,target,driver,*,continuation=False):
        self.key=secrets.token_bytes(32)
        self.failed=False
        self.writes=0
        self.duration=0
        self.order={op.name:k for k,op in enumerate(driver.model.actions,1)}
        self.header=dict(schema=1,scope=tag(self.key,b'scope',scope(target,driver.model)),
                         owner=tag(self.key,b'owner',driver.identity),count=len(self.order))
        self.reached=0
        if driver.model.via:self.header.update(schema=2,required_via=len(driver.model.via))
        try:
            self.record=Record(Path(checkpoint(raw,(RESUME,) if continuation else (FILE,))),False)
            self.root=self.record.path.parent
            self.directory=self.root.lstat()
        except OSError:raise ValueError('DESKTOP_RECORD_PATH') from None

    def guard(self):
        parent=checked_path(self.root,directory=True)
        require(os.path.samestat(self.directory,parent.lstat()),'DESKTOP_RECORD_CHANGED')

    def save(self,events,state='active'):
        require(not self.failed,'DESKTOP_RECORD_UNAVAILABLE')
        start=time.perf_counter_ns()
        try:
            confirmed=[]
            pending=None
            delivery='none'
            for event in events:
                n=self.order[event['action']]
                require(pending is None,'INCONSISTENT_DESKTOP_EVENT')
                if event['verified']:
                    require(event['delivery']=='sent','INCONSISTENT_DESKTOP_EVENT')
                    confirmed.append(n)
                elif event['delivery']!='not_sent':
                    pending=n
                    delivery=event['delivery']
            data=dict(self.header,state=state,confirmed=confirmed,pending=pending,delivery=delivery)
            if self.header['schema']>=2:data['reached']=self.reached
            validate(data)
            text=compact(dict(data=data,mac=tag(self.key,b'record',data)))
            require(len(text)<=LIMIT,'BAD_DESKTOP_RECORD')
            self.record.put(text,self.guard)
            self.writes+=1
        except Exception:
            self.failed=True
            raise ValueError('DESKTOP_RECORD_UNAVAILABLE') from None
        finally:self.duration+=time.perf_counter_ns()-start

    def summary(self):
        return dict(writes=self.writes,ms=round(self.duration/1e6,3),available=not self.failed)


def inspect_record(args):
    require(type(args) is dict and {'checkpoint','receipt_key'}<=args.keys()<=
            {'checkpoint','receipt_key','inspect'},'CHECK_DESKTOP_PROGRESS')
    raw=checkpoint(args['checkpoint'],(FILE,RESUME))
    token=args['receipt_key']
    require(type(token) is str and HEX.fullmatch(token),'CHECK_DESKTOP_PROGRESS')
    key=bytes.fromhex(token)
    try:
        payload=read_local(raw,{'.json'},LIMIT)
        envelope=json.loads(payload.decode('ascii'),object_pairs_hook=no_duplicates)
        require(type(envelope) is dict and envelope.keys()=={'data','mac'} and
                compact(envelope)==payload,'BAD_DESKTOP_RECORD')
        data=envelope['data']
        validate(data)
        require((Path(raw).name==RESUME)==(data['schema']==4),'BAD_DESKTOP_RECORD')
        require(type(envelope['mac']) is str and HEX.fullmatch(envelope['mac']) and
                hmac.compare_digest(tag(key,b'record',data),envelope['mac']),'BAD_DESKTOP_RECORD')
    except Exception:raise ValueError('DESKTOP_RECORD_UNVERIFIED') from None
    return key,data,payload


def history(data):
    return dict(status='recorded',read_only=True,screen_checked=False,recorded_state=data['state'],
                continuation_record=data['schema']==4,excluded_steps=list(data.get('excluded',[])),
                prior_pending=data.get('prior_pending'),recovery_opt_in=data['schema']==3,
                observed_via_at_record=data.get('reached',0),required_via=data.get('required_via',0),
                completed_at_record=data['state']=='verified',confirmed_steps=list(data['confirmed']),
                pending_step=data['pending'],pending_delivery=data['delivery'],
                needs_recheck=data['pending'] is not None or data['state']!='verified',
                replay_permitted=False,automatic_retry=False)


def reconcile(driver,data):
    """Read twice. Never ascribe a change to a click from a previous controller."""
    model=driver.model
    require(len(model.actions)==data['count'],'DESKTOP_SCOPE_CHANGED')
    first=driver.read(full=True)
    time.sleep(.03)
    live=driver.read(full=True)
    require(first==live,'SCENE_CHANGED')
    current=values(live)
    require(data.get('required_via',0)==len(model.via),'DESKTOP_SCOPE_CHANGED')
    reached=model.advance(current,data.get('reached',0))
    observed=model.complete(current,reached)
    steps=data['confirmed']
    pending=data['pending']
    active=model.actions[pending-1] if pending else None
    matched=satisfies(current,active.expect) if active else None
    spent={model.actions[n-1].press for n in steps+data.get('excluded',[])}
    if active:spent.add(active.press)
    plan=None
    if observed:decision='goal_observed'
    elif data['state']=='stopped':decision='stopped'
    elif data['state']=='verified':decision='goal_changed'
    elif active and not matched:decision='unresolved'
    else:
        route=model.route(live,spent,reached=reached)
        decision='remaining' if route else 'no_route'
        if route:plan=[model.actions.index(a)+1 for a in route]
    return dict(screen_checked=True,goal_observed=observed,pending_effect_observed=matched,
                observed_via_now=reached,
                perception=dict(getattr(driver,'stats',{})),
                decision=decision,remaining_candidates=plan,needs_recheck=not observed or
                bool(active and not matched))


def query(args,win=None):
    key,data,payload=inspect_record(args)
    result=history(data)
    if 'inspect' not in args:return result
    require(data['state']!='stopped','STOPPED_RECORD_ONLY')
    import desktop_control as ctl
    request=args['inspect']
    require(type(request) is dict and not request.keys() & {'preview','use_scan','checkpoint','timing','resume_from','recover_once'},
            'CHECK_DESKTOP_INSPECTION')
    target,model=ctl.parse(request)
    require(model.goals and hmac.compare_digest(data['scope'],tag(key,b'scope',scope(target,model))),
            'DESKTOP_SCOPE_CHANGED')
    require(win is not None,'CHECK_DESKTOP_INSPECTION')
    with native.active_request(win):
        driver=ctl.bind(win,request,target,model)
        require(hmac.compare_digest(data['owner'],tag(key,b'owner',driver.identity)),'TARGET_CHANGED')
        result.update(reconcile(driver,data))
        native.check(win)
        require(inspect_record(args)[2]==payload,'DESKTOP_RECORD_CHANGED')
        if getattr(win,'control',None):win.control.finish()
    return result

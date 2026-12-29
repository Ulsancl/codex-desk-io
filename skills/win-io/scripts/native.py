#!/usr/bin/env python3
"""Desk IO standalone foreground operator. No daemon, remote commands or background input."""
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
from window_frame import APPS, require
from native_api import Desktop
from local_ocr import read, unique, region

TTL_MS=45000
KEYS={'notepad':{'edit','richeditd2dpt','richedit50w','richedit20w'},
      'word':{'_wwg'},'excel':{'excel7'}}
MOUSE={'click','move','scroll'}


def digest(obj):
    return hashlib.sha256(json.dumps(obj,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()


def framehash(image):
    return hashlib.sha256(image.tobytes()).hexdigest()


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
    elif op=='type':
        fields={'op','text'}
        value=action.get('text')
        require(type(value) is str and 0<len(value)<=160 and
                not any(unicodedata.category(ch) in ('Cc','Cs','Cf','Zl','Zp') for ch in value),
                'SINGLE_LINE_TEXT_ONLY')
    elif op=='digit':
        fields={'op','digit'}
        require(type(action.get('digit')) is str and re.fullmatch('[0-9]',action['digit']),'BAD_DIGIT')
    else:
        raise ValueError('UNSUPPORTED_OPERATION')
    require(set(action)==fields,'UNEXPECTED_FIELDS')


def check_action(binding,action):
    validate(action)
    t=binding.target
    if action['op'] in MOUSE:
        x,y=action['point']
        l,top,r,b=binding.client
        require(l<=t.bounds[0]+x<r and top<=t.bounds[1]+y<b,'OUTSIDE_CLIENT')
    elif action['op']=='type':
        require(binding.focus_class in KEYS.get(t.app,set()),'UNVERIFIED_EDIT_FIELD')
        if t.app=='excel':
            require(not action['text'].lstrip().startswith(('=','+','-','@')),'FORMULA_BLOCKED')
    else:
        require(t.app=='calculator','DIGITS_REQUIRE_CALCULATOR')


def exact_binding(win,handle,app,expected):
    b=win.binding(handle,app,expected)
    require(b.target.hwnd==handle and b.target.app==app,'TARGET_CHANGED')
    return b


def stable_frame(win,b):
    image=win.pixels(b)
    t=b.target
    end=exact_binding(win,t.hwnd,t.app,t.title_digest)
    require(end.target==t and end.process_start==b.process_start and
            end.dpi==b.dpi and end.client==b.client, 'TARGET_CHANGED')
    require(end.focus==b.focus and end.focus_class==b.focus_class, 'FOCUS_CHANGED')
    return image


def ticket(win,b,image,activity):
    return {'v':1,'app':b.target.app,'hwnd':b.target.hwnd,'title':b.target.title_digest,
            'window':digest(b),'image':framehash(image),'activity':list(activity),
            'tick':win.tick64()}


def observe(win,app,expected=None,hwnd=None):
    active=win.active()
    require(active and (hwnd is None or hwnd==active),'FOREGROUND_CHANGED')
    activity=win.activity()
    b=exact_binding(win,active,app,expected)
    image=stable_frame(win,b)
    require(activity==win.activity(),'USER_ACTIVE')
    return ticket(win,b,image,activity),image


def apply_once(win,proof,action,timeout=700,verify=None):
    """One input dispatch only. A verified result requires a separate semantic oracle."""
    require(type(proof) is dict and proof.pop('v',None)==1,'INVALID_TICKET')
    with win.exclusive():
        return _act(win,proof,action,timeout,verify)


def _act(win,proof,action,timeout,verify):
    validate(action)
    require(type(timeout) is int and 0<=timeout<=2000,'BAD_TIMEOUT')
    def valid():
        require(0<=win.tick64()-proof['tick']<=TTL_MS,'EXPIRED')
        require(win.active()==proof['hwnd'],'FOREGROUND_CHANGED')
        require(list(win.activity())==proof['activity'],'USER_ACTIVE')
    valid()
    b=exact_binding(win,proof['hwnd'],proof['app'],proof['title'])
    require(digest(b)==proof['window'],'TARGET_CHANGED')
    check_action(b,action)
    before=stable_frame(win,b)
    require(framehash(before)==proof['image'],'SCENE_CHANGED')
    if verify is not None:
        require(verify(before) is False,'ALREADY_PRESENT_OR_AMBIGUOUS')
        require(framehash(stable_frame(win,b))==proof['image'],'SCENE_CHANGED')
    valid()
    count=win.dispatch(b,action,tuple(proof['activity']))
    # Once dispatched, any error is an unknown outcome. Never send again.
    result={'dispatched':True,'events':count,'changed':False,'verified':False}
    deadline=time.perf_counter()+timeout/1000
    t=b.target
    while True:
        try:
            new=exact_binding(win,t.hwnd,t.app,t.title_digest)
            if new.target!=t or new.process_start!=b.process_start or new.dpi!=b.dpi:
                raise ValueError('TARGET_CHANGED')
            after=stable_frame(win,new)
        except (ValueError,OSError) as err:
            if (str(err) in ('GUI_BUSY','FOCUS_UNKNOWN','FOCUS_CHANGED') and win.active()==t.hwnd
                    and time.perf_counter()<deadline):
                time.sleep(.012)
                continue
            result['status']='CHECK_TARGET_AGAIN'
            result['reason']=str(err) if isinstance(err,ValueError) else 'WINDOW_UNAVAILABLE'
            return result,None
        changed=framehash(after)!=proof['image']
        if changed and verify is None:
            result.update(changed=True,status='CHECK_RESULT')
            return result,after
        if changed and verify is not None and verify(after) is True:
            result.update(changed=True,verified=True,status='EXPECTED_TEXT_OBSERVED')
            return result,after
        if time.perf_counter()>=deadline or action['op']=='move':
            result.update(changed=changed,status='NO_CONFIRMED_CHANGE')
            return result,after
        time.sleep(.012)


def store_dir():
    base=Path(os.environ['LOCALAPPDATA'])/'DeskIO'/'pending-v5'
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


def no_duplicates(pairs):
    require(len(pairs)==len(dict(pairs)),'DUPLICATE_FIELDS')
    return dict(pairs)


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
        image.crop(box).save(data,format='PNG',compress_level=2)
        out['png']=base64.b64encode(data.getvalue()).decode('ascii')
    return out


def parse(plan,execute):
    require(type(plan) is dict,'INVALID_REQUEST')
    keys={'op','preview','crop','expect','ocr','scale','lang','expect_digit'}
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
        keys.update({'app','hwnd','title_sha256','prepare'})
        require(not execute and type(plan.get('app')) is str and plan.get('app') in APPS,'SPECIFY_APP')
        require(type(plan.get('prepare',False)) is bool,'BAD_PREPARE')
        require(type(plan.get('hwnd',1)) is int and plan.get('hwnd',1)>0,'BAD_HANDLE')
        if plan.get('app')!='calculator' or 'title_sha256' in plan:
            require(type(plan.get('title_sha256')) is str and
                    re.fullmatch('[a-f0-9]{64}',plan['title_sha256']),'TITLE_REQUIRED')
        require(plan.get('preview') or plan.get('ocr') or 'expect_digit' in plan,'OBSERVATION_REQUIRED')
        if plan.get('prepare'):
            require(plan.get('preview') and not plan.get('crop'),'FULL_TARGET_REVIEW_REQUIRED')
    elif plan.get('op')=='act':
        keys.update({'ticket','action'})
        require(execute,'EXECUTE_REQUIRED')
        require(plan.get('preview') or 'expect' in plan or 'expect_digit' in plan,'RESULT_CHECK_REQUIRED')
        validate(plan.get('action'))
    else:
        raise ValueError('INVALID_REQUEST')
    require(set(plan)<=keys,'UNEXPECTED_FIELDS')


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
    require(bool(args.image_out or args.inline)==plan.get('preview',False),'SELECT_PREVIEW_DESTINATION')
    out=output_path(args.image_out) if args.image_out else None
    if plan.get('ocr'):
        from local_ocr import engine
        engine(plan.get('lang'))
    start=time.perf_counter()
    win=Desktop()
    if args.execute:
        proof=consume(plan['ticket'])
        if 'expect_digit' in plan:
            require(proof['app']=='calculator','DIGITS_REQUIRE_CALCULATOR')
        def verify(image):
            result=details(image,{**plan,'preview':False})
            return None if result.get('reason') in ('AMBIGUOUS_TEXT','INCONCLUSIVE_DIGIT') else result.get('verified')
        expect='expect' in plan or 'expect_digit' in plan
        outcome,image=apply_once(win,proof,plan['action'],timeout=1200,verify=verify if expect else None)
        display={k:v for k,v in plan.items() if k not in ('ocr','expect','expect_digit')} if expect else plan
        outcome.update(details(image,display))
    else:
        if 'expect_digit' in plan:
            require(plan['app']=='calculator','DIGITS_REQUIRE_CALCULATOR')
        proof,image=observe(win,plan['app'],plan.get('title_sha256'),plan.get('hwnd'))
        outcome=details(image,plan)
    if out and 'png' in outcome:
        with out.open('xb') as file:
            file.write(base64.b64decode(outcome.pop('png'),validate=True))
        outcome['image_written']=True
    if not args.execute and plan.get('prepare'):
        require(win.tick64()-proof['tick']<TTL_MS,'EXPIRED')
        outcome.update(ticket=save_proof(proof),ttl_ms=TTL_MS)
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

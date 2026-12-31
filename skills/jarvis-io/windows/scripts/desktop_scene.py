"""A short-lived, model-directed scene. The model chooses a visible control,
never an input coordinate. No app scripts, command execution or automatic click loop."""
from __future__ import annotations

from dataclasses import dataclass
from functools import partial
import secrets
import time

import control_map
from controls import _contains, _hit
from desktop_control import owner, safe_code, select_binding
from freshness import remaining, stamp
from interaction import check
from local_ocr import region
import native
from request_metrics import phase
import scene_window
from window_frame import informative, require

DEFAULT_ROLES=('checkbox','radio','button')
ROLES=DEFAULT_ROLES+('tab_item','text','image')
MAX_PIXELS=2_000_000


def parse(args):
    require(type(args) is dict and {'target'}<=args.keys()<=
            {'target','within','scope','roles','preview','ocr','lang','field_label'},'CHECK_SCENE_FIELDS')
    require(('scope' in args)!=('within' in args),'SELECT_CONTROL_AREA')
    if 'within' in args:
        require(type(args['within']) is list,'BAD_REGION')
        region((65536,65536),args['within'])
    else:require(args['scope'] in ('client','top'),'SELECT_CONTROL_AREA')
    roles=args.get('roles',list(DEFAULT_ROLES))
    require(type(roles) is list and 1<=len(roles)<=len(ROLES) and
            all(type(r) is str and r in ROLES for r in roles) and
            len(roles)==len(set(roles)),'CHECK_CONTROL_ROLE')
    for opt in ('preview','ocr'):
        require(type(args.get(opt,False)) is bool,'BAD_ARGUMENT')
    target=args['target']
    require(type(target) is dict,'EXACT_WINDOW_REQUIRED')
    if 'image' in roles:
        require('app' not in target and args.get('preview'),'IMAGE_PREVIEW_REQUIRED')
    if 'field_label' in args:
        require('app' not in target and 'text' in roles and
                control_map.safe_label(args['field_label']),'CHECK_FIELD_LABEL')
    # Use the established validator for named documents and language codes.
    flags={k:args[k] for k in ('within','lang','ocr','preview') if k in args}
    if 'within' not in args:flags['band']='top'
    if 'app' in target:
        require(target.keys()<={'app','document','folder','hwnd'} and args.get('scope')!='client'
                and 'text' not in roles,'SELECT_CONTROL_AREA')
        control_map.validate(dict(target,roles=roles,labels=True,**flags))
    else:
        scene_window.validate(target)
        if 'lang' in flags:
            import re
            require(args.get('ocr') and type(args['lang']) is str and
                    re.fullmatch('[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8}){0,2}',args['lang']),'BAD_OCR_LANG')
    return args|{'roles':roles}


def reference(row):
    """Only unambiguous, rendered, non-sensitive control names can get a ref."""
    if not (row.get('unique_in_area') and row.get('enabled') and row.get('rendered')
            and row.get('visual_text','matched')=='matched'):return ()
    role,state=row['role'],row['state']
    if role=='edit' and state=='empty':return ('fill',)
    if role=='checkbox' and state in ('off','on'):return ('on' if state=='off' else 'off',)
    if role in ('radio','tab_item') and state=='clear':return ('selected',)
    if role=='button' and state=='enabled':return ('reveal','inspect')
    return ()


def tiles(rows,images):
    """One compact numbered contact sheet. No pixels outside eligible controls."""
    from PIL import Image, ImageDraw, ImageFont
    width=max(im.width for im in images)
    height=sum(im.height+6 for im in images)+6
    require((width+58)*height<=3_200_000 and max(height,width)<=4200,'REDUCE_CONTROL_AREA')
    board=Image.new('RGB',(width+58,height),(25,32,43))
    draw=ImageDraw.Draw(board)
    try:font=ImageFont.load_default(size=16)
    except TypeError:font=ImageFont.load_default()
    y=6
    for row,image in zip(rows,images):
        draw.text((10,y+max(0,(image.height-18)//2)),str(row['index']),fill=(143,222,253),font=font)
        board.paste(image,(50,y))
        y+=image.height+6
    encoded=native.details(board,dict(preview=True))['png']
    require(len(encoded)<=5*1024*1024,'IMAGE_TOO_LARGE')
    return encoded


class Capture:
    def __init__(self,args,settle=False):
        self.args=args
        self.settle=settle
        self.preview=None
        self.proof=None

    def area(self,b):
        if self.args.get('scope')=='top':return control_map.area(b,{'band':'top'})
        if b.target.app!=scene_window.APP:return control_map.area(b,self.args)
        x,y,r,d=b.target.bounds
        box=b.client
        if 'within' in self.args:
            a,t,u,v=region((r-x,d-y),self.args['within'])
            box=(x+a,y+t,x+u,y+v)
        require(_contains(b.client,box) and _contains(b.target.bounds,box),'OUTSIDE_CLIENT')
        require((box[2]-box[0])*(box[3]-box[1])<=MAX_PIXELS,'REDUCE_CONTROL_AREA')
        return box

    def capture(self,w,b,allowed,rows):
        phase('capture')
        # Keep only the fingerprint and selected data beyond this callback.
        activity=w.activity()
        at=stamp(w)
        frame=native.stable_frame(w,b)
        self.proof=native.ticket(w,b,frame,activity,at=at)
        if self.settle:
            # Some providers animate for several frames after the semantic
            # state changes. Check pixels here, between the two UIA checks.
            # Do not repeat expensive tree queries, OCR or PNG work per frame.
            limit=time.monotonic()+.78
            while True:
                time.sleep(.018)
                check(w)
                require(w.activity()==activity,'USER_ACTIVE')
                sample=native.stable_frame(w,b)
                digest=native.framehash(sample)
                if self.proof['image']==digest:break
                require(time.monotonic()<limit,'SCENE_MOVING')
                self.proof['image']=digest
                frame=sample
        eligible=[]
        images=[]
        for index,row in enumerate(rows,1):
            row['index']=index
            if not row.get('label') and row['role']!='image':continue
            l,t,r,d=control_map._crop(row['box'])
            x,y=b.target.bounds[:2]
            require(_contains(allowed,(x+l,y+t,x+r,y+d)),'OUTSIDE_CLIENT')
            img=frame.crop((l,t,r,d))
            row['rendered']=informative(img)
            if row['role']=='image':row['pixel_id']=native.framehash(img)
            if not row['rendered'] and row['role']!='image':continue
            eligible.append(row)
            images.append(img)
        if images and self.args.get('ocr'):
            phase('ocr')
            from control_ocr import compare
            labels=[(r,im) for r,im in zip(eligible,images) if r['role']!='image' and r.get('label')]
            if labels:compare([r for r,_ in labels],[im for _,im in labels],self.args.get('lang'))
        if images and self.args.get('preview'):
            phase('preview')
            self.preview=tiles(eligible,images)
        phase('controls')


def read(w,b,args,*,settle=False):
    phase('controls')
    callback=Capture(args,settle)
    result=control_map.discover(w,b,dict(roles=args['roles'],labels=True),
              scene=callback,read_label=partial(control_map.caption,allow_text='text' in args['roles']))
    if 'field_label' in args:
        import scene_field
        scene_field.offer(w,b,callback.area(b),result['controls'],args['field_label'])
    check(w)
    require(w.activity()==tuple(callback.proof['activity']),'USER_ACTIVE')
    return View(w,b,args,result['controls'],result['area'],callback.proof),callback.preview


def key(row):
    return row['role'],row.get('label')


def unique(rows):
    return {key(r):r for r in rows if r.get('unique_in_area')}


def changes(before,after):
    """All indices in added/changed/moved are from the new view. Removed uses the old view."""
    old,new=unique(before),unique(after)
    common=old.keys() & new.keys()
    def pictures(rows):
        return [(r['box'],r['pixel_id']) for r in rows if r['role']=='image']
    return dict(images_changed=pictures(before)!=pictures(after),
                added=sorted(new[k]['index'] for k in new.keys()-old.keys()),
                removed=sorted(old[k]['index'] for k in old.keys()-new.keys()),
                changed=sorted(new[k]['index'] for k in common
                               if any(new[k][f]!=old[k][f] for f in ('enabled','state'))),
                moved=sorted(new[k]['index'] for k in common if new[k]['box']!=old[k]['box']))


@dataclass
class View:
    win:object
    binding:object
    args:dict
    rows:list
    area:list
    proof:dict

    def reply(self,preview,**fields):
        check(self.win)
        offered={}
        items=[]
        for row in self.rows:
            data={k:row[k] for k in ('index','role','label','box','state','enabled','visual_text') if k in row}
            choices=reference(row)
            if choices:
                ref=secrets.token_hex(10)
                data.update(ref=ref,to=list(choices))
                offered[ref]=row
            else:
                data['read_only']=True
                if row.get('unique_in_area') is False:data['ambiguous']=True
            items.append(data)
        result=dict(controls=items,area=self.area,untrusted_content=True,
                    next='choose_or_finish' if offered else 'inspect_only',**fields)
        if preview:result.update(png=preview,preview_kind='indexed_controls')
        if not offered:return None,result
        result['ttl_ms']=remaining(self.win,self.proof)
        return (self,offered),result

    def current(self,*,after=False):
        w,b=self.win,self.binding
        check(w)
        t=b.target
        live=native.exact_binding(w,t.hwnd,t.app,t.title_digest)
        require(owner(live)==owner(b) and live.client==b.client and live.dpi==b.dpi and
                live.target.bounds==t.bounds,'TARGET_CHANGED')
        if t.app==scene_window.APP:require(w.owner(live.focus)[0]==t.pid,'CONTROL_OWNER_CHANGED')
        require(after or live==b,'FOCUS_CHANGED')
        return live


def observe(desktop,args):
    args=parse(args)
    target=args['target']
    if 'app' in target:
        w=desktop
        b=select_binding(w,target,{k:v for k,v in target.items() if k!='hwnd'})
    else:w,b=scene_window.bind(desktop,target)
    view,preview=read(w,b,args,settle=True)
    return view.reply(preview,status='observed',read_only=True)


def select(args,pending):
    require(pending,'EXPIRED_OR_USED')
    require(type(args) is dict and {'ref','to'}<=args.keys()<={'ref','to','expect','text'} and
            type(args['ref']) is str and len(args['ref'])==20,'CHECK_SCENE_STEP')
    view,offered=pending
    row=offered.get(args['ref'])
    require(row is not None,'EXPIRED_OR_USED')
    to=args['to']
    require(to in reference(row),'CHECK_SCENE_EFFECT')
    require(('expect' in args)==(to=='reveal'),'CHECK_SCENE_EFFECT')
    require(('text' in args)==(to=='fill'),'CHECK_SCENE_EFFECT')
    if to=='fill':
        native.validate({'op':'type','text':args['text']})
        require(args['text'].strip(),'SINGLE_LINE_TEXT_ONLY')
    if to=='reveal':
        expect=args['expect']
        require(type(expect) is dict and expect.keys()=={'role','label'} and
                expect['role']!='image' and expect['role'] in view.args['roles']
                and control_map.safe_label(expect['label']),
                'CHECK_SCENE_EFFECT')
        require(not any(key(r)==key(expect) for r in view.rows),'ALREADY_VISIBLE')
    return view,row


def act(view,row,args):
    """One guarded native dispatch. No model-supplied coordinates or new deadline."""
    w,b=view.win,view.binding
    remaining(w,view.proof)
    view.current()
    activity=w.activity()
    if activity!=tuple(view.proof['activity']):
        # A user's mouse movement is not a cancellation. Require an unchanged
        # reviewed scene before proceeding and still honor the original expiry.
        require(w.observation_ready(),'USER_ACTIVE')
    fresh,preview=read(w,b,view.args)
    require(w.activity()==activity,'USER_ACTIVE')
    view.current()
    if (fresh.rows!=view.rows or fresh.area!=view.area or
            fresh.proof['image']!=view.proof['image']):
        # The old choice is consumed even though input was withheld. No
        # automatic remapping of a position or effect to another control.
        return fresh.reply(preview,status='needs_review',reason='SCENE_CHANGED',delivery='not_sent',
                           verified=False,automatic_retry=False,delta=changes(view.rows,fresh.rows))
    if args['to']=='fill':
        import scene_field
        after=scene_field.fill(view,row,args['text'],activity)
        view.current()
        current,preview=read(w,b,view.args,settle=True)
        require(w.activity()==after and not any(r['role']=='edit' for r in current.rows),
                'FIELD_UNCONFIRMED')
        return current.reply(preview,status='verified',verified=True,delivery='sent',
                    automatic_retry=False,step=row['index'],delta=changes(view.rows,current.rows),
                    entry_verified=True)
    x,y,width,height=row['box']
    point=[x+width//2,y+height//2]
    guard=dict(name_is=row['label'],role=row['role'],point=point,box=row['box'])
    hit=_hit(w,b,b.target.bounds[0]+point[0],b.target.bounds[1]+point[1])
    require(hit==row['hit'],'HIT_CHANGED')
    proof=dict(view.proof,activity=list(activity),guard_hit=hit,control_state=row['state'],
               guard=native._guard_digest(guard,semantic=True))
    result,_=native.apply_once(w,proof,dict(op='click',point=point),timeout=70,click_guard=guard)
    require(result.get('dispatched') is True and result.get('guarded_click') is True,'UNKNOWN_CLICK_RESULT')


def satisfied(args,previous,row,current):
    if args['to']=='inspect':
        # Observations, including new labels, are evidence for the model.
        # They never prove completion of a task with an unspecified result.
        delta=changes(previous,current)
        return bool(delta['added'] or delta['removed'] or delta['changed'] or delta['images_changed'])
    expected=args.get('expect',row)
    actual=unique(current).get(key(expected))
    if not actual or not actual.get('rendered') or actual.get('visual_text','matched')!='matched':return False
    return args['to']=='reveal' or actual['state']==args['to']


def confirm(view,row,args):
    w=view.win
    until=time.monotonic()+2.5
    first=None
    while True:
        b=view.current(after=True)
        phase('verify')
        current,preview=read(w,b,view.args,settle=first is None)
        require(time.monotonic()<until,'EFFECT_UNCONFIRMED')
        if satisfied(args,view.rows,row,current.rows):
            if (first and first.binding==b and first.rows==current.rows and first.area==current.area
                    and first.proof['image']==current.proof['image']):
                require(first.proof['activity']==current.proof['activity'],'USER_ACTIVE')
                verified=args['to']!='inspect'
                return current.reply(preview,status='verified' if verified else 'observed',
                           verified=verified,delivery='sent',automatic_retry=False,
                           delta=changes(view.rows,current.rows),step=row['index'])
            first=current
        else:first=None
        time.sleep(.03)


def step(desktop,args,pending):
    view,row=select(args,pending)
    require(getattr(view.win,'_desktop',view.win) is desktop,'TARGET_CHANGED')
    try:
        try:replaced=act(view,row,args)
        except ValueError as exc:
            control=getattr(desktop,'control',None)
            if (str(exc)!='USER_ACTIVE' or not control or control.delivery!='not_sent'):raise
            control.settle(view.binding.target.hwnd,time.monotonic()+1.25)
            # Only the proven pre-dispatch case. Recheck the entire original
            # scene, including location, owner, pixels, activity and expiry.
            replaced=act(view,row,args)
        if replaced:return replaced
        return confirm(view,row,args)
    except Exception as exc:
        # An uncertain delivery and a definite pre-dispatch stop differ. Neither
        # grants a retry or a reference from a partly observed new screen.
        reason=safe_code(exc)
        delivery=getattr(getattr(desktop,'control',None),'delivery','unknown')
        stop=reason in ('ESC_STOPPED','REQUEST_CANCELLED')
        return None,dict(status='stopped',reason=reason,delivery=delivery,verified=False,
                         automatic_retry=False,next='stop' if stop else 'inspect_without_replay')

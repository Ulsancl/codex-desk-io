"""Repeat a reviewed drawing in one foreground Paint canvas. No keyboard or file actions."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import sys
import time

if __package__ in ('',None):
    sys.path.insert(0,str(Path(__file__).resolve().parent))

import drag
import paint_reference
import native
from frame_digest import rgb_digest
from window_frame import require, no_duplicates

LIMIT=128


def inside(box,pt):
    return box[0]<=pt[0]<box[2] and box[1]<=pt[1]<box[3]


def contains(a,b):
    return a[0]<=b[0]<b[2]<=a[2] and a[1]<=b[1]<b[3]<=a[3]


def validate(plan):
    require(type(plan) is dict and set(plan)-{'panels','checkpoint'}=={'document','hwnd','size','workspace','canvas','controls',
                                               'steps','start_rgb'},'BAD_PAINT_PLAN')
    require(plan['document'] in drag.UNTITLED and type(plan['hwnd']) is int and
            0<plan['hwnd']<=0xffffffff,'UNTITLED_PAINT_REQUIRED')
    size=plan['size']
    require(type(size) is list and len(size)==2 and all(type(i) is int and 1<=i<=65536 for i in size)
            and size[0]*size[1]<=16777216,'BAD_PAINT_SIZE')
    work=drag.rectangle(plan['workspace'])
    area=drag.rectangle(plan['canvas'])
    require(contains((0,0,*size),work) and contains(work,area) and
            min(area[2]-area[0],area[3]-area[1])>=40,'BAD_PAINT_AREA')
    controls=plan['controls']
    require(type(controls) is list and len(controls)<=32,'BAD_PAINT_CONTROLS')
    allowed=set()
    for pt in controls:
        native.validate(dict(op='click',point=pt))
        require(inside(work,pt) and not inside(area,pt) and tuple(pt) not in allowed,'BAD_TOOL_POINT')
        allowed.add(tuple(pt))
    steps=plan['steps']
    require(type(steps) is list and 1<=len(steps)<=LIMIT,'BAD_STEPS')
    def is_hash(s):return type(s) is str and bool(re.fullmatch('[0-9a-f]{64}',s))
    prev=plan['start_rgb']
    require(is_hash(prev),'BAD_FRAME_SIGNATURE')
    draws=0
    for index,step in enumerate(steps):
        require(type(step) is dict and set(step)=={'action','rgb'},'BAD_PAINT_STEP')
        a=step['action']
        native.validate(a)
        op=a['op']
        if op=='drag':
            require(a['document']==plan['document'],'DRAG_DOCUMENT_CHANGED')
            drag.validate(a['path'],plan['canvas'])
            draws+=1
        elif op=='click':
            if not inside(area,a['point']):
                require(tuple(a['point']) in allowed,'UNREVIEWED_TOOL')
        else:
            require(op=='move' and index==len(steps)-1 and inside(work,a['point']),'PAINT_MOUSE_ONLY')
        require(is_hash(step['rgb']) and prev!=step['rgb'],'EXPECTED_CHANGE_REQUIRED')
        prev=step['rgb']
    require(draws,'NO_STROKES')
    first=plan.get('checkpoint',0)
    require(type(first) is int and 0<=first<len(steps),'BAD_CHECKPOINT')
    return work,area


def signature(image,workspace):
    """SHA-256 of the exact RGB bytes of [left,top,width,height], without scaling."""
    return rgb_digest(image,drag.rectangle(workspace)).hex()


def from_reviewed_frames(*,document,hwnd,canvas,workspace,controls,actions,frames,panels=None):
    """Compile known local input and reviewed RGB frames. Never dispatch or open a file."""
    require(type(actions) is list and 1<=len(actions)<=LIMIT,'BAD_STEPS')
    it=iter(frames)
    initial=next(it,None)
    require(initial is not None and initial.mode=='RGB','BAD_FIRST_FRAME')
    plan=copy.deepcopy(dict(document=document,hwnd=hwnd,canvas=canvas,workspace=workspace,
                            size=list(initial.size),controls=controls,
                            start_rgb=signature(initial,workspace),
                            steps=[dict(action=a,rgb='') for a in actions]))
    def reviewed():
        yield initial
        for step in plan['steps']:
            f=next(it,None)
            require(f is not None and f.mode=='RGB' and f.size==initial.size,'BAD_FRAME_COUNT')
            step['rgb']=signature(f,workspace)
            yield f
        require(next(it,None) is None,'BAD_FRAME_COUNT')
    boxes=[] if panels is None else panels
    plan['panels']=paint_reference.samples(plan,boxes,reviewed())
    validate(plan)
    paint_reference.unpack(plan)
    require(len(json.dumps(plan,ensure_ascii=False,separators=(',',':')).encode('utf8'))<=1048576,
            'REQUEST_TOO_LARGE')
    return plan


def _anchor(b):
    t=b.target
    return native.digest([t.hwnd,t.pid,t.app,t.kind,t.bounds,b.process_start,b.client,b.dpi])


def prepare(win,plan):
    work,area=validate(plan)
    panels=paint_reference.unpack(plan)
    index=plan.get('checkpoint',0)
    hwnd,title=native.named_target(win,'paint',plan['document'],plan['hwnd'])
    proof,image=native.observe(win,'paint',title,hwnd,prepare=True)
    b=native.exact_binding(win,hwnd,'paint',title)
    require(native.digest(b)==proof['window'] and list(image.size)==plan['size'],'TARGET_CHANGED')
    drag.rectangle(plan['canvas'],b)
    if not index:
        require(image.crop(area).getextrema()==((255,255),)*3,'WHITE_CANVAS_REQUIRED')
    expected=plan['steps'][index-1]['rgb'] if index else plan['start_rgb']
    require(paint_reference.matches(image,work,expected,panels,index),'INITIAL_WORKSPACE_MISMATCH')
    for step in plan['steps']:native.check_action(b,step['action'])
    require(tuple(proof['activity'])==win.activity(),'USER_ACTIVE')
    proof.update(paint_repeat=native.digest(plan),anchor=_anchor(b))
    native.remaining(win,proof)
    return proof,image


def _after(win,proof,b,step,timeout,work,panels,index):
    """Only poll for the expected result. Never resubmit even on a timeout."""
    end=time.perf_counter()+timeout
    a=step['action']
    dst=a['path'][-1] if a['op']=='drag' else a['point']
    hwnd=b.target.hwnd
    expected=b.target.title_digest
    checks=0
    while True:
        native.check(win)
        native.remaining(win,proof)
        require(win.active()==hwnd,'FOREGROUND_CHANGED')
        caption=win.caption(hwnd)
        title=hashlib.sha256(caption.encode('utf8')).hexdigest()
        if title!=expected:
            require(caption.startswith('*') and hashlib.sha256(caption[1:].encode('utf8')).hexdigest()==expected,
                    'TARGET_CHANGED')
        try:
            new=native.exact_binding(win,hwnd,'paint',title)
        except ValueError as exc:
            if str(exc)!='GUI_BUSY' or time.perf_counter()>=end:raise
            time.sleep(.008)
            continue
        require(_anchor(new)==proof['anchor'],'TARGET_CHANGED')
        activity=win.activity()
        require((activity[1]-new.target.bounds[0],activity[2]-new.target.bounds[1])==tuple(dst),
                'POINTER_MOVED')
        image=native.stable_frame(win,new)
        checks+=1
        if paint_reference.matches(image,work,step['rgb'],panels,index):
            native.check(win)
            require(activity==win.activity(),'USER_ACTIVE')
            return new,image,activity,checks
        if time.perf_counter()>=end:raise ValueError('CHECK_PAINT_RESULT')
        time.sleep(.008)


def repeat(win,proof,plan,stats,*,timeout=1.65):
    require(type(proof) is dict and proof.pop('v',None)==1 and proof.get('app')=='paint',
            'INVALID_TICKET')
    plan=copy.deepcopy(plan)
    work,_=validate(plan)
    panels=paint_reference.unpack(plan)
    require(proof.get('paint_repeat')==native.digest(plan) and proof.get('hwnd')==plan['hwnd'],
            'PAINT_PLAN_CHANGED')
    totals={'review':0.,'input':0.,'match':0.}
    first=plan.get('checkpoint',0)
    stats.update(completed=first,attempted=first,checkpoint=first,captures=0,events=0,drags=0,step_ms=[],total_ms=totals,
                 verified=False,retry=False)
    with win.exclusive():
        for i,step in enumerate(plan['steps'][first:],first):
            start=time.perf_counter()
            action=step['action']
            proof['drag_area']=plan['canvas']
            baseline=tuple(proof['activity'])
            b,_=native._preflight(win,proof,action,None,baseline)
            require(_anchor(b)==proof['anchor'],'TARGET_CHANGED')
            t1=time.perf_counter()
            stats['attempted']=i+1
            stats['events']+=native.dispatch_reviewed(win,b,action,baseline,proof)
            t2=time.perf_counter()
            new,image,activity,n=_after(win,proof,b,step,timeout,work,panels,i+1)
            stats['captures']+=n
            stats['drags']+=int(action['op']=='drag')
            # Same initial dual-clock deadline for the entire job. Preserve the
            # complete current frame for the independent next preflight.
            proof.update(window=native.digest(new),image=native.framehash(image),
                         activity=list(activity),title=new.target.title_digest)
            native.remaining(win,proof)
            native.check(win)
            t3=time.perf_counter()
            totals['review']+=t1-start
            totals['input']+=t2-t1
            totals['match']+=t3-t2
            stats['step_ms'].append(round((t3-start)*1000,3))
            stats['completed']=i+1
        # The pointer coordinates in the status bar can finish painting after
        # the workspace. Require two consecutive identical complete images.
        until=time.perf_counter()+min(timeout,.65)
        previous=proof['image']
        while True:
            native.check(win)
            native.remaining(win,proof)
            require(win.activity()==activity,'USER_ACTIVE')
            final=native.stable_frame(win,new)
            require(win.activity()==activity,'USER_ACTIVE')
            seen=native.framehash(final)
            if seen==previous:break
            require(time.perf_counter()<until and
                    paint_reference.matches(final,work,step['rgb'],panels,i+1),'FINAL_SCENE_CHANGED')
            previous=seen
        native.check(win)
        native.remaining(win,proof)
    stats.update(verified=True,total_ms={k:round(v*1000,3) for k,v in totals.items()})
    return final


def main():
    parser=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    opts=parser.add_mutually_exclusive_group(required=True)
    opts.add_argument('--prepare',action='store_true')
    opts.add_argument('--execute',metavar='TICKET')
    parser.add_argument('--image-out',required=True)
    args=parser.parse_args()
    start=time.perf_counter()
    result={}
    win=None
    try:
        out=native.output_path(args.image_out)
        raw=sys.stdin.buffer.read(1048577)
        require(len(raw)<=1048576,'REQUEST_TOO_LARGE')
        plan=json.loads(raw.decode('utf-8-sig'),object_pairs_hook=no_duplicates)
        validate(plan)
        win=native.Desktop()
        with native.active_request(win):
            if args.prepare:
                proof,image=prepare(win,plan)
            else:
                proof=native.consume(args.execute)
                image=repeat(win,proof,plan,result)
            native.check(win)
            with out.open('xb') as stream:image.save(stream,format='PNG',compress_level=2)
            if args.prepare:
                result.update(ticket=native.save_proof(proof),ttl_ms=native.remaining(win,proof),
                              steps=len(plan['steps']),checkpoint=plan.get('checkpoint',0),prepared=True)
            win.control.finish()
        result['ms']=round((time.perf_counter()-start)*1000,3)
        print(json.dumps(result))
        return 0
    except Exception as exc:
        reason=str(exc) if type(exc) in (RuntimeError,ValueError) else ''
        if reason.startswith('DELIVERY_UNKNOWN '):reason='DELIVERY_UNKNOWN'
        if not re.fullmatch('[A-Z_]{1,72}',reason):reason='INSPECT_PAINT'
        print(json.dumps(dict(error=reason,retry=False,completed=result.get('completed',0),
                              captured=result.get('captures',0),timings=result.get('step_ms',[]),
                              attempted=result.get('attempted',0),
                              elapsed_ms=round(1000*(time.perf_counter()-start),3))))
        return 1
    finally:
        if win:win.control.close()


if __name__=='__main__':sys.exit(main())

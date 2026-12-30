"""New drawings in Paint. Interpret reviewed control points, never render artwork or load a reference."""
from __future__ import annotations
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

from PIL import ImageChops
import drag
import native
from window_frame import require,no_duplicates

MAX_COMMANDS=112
MAX_SPANS=32000


def anchor(b):
    t=b.target
    return native.digest([t.hwnd,t.pid,t.app,t.kind,t.bounds,b.process_start,b.client,b.dpi])


def inside(p,box):
    return box[0]<=p[0]<box[2] and box[1]<=p[1]<box[3]


def rect(points,pad=0):
    xs,ys=zip(*points)
    return min(xs)-pad,min(ys)-pad,max(xs)+1+pad,max(ys)+1+pad


def smooth(p,loop):
    """Interpolate the artist's waypoints; the only output is a mouse path."""
    require(len(p)>=3 and (not loop or p[0]!=p[-1]),'BAD_CURVE')
    v=[p[-1] if loop else p[0],*p,*([p[0],p[1]] if loop else [p[-1]])]
    out=[p[0]]
    for i in range(len(v)-3):
        a,b,c,d=v[i:i+4]
        # Split a cubic until both control points lie close to the chord.
        u=[b[j]+(c[j]-a[j])/6 for j in (0,1)]
        w=[c[j]-(d[j]-b[j])/6 for j in (0,1)]
        def half(l,r):return [(l[j]+r[j])/2 for j in (0,1)]
        def append(a,b,c,d,depth):
            dx,dy=d[0]-a[0],d[1]-a[1]
            def near(pt):
                x,y=pt[0]-a[0],pt[1]-a[1]
                t=max(0,min(1,(x*dx+y*dy)/max(1,dx*dx+dy*dy)))
                return (x-t*dx)**2+(y-t*dy)**2<=1.0
            if near(b) and near(c):
                point=[round(d[0]),round(d[1])]
                if point!=out[-1]:out.append(point)
                require(len(out)<=drag.MAX_VERTICES,'TOO_MANY_CURVE_POINTS')
                return
            require(depth<12,'BAD_CURVE')
            ab,bc,cd=half(a,b),half(b,c),half(c,d)
            l,r=half(ab,bc),half(bc,cd)
            mid=half(l,r)
            append(a,ab,l,mid,depth+1)
            append(mid,r,cd,d,depth+1)
        append(b,u,w,c,0)
    return out


def compile_plan(p):
    fields={'hwnd','document','size','canvas','units','tools','colors','widths','commands'}
    require(type(p) is dict and fields<=p.keys()<=fields|{'current_canvas','initial_tool'},'BAD_DRAWING')
    require(type(p['hwnd']) is int and 0<p['hwnd']<=0xffffffff and
            p['document'] in drag.UNTITLED,'UNTITLED_PAINT_REQUIRED')
    for v in (p['size'],p['units']):
        require(type(v) is list and len(v)==2 and all(type(i) is int and 40<=i<=65536 for i in v),
                'BAD_DIMENSIONS')
    width,height=p['size']
    box=drag.rectangle(p['canvas'])
    l,t,r,b=box
    require(width*height<=16777216 and 0<l<r<=width and 0<t<b<=height and
            min(r-l,b-t)>=40 and (r-l)*(b-t)<=8388608,'BAD_CANVAS')
    if 'current_canvas' in p:
        require(type(p['current_canvas']) is str and re.fullmatch('[0-9a-f]{64}',p['current_canvas']),
                'BAD_CURRENT_CANVAS')
    mode=p.get('initial_tool','brush')
    require(mode in ('brush','bucket') and (mode=='brush' or 'current_canvas' in p),'BAD_INITIAL_TOOL')
    require(type(p['tools']) is dict and set(p['tools'])=={'primary','brush','bucket','park'},
            'BAD_TOOLS')
    seen=set()
    for group,limit in (('tools',4),('widths',6),('colors',24)):
        targets=p[group]
        require(type(targets) is dict and len(targets)<=limit,'BAD_TOOLS')
        for name,pt in targets.items():
            require(type(name) is str and re.fullmatch(r'[a-z][a-z0-9_]{0,20}',name),'BAD_TOOL_NAME')
            native.validate(dict(op='click',point=pt))
            x,y=pt
            require(0<x<width and 0<y<height and tuple(pt) not in seen,'BAD_TOOL_POINT')
            seen.add(tuple(pt))
            if group=='widths':require(x<l and t<y<b,'WIDTH_NOT_ON_SIDE')
            elif group=='tools' and name=='park':
                require((x<l or x>=r) and t<y<b,'PARK_OUTSIDE_ART')
            else:require(y<t,'TOOL_NOT_ABOVE_CANVAS')
    def points(args):
        require(len(args)%2==0 and 2<=len(args)<=2*drag.MAX_VERTICES,'BAD_WAYPOINTS')
        out=[]
        for x,y in zip(args[::2],args[1::2]):
            u,v=p['units']
            require(type(x) is int and type(y) is int and 0<=x<u and 0<=y<v,'WAYPOINT_OUTSIDE')
            xy=[l+round((r-l)*x/u),t+round((b-t)*y/v)]
            require(inside(xy,box) and (not out or out[-1]!=xy),'BAD_WAYPOINT')
            out.append(xy)
        return out
    cmds=p['commands']
    require(type(cmds) is list and 1<=len(cmds)<=MAX_COMMANDS,'BAD_COMMAND_COUNT')
    result=[]
    for cmd in cmds:
        require(type(cmd) is list and cmd and type(cmd[0]) is str,'BAD_GESTURE')
        kind,*args=cmd
        region=None
        if kind in ('line','curve','loop'):
            require(mode=='brush','NEED_BRUSH')
            path=points(args)
            if kind!='line':path=smooth(path,kind=='loop')
            drag.validate(path,p['canvas'])
            a=dict(op='drag',document=p['document'],path=path)
        elif kind=='dot':
            require(mode=='brush' and len(args)==2,'NEED_BRUSH')
            a=dict(op='click',point=points(args)[0])
        elif kind=='pour':
            require(mode=='bucket' and len(args)==6,'NEED_BUCKET')
            seed,tl,br=points(args)
            # The inclusive last grid cell covers the last physical pixel,
            # also at non-unit scale. The click remains at the seed.
            region=(*tl,l+((args[4]+1)*(r-l)+p['units'][0]-1)//p['units'][0],
                    t+((args[5]+1)*(b-t)+p['units'][1]-1)//p['units'][1])
            require(inside(seed,region),'BAD_FILL_BOUNDS')
            a=dict(op='click',point=seed)
        elif kind in ('color','width'):
            controls=p[kind+'s']
            require(len(args)==1 and type(args[0]) is str and args[0] in controls,'UNKNOWN_CONTROL')
            require(kind!='width' or mode=='brush','NEED_BRUSH')
            a=dict(op='click',point=controls[args[0]])
        else:
            require(not args and kind in ('brush','bucket','park') and kind!=mode,'BAD_TOOL_SWITCH')
            if kind!='park':mode=kind
            a=dict(op='move' if kind=='park' else 'click',point=p['tools'][kind])
        native.validate(a)
        result.append((kind,a,region))
    require(any(k in ('curve','line','loop','pour','dot') for k,_,_ in result),'NO_ART')
    require(result[-1][0]=='park','PARK_POINTER_LAST')
    return result


def equal_pixels(image,color):
    """A read-only comparison against an observed RGB value."""
    layers=[ch.point([int(i==v) for i in range(256)]) for ch,v in zip(image.split(),color)]
    return ImageChops.darker(layers[0],ImageChops.darker(layers[1],layers[2])).tobytes()


def component(image,canvas,seed,bounds,check):
    """Measure a 4-connected component of the *live* canvas before using Paint's bucket."""
    x,y,u,v=canvas
    width=u-x
    raw=bytearray(equal_pixels(image.crop(canvas),image.getpixel(tuple(seed))))
    spans=[]
    pending=[(seed[1]-y)*width+seed[0]-x]
    while pending:
        off=pending.pop()
        if not raw[off]:continue
        if len(spans)%128==0:check()
        row=off//width
        start=row*width
        a=raw.rfind(0,start,off)+1
        if a==0:a=start
        end=raw.find(0,off,start+width)
        if end<0:end=start+width
        require(inside((a-start+x,row+y),bounds) and inside((end-1-start+x,row+y),bounds),
                'FILL_WOULD_ESCAPE')
        raw[a:end]=bytes(end-a)
        spans.append((a,end))
        require(len(spans)<=MAX_SPANS,'COMPLEX_FILL')
        for delta in (-width,width):
            left,right=a+delta,end+delta
            if left<0 or right>len(raw):continue
            i=raw.find(1,left,right)
            while i>=0:
                pending.append(i)
                require(len(pending)<=MAX_SPANS,'COMPLEX_FILL')
                gap=raw.find(0,i,right)
                if gap<0:break
                i=raw.find(1,gap,right)
    return spans

def canvas_digest(image,p):
    return native.rgb_digest(image,drag.rectangle(p['canvas'])).hex()


def _ink_path(path):
    return [(x,y) for x,y,_ in drag.pixels(path)]


def coverage(image,points,ink):
    """Return the number of centerline pixels carrying the requested solid color."""
    read=image.load()
    return sum(read[x,y]==ink for x,y in points)


def _tip_only(image,points,ink,center):
    """Detect a possible brush preview, never use this as proof of a stroke."""
    read=image.load()
    count=0
    for x,y in points:
        pixel=read[x,y]
        if pixel==ink:continue
        if abs(x-center[0])>42 or abs(y-center[1])>42:return False
        if any(abs(a-b)>2 for a,b in zip(pixel,ink)):return False
        count+=1
    return 0<count<=max(1,len(points)//20)


def _width_changed(previous,current,center):
    # Paint's track and thumb may be exactly the same color at the center.
    # Check the flanks of the knob as well. A mere hover elsewhere cannot pass.
    x,y=center
    if previous.getpixel(center)!=current.getpixel(center):return True
    color=current.getpixel(center)
    def extent(frame,sign):
        for d in range(1,22):
            if not 0<=x+sign*d<frame.width or frame.getpixel((x+sign*d,y))!=color:return d-1
        return 21
    left,right=extent(current,-1),extent(current,1)
    return min(left,right)>=4 and left+right>=extent(previous,-1)+extent(previous,1)+4


def _within_drawing(before,after,canvas,allowed,last_tip):
    """Reject changes to artwork outside the approved stroke or fill limits."""
    x,y,r,b=canvas
    changed=ImageChops.difference(before.crop(canvas),after.crop(canvas))
    def local(box):
        a,d,u,v=box
        return max(0,a-x),max(0,d-y),min(r,u)-x,min(b,v)-y
    changed.paste((0,0,0),local(allowed))
    if last_tip:changed.paste((0,0,0),local(rect([last_tip],42)))
    return changed.getbbox() is None


def _read_after(win,p,proof,previous,binding,step,stats,tip,ink,timeout):
    kind,a,bounds=step
    target=binding.target
    hwnd=target.hwnd
    dst=a['path'][-1] if a['op']=='drag' else a['point']
    canvas=drag.rectangle(p['canvas'])
    primary=tuple(p['tools']['primary'])
    center=tuple(dst)
    started=time.perf_counter()
    deadline=started+timeout
    candidate=None
    hover=None
    lifted=False
    expected=ink
    if kind=='color':expected=previous.getpixel(center)
    path=_ink_path(a['path']) if a['op']=='drag' else [center]
    art=kind in ('line','loop','curve','dot','pour')
    while True:
        native.check(win)
        native.remaining(win,proof)
        require(win.active()==hwnd,'FOREGROUND_CHANGED')
        caption=win.caption(hwnd)
        title=hashlib.sha256(caption.encode('utf8')).hexdigest()
        if title!=target.title_digest:
            require(caption.startswith('*') and
                    hashlib.sha256(caption[1:].encode('utf8')).hexdigest()==target.title_digest,
                    'TARGET_CHANGED')
        try:
            new=native.exact_binding(win,hwnd,'paint',title)
        except ValueError as exc:
            if str(exc)!='GUI_BUSY' or time.perf_counter()>=deadline:raise
            time.sleep(.01)
            continue
        require(anchor(new)==proof['anchor'],'TARGET_CHANGED')
        activity=win.activity()
        destination=tuple(p['tools']['park']) if lifted else center
        require((activity[1]-target.bounds[0],activity[2]-target.bounds[1])==destination,'POINTER_MOVED')
        current=native.stable_frame(win,new)
        stats['reads']+=1
        require(win.activity()==activity,'USER_ACTIVE')
        ready=current.getpixel(primary)==expected
        if art:
            if ready and a['op']=='drag' and not lifted and time.perf_counter()-started>=.17 and _tip_only(current,path,ink,center):
                # Snapshot the stationary preview twice. A guarded, buttons-up
                # move to the explicitly reviewed margin can reveal the stroke.
                # Neither the original drag nor a click is ever repeated.
                key=(native.framehash(current),activity,new)
                if hover==key:
                    require(_within_drawing(previous,current,canvas,rect(path,42),tip),
                            'OUTSIDE_EXPECTED_REGION')
                    review=dict(proof,window=native.digest(new),image=key[0],
                                activity=list(activity),title=new.target.title_digest)
                    lift=dict(op='move',point=p['tools']['park'])
                    fresh,_=native._preflight(win,review,lift,None,activity)
                    stats['events']+=native.dispatch_reviewed(win,fresh,lift,activity,review)
                    stats['cursor_lifts']+=1
                    lifted=True
                    candidate=None
                    continue
                hover=key
            ready=ready and current.getpixel(center)==ink
            if ready and a['op']=='drag':ready=coverage(current,path,ink)==len(path)
        elif kind=='width':
            ready=ready and _width_changed(previous,current,center)
            # Require the temporary size example to disappear. The previous
            # brush hover can leave the canvas as the pointer reaches the UI.
            if ready and tip:
                ready=_within_drawing(previous,current,canvas,rect([tip],42),None)
            elif ready:ready=ImageChops.difference(previous.crop(canvas),current.crop(canvas)).getbbox() is None
        elif kind in ('brush','bucket'):
            tile=rect([center],28)
            ready=ready and ImageChops.difference(previous.crop(tile),current.crop(tile)).getbbox() is not None
        elif kind=='color':
            ready=ready and expected!=ink
        observed=native.framehash(current) if ready else None
        if art and observed==proof['image']:ready=False
        now=time.perf_counter()
        if ready and candidate and candidate[0]==(observed,activity,new) and now-candidate[1]>=.035:
            if art:
                limit=bounds if kind=='pour' else rect(path,42)
                require(_within_drawing(previous,current,canvas,limit,tip),'OUTSIDE_EXPECTED_REGION')
                if kind=='pour':
                    actual=equal_pixels(current.crop(canvas),ink)
                    require(all(actual.find(0,start,end)==-1 for start,end in stats['_spans']),
                            'INCOMPLETE_FILL')
                    stats['filled_pixels']+=sum(end-start for start,end in stats.pop('_spans'))
                elif a['op']=='drag':
                    stats['centerline_samples']+=len(path)
                    stats['centerline_exact']+=coverage(current,path,ink)
            elif kind!='width':
                require(_within_drawing(previous,current,canvas,(canvas[0],canvas[1],canvas[0],canvas[1]),tip),
                        'UNEXPECTED_CANVAS_CHANGE')
            if tip:
                # When the pointer has moved away, recheck the previous mark
                # without its brush overlay. Skip only intentional overpainting.
                if not art or (kind!='pour' and not inside(tip,rect(path,42))):
                    require(current.getpixel(tuple(tip))==previous.getpixel(tuple(tip)),'TIP_NOT_PERSISTENT')
                    stats['tip_checks']+=1
            native.check(win)
            return new,current,activity,observed,lifted
        if now>=deadline:raise ValueError('CHECK_DRAWING_RESULT')
        if not ready:candidate=None
        elif not candidate or candidate[0]!=(observed,activity,new):
            candidate=((observed,activity,new),now)
        time.sleep(.03 if kind=='width' and not ready else .006)


def prepare(win,p):
    steps=compile_plan(p)
    hwnd,title=native.named_target(win,'paint',p['document'],p['hwnd'])
    proof,image=native.observe(win,'paint',title,hwnd,prepare=True)
    b=native.exact_binding(win,hwnd,'paint',title)
    require(list(image.size)==p['size'] and native.digest(b)==proof['window'],'TARGET_CHANGED')
    box=drag.rectangle(p['canvas'],b)
    if 'current_canvas' in p:
        require(canvas_digest(image,p)==p['current_canvas'],'CHECK_CANVAS')
    else:
        require(image.crop(box).getextrema()==((255,255),)*3,'WHITE_CANVAS_REQUIRED')
    for _,a,_ in steps:native.check_action(b,a)
    for pt in p['tools'].values():native.check_action(b,dict(op='move',point=pt))
    ink=image.getpixel(tuple(p['tools']['primary']))
    for kind,a,_ in steps:
        if kind=='color':
            new=image.getpixel(tuple(a['point']))
            require(new!=ink,'CHECK_SWATCH')
            ink=new
    require(tuple(proof['activity'])==win.activity(),'USER_ACTIVE')
    proof.update(paint_live=native.digest(p),anchor=anchor(b))
    native.remaining(win,proof)
    return proof,image


def execute(win,proof,p,stats,timeout=2.5):
    require(type(proof) is dict and proof.pop('v',None)==1 and proof.get('app')=='paint','INVALID_TICKET')
    p=copy.deepcopy(p)
    steps=compile_plan(p)
    require(proof.get('paint_live')==native.digest(p) and proof.get('hwnd')==p['hwnd'],'DRAWING_PLAN_CHANGED')
    proof['drag_area']=p['canvas']
    stats.update(completed=0,attempted=0,reads=0,events=0,drags=0,dots=0,pours=0,tip_checks=0,cursor_lifts=0,centerline_samples=0,
                 centerline_exact=0,filled_pixels=0,step_ms=[],verified=False,retry=False)
    totals={'preflight':0.,'input':0.,'result':0.}
    canvas=drag.rectangle(p['canvas'])
    tip=None
    with win.exclusive():
        for i,step in enumerate(steps):
            start=time.perf_counter()
            kind,a,bounds=step
            b,_,before=native._preflight(win,proof,a,None,tuple(proof['activity']),return_image=True)
            require(anchor(b)==proof['anchor'],'TARGET_CHANGED')
            ink=before.getpixel(tuple(p['tools']['primary']))
            if kind=='pour':
                require(before.getpixel(tuple(a['point']))!=ink,'FILL_ALREADY_PRESENT')
                stats['_spans']=component(before,canvas,a['point'],bounds,lambda:native.check(win))
            elif kind=='dot':require(before.getpixel(tuple(a['point']))!=ink,'DOT_ALREADY_PRESENT')
            elif a['op']=='drag':
                points=_ink_path(a['path'])
                require(coverage(before,points,ink)<len(points),'STROKE_ALREADY_PRESENT')
            elif kind=='color':require(before.getpixel(tuple(a['point']))!=ink,'CHECK_SWATCH')
            t1=time.perf_counter()
            stats['attempted']=i+1
            stats['events']+=native.dispatch_reviewed(win,b,a,tuple(proof['activity']),proof)
            t2=time.perf_counter()
            new,image,activity,observed,lifted=_read_after(win,p,proof,before,b,step,stats,tip,ink,timeout)
            proof.update(window=native.digest(new),image=observed,activity=list(activity),title=new.target.title_digest)
            tip=(a['path'][-1] if a['op']=='drag' else a['point'] if kind=='dot' else None)
            if lifted:tip=None
            stats['completed']+=1
            stats['drags']+=int(a['op']=='drag')
            stats['pours']+=int(kind=='pour')
            stats['dots']+=int(kind=='dot')
            native.remaining(win,proof)
            native.check(win)
            end=time.perf_counter()
            totals['preflight']+=t1-start
            totals['input']+=t2-t1
            totals['result']+=end-t2
            stats['step_ms'].append(round((end-start)*1000,3))
    stats.update(verified=True,stages_ms={k:round(v*1000,3) for k,v in totals.items()})
    return image


def main():
    parser=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--prepare',action='store_true')
    mode.add_argument('--execute',metavar='TICKET')
    parser.add_argument('--image-out',required=True)
    args=parser.parse_args()
    start=time.perf_counter()
    result={}
    win=None
    try:
        out=native.output_path(args.image_out)
        raw=sys.stdin.buffer.read(65537)
        require(len(raw)<=65536,'REQUEST_TOO_LARGE')
        plan=json.loads(raw.decode('utf-8-sig'),object_pairs_hook=no_duplicates)
        steps=compile_plan(plan)
        win=native.Desktop()
        with native.active_request(win):
            if args.prepare:
                proof,image=prepare(win,plan)
            else:
                image=execute(win,native.consume(args.execute),plan,result)
            native.check(win)
            with out.open('xb') as stream:image.save(stream,format='PNG',compress_level=2)
            if args.prepare:
                result.update(ticket=native.save_proof(proof),ttl_ms=native.remaining(win,proof),
                              commands=len(steps),prepared=True)
            win.control.finish()
        result['ms']=round((time.perf_counter()-start)*1000,3)
        print(json.dumps(result))
        return 0
    except Exception as exc:
        reason=str(exc) if type(exc) in (RuntimeError,ValueError) else ''
        if reason.startswith('DELIVERY_UNKNOWN '):reason='DELIVERY_UNKNOWN'
        if not re.fullmatch('[A-Z_]{1,72}',reason):reason='INSPECT_PAINT'
        result.pop('_spans',None)
        result.update(error=reason,verified=False,retry=False,elapsed_ms=round((time.perf_counter()-start)*1000,3))
        print(json.dumps(result))
        return 1
    finally:
        if win:win.control.close()


if __name__=='__main__':sys.exit(main())

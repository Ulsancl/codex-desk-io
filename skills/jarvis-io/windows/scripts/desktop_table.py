"""Read a named intersection from a visible ruled table. No navigation, edits or on-disk reads."""
from __future__ import annotations

from collections import defaultdict
import re
import time

import native
from controls import _hit
from desktop_control import select_binding
from desktop_seek import EDITORS,viewport
from office_visible import PointReader
from row_cells import checked_labels,checked_values,selection
from viewport_words import agree,canonical,decode_pair,locate
from visible_grid import grid
from window_frame import require


def parse(args):
    keys={'app','hwnd','document','key_header','rows','columns'}
    require(type(args) is dict and keys<=args.keys()<=keys|{'lang','within','preview'},
            'CHECK_VISIBLE_TABLE')
    app=args['app']
    require(type(app) is str and app in EDITORS,'DOCUMENT_VIEW_UNAVAILABLE')
    require(type(args['hwnd']) is int and 0<args['hwnd']<=0xffffffff,'EXACT_DOCUMENT_REQUIRED')
    require(type(args.get('preview',False)) is bool,'BAD_ARGUMENT')
    if 'lang' in args:
        require(type(args['lang']) is str and re.fullmatch('[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8}){0,2}',args['lang']),
                'BAD_OCR_LANG')
    if 'within' in args:
        rect=args['within']
        require(type(rect) is list and len(rect)==4 and all(type(n) is int and 0<=n<=65536 for n in rect)
                and min(rect[2:])>=120,'BAD_REGION')
    target=dict(app=app,document=args['document'])
    native.parse(dict(op='locate',**target),False)
    selection(args)
    return target


class Guard:
    """Pin all coordinate, provider and screen checks to one local foreground document."""
    def __init__(self,win,b,args):
        self.win=win
        self.binding=b
        self.activity=win.activity()
        self.deadline=time.monotonic()+15
        self.lang=args.get('lang')
        self.within=args.get('within')
        self.area=viewport(win,b,self.within)[0]
        self.title=args['document']
        x,y,_,_=b.target.bounds
        self.origin=(self.area[0]+x,self.area[1]+y)
        self.hits=0

    def __call__(self):
        w=self.win
        t=self.binding.target
        native.check(w)
        require(time.monotonic()<self.deadline,'TABLE_TIMEOUT')
        require(w.active()==t.hwnd,'FOREGROUND_CHANGED')
        require(self.activity==w.activity(),'USER_ACTIVE')

    def exact(self):
        self()
        b=self.binding
        t=b.target
        require(native.exact_binding(self.win,t.hwnd,t.app,t.title_digest)==b,'TARGET_CHANGED')
        rect,caret=viewport(self.win,b,self.within)
        require(self.area==rect,'VIEW_CHANGED')
        return caret

    def screen(self):
        self.exact()
        frame=native.stable_frame(self.win,self.binding,self.area)
        self.exact()
        pixels=frame.crop(self.area)
        return pixels,native.framehash(pixels)

    def identity(self,client):
        self.exact()
        t=self.binding.target
        return client.identity(t.app,t.hwnd,self.title)

    def point(self,box):
        self()
        l,t,r,b=box
        require(0<=l<r<=self.area[2]-self.area[0] and 0<=t<b<=self.area[3]-self.area[1],
                'OUTSIDE_EDITOR')
        x,y=self.origin
        px,py=x+(l+r)//2,y+(t+b)//2
        binding=self.binding
        require(_hit(self.win,binding,px,py)==binding.focus,'TABLE_CELL_OCCLUDED')
        return px,py

    def read(self,client,identity,layout,i,j):
        box=layout.cell(i,j)
        self.exact()
        point=self.point(box)
        cell=client.cell(self.binding.target.app,point,identity)
        self.hits+=1
        require(self.point(box)==point,'TABLE_CELL_OCCLUDED')
        return cell


def addresses(guard,client,identity,layout,args):
    """Resolve approved names at live, visible centers. Do not return any other cell text."""
    anchor=guard.read(client,identity,layout,0,0)
    require(canonical(anchor.text)==canonical(args['key_header']),'TABLE_KEY_CHANGED')
    confirmed={(0,0):anchor}
    def identify(names,row):
        desired={canonical(item['name_is']):item['id'] for item in names}
        hits=defaultdict(list)
        for n in range(1,layout.rows if row else layout.cols):
            i,j=(n,0) if row else (0,n)
            value=guard.read(client,identity,layout,i,j)
            verify_address(value,anchor,i,j)
            name=desired.get(canonical(value.text))
            if name is not None:
                hits[name].append(n)
                confirmed[i,j]=value
        require(all(len(hits[k])<=1 for k in desired.values()),'AMBIGUOUS_TABLE_LABEL')
        require(all(hits[k] for k in desired.values()),'TABLE_LABEL_NOT_VISIBLE')
        return [(item,hits[item['id']][0]) for item in names]
    rows=identify(args['rows'],True)
    cols=identify(args['columns'],False)
    return anchor,confirmed,rows,cols


def verify_address(cell,anchor,row,column):
    require(cell.table==anchor.table and cell.row==anchor.row+row and cell.column==anchor.column+column,
            'TABLE_ADDRESS_CHANGED')


def measure(guard,client,identity,layout,frames,captions,args):
    anchor,confirmed,rows,cols=addresses(guard,client,identity,layout,args)
    labels={addr:(layout.cell(*addr),cell.text) for addr,cell in confirmed.items()}
    accepted=checked_labels(frames,captions,labels,guard)
    require(set(labels)==accepted,'TABLE_LABEL_UNCONFIRMED')
    fields=[]
    boxes=[]
    expected=[]
    kinds=[]
    for row,i in rows:
        for column,j in cols:
            cell=guard.read(client,identity,layout,i,j)
            verify_address(cell,anchor,i,j)
            confirmed[i,j]=cell
            fields.append((row['id'],column['id']))
            boxes.append(layout.cell(i,j))
            expected.append(cell.text)
            kinds.append(column['kind'])
    verified=checked_values(frames,boxes,expected,kinds,guard)
    guard.exact()
    require(guard.identity(client)==identity,'OFFICE_DOCUMENT_CHANGED')
    # Even silent recalculation or a sheet switch invalidates the entire read.
    for (i,j),prior in confirmed.items():
        require(prior==guard.read(client,identity,layout,i,j),'OFFICE_CELL_CHANGED')
    require(guard.identity(client)==identity,'OFFICE_DOCUMENT_CHANGED')
    return fields,boxes,expected,verified

def output(guard,layout,frames,data,preview):
    fields,boxes,expected,verified=data
    rows={}
    images=[]
    left,top=guard.area[:2]
    for (row,col),rect,text,okay in zip(fields,boxes,expected,verified):
        x,y,r,b=rect
        cell={'box':[x+left,y+top,r-x,b-y],'verified':okay}
        if okay:
            first,second=(frame.crop(rect) for frame in frames)
            require(native.framehash(first)==native.framehash(second),'TABLE_PIXELS_CHANGED')
            cell['display']=text
            if preview:
                require(first.width*first.height<=180000,'CONTROL_PREVIEW_TOO_LARGE')
                images.append(dict(id=row+'.'+col,png=native.details(first,{'preview':True})['png']))
        else:
            cell['reason']='NUMBER_UNCONFIRMED'
        rows.setdefault(row,{})[col]=cell
    result=dict(read_only=True,verified=all(verified),status='verified' if all(verified) else 'needs_review',
                visible_shape=[layout.rows,layout.cols],confirmed=sum(verified),requested=len(verified),
                rows=rows,office_points=guard.hits,automatic_retry=False)
    if images:
        require(sum(len(v['png']) for v in images)<=6*1024*1024,'IMAGE_TOO_LARGE')
        result.update(previews=images,preview_ids=[im['id'] for im in images])
    return result


def run(win,args):
    target=parse(args)
    begin=time.perf_counter()
    b=select_binding(win,args,target)
    guard=Guard(win,b,args)
    native.indicate(win,b,'observe')
    first,opening=guard.screen()
    for _ in range(4):
        time.sleep(.04)
        second,marker=guard.screen()
        if opening==marker:break
        first,opening=second,marker
    else:raise ValueError('VIEW_MOVING')
    frames=(first,second)
    captions=decode_pair(first,second,guard.lang)
    guard.exact()
    anchors=[locate(group,args['key_header']) for group in captions]
    require(all(anchors),'TABLE_KEY_NOT_FOUND')
    bounds=agree(*anchors)
    layout=grid(first,bounds)
    require(grid(second,bounds)==layout,'TABLE_GRID_CHANGED')
    with PointReader(b.focus) as client:
        identity=guard.identity(client)
        data=measure(guard,client,identity,layout,frames,captions,args)
        result=output(guard,layout,frames,data,args.get('preview',False))
        # Read-only and bounded. A blinking insertion mark can change pixels
        # or disappear from the OS caret report. Require exact unmasked pixels.
        for attempts in range(8):
            image,closing=guard.screen()
            if opening==closing:break
            if b.target.app!='word' or attempts==7:raise ValueError('TABLE_VIEW_CHANGED')
            time.sleep(.06)
        require(grid(image,bounds)==layout,'TABLE_GRID_CHANGED')
        result['final_rechecks']=attempts
        require(guard.identity(client)==identity,'OFFICE_DOCUMENT_CHANGED')
    guard.exact()
    result['ms']=round((time.perf_counter()-begin)*1000,3)
    return result

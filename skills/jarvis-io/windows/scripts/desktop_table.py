"""Read a named intersection from a visible ruled table. No navigation, edits or on-disk reads."""
from __future__ import annotations

from collections import defaultdict
from contextlib import nullcontext
import re
import time

import native
from controls import _hit
from desktop_control import select_binding
from desktop_seek import EDITORS,viewport
from office_visible import PointReader
from row_cells import checked_labels,checked_values,optical_lane,selection
from viewport_words import agree,canonical,decode_pair,locate
from visible_grid import grid,header_column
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
        self.last_caret=tuple(self.exact())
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
    guard.anchor_cell=anchor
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


def measure(guard,client,identity,layout,frames,captions,args,*,lane=None):
    anchor,confirmed,rows,cols=addresses(guard,client,identity,layout,args)
    labels={addr:(layout.cell(*addr),cell.text) for addr,cell in confirmed.items()}
    accepted=checked_labels(frames,captions,labels,guard)
    require(set(labels)==accepted,'TABLE_LABEL_UNCONFIRMED')
    selections=[(row,i,column,j) for row,i in rows for column,j in cols]
    fields=[(row['id'],column['id']) for row,_,column,_ in selections]
    boxes=[layout.cell(i,j) for _,i,_,j in selections]
    kinds=[column['kind'] for _,_,column,_ in selections]
    expected=[]
    work=lane(frames,boxes,guard) if lane is not None else nullcontext(None)
    with work as optical:
        for _,i,_,j in selections:
            cell=guard.read(client,identity,layout,i,j)
            verify_address(cell,anchor,i,j)
            confirmed[i,j]=cell
            expected.append(cell.text)
        guard.exact()
        require(guard.identity(client)==identity,'OFFICE_DOCUMENT_CHANGED')
        # Recheck the same cells while their images are being read independently.
        for (i,j),prior in confirmed.items():
            require(prior==guard.read(client,identity,layout,i,j),'OFFICE_CELL_CHANGED')
        require(guard.identity(client)==identity,'OFFICE_DOCUMENT_CHANGED')
        verified=checked_values(frames,boxes,expected,kinds,guard,optical=optical)
        guard.parallel=optical is not None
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


def title_cursor(first,current,layout,area,caret,opening=()):
    """The only tolerated difference is a complete OS-reported cursor in the key heading.
    No amount cell or row caption is eligible. Never change an image or an input check.
    """
    from PIL import ImageChops
    if opening and caret:
        if (tuple(opening[2:])!=tuple(caret[2:]) or opening[0]!=caret[0] or
                abs(opening[1]-caret[1])>1):return False
    caret=caret or opening
    if not caret or first.size!=current.size:return False
    x,y,width,height=caret
    x-=area[0]
    y-=area[1]
    if width!=1 or not 5<=height<=160:return False
    changed=ImageChops.difference(first,current)
    box=changed.getbbox()
    if not box:return False
    l,t,r,b=box
    a,u,c,d=layout.cell(0,0)
    if not (a+3<l and u+3<t and r<c-3 and b<d-3 and l==x and r==x+1
            and b-t==height and abs(t-y)<=min(12,height//5)):return False
    # Reject sparse stroke edits. An intact blinking column changes every pixel.
    diff=changed.crop(box).convert('L')
    return diff.getextrema()[0]>=32


def from_headings(captions,columns,first,second):
    """Require two exact requested headings, in distinct columns of one closed top row."""
    headings=[]
    for spec in columns:
        both=[locate(text,spec['name_is']) for text in captions]
        if all(both):headings.append(agree(*both))
    if len(headings)<2:return None
    top=max(box[1] for box in headings)
    bottom=min(box[1]+box[3] for box in headings)
    require(bottom-top>=.4*min(box[3] for box in headings),'TABLE_HEADERS_MISALIGNED')
    origin=min(headings)
    layout=grid(first,origin,include_left=True)
    require(grid(second,origin,include_left=True)==layout,'TABLE_GRID_CHANGED')
    require(len({header_column(layout,box) for box in headings})==len(headings),'TABLE_HEADERS_MISALIGNED')
    return origin,layout


def discover(guard,key_header,columns):
    """A fresh stable pair is required after a missing Word title. Never use partial matches."""
    first,opening=guard.screen()
    for scan in range(3):
        for _ in range(4):
            time.sleep(.04)
            second,marker=guard.screen()
            if opening==marker:break
            first,opening=second,marker
        else:raise ValueError('VIEW_MOVING')
        caret=guard.last_caret
        captions=decode_pair(first,second,guard.lang)
        guard.exact()
        anchors=[locate(group,key_header) for group in captions]
        if all(anchors):
            bounds=agree(*anchors)
            layout=grid(first,bounds)
            require(grid(second,bounds)==layout,'TABLE_GRID_CHANGED')
            return (first,second),opening,caret,captions,bounds,layout,scan,False
        # An insertion mark can interfere with a full-image title reading.
        # Do not infer the title. Two other names can locate the first cell
        # for a cropped read. Its native name is still checked before data.
        other=from_headings(captions,columns,first,second)
        if other:
            bounds,layout=other
            key={(0,0):(layout.cell(0,0),key_header)}
            if checked_labels((first,second),captions,key,guard)=={(0,0)}:
                return (first,second),opening,caret,captions,bounds,layout,scan,True
        if scan==2 or guard.binding.target.app!='word':break
        # Re-reading unchanged pixels cannot add evidence. A title may be
        # partially obscured by a blinking insertion bar on a newly opened page.
        for _ in range(5):
            time.sleep(.055)
            current,digest=guard.screen()
            if digest!=opening:
                first,opening=current,digest
                break
        else:break
    raise ValueError('TABLE_KEY_NOT_FOUND')


def run(win,args):
    target=parse(args)
    begin=time.perf_counter()
    b=select_binding(win,args,target)
    guard=Guard(win,b,args)
    native.indicate(win,b,'observe')
    frames,opening,opening_caret,captions,bounds,layout,scans,alternate=discover(
        guard,args['key_header'],args['columns'])
    first=frames[0]
    with PointReader(b.focus) as client:
        identity=guard.identity(client)
        data=measure(guard,client,identity,layout,frames,captions,args,lane=optical_lane)
        result=output(guard,layout,frames,data,args.get('preview',False))
        # Numeric cells always require byte-identical pixels. A verified title
        # caret needs a further unchanged frame and another Office header lookup.
        prior=None
        extra=False
        for attempts in range(8):
            image,closing=guard.screen()
            if opening==closing:break
            if b.target.app=='word' and title_cursor(first,image,layout,guard.area,guard.last_caret,opening_caret):
                if prior==closing:
                    require(guard.read(client,identity,layout,0,0)==guard.anchor_cell,'TABLE_KEY_CHANGED')
                    image,final=guard.screen()
                    require(final in (opening,closing),'TABLE_VIEW_CHANGED')
                    extra=True
                    break
                prior=closing
            else:prior=None
            if b.target.app!='word' or attempts==7:raise ValueError('TABLE_VIEW_CHANGED')
            time.sleep(.06)
        require(grid(image,bounds,include_left=alternate)==layout,'TABLE_GRID_CHANGED')
        result.update(final_rechecks=attempts,header_rechecks=scans,
                      header_search='adjacent_columns' if alternate else 'key')
        require(guard.identity(client)==identity,'OFFICE_DOCUMENT_CHANGED')
        result.update(office_points=guard.hits,title_caret_rechecked=extra,parallel_ocr=guard.parallel)
        if b.target.app=='word':
            require(client.structure.full_checks==2+int(extra),'TABLE_STRUCTURE_UNCONFIRMED')
            result.update(table_checks=client.structure.full_checks,row_checks=client.structure.row_checks,
                          revision_groups=client.structure.revisions.checks,
                          individual_revisions=client.structure.revisions.individual)
    guard.exact()
    result['ms']=round((time.perf_counter()-begin)*1000,3)
    return result

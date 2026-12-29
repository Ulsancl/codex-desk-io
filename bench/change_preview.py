"""Compare two read-only preview modes on generated spreadsheet-like surfaces, in memory."""
from __future__ import annotations

import argparse
import base64
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns
from unittest.mock import patch

from PIL import Image,ImageDraw,ImageOps

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/windows/scripts')]
import region_delta
from region_delta import Comparison


def previous_digest(image,check):
    """The one-MiB strip size used by the previous region-only implementation."""
    d=sha256()
    rows=max(1,1048576//(image.width*3))
    if rows>=image.height:d.update(image.tobytes())
    else:
        for i in range(0,image.height,rows):
            check()
            d.update(image.crop((0,i,image.width,min(i+rows,image.height))).tobytes())
    return d.digest()


def picture(w,h):
    img=Image.new('RGB',(w,h),'white')
    draw=ImageDraw.Draw(img)
    for y in range(0,h,34):
        if y%68:draw.rectangle((0,y,w,y+34),fill='#f7fafe')
        for x in range(0,w,121):
            draw.text((x+10,y+10),f'{(x+y)*31100:,}',fill='#26354b')
        draw.line((0,y,w,y),fill='#a8bdcd')
    for x in range(0,w,121):draw.line((x,0,x,h),fill='#a8bdcd')
    return img


def scenario(size,n,mode):
    initial=picture(*size)
    changed=initial.copy()
    x,y=initial.width//2,initial.height//2
    if mode=='field':
        d=ImageDraw.Draw(changed)
        d.rectangle((x,y,x+111,y+28),fill='#d0f0da',outline='#148455',width=2)
        d.text((x+7,y+10),'12,345,678',fill='#176252')
    elif mode=='full':changed=ImageOps.invert(initial)
    elif mode!='unchanged':raise ValueError('scenario')
    options=dict(regions=[dict(id='table',preview=True,max_edge=1280)])
    plan=dict(app='excel',hwnd=21,document='sheet.xlsx',**options)

    def measure(image,previous,tiles):
        start=perf_counter_ns()
        test=Comparison(previous.token if previous else 'start',plan,previous,False,change_preview=tiles)
        response=test.analyze(image,options,'fixture',500,lambda:None)
        state=test.finish(501,response)
        elapsed=(perf_counter_ns()-start)/1e6
        if not state:raise RuntimeError('comparison lost')
        if not previous:return state
        if mode=='unchanged':
            if response['changed_regions'] or 'previews' in response:raise ValueError('unexpected change')
            return elapsed,0
        row=response['regions'][0]
        a,b,w,h=row['crop']
        if mode=='field' and not (a<=x and b<=y and a+w>x+111 and b+h>y+28):
            raise ValueError('missed changed pixels')
        if mode=='full' and row['crop']!=[0,0,*size]:raise ValueError('partial result')
        png=response['previews'][0]['png']
        check=image.crop((a,b,a+w,b+h))
        if max(w,h)>1280:
            check=check.resize(tuple(round(i*1280/max(w,h)) for i in (w,h)),
                               Image.Resampling.LANCZOS,reducing_gap=2.0)
        with Image.open(BytesIO(base64.b64decode(png))) as preview:
            if preview.tobytes()!=check.tobytes():raise ValueError('wrong pixels')
        return elapsed,len(png)

    # Independent initial observations, prepared outside the timed follow-ups.
    labels=('previous','region','tiles')
    def run(img,prior,mode):
        digest=previous_digest if mode=='previous' else region_delta.rgb_digest
        with patch.object(region_delta,'rgb_digest',digest):return measure(img,prior,mode=='tiles')
    baseline={t:[run(initial,None,t) for _ in range(n+1)] for t in labels}
    rows={t:[] for t in baseline}
    for i in range(n+1):
        j=i%3
        order=labels[j:]+labels[:j]
        for flag in (order if i%2 else reversed(order)):
            result=run(changed,baseline[flag][i],flag)
            if i:rows[flag].append(result)
    summary=dict(size=list(size),mode=mode,pairs=n)
    for t in labels:
        summary[t]=dict(ms=round(median(r[0] for r in rows[t]),3),base64_bytes=rows[t][0][1])
    return summary


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument('--pairs',type=int,default=12)
    parser.add_argument('--size',choices=['hd','4k'],default='hd')
    opt=parser.parse_args()
    if not 1<=opt.pairs<=50:parser.error('pairs')
    wh=(1920,1080) if opt.size=='hd' else (3840,2160)
    print(json.dumps([scenario(wh,opt.pairs,m) for m in ('field','unchanged','full')],indent=2))

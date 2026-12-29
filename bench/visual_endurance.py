"""Synthetic comparison lifecycle. No desktop, Windows OCR, file input or web access."""
from __future__ import annotations

import argparse
from collections import Counter
import gc
import json
from pathlib import Path
import sys
from time import perf_counter,sleep
import tracemalloc

from PIL import Image,ImageDraw

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'tests'),str(ROOT/'skills/jarvis-io/windows/scripts')]
from jarvis_mcp import Session,VERSION
from test_jarvis_mcp import Doc
import native
import local_ocr


class Surface(Doc):
    def pixels_in(self,b,box):
        return native.WindowSlice(self.frame.size,box,self.frame.crop(box))
    def dispatch(self,*args):
        raise RuntimeError('unexpected dispatch')


def simulated_ocr(img,*_):
    return [{'text':str(i+1),'box':[22,72*i+16,15,37]} for i in range(img.height//72)]


def ensure(test,message):
    if not test:raise RuntimeError(message)


def exercise(engine,window,n,counts):
    window.clock+=100
    picture=Image.new('RGB',(250,100),'white')
    pen=ImageDraw.Draw(picture)
    for i in range(3):pen.rectangle((18+i*41,19,28+i*41,41),fill='black')
    window.frame=picture
    req=dict(app='notepad',hwnd=21,document='bench.txt',masks=[[10,10,3,4]],compare='start',
             regions=[dict(id='sample',crop=[5,5,123,50],preview=True,
                           grid=dict(shape=[1,3],x=[0,41,82,123],y=[0,50],guide='none')),
                      dict(id='mark',crop=[13,61,36,19],points=[[1,1]],preview=True)])
    first=engine.call('observe',req)
    ensure(first['comparison']=='initial' and first['regions'][0]['grid']['counts']=={'masked':1,'text':2},
           'initial observation')
    token=first['frame_id']
    ensure(not engine.pending and len(engine.baseline.pixels)==2,'unexpected input or state')
    req['compare']=token
    mode=n%8
    changed=[]
    expected=None
    if mode==1:picture.putpixel((11,11),(0,0,0))
    if mode==2:
        picture.putpixel((14,62),(1,2,3))
        changed=['mark']
    if mode==3:
        picture.putpixel((59,22),(1,1,1))
        changed=['sample']
    if mode==4:picture.putpixel((230,92),(0,0,0))
    if mode==5:
        window.clock+=45001
        expected='COMPARISON_EXPIRED_OR_USED'
    if mode==6:
        req['masks']=[]
        expected='COMPARISON_SCOPE_CHANGED'
    if mode==7:
        window.bound=window.bound._replace(process_start=window.bound.process_start+1)
        expected='COMPARISON_TARGET_CHANGED'
    try:second=engine.call('observe',req)
    except ValueError as exc:
        ensure(str(exc)==expected and not engine.baseline,'invalidated comparison')
        counts[expected]+=1
    else:
        ensure(expected is None and second['changed_regions']==changed,'wrong change set')
        ensure(len(second.get('previews',[]))==len(changed),'unexpected image count')
        ensure(second['frame_id']!=token and 'ticket' not in second,'wrong key')
        counts[second['comparison']]+=1
        try:engine.call('observe',req)
        except ValueError as exc:ensure(str(exc)=='COMPARISON_EXPIRED_OR_USED','key reuse')
        else:raise RuntimeError('old key accepted')
        counts['old_key_rejected']+=1
    ensure(not engine.pending and not engine.baseline and window.calls==0,'state leak')
    counts['pairs']+=1


def main():
    parser=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    parser.add_argument('--seconds',type=float,default=60)
    parser.add_argument('--interval',type=float,default=.5)
    parser.add_argument('--report',type=float,default=60)
    args=parser.parse_args()
    if not (0<args.seconds<=86400 and .002<=args.interval<=5 and 1<=args.report<=3600):
        parser.error('check duration, interval and report limits')
    saved=local_ocr.read
    win=Surface()
    session=Session(win)
    counts=Counter()
    timings=[]
    start=perf_counter()
    end=start+args.seconds
    due=start+args.report
    tracemalloc.start(1)
    def emit(final):
        gc.collect()
        current,peak=tracemalloc.get_traced_memory()
        sample=sorted(timings)
        def percentile(p):
            return round(sample[int((len(sample)-1)*p)],3) if sample else None
        print(json.dumps(dict(version=VERSION,synthetic=True,complete=final,
              seconds=round(perf_counter()-start,2),counts=counts,intervalP50ms=percentile(.5),
              intervalP95ms=percentile(.95),tracedKiB=round(current/1024,1),peakKiB=round(peak/1024,1))),
              flush=True)
        timings.clear()
    try:
        local_ocr.read=simulated_ocr
        while perf_counter()<end:
            tick=perf_counter()
            exercise(session,win,counts['pairs'],counts)
            timings.append((perf_counter()-tick)*1000)
            if perf_counter()>=due:
                emit(False)
                due=perf_counter()+args.report
            sleep(max(0,min(end,tick+args.interval)-perf_counter()))
    finally:
        local_ocr.read=saved
        session.close()
    emit(True)


if __name__=='__main__':main()

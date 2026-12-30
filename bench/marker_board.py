"""Known counts in an in-memory dashboard. No windows, network, file access or OCR."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns
from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/windows/scripts'))
import visual


def symbol(s,kind,noise=0):
    image=Image.new('RGB',(s,s),'white')
    draw=ImageDraw.Draw(image)
    color=tuple(c+noise for c in ((15,113,96),(175,78,20),(42,87,190))[kind])
    if kind==0:
        draw.ellipse((1,1,s-2,s-2),fill=color)
        draw.line([(5,10),(8,13),(14,6)],fill='white',width=2)
    elif kind==1:
        draw.rounded_rectangle((1,1,s-2,s-2),4,fill=color)
        draw.rectangle((9,5,10,10),fill='white')
        draw.rectangle((9,13,10,14),fill='white')
    else:
        draw.polygon([(10,1),(18,10),(10,18),(1,10)],fill=color)
    return image


def board(w,h,noise=0):
    image=Image.new('RGB',(w,h),'white')
    draw=ImageDraw.Draw(image)
    for k in range(3):image.paste(symbol(20,k),(16+42*k,7))
    draw.line((0,38,w,38),fill='#aec2da')
    targets=[]
    masks=[]
    saved={k:[] for k in range(3)}
    i=0
    for y in range(48,h-25,38):
        for x in range(12,w-28,60):
            k=(x+y+i*i)%3
            image.paste(symbol(20,k,noise if i%5==2 else 0),(x,y))
            draw.text((x+26,y+4),str(i%100),fill='#334c60')
            if i%29==4 and len(masks)<24:masks.append([x+4,y+5,8,8])
            else:targets.append(([x,y,20,20],k,noise if i%5==2 else 0))
            i+=1
    for box,k,jitter in targets:saved[k].append((box,jitter))
    return image,saved,masks


def run(n=12):
    w,h=1120,760
    image,oracle,masks=board(w,h,noise=5)
    def measure(tolerance):
        specs=[dict(id='test'+str(i),sample=[16+42*i,7,20,20],within=[0,40,w,h-40],
                    tolerance=tolerance) for i in range(3)]
        args=dict(regions=[dict(id='panel',markers=specs)],masks=masks)
        t=perf_counter_ns()
        out=visual.analyze(image,args)
        duration=(perf_counter_ns()-t)/1e6
        matched=out['regions'][0]['markers']
        for i,group in enumerate(matched):
            if group['status']!='complete' or group['overlapping'] or group['sample_counted']:
                raise ValueError('placement')
            if group['boxes']!=[box for box,jitter in oracle[i] if jitter<=tolerance]:
                raise ValueError('unexpected placements')
        return duration,[item['visible_placements'] for item in matched]
    times={0:[],5:[]}
    results={}
    for i in range(n+1):
        for tol in ((0,5) if i%2 else (5,0)):
            duration,counts=measure(tol)
            if i:times[tol].append(duration)
            results[tol]=counts
    return dict(size=[w,h],pairs=n,masked=len(masks),counts=results,all_boxes_matched=True,
                median_ms={k:round(median(v),3) for k,v in times.items()})


if __name__=='__main__':
    p=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    p.add_argument('--pairs',type=int,default=12)
    a=p.parse_args()
    if not 1<=a.pairs<=100:p.error('pairs')
    print(json.dumps(run(a.pairs),indent=2))

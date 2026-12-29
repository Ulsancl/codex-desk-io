"""Controlled tests of read-only image processing. Never opens a window or reads a personal image."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import statistics
import sys
import time

from PIL import Image,ImageDraw,ImageFont

repo=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(repo/'skills/jarvis-io/windows/scripts'),str(repo/'tests')]
import native
from test_jarvis_mcp import Doc
from visual import analyze


def paired(fn,n):
    times=[[],[]]
    first=None
    for i in range(n+2):
        for k in (i%2,1-i%2):
            begin=time.perf_counter_ns()
            value=fn(k)
            ms=(time.perf_counter_ns()-begin)/1e6
            if first is None:first=value
            if first!=value:raise RuntimeError('Results differ')
            if i>=2:times[k].append(round(ms,4))
    a,b=map(statistics.median,times)
    return dict(ms=times,medianMs=[a,b],ratio=round(a/b,3),matched=True)


def previews():
    # Frame acquisition here is one RGB copy. This excludes Windows rendering.
    source=Image.new('RGB',(2880,1800),'#f9fbff')
    pen=ImageDraw.Draw(source)
    for x in range(112,2800,212):
        for y in range(105,1770,68):
            pen.rectangle((x,y,x+122,y+12),fill='#28486B')
    win=Doc()
    win.pixels=lambda _:source.copy()
    base={'app':'notepad','document':'bench.txt'}
    boxes=[[50+700*i,360,600,760] for i in range(4)]
    def run(k):
        if not k:
            return [native.view_plan(win,dict(base,crop=box,preview=True))[1]['png'] for box in boxes]
        plan=dict(base,regions=[dict(id='r'+str(i),crop=box,preview=True) for i,box in enumerate(boxes)])
        return [item['png'] for item in native.view_plan(win,plan)[1]['previews']]
    return paired(run,15)


def local_ocr():
    lines=['회의 일정','승인 확인','오전 10시','2월 17일','출석 명단','교육 자료','참석자 38명','금액 12700원',
           '2025년 보고서','저장 완료']
    negatives=['오전 11시','참석자 33명','금액 12780원','2월 11일','2026년 보고서']
    samples=[]
    for px in (12,15,18,21,24,28):
        for fontname in ('malgun.ttf','malgunbd.ttf'):
            font=ImageFont.truetype(str(Path(os.environ['WINDIR'])/'Fonts'/fontname),px)
            for dark in (False,True):
                image=Image.new('RGB',(372,430),'#202E44' if dark else 'white')
                pen=ImageDraw.Draw(image)
                for i,text in enumerate(lines):
                    pen.text((20,20+42*i),text,font=font,anchor='lm',fill='#FFFFFF' if dark else '#172436')
                samples.append((image,px,dark,fontname))
    def recognize(im,adaptive):
        req={'id':'page','ocr':True,'find':lines+negatives}
        if not adaptive:req.update(scale=1,contrast='original')
        start=time.perf_counter_ns()
        ocr=analyze(im,{'regions':[req]})['regions'][0]['ocr']
        elapsed=(time.perf_counter_ns()-start)/1e6
        if ocr['status']!='ok':raise RuntimeError(ocr['reason'])
        hits=ocr['matches']
        return dict(ms=round(elapsed,3),scale=ocr['scale'],contrast=ocr['contrast'],
                    exact=sum(h['status']=='unique' for h in hits[:len(lines)]),
                    falseHits=sum(h['status']!='missing' for h in hits[len(lines):]))
    # Warm up the local engine on an unrelated static drawing.
    recognize(Image.new('RGB',(128,64),'white'),False)
    results=[]
    for i,(im,px,dark,fontname) in enumerate(samples):
        pair={'sizePx':px,'dark':dark,'font':fontname}
        for k in (i%2,1-i%2):
            pair['adaptive' if k else 'original']=recognize(im,k)
        results.append(pair)
    total=len(lines)*len(samples)
    summary={}
    for name in ('original','adaptive'):
        rows=[p[name] for p in results]
        summary[name]={'exact':sum(x['exact'] for x in rows),'total':total,
                       'wrongPhraseHits':sum(x['falseHits'] for x in rows),
                       'negativeChecks':len(samples)*len(negatives),
                       'medianMs':round(statistics.median(x['ms'] for x in rows),3)}
    return {'summary':summary,'frames':results}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ko-ocr',action='store_true',help='Requires Korean Windows OCR and Malgun Gothic.')
    args=parser.parse_args()
    output={'previews':previews()}
    if args.ko_ocr:output['koOCR']=local_ocr()
    print(json.dumps(output,separators=(',',':')))

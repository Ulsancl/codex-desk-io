"""Compare processed full and editor images with the previous single-buffer digests."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns
import tracemalloc

from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/windows/scripts'))
from native import editor_hash,framehash


def run(w,h,editor,n=18):
    screen=Image.new('RGB',(w,h),'white')
    draw=ImageDraw.Draw(screen)
    for x in range(0,w,7):draw.line((x,0,w-x,h),fill='#168A38',width=2)
    box=(20,140,w-25,h-18)
    x,y=w//2,h//2
    scope=(box,(x,y,1,30))

    def previous():
        im=screen
        if editor:
            im=screen.crop(box)
            im.paste((0,0,0),(x-20,y-146,x-19,y-104))
        return sha256(im.tobytes()).hexdigest()

    def strips():
        return editor_hash(screen,scope,'word') if editor else framehash(screen)

    expected=previous()
    elapsed={}
    peaks={}
    jobs=[previous,strips]
    for job in jobs:
        elapsed[job.__name__]=[]
        tracemalloc.start(1)
        try:
            if job()!=expected:raise RuntimeError('verification failed')
            peaks[job.__name__]=tracemalloc.get_traced_memory()[1]
        finally:tracemalloc.stop()
    for i in range(n):
        for job in (jobs if i%2 else reversed(jobs)):
            start=perf_counter_ns()
            value=job()
            used=(perf_counter_ns()-start)/1e6
            if value!=expected:raise RuntimeError('verification failed')
            elapsed[job.__name__].append(used)
    return dict(size=[w,h],editor=editor,pairs=n,equal=True,peak_python_bytes=peaks,
                median_ms={k:round(median(v),3) for k,v in elapsed.items()})


if __name__=='__main__':
    print(json.dumps([run(w,h,editor) for w,h in ((1920,1080),(3840,2160)) for editor in (False,True)],indent=2))

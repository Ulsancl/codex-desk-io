"""Measure the pixel conversion stage alone. Synthetic DIBs, no desktop or input."""
from __future__ import annotations

import ctypes as c
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns

from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/windows/scripts'))
from window_frame import decode_frame,informative,rgb_from_dib


def trial(w,h,box,count=32):
    source=Image.new('RGB',(w,h),'#FAF9F7')
    pen=ImageDraw.Draw(source)
    for y in range(36,h,47):pen.line((0,y,w,y),fill='#819AB4')
    for x in range(40,w,126):pen.line((x,0,x,h),fill='#998864')
    truth=source.crop(box).tobytes()
    buf=c.create_string_buffer(source.tobytes('raw','BGRX'))
    bits=c.cast(buf,c.c_void_p)
    def measure(partial):
        start=perf_counter_ns()
        image=(decode_frame(bits,w,h,box) if partial else rgb_from_dib(bits,w,h))
        ok=informative(image)
        sample=image.crop(box)
        duration=round((perf_counter_ns()-start)/1e6,4)
        if not ok or sample.tobytes()!=truth:raise ValueError('PIXEL_MISMATCH')
        return duration
    result={'full':[],'partial':[]}
    for i in range(count+2):
        for key in (('full','partial') if i%2 else ('partial','full')):
            duration=measure(key=='partial')
            if i>=2:result[key].append(duration)
    return dict(size=[w,h],rect=box,pairs=count,pixelsMatch=True,
                ms={key:median(values) for key,values in result.items()},samples=result)


if __name__=='__main__':
    cases=[(1920,1080,(10,40,690,380)),(2880,1800,(110,465,790,805)),
           (3840,2160,(3160,1820,3840,2160)),(1920,1080,(0,0,1920,1080))]
    print(json.dumps([trial(*args) for args in cases],indent=2))

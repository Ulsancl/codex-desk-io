"""Compare two in-memory paths using synthetic DIBs. Does not open a desktop."""
import ctypes as c
from pathlib import Path
import json
import statistics
import sys
from time import perf_counter_ns
from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills'/'jarvis-io'/'windows'/'scripts'))
from window_frame import informative,rgb_from_dib


def compare(w,h):
    image=Image.new('RGB',(w,h),'#ffffff')
    pen=ImageDraw.Draw(image)
    pen.rectangle((0,0,w-1,h//7),fill='#126d60')
    for y in range(h//6,h,32):
        pen.line((0,y,w,y),fill='#d1dce1')
    for x in range(0,w,137):
        pen.line((x,h//7,x,h),fill='#c5cdd2')
    source=image.tobytes('raw','BGRX')
    buf=c.create_string_buffer(source)
    bits=c.cast(buf,c.c_void_p)
    def before():
        frame=Image.frombytes('RGB',(w,h),c.string_at(bits,w*h*4),'raw','BGRX')
        return frame,any(hi-lo>12 for lo,hi in frame.getextrema())
    def after():
        frame=rgb_from_dib(bits,w,h)
        return frame,informative(frame)
    for op in [before,after]:
        frame,ok=op()
        assert ok and frame.tobytes()==image.tobytes()
    results=[[],[]]
    for i in range(24):
        for k in (i%2,1-i%2):
            t=perf_counter_ns()
            frame,ok=(before,after)[k]()
            results[k].append(round((perf_counter_ns()-t)/1e6,4))
            assert ok
            del frame
    med=[statistics.median(values) for values in results]
    return dict(size=[w,h],trials=24,beforeMs=results[0],afterMs=results[1],
                medianMs=med,speedup=round(med[0]/med[1],2),samePixels=True)


if __name__=='__main__':
    print(json.dumps([compare(*size) for size in [(1920,1080),(2880,1800)]]))

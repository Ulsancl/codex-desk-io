"""Isolate non-action editor preview work. Replays the v6 hash path on the same image."""
import json
from pathlib import Path
import statistics
import sys
import time
from PIL import Image,ImageDraw

base=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(base/'skills/jarvis-io/windows/scripts'),str(base/'tests')]
from test_jarvis_mcp import Doc
import native


def run(w,h):
    win=Doc()
    win.frame=Image.new('RGB',(w,h),'#f8f9ff')
    pen=ImageDraw.Draw(win.frame)
    for i in range(100,h,40):
        pen.rectangle((70,i,w-(i%211)-135,i+4),fill='#46596d')
    win.scope=[[5,75,w-5,h-12],[60,110,1,23]]
    plan={'app':'notepad','document':'bench.txt','preview':True,'editor_only':True}
    def preview(binding):
        # v6 computed a fingerprint even when the caller didn't request a ticket.
        return native.view_plan(win,{**plan,'prepare':binding})[1]
    assert preview(True)==preview(False)
    times=[[],[]]
    for i in range(15):
        for k in (i%2,1-i%2):
            start=time.perf_counter_ns()
            result=preview(k==0)
            elapsed=(time.perf_counter_ns()-start)/1e6
            assert result['editor_only'] and result['png']
            if i>=3:times[k].append(round(elapsed,4))
    return {'size':[w,h],'samePNG':True,'beforeMs':times[0],'afterMs':times[1],
            'medians':list(map(statistics.median,times))}


if __name__=='__main__':print(json.dumps([run(1920,1080),run(2880,1800)]))

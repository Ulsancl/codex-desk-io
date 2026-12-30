"""Simulated progress indicator. Count calls and intermediate pictures, not GUI latency."""
from pathlib import Path
import json
import sys
from time import perf_counter

from PIL import Image,ImageDraw

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'tests'),str(ROOT/'skills/jarvis-io/windows/scripts')]
from test_jarvis_mcp import Doc
from jarvis_mcp import Session


class Work(Doc):
    def __init__(self):
        super().__init__()
        self.steps=0
    def pixels(self,_binding):
        # One baseline, one unchanged observation and four distinct percentages.
        frame=Image.new('RGB',(250,100),'white')
        self.steps+=1
        bar=max(0,min(4,self.steps-2))
        if bar:ImageDraw.Draw(frame).rectangle((20,20,20+48*bar,50),fill='#155777')
        return frame


def run(wait):
    win=Work()
    session=Session(win)
    try:
        plan=dict(app='notepad',document='bench.txt',hwnd=21,
                  regions=[dict(id='progress',crop=[10,12,220,51],preview=True)])
        state=session.call('observe',plan|dict(compare='start'))
        if wait:plan.update(wait_for_change_ms=1400)
        requests=images=0
        last=None
        begin=perf_counter()
        for _ in range(10):
            state=session.call('observe',plan|dict(compare=state['frame_id']))
            requests+=1
            if state.get('previews'):
                images+=len(state['previews'])
                last=state['previews'][0]['png']
            if wait or (state['comparison']=='unchanged' and last):break
        if wait and state['change_wait']['status']!='settled':raise ValueError('unstable')
        if win.calls or win.steps<7 or session.pending:raise ValueError('invalid transition')
        return dict(followup_calls=requests,previews=images,captures=win.steps-1,
                    elapsed_ms=round(1000*(perf_counter()-begin),3)),last
    finally:session.close()


if __name__=='__main__':
    separate,reference=run(False)
    combined,latest=run(True)
    if not latest or latest!=reference:raise ValueError('wrong preview')
    print(json.dumps(dict(synthetic=True,one_by_one=separate,wait_for_change=combined,identical_end=True)))

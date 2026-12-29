"""Check receive-to-result timing across real stdio pipes with a synthetic desktop."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter_ns,sleep
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'tests'),str(ROOT/'skills/jarvis-io/windows/scripts')]
import jarvis_mcp
from test_interaction import Live
from test_jarvis_mcp import rpc,tool


def simulated():
    class Model(Live):
        def dispatch(self,*_):
            self.calls+=1
            self.frame=self.frame.copy()
            self.frame.putpixel((100,50),(self.calls%256,10,30))
            return 2
    with patch.object(jarvis_mcp,'Session',return_value=jarvis_mcp.Session(Model())):
        jarvis_mcp.serve(sys.stdin.buffer,sys.stdout.buffer)


def run(n,wait_ms):
    rows=[]
    child=[sys.executable,'-I','-B','-X','utf8',str(Path(__file__).resolve()),'--simulated-server']
    with subprocess.Popen(child,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as p:
        def request(msg):
            p.stdin.write(json.dumps(msg).encode()+b'\n')
            p.stdin.flush()
            if 'id' not in msg:return
            reply=json.loads(p.stdout.readline())
            if reply['id']!=msg['id'] or 'error' in reply:raise ValueError('protocol response')
            if msg['method']=='tools/call':return json.loads(reply['result']['content'][0]['text'])
        try:
            request(rpc('initialize'))
            request(rpc('notifications/initialized',i=None))
            for i in range(n+1):
                start=perf_counter_ns()
                a=request(tool('observe',app='notepad',document='bench.txt',hwnd=21,editor_only=True,
                               timing=True,preview=True,prepare=True)|{'id':2*i+2})
                sleep(wait_ms/1000)
                b=request(tool('act',ticket=a['ticket'],preview=True,timing=True,
                               action=dict(op='type',text='예'))|{'id':2*i+3})
                elapsed=(perf_counter_ns()-start)/1e6
                if not (b['delivery']=='sent' and b['dispatched'] and b['changed']):
                    raise ValueError('simulate once')
                gap=b['timing']['review_gap_ms']
                queue=sum(value['timing']['queue_ms'] for value in (a,b))
                work=sum(value['timing']['server_ms'] for value in (a,b))
                unexplained=elapsed-gap-queue-work
                if gap+1<wait_ms or unexplained<-.006:raise ValueError('incorrect interval')
                if i:rows.append(dict(elapsed=elapsed,gap=gap,queue=queue,work=work,outside=unexplained))
        finally:
            p.stdin.close()
        if p.wait(timeout=15):raise ValueError('test process')
    return dict(synthetic=True,version=jarvis_mcp.VERSION,real_desktop=False,pairs=n,simulated_pause_ms=wait_ms,
                medians_ms={k:round(median(row[k] for row in rows),3) for k in rows[0]},
                maximum_outside_ms=round(max(row['outside'] for row in rows),3))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument('--pairs',type=int,default=12)
    parser.add_argument('--pause',type=int,default=120)
    parser.add_argument('--simulated-server',action='store_true',help=argparse.SUPPRESS)
    opts=parser.parse_args()
    if opts.simulated_server:simulated()
    elif 1<=opts.pairs<=100 and 0<=opts.pause<=1000:
        print(json.dumps(run(opts.pairs,opts.pause),indent=2))
    else:parser.error('check pair and pause bounds')

"""Alternate individual and batched generation. Temporary, synthetic reports only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parent))
from reports import fixture,report


def trial(count,rows,repeats):
    plans=[fixture(rows+i) for i in range(count)]
    for i,p in enumerate(plans,1):p['title']=f'접수 자료 비교 {i}'
    timings=[]
    for i in range(repeats):
        run={}
        for key in (('individual','batch') if not i%2 else ('batch','individual')):
            with TemporaryDirectory(prefix='jarvis-pairs-') as tmp:
                folder=Path(tmp)
                start=perf_counter()
                if key=='batch':
                    out=report.batch(plans,folder/'all')
                else:
                    out={'reports':[report.run(plan,folder/str(j)) for j,plan in enumerate(plans)]}
                saved=perf_counter()
                if [z['workbook']['rows'] for z in out['reports']]!=list(range(rows,rows+count)):
                    raise RuntimeError('Unexpected records')
                if key=='batch':
                    reviewed=report.batch(plans,folder/'all',verify=True)['reports']
                else:
                    reviewed=[report.run(plan,folder/str(j),verify=True) for j,plan in enumerate(plans)]
                checked=perf_counter()
                for j,proof in enumerate(reviewed):
                    if any(proof[k]!=out['reports'][j][k] for k in ('workbook','brief')):
                        raise RuntimeError('Report mismatch')
                run[key]=round((saved-start)*1000,3)
                run[key+'Check']=round((checked-saved)*1000,3)
        timings.append(run)
    return {'sizes':[rows+j for j in range(count)],'pairs':repeats,'milliseconds':timings,
            'medianMs':{key:round(median(r[key] for r in timings),3) for key in timings[0]}}


if __name__=='__main__':
    p=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    p.add_argument('--count',type=int,default=4)
    p.add_argument('--rows',type=int,default=5)
    p.add_argument('--pairs',type=int,default=4)
    a=p.parse_args()
    if not (1<=a.count<=12 and 1<=a.pairs<=12 and 1<=a.rows and
            a.rows+a.count<=2001 and (2*a.rows+a.count-1)*a.count<=8000):
        p.error('Invalid report count, pair count or size')
    print(json.dumps(trial(a.count,a.rows,a.pairs),indent=2))

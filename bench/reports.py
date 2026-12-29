"""Build and reverify paired Excel/Word outputs in new temporary folders."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'skills/jarvis-io/scripts'))
import report
from evidence import load_request


def fixture(n):
    plan=load_request(ROOT/'examples/evidence.json')
    plan.pop('expected')
    left,right=plan['sources']
    left['table']['rows']=[[f'행-{i:04}','0',str((i*317)%240)] for i in range(n)]
    right['table']['rows']=[[str((i*317)%240+(1 if i%19==0 else 0)) if i%13 else '미집계',
                             f'행-{i:04}'] for i in range(n-1,-1,-1)]
    return plan


def measure(n):
    model=fixture(n)
    with TemporaryDirectory(prefix='jarvis-bench-') as folder:
        dest=Path(folder)/'pair'
        start=time.perf_counter()
        output=report.run(model,dest)
        saved=time.perf_counter()
        check=report.run(model,dest,verify=True)
        if (not check['verified'] or output['workbook']['originals']!=2*n or
                output['workbook']['rows']!=n or output['workbook']['formulas']!=2*n+3):
            raise ValueError('VERIFICATION_FAILED')
        return dict(rows=n,total=round((saved-start)*1000,3),verify=check['ms'],
                    count=output['workbook']['formulas'])


def main():
    p=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    p.add_argument('--rows',nargs='+',type=int,default=[5,100,500,1000])
    p.add_argument('--repeat',type=int,default=3)
    args=p.parse_args()
    if not 1<=args.repeat<=12 or len(args.rows)>6 or not all(1<=n<=2000 for n in args.rows):
        p.error('Use up to six sizes between 1 and 2000 with 1 to 12 repeats')
    for n in args.rows:
        runs=[measure(n) for _ in range(args.repeat)]
        print(json.dumps(dict(rows=n,medianMs=median(item['total'] for item in runs),runs=runs)),flush=True)


if __name__=='__main__':main()

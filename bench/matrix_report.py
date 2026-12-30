"""Measure the local image / table -> two reports -> verify workflow in separate processes."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import shutil
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter_ns

ROOT=Path(__file__).resolve().parents[1]


def invoke(cmd):
    start=perf_counter_ns()
    result=subprocess.run(cmd,capture_output=True,cwd=ROOT,timeout=120,check=False)
    elapsed=(perf_counter_ns()-start)/1e6
    if result.returncode:raise ValueError('check runtime and Korean OCR availability')
    return json.loads(result.stdout),round(elapsed,3)


def run(n,ocr):
    rows=[]
    node=shutil.which('node')
    if not node:raise ValueError('node required')
    with TemporaryDirectory() as d:
        folder=Path(d)
        plan=json.loads((ROOT/'examples/status-review.json').read_text(encoding='utf8'))
        if ocr:plan['sources'][0]['select']['header_check']=dict(lang='ko',scale=2)
        path=folder/'input.json'
        path.write_text(json.dumps(plan,ensure_ascii=False),encoding='utf8')
        cmd=[node,'jarvis.mjs']+(['--ocr'] if ocr else [])+['tables']
        inputs=['--source','panel','examples/markers.png','--source','log','examples/status-log.csv']
        fig=['--figure','panel','examples/markers.png','문서별 여섯 단계의 검토 표시']
        for i in range(n):
            dest=folder/str(i)
            a,elapsed1=invoke(cmd+['report',path,dest,*inputs,*fig,'--previews'])
            b,elapsed2=invoke(cmd+['verify',path,dest,*inputs,*fig])
            if not (a['recalculation_probe'] and a['verified'] and b['verified'] and
                    a['workbook']==b['workbook'] and a['brief']==b['brief'] and
                    a['workbook']['originals']==72 and a['workbook']['rows']==36 and
                    a['workbook']['sheets']==3 and a['brief']['rows']==3):
                raise ValueError('incorrect result')
            rows.append(dict(create_ms=elapsed1,verify_ms=elapsed2,sum_ms=round(elapsed1+elapsed2,3)))
    return dict(ocr=ocr,examples=n,verified=True,commands=rows,
                median={k:round(median(row[k] for row in rows),3) for k in rows[0]})


if __name__=='__main__':
    parser=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    parser.add_argument('--runs',type=int,default=5)
    parser.add_argument('--ocr',action='store_true')
    args=parser.parse_args()
    if not 1<=args.runs<=15:parser.error('runs')
    print(json.dumps(run(args.runs,args.ocr),indent=2))

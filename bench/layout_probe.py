"""Time geometry and label proposals separately from a second, independent OCR check."""
from __future__ import annotations
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'skills/jarvis-io/scripts'))
import evidence
import marker_map
import tables


def run():
    geo=evidence.load_request(ROOT/'examples/status-geometry.json')
    src=ROOT/'examples/markers.png'
    data=src.read_bytes()
    plan=evidence.load_request(ROOT/'examples/status-mapped.json')
    reference=evidence.load_request(ROOT/'examples/status-review.json')['sources'][0]['select']
    files=[('panel',src),('log',ROOT/'examples/status-log.csv')]
    samples=[]
    for iteration in range(13):
        start=perf_counter_ns()
        out,mapping=marker_map.propose(data,'.png',geo)
        found=perf_counter_ns()
        if mapping is None:raise RuntimeError('unresolved labels')
        for k in ('columns','rows','legend'):
            if [r['text'] for r in mapping[k]]!=[r['text'] for r in reference[k]]:
                raise RuntimeError('label mismatch')
        plan['sources'][0]['select']=mapping
        result=evidence.reconcile(tables.collect(plan,files))
        checked=perf_counter_ns()
        if result['summary']['counts']['agree']!=33 or result['summary']['review']!=3:
            raise RuntimeError('matrix mismatch')
        if iteration:
            samples.append(dict(map_ms=round((found-start)/1e6,3),
                                check_ms=round((checked-found)/1e6,3),review=len(out['review'])))
    return dict(pairs=len(samples),labels=out['checked_labels'],cells=len(result['rows']),
                medians={k:round(median(s[k] for s in samples),3) for k in ('map_ms','check_ms')},
                matched_fixture=True,samples=samples)


if __name__=='__main__':print(json.dumps(run(),indent=2))

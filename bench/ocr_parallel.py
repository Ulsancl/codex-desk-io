"""Read independent Korean header crops and generated table regions with identical settings."""
from __future__ import annotations
from collections import Counter
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'bench'),str(ROOT/'skills/jarvis-io/scripts')]
import evidence
import grid_ocr
import matrix_source
import picture
import local_ocr
import ocr_batch
import visual


def serial(jobs,lang,*,words_only=False,check=lambda:None):
    answers=[]
    for image,box,scale in jobs:
        check()
        answers.append(local_ocr.word_boxes(image,lang) if words_only else local_ocr.read(image,box,lang,scale))
        check()
    return answers


def measure(index,operation,times):
    results=[]
    for key in (('serial','parallel') if index%2 else ('parallel','serial')):
        with patch.object(ocr_batch,'read',serial if key=='serial' else original):
            start=perf_counter_ns()
            result=operation()
            duration=(perf_counter_ns()-start)/1e6
        times[key].append(round(duration,3))
        results.append(result)
    if results[0]!=results[1]:raise ValueError('OCR_OUTPUT_CHANGED')
    return results[0]


original=ocr_batch.read


def summary(times):
    return dict(pairs=len(times['parallel']),identical=True,
                median_ms={k:round(median(v),3) for k,v in times.items()},samples_ms=times)


def headers():
    spec=evidence.load_request(ROOT/'examples/status-review.json')['sources'][0]['select']
    pic=picture.image_from_bytes((ROOT/'examples/markers.png').read_bytes(),'.png')
    _,probes,_=matrix_source._geometry(spec,pic.size)
    def work():return ocr_batch.read([(pic,b,2) for _,b in probes],'ko')
    measure(0,work,dict(serial=[],parallel=[]))
    times=dict(serial=[],parallel=[])
    for i in range(16):
        value=measure(i,work,times)
        if not all(len(v)==1 and v[0]['text']==label for (label,_),v in zip(probes,value)):
            raise ValueError('HEADER_CHANGED')
    return dict(headers=len(probes),**summary(times))


def regions():
    spec=evidence.load_request(ROOT/'examples/status-review.json')['sources'][0]['select']
    pic=picture.image_from_bytes((ROOT/'examples/markers.png').read_bytes(),'.png')
    crops=[record['box'] for record in spec['columns']+spec['rows']]
    times=dict(serial=[],parallel=[])
    pipeline=visual._parallel_reads
    total=0
    for i in range(16):
        result=[]
        request=dict(regions=[dict(id='p'+str(j),crop=box,ocr=True,scale='auto' if i%4<2 else 2)
                              for j,box in enumerate(crops)],masks=[[361,127,6,21]])
        for key in (('serial','parallel') if i%2 else ('parallel','serial')):
            with patch.object(visual,'_parallel_reads',pipeline if key=='parallel' else lambda *_:{}):
                start=perf_counter_ns()
                out=visual.analyze(pic,request)
                times[key].append(round((perf_counter_ns()-start)/1e6,3))
            if any(row['ocr']['status']!='ok' for row in out['regions']):raise ValueError('CHECK_OCR')
            result.append(out)
        if result[0]!=result[1]:raise ValueError('REGION_OUTPUT_CHANGED')
        total+=len(crops)
    return dict(crops=total,**summary(times))


def grid(pic):
    options=dict(shape=[9,4],method='auto',integer_columns=[1,2,3],header_rows=1)
    out=visual.analyze(pic,dict(regions=[dict(id='matrix',grid=options)]))['regions'][0]['grid']
    if out['status']!='ok' or out['guide']!='ko':raise ValueError('CHECK_KOREAN_OCR')
    return out


def tables():
    trials=[(14,False,False),(17,True,True),(19,False,True),(21,True,False),
            (24,False,False),(27,True,True),(30,True,False),(32,False,True)]
    image,_=grid_ocr.fixture(20,False,False)
    measure(0,lambda:grid(image),dict(serial=[],parallel=[]))
    times=dict(serial=[],parallel=[])
    counts=Counter()
    for k,setting in enumerate(trials):
        image,truth=grid_ocr.fixture(*setting,independent=True,final=True)
        result=measure(k,lambda:grid(image),times)
        for i,row in enumerate(result['cells']):
            for j,cell in enumerate(row):
                expected=truth[i][j]
                if not expected:
                    counts['empty']+=cell['state']=='uniform'
                    continue
                counts['cells']+=1
                counts['correct']+=cell.get('text')==expected
                if i and j:
                    counts['integers']+=1
                    counts['correct_integers']+=cell.get('text')==expected
    return dict(**counts,**summary(times))


if __name__=='__main__':
    print(json.dumps(dict(ko=True,lanes=ocr_batch.LANES,headers=headers(),tables=tables(),regions=regions()),indent=2))

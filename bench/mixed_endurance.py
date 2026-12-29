"""Exercise shuffled table-to-document bindings in memory using generated inputs only."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import date,timedelta
import gc
from io import BytesIO,StringIO
import json
from pathlib import Path
import random
import sys
from time import perf_counter,sleep
import tracemalloc
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape
from zipfile import ZipFile

from docx import Document
from pptx import Presentation
from pptx.util import Inches

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'tests'),str(ROOT/'skills/jarvis-io/scripts'),str(ROOT/'skills/jarvis-io/windows/scripts')]
import fill
from jarvis_mcp import VERSION
import table_source
import test_grid_check as excel
import test_office_read as samples

LABELS=['항목','금액','일자']
TOKENS=['{{'+s+'}}' for s in LABELS]
VARIANTS=('한글 & 문서','A < B > C','"가, 나"','003.40','단위 µm','+모임','견본 🍎','=식','2028년','a/b')


def ensure(test,message):
    if not test:raise RuntimeError(message)


def templates():
    doc=Document()
    for token in TOKENS:doc.add_paragraph(token)
    buf=BytesIO()
    doc.save(buf)
    yield '.docx',buf.getvalue(),'word/document.xml',1
    pkg=samples.hwpx()
    pkg['Contents/section0.xml']=samples.section(''.join(samples.paragraph(s) for s in TOKENS))
    yield '.hwpx',samples.pack(pkg),'Contents/section0.xml',2
    deck=Presentation()
    slide=deck.slides.add_slide(deck.slide_layouts[6])
    for i,s in enumerate(TOKENS):slide.shapes.add_textbox(0,Inches(i),Inches(4),Inches(1)).text=s
    buf=BytesIO()
    deck.save(buf)
    yield '.pptx',buf.getvalue(),'ppt/slides/slide1.xml',1


def data_for(rows,source):
    if source=='.xlsx':
        parts=samples.read_parts(excel.mock_archive())
        body=[]
        for index,row in enumerate([LABELS]+rows,1):
            cells=[]
            for c,v in zip('ABC',row):
                numeric=index>1 and c=='B'
                attr='' if numeric else ' t="str"'
                cells.append(f'<c r="{c}{index}"{attr}><v>{escape(v)}</v></c>')
            body.append(f'<row r="{index}">'+''.join(cells)+'</row>')
        parts[excel.FIRST]=f'<worksheet xmlns="{excel.NS}"><sheetData>'+''.join(body)+'</sheetData></worksheet>'
        return samples.pack(parts),dict(sheet='표',range=f'A1:C{len(rows)+1}')
    buf=StringIO(newline='')
    csv.writer(buf,delimiter=',' if source=='.csv' else '\t').writerows([LABELS]+rows)
    return buf.getvalue().encode('utf-8-sig'),dict(rows=[1,len(rows)+1],columns=[1,3])


def mapping(part):
    columns=[dict(index=i,path=[s]) for i,s in enumerate(LABELS)]
    return dict(key=columns[0],fields=[
        {'part':part,'paragraph':i+1,'token':s,'from':columns[i],**extra}
        for i,(s,extra) in enumerate(zip(TOKENS,({},dict(format='integer',suffix='원'),
                                                dict(format='ko_date',if_empty='미정'))))])


def reject(op,reason):
    try:op()
    except ValueError as exc:
        if str(exc)==reason:return
        raise
    raise RuntimeError('unexpected acceptance '+reason)


def exercise(rng,index,masters,counts):
    source=('.csv','.tsv','.xlsx')[index%3]
    kind,data,name,part=masters[(index//3)%3]
    rows=[]
    expected={}
    for j in range(rng.randint(3,8)):
        key=f'{rng.choice(VARIANTS)} {index:06}.{j}'
        amount=0 if j==0 else rng.randrange(-10**11,10**11)
        day=date(1980,1,1)+timedelta(days=rng.randrange(25000)) if j else None
        rows.append([key,str(amount),day.isoformat() if day else ''])
        expected[key]=[key,f'{amount:,}원',f'{day.year}년 {day.month}월 {day.day}일' if day else '미정']
    keys=[rows[0][0],rng.choice(rows[1:])[0]]
    rng.shuffle(keys)
    rng.shuffle(rows)
    raw,select=data_for(rows,source)
    plan=mapping(part)|dict(keys=keys,select=select)
    fill._validate(plan,kind,source)
    selected=table_source.inspect(raw,source,select)
    requests=list(fill._plans(selected,plan))
    ensure(len(requests)==len(keys),'wrong item count')
    output=fill.Template(data,kind,requests[0][1],verify=False)
    saved=[]
    for key,(row,request) in zip(keys,requests):
        ensure(rows[row-2][0]==key,'wrong row address')
        result=output.render(request)
        with ZipFile(BytesIO(result)) as z:
            root=ET.fromstring(z.read(name))
            values=[node.text for node in root.iter() if node.tag.endswith('}t')]
            ensure(values==expected[key],'wrong text or field order')
        saved.append(result)
    verify=fill.Template(data,kind,requests[0][1],verify=True)
    for (_,request),binary in zip(requests,saved):verify.render(request,binary)
    reject(lambda:verify.render(requests[0][1],saved[1]),'RESULT_BYTES_CHANGED')
    counts['swap_rejected']+=1
    if index%2:
        reject(lambda:list(fill._plans(selected,plan|{'keys':['unknown']})),'KEY_NOT_FOUND')
        counts['unknown_key_rejected']+=1
    else:
        selected['table']['data'].append(selected['table']['data'][0])
        reject(lambda:list(fill._plans(selected,plan)),'DUPLICATE_SOURCE_KEY')
        counts['duplicate_rejected']+=1
    counts[source[1:]+'_'+kind[1:]]+=1
    counts['copies']+=len(keys)
    counts['fields']+=len(keys)*3
    counts['iterations']+=1


def main():
    parser=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    parser.add_argument('--seconds',type=float,default=60)
    parser.add_argument('--interval',type=float,default=1)
    parser.add_argument('--report',type=float,default=60)
    parser.add_argument('--seed',type=int,default=9173)
    args=parser.parse_args()
    if not (0<args.seconds<=86400 and .01<=args.interval<=5 and 1<=args.report<=3600):
        parser.error('check duration, interval and report limits')
    rng=random.Random(args.seed)
    masters=list(templates())
    counts=Counter()
    start=perf_counter()
    end=start+args.seconds
    due=start+args.report
    tracemalloc.start(1)

    def emit(done):
        gc.collect()
        current,peak=tracemalloc.get_traced_memory()
        print(json.dumps(dict(version=VERSION,synthetic=True,complete=done,
              seconds=round(perf_counter()-start,2),seed=args.seed,counts=counts,
              tracedKiB=round(current/1024,1),peakKiB=round(peak/1024,1))),flush=True)

    while perf_counter()<end:
        tick=perf_counter()
        exercise(rng,counts['iterations'],masters,counts)
        if perf_counter()>=due:
            emit(False)
            due=perf_counter()+args.report
        sleep(max(0,min(end,tick+args.interval)-perf_counter()))
    emit(True)


if __name__=='__main__':main()

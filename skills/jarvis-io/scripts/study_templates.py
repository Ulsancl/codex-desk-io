"""Prepare validated blank templates and reviewable plans. Never open an editor."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from batch_records import Plan,snapshot
from local_files import MIB,encode,read_local,require
from study import clean
from study_report import TITLES,_number,describe,series_label

HERE=Path(__file__).resolve().parent
TEMPLATES=('template.xlsx','template.docx','template.txt')


def _value(raw):
    n=Decimal(raw)
    require(not n or -10<=n.adjusted()<=13,'STUDY_EXPORT_RANGE')
    # Keep full decimal strings in evidence.json. Excel stores at most 15 digits.
    compact=format(n,'.15g')
    return int(n) if n==n.to_integral_value() else float(compact)


def decimals(inputs,unit):
    numbers=[Decimal(str(n)) for n in inputs if type(n) in (float,int)]
    if len(numbers)>1:numbers.append(numbers[0]-numbers[1])
    digits=2 if unit=='%' else 0
    for number in numbers:
        if number:
            if number.adjusted()<-6:return -1
            count=max(0,-number.normalize().as_tuple().exponent)
            digits=max(digits,min(count,max(2,4-number.adjusted())))
    return min(8,digits)


def _word(lines,sources):
    from docx import Document
    from report_word import _style,_link
    doc=Document()
    _style(doc)
    doc.core_properties.author='Jarvis IO'
    doc.core_properties.title='공개 자료 비교'
    for style,_ in lines:
        doc.add_paragraph(style=style)
    doc.add_heading('원문과 열람일',level=1)
    for num,title,origin,date,url in sources:
        p=doc.add_paragraph()
        p.add_run(num+'  ')
        _link(p,title,url)
        p.add_run('  '+origin+', '+date)
    stream=BytesIO()
    doc.save(stream)
    return stream.getvalue()


def _sheet(model):
    node=os.environ.get('JARVIS_IO_NODE') or shutil.which('node')
    require(node and Path(node).is_absolute() and Path(node).name.lower() in ('node.exe','node'),'NODE_REQUIRED')
    with tempfile.TemporaryDirectory(prefix='jarvis-study-') as folder:
        p=subprocess.run([node,HERE/'study_book.mjs','--worker'],cwd=folder,timeout=60,
                         creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                         input=encode(model),capture_output=True,shell=False)
        require(p.returncode==0,'STUDY_TEMPLATE_FAILED')
        return read_local(Path(folder)/TEMPLATES[0],{'.xlsx'})


def prepare(data):
    summary=data['summary']
    sources=data['sources']
    ids=list(sources)
    labels=[[f'[{i+1}]',s['title'],s['origin'],s['accessed'],s['url']] for i,s in enumerate(sources.values())]
    main=describe(summary)
    meaning='표시 정밀도는 마지막 표시 자리의 반 단위씩 범위를 넓혀 확인했다. 일치 여부와 별개로 출처와 기준을 확인해야 한다.'
    width=max(len(m['series']) for m in data['metrics'])
    model=dict(title=data['title'],maxSeries=width,sources=labels,groups=[],
               note='대괄호 안 번호는 출처 시트의 자료 번호다. 원래 수치와 비교 기준은 근거 파일에서 확인한다.')
    lines=[('Title',data['title'])]
    if data.get('overview'):lines.append(('Normal',data['overview']))
    lines.append(('Normal',main))
    cells=[]
    r=4
    for m in data['metrics']:
        title=m['title']+' ('+m['unit']+')'
        if m['absolute']:title+=' / 절댓값 비교'
        title=title.strip()
        lines.append(('Heading 1',title))
        head=[f'[{ids.index(s["page"])+1}] '+series_label(s,m,sources) for s in m['series']]
        group=dict(title=title,labels=head,start=r,rows=[],note=m.get('note'))
        model['groups'].append(group)
        if m.get('note'):lines.append(('Normal',m['note']))
        r+=2
        for row in m['rows']:
            snippets=[]
            inputs=[]
            for j,reading in enumerate(row['readings']):
                src=m['series'][j]
                if reading['status']=='ok':
                    value=_value(reading['value'])
                    display=_number(reading['value'])
                else:
                    display=TITLES[reading['status']]
                    value=display
                inputs.append(value)
                cells.append(dict(cell=chr(66+j)+str(r),value=value))
                different=len({v['unit'] for v in m['series']})>1 or len({v['basis'] for v in m['series']})>1
                tag=head[j] if different or 'label' in src or len({v['page'] for v in m['series']})<len(head) else f"[{ids.index(src['page'])+1}]"
                snippets.append(tag+' '+display)
            # A missing third observation must not conceal a denominator change
            # between the two displayed inputs to the subtraction formula.
            comparable=(len({clean(s['basis']) for s in m['series']})==1
                        and all(type(n) in (int,float) for n in inputs[:2]))
            finding=TITLES[row['status']]
            review=row['status']!='exact'
            group['rows'].append(dict(subject=row['subject'],diff=comparable,review=review,
                                      precision=decimals(inputs,m['unit'])))
            cells.append(dict(cell=chr(67+width)+str(r),value=finding))
            line=row['subject']+'    '+', '.join(snippets)+'    '+finding
            lines.append(('Normal',line))
            r+=1
        r+=2 if m.get('note') else 1
    if any(m['rounding'] for m in data['metrics']):lines.append(('Normal',meaning))
    model['last']=r
    memo=[text for _,text in lines]+['원문과 열람일']
    for marker,title,_,date,url in labels:
        memo.extend([marker+' '+title+' ('+date+')',url])
    require(len(cells)<=512 and len(memo)<=512 and len(encode(model))<2*MIB,'REDUCE_STUDY_EXPORT')
    plans={
        'excel':dict(schema=1,app='excel',sheet='비교',items=cells,checkpoint_every=16),
        'word':dict(schema=1,app='word',items=[dict(paragraph=i,value=t) for i,(_,t) in enumerate(lines,1)],
                    checkpoint_every=8),
        'notepad':dict(schema=1,app='notepad',items=[dict(line=i,value=t) for i,t in enumerate(memo,1)],
                       checkpoint_every=16)}
    for plan in plans.values():Plan.parse(plan)
    return plans,model,lines


def build(plans,model,lines,check):
    check()
    with ThreadPoolExecutor(max_workers=1) as pool:
        book=pool.submit(_sheet,model)
        doc=_word(lines,model['sources'])
        check()
        text=b'\r\n'*(len(plans['notepad']['items'])-1)
        assets=dict(zip(TEMPLATES,(book.result(),doc,text)))
    check()
    verify(plans,assets)
    return assets


def verify(plans,assets):
    from desktop_goal import check_document
    for name,request in plans.items():
        plan=Plan.parse(request)
        raw=assets['template'+plan.ext]
        check_document(name,raw)
        require(snapshot(plan,raw).prefix(plan)==0,'TEMPLATE_NOT_EMPTY')

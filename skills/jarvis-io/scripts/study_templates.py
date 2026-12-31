"""Prepare validated blank templates and reviewable plans. Never open an editor."""
from __future__ import annotations

from decimal import Decimal
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager

from batch_records import Plan,snapshot
from local_files import MIB,encode,read_local,require
from study import clean
from study_report import TITLES,_number,attribution,describe,series_label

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


def _word(lines,sources,tables=None):
    from docx import Document
    from report_word import _style,_link
    doc=Document()
    _style(doc)
    detail=bool(tables) or any(style=='Caption' for style,_ in lines)
    if detail:
        from docx.shared import Mm,Pt,RGBColor
        page=doc.sections[0]
        page.page_width,page.page_height=Mm(210),Mm(297)
        page.top_margin=page.bottom_margin=Mm(22)
        page.left_margin=page.right_margin=Mm(22)
        for name,size,tone in [('Normal',11,'203644'),('Title',20,'183B4D'),
                               ('Heading 1',14,'0C5D57'),('Caption',10,'36566A')]:
            item=doc.styles[name]
            item.font.size=Pt(size)
            item.font.color.rgb=RGBColor.from_string(tone)
            item.paragraph_format.keep_together=True
            item.paragraph_format.line_spacing=1.16
            if name=='Caption':item.paragraph_format.keep_with_next=True
    doc.core_properties.author='Jarvis IO'
    doc.core_properties.title='공개 자료 비교'
    if tables:
        from study_word_tables import insert
        insert(doc,tables)
    else:
        for style,_ in lines:doc.add_paragraph(style=style)
    doc.add_heading('원문과 열람일',level=1)
    for num,title,origin,date,url in sources:
        p=doc.add_paragraph()
        if detail and len(sources)<=6 and num!=sources[-1][0]:p.paragraph_format.keep_with_next=True
        p.add_run(num+'  ')
        _link(p,title,url)
        p.add_run('  '+origin+', '+date)
    stream=BytesIO()
    doc.save(stream)
    return stream.getvalue()


def node_program():
    node=os.environ.get('JARVIS_IO_NODE') or shutil.which('node')
    require(node and Path(node).is_absolute() and Path(node).name.lower() in ('node.exe','node'),'NODE_REQUIRED')
    return node


def _sheet(model):
    node=node_program()
    with tempfile.TemporaryDirectory(prefix='jarvis-study-') as folder:
        p=subprocess.run([node,HERE/'study_book.mjs','--worker'],cwd=folder,timeout=60,
                         creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                         input=encode(model),capture_output=True,shell=False)
        require(p.returncode==0,'STUDY_TEMPLATE_FAILED')
        return read_local(Path(folder)/TEMPLATES[0],{'.xlsx'})


class PendingSheet:
    """One worker per study. Do not send any payload before the study is validated."""
    def __init__(self,worker,folder,check,started):
        self.worker=worker
        self.folder=folder
        self.check=check
        self.started=started
        self.submitted=None
        self.ended=None
        self.open=True

    def build(self,model):
        require(self.open and self.submitted is None,'SHEET_WORKER_USED')
        raw=encode(model)
        require(0<len(raw)<=2*MIB,'REDUCE_STUDY_EXPORT')
        self.check()
        require(self.worker.poll() is None,'STUDY_TEMPLATE_FAILED')
        self.submitted=time.perf_counter_ns()
        try:self.worker.communicate(input=raw,timeout=60)
        except (subprocess.TimeoutExpired,BrokenPipeError):
            raise ValueError('STUDY_TEMPLATE_FAILED') from None
        require(self.worker.returncode==0,'STUDY_TEMPLATE_FAILED')
        self.check()
        result=read_local(self.folder/TEMPLATES[0],{'.xlsx'})
        self.ended=time.perf_counter_ns()
        return result

    def timing(self):
        return dict(submitted=self.submitted is not None,completed=self.ended is not None,
                    before_data_ms=round((self.submitted-self.started)/1e6,3) if self.submitted else None,
                    after_data_ms=round((self.ended-self.submitted)/1e6,3) if self.ended else None)


@contextmanager
def during_capture(check):
    """Prepare the local export runtime while the selected study reads public tables."""
    check()
    node=node_program()
    with tempfile.TemporaryDirectory(prefix='jarvis-study-') as folder:
        start=time.perf_counter_ns()
        with subprocess.Popen([node,HERE/'study_book.mjs','--during-capture'],cwd=folder,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,shell=False) as worker:
            pending=PendingSheet(worker,Path(folder),check,start)
            try:yield pending
            finally:
                pending.open=False
                if not worker.stdin.closed:
                    try:worker.stdin.close()
                    except BrokenPipeError:pass
                # Time out only the private Node child created above. Never a desktop app.
                try:worker.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    worker.kill()
                    worker.wait()


def display_precision(value):
    if type(value) not in (float,int,Decimal) or not value:return 0
    n=Decimal(str(value)).normalize()
    if n.adjusted()<-6:return -1
    return min(9,max(0,-n.as_tuple().exponent),max(2,5-n.adjusted()))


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
        head=[attribution(s,ids)+' '+series_label(s,m,sources) for s in m['series']]
        group=dict(title=title,labels=head,start=r,rows=[],note=m.get('note'))
        ratios=any('relative_to' in s for s in m['series'])
        if ratios and m['unit']=='%':group['diff_label']='첫째 − 둘째 (%p)'
        model['groups'].append(group)
        if m.get('note'):lines.append(('Normal',m['note']))
        if ratios:
            legend='수치 순서    '+'    ·    '.join(head)
            if len(legend.encode('utf-16-le'))<=1024:lines.append(('Caption',legend))
            else:lines.extend(('Caption',f'{j+1}. '+v) for j,v in enumerate(head))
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
                detail=(different or 'label' in src or 'relative_to' in src or 'sum_of' in src
                        or len({v['page'] for v in m['series']})<len(head))
                tag=head[j] if detail else attribution(src,ids)
                if ratios:snippets.append(display+('%' if m['unit']=='%' and reading['status']=='ok' else ''))
                else:snippets.append(tag+' '+display)
            # A missing third observation must not conceal a denominator change
            # between the two displayed inputs to the subtraction formula.
            comparable=(len({clean(s['basis']) for s in m['series']})==1
                        and all(type(n) in (int,float) for n in inputs[:2]))
            finding=TITLES[row['status']]
            review=row['status']!='exact'
            group['rows'].append(dict(subject=row['subject'],diff=comparable,review=review,
                                      precision=decimals(inputs,m['unit'])))
            if ratios:
                delta=Decimal(str(inputs[0]))-Decimal(str(inputs[1])) if comparable else 0
                group['rows'][-1]['digits']=[display_precision(v) for v in inputs+[None]*(width-len(inputs))+[delta]]
            cells.append(dict(cell=chr(67+width)+str(r),value=finding))
            separator='    ·    ' if ratios else ', '
            line=row['subject']+'    '+separator.join(snippets)+'    '+finding
            lines.append(('Normal',line))
            r+=1
        r+=2 if m.get('note') else 1
    if any('sum_of' in s for m in data['metrics'] for s in m['series']):
        lines.append(('Normal','합계에 포함한 항목과 제외한 항목은 함께 저장한 조사 보고서에서 확인할 수 있다.'))
    if any('relative_to' in s for m in data['metrics'] for s in m['series']):
        lines.append(('Normal','대괄호 속 숫자는 출처다. 나눗셈은 분자와 분모의 단위를 먼저 맞췄고, 백분율에는 100을 곱했다.'))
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
    if data.get('word_layout')=='tables':
        from study_word_tables import make
        plans['word'],model['word_tables']=make(data,model,main,meaning)
        require(len(encode(model))<2*MIB,'REDUCE_STUDY_EXPORT')
    for plan in plans.values():Plan.parse(plan)
    return plans,model,lines


def build(plans,model,lines,check,*,pending=None):
    from concurrent.futures import ThreadPoolExecutor
    check()
    with ThreadPoolExecutor(max_workers=1) as pool:
        book=pool.submit(pending.build if pending is not None else _sheet,model)
        doc=_word(lines,model['sources'],model.get('word_tables'))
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

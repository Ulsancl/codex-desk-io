"""Prepare an empty Word grid and explicit per-cell, per-paragraph study plan."""
from __future__ import annotations
from math import ceil
from local_files import require
from study_report import TITLES,_number


def panels(count):
    """Split wide data into adjacent panels of two or three series."""
    n=ceil(count/3)
    base,extra=divmod(count,n)
    i=0
    for j in range(n):
        end=i+base+(j<extra)
        yield i,end
        i=end


def length(text):
    return sum(1 if ord(ch)>127 else .54 for ch in text)


def make(data,model,main,meaning):
    elements=[]
    items=[]
    p=0
    t=0
    height=0
    def para(style,value,*,page=False,keep=False):
        nonlocal p,height
        if page:height=0
        p+=1
        elements.append(dict(style=style,page=page,keep=keep))
        items.append(dict(paragraph=p,value=value))
        height+=ceil(length(value)/(24 if style=='Title' else 39))*6+(8 if style in ('Heading 1','Title') else 3)
    para('Title',data['title'])
    if data.get('overview'):para('Normal',data['overview'])
    para('Normal',main)
    for metric,g in zip(data['metrics'],model['groups']):
        labels=g['labels']
        sections=list(panels(len(labels)))
        for n,(start,end) in enumerate(sections,1):
            title=g['title'] if len(sections)==1 else g['title']+f' · {n}/{len(sections)}'
            note=g.get('note') if n==1 else None
            estimate=8+ceil(length(title)/39)*6+min(12,len(metric['rows']))*9.2+15
            if note:estimate+=ceil(length(note)/39)*6+3
            para('Heading 1',title,page=height>48 and height+estimate>242,keep=True)
            if note:para('Normal',note,keep=True)
            head=labels[start:end]
            if any(length(s)>24 for s in head):
                for col,s in enumerate(head,start+1):para('Caption',f'자료 {col}  {s}',keep=True)
                head=[f'자료 {col}' for col in range(start+1,end+1)]
            headers=['항목',*head,'전체 판정' if len(sections)>1 else '대조 결과']
            t+=1
            elements.append(dict(table=t,headers=headers,rows=len(metric['rows'])+1))
            for r,row in enumerate(metric['rows'],2):
                vals=[row['subject']]
                for sample in row['readings'][start:end]:
                    vals.append(_number(sample['value']) if sample['status']=='ok' else TITLES[sample['status']])
                vals.append(TITLES[row['status']])
                items.extend(dict(table=t,row=r,column=c,value=v) for c,v in enumerate(vals,1))
            height+=15+len(metric['rows'])*9.2
            if height>248:height=height%235+15
    if any('sum_of' in s for m in data['metrics'] for s in m['series']):
        para('Normal','합계에 포함한 항목과 제외한 항목은 함께 저장한 조사 보고서에서 확인할 수 있다.')
    if any('relative_to' in s for m in data['metrics'] for s in m['series']):
        para('Normal','표의 대괄호는 아래 원문 번호다. 나눗셈은 두 부피나 수량의 단위를 맞춘 뒤 계산했다. 백분율은 그 값에 100을 곱한 결과다.')
    if any(m['rounding'] for m in data['metrics']):para('Normal',meaning)
    require(len(items)<=512 and t<=64,'REDUCE_STUDY_EXPORT')
    return dict(schema=2,app='word',items=items,checkpoint_every=16),elements


def insert(doc,elements):
    from docx.shared import Mm,Pt,RGBColor
    from docx.enum.table import WD_TABLE_ALIGNMENT,WD_CELL_VERTICAL_ALIGNMENT,WD_ROW_HEIGHT_RULE
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    after=False
    for item in elements:
        if 'style' in item:
            p=doc.add_paragraph(style=item['style'])
            if item['page']:p.paragraph_format.page_break_before=True
            if item['keep']:p.paragraph_format.keep_with_next=True
            if after and item['style']!='Heading 1':p.paragraph_format.space_before=Pt(8)
            after=False
            continue
        head=item['headers']
        widths=[47,42,42,35] if len(head)==4 else [39,32,32,32,31]
        require(len(widths)==len(head),'WORD_TABLE_WIDTH')
        table=doc.add_table(rows=item['rows'],cols=len(head))
        table.alignment=WD_TABLE_ALIGNMENT.CENTER
        table.autofit=False
        for i,col in enumerate(table.columns):col.width=Mm(widths[i])
        for r,row in enumerate(table.rows):
            row.height=Mm(11 if r==0 else 8.8)
            row.height_rule=WD_ROW_HEIGHT_RULE.AT_LEAST
            properties=row._tr.get_or_add_trPr()
            properties.append(OxmlElement('w:cantSplit'))
            if not r:properties.append(OxmlElement('w:tblHeader'))
            for c,cell in enumerate(row.cells):
                cell.width=Mm(widths[c])
                cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
                shading=OxmlElement('w:shd')
                shading.set(qn('w:fill'),'135F57' if not r else ('E9F3F3' if r%2 else 'F7FAFB'))
                cell._tc.get_or_add_tcPr().append(shading)
                p=cell.paragraphs[0]
                fmt=p.paragraph_format
                fmt.space_after=Pt(1)
                fmt.space_before=Pt(1)
                fmt.left_indent=Pt(2)
                fmt.right_indent=Pt(2)
                fmt.line_spacing=1.02
                fmt.keep_with_next=not r
                if not c:fmt.alignment=WD_ALIGN_PARAGRAPH.LEFT
                elif c==len(head)-1:fmt.alignment=WD_ALIGN_PARAGRAPH.CENTER
                else:fmt.alignment=WD_ALIGN_PARAGRAPH.RIGHT
                if not r:
                    run=p.add_run(head[c])
                    run.bold=True
                    run.font.size=Pt(9)
                    run.font.color.rgb=RGBColor.from_string('FFFFFF')
        after=True

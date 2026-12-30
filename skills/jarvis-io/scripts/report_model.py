"""Shared, presentation-neutral records for the spreadsheet, brief, and verifier."""
from __future__ import annotations

from base64 import b64encode
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import NamedTuple

from evidence import label,reconcile
from local_files import MIB,read_local,require

STATUS={'agree':'일치','single_origin':'원출처 한 곳','partial':'일부 누락','different':'값 차이',
        'missing':'자료 없음','duplicate':'중복','invalid':'표기 확인','incompatible':'기준 다름',
        'unexpected':'목록 외 항목'}
CELL={'number':'수치','text':'문구','missing':'미집계','merged':'병합 셀','invalid':'표기 확인',
      'incompatible':'기준 다름','absent':'항목 없음'}
REASONS={'basis':'대상 범위 다름','period':'기간 다름','unit':'단위 다름',
         'undated':'판본 날짜 미확인','newer_version':'기준일 이후 자료'}
BOOK='comparison.xlsx'
BRIEF='brief.docx'
INTERVALS={'overlap':'구간 겹침','touching':'한 점 공유','separate':'구간 분리',
           'unavailable':'구간 누락','invalid':'표기 확인','incompatible':'기준 다름','shared_origin':'출처 중복'}


def interval_summary(item):
    key=item['status']
    if key=='overlap':return f"공통 {item['lower']} ~ {item['upper']}"
    if key=='touching':return f"한 점 공유 {item['lower']}"
    if key=='separate':return '간격 '+item['gap']
    return INTERVALS[key]


def original_range(item):
    raw=item['raw']
    if not raw:return '구간 없음'
    require(all(s is None or len(s)<=96 for s in raw.values()),'INTERVAL_LABEL_TOO_LONG')
    def display(k):return raw[k] or '누락'
    if 'radius' in raw:return '± '+display('radius') if raw['radius'] else '폭 누락'
    return display('lower')+' ~ '+display('upper')


class SceneFigure(NamedTuple):
    data:bytes
    extension:str
    masks:tuple


def figure(source,filename,caption,source_index,sources=()):
    """A command-line path or an explicitly bound local scene, never web content."""
    from PIL import Image
    from picture import FORMATS,image_from_bytes
    require(source in source_index,'FIGURE_SOURCE_REQUIRED')
    caption=label(caption,180)
    if isinstance(filename,SceneFigure):
        data=filename.data
        ext=filename.extension
        require(ext in FORMATS and len(data)<=12*MIB,'CHECK_FIGURE')
        masks=list(filename.masks)
    else:
        data=read_local(filename,FORMATS,12*MIB)
        ext=Path(filename).suffix.lower()
        masks=[]
    digest=sha256(data).hexdigest()
    for src in sources:
        local=src.get('local',{})
        if local.get('format')!='image':continue
        if src['id']==source:require(local['sha256']==digest,'FIGURE_SOURCE_CHANGED')
        if local['sha256']==digest:masks.extend(local['matrix']['masks'])
    img=image_from_bytes(data,ext)
    for x,y,w,h in masks:
        require(x+w<=img.width and y+h<=img.height,'BAD_MASK')
        img.paste((0,0,0),(x,y,x+w,y+h))
    require(min(img.size)>=32 and max(img.size)<=16*min(img.size),'BAD_FIGURE_SIZE')
    img.thumbnail((1600,1200),Image.Resampling.LANCZOS)
    stream=BytesIO()
    img.save(stream,format='PNG',compress_level=3)
    require(stream.tell()<=4*MIB,'FIGURE_TOO_LARGE')
    return dict(index=source_index[source],caption=caption,width=img.width,height=img.height,
                png=b64encode(stream.getvalue()).decode('ascii'))


def _typed(value):
    # Spreadsheet numbers have finite precision. Preserve long decimals as text
    # throughout the entire comparison row, not just the longest field.
    digits=value.lstrip('-').replace('.','').lstrip('0')
    return (len(digits)<=15 and len(value.partition('.')[2])<=12 and
            abs(Decimal(value))<10**15 and Decimal(str(float(value)))==Decimal(value))


def _cell(samples,precision,unit,*,text=False):
    if not samples:return '항목 없음'
    if len(samples)>1:return f'중복 {len(samples):,}건'
    sample=samples[0]
    if sample['state']=='text':return sample['value']
    if text and sample['state']=='missing':return '표기 없음'
    if sample['state']!='number':return CELL[sample['state']]
    text=sample['value']
    if precision:return text
    amount=Decimal(text)
    if unit=='%':amount/=100
    return int(amount) if amount==int(amount) else float(amount)


def _display(cell,unit):
    if type(cell) is str:return cell
    value=Decimal(str(cell))*(100 if unit=='%' else 1)
    digits=max(0,-value.normalize().as_tuple().exponent)
    return format(value,f',.{digits}f')


def _row(row,unit,independent,sources,text=False):
    amounts=[s['value'] for values in row['samples'] for s in values if s['state']=='number']
    decimals=max((len(v.partition('.')[2]) for v in amounts),default=0)
    integer_digits=max((len(v.lstrip('-').partition('.')[0].lstrip('0')) for v in amounts),default=0)
    precision=any(not _typed(v) for v in amounts) or integer_digits+decimals>15
    status=row['status']
    cells=[_cell(samples,precision,unit,text=text) for samples in row['samples']]
    for i,(src,samples) in enumerate(zip(sources,row['samples'])):
        # Give comparable units their original notation, but never silently
        # coerce values from different observation populations into a calculation.
        if (not text and src.get('reasons')==['basis'] and src['unit']==unit and len(samples)==1 and
                samples[0]['state']=='incompatible'):
            raw=samples[0]['raw'].strip()
            if len(raw)<=24 and all(c in '0123456789.,−-+%' for c in raw):cells[i]=raw+' (참고)'
    display=[_display(c,unit) for c in cells]
    method='fixed'
    if text:
        if (independent and status in ('agree','different') and
                all(len(x)==1 and x[0]['state']=='text' for x in row['samples'])):
            method='exact'
    elif (status in ('agree','different','partial','missing') and independent and
            not (status=='different' and len(amounts)<len(cells))):
        if not precision:method='number'
        elif status in ('agree','different') and all(len(x)==1 and x[0]['state']=='number'
                                                      for x in row['samples']):method='exact'
    notes=[STATUS[issue] for issue in row['issues'] if issue!=status and issue!='single_origin']
    if not independent and status!='single_origin':notes.append(STATUS['single_origin'])
    if precision:notes.append('정밀 수치 원문')
    spread=None
    if method=='number' and all(type(x) in (int,float) for x in cells):
        values=[Decimal(v) for v in amounts]
        spread=values[1]-values[0] if len(values)==2 else max(values)-min(values)
    if not notes:
        addresses=['+'.join(e.get('location',str(e['row']) if e['row'] is not None else '본문') for e in entries)
                   if len(entries)<4 else f'{len(entries)}건'
                   for entries in row['samples']]
        heading='위치 ' if any('matrix' in src.get('local',{}) for src in sources) else '표 행 '
        notes=[heading+' / '.join(v or '없음' for v in addresses)]
    return dict(key=row['key'],values=cells,display=display,status=STATUS[status],method=method,
                precision=precision,note=', '.join(notes),
                spread=float(spread) if spread is not None else None,
                decimals=decimals)


def build(plan,figures=()):
    evidence=reconcile(plan)
    require(len(figures)<=4,'TOO_MANY_FIGURES')
    sources=evidence['sources']
    source_index={src['id']:i for i,src in enumerate(sources)}
    images=[figure(*args,source_index,sources) for args in figures]
    require(sum(len(x['png']) for x in images)<=12*MIB,'FIGURES_TOO_LARGE')
    groups={}
    for i,src in enumerate(sources,1):
        group=groups.setdefault(src['group'],len(groups)+1)
        src.update(number=i,originGroup=group)
        if 'reasons' in src:
            detail=[src.get('basis'),src.get('version_date') and '판본 '+src['version_date'],
                    *(REASONS[reason] for reason in src['reasons'])]
            src['comparisonNote']=', '.join(x for x in detail if x)
        if 'interval_label' in evidence:
            label_text=src.get('interval_label','구간 미제공')
            clause=' / '.join(' / '.join(c['path']) for c in src.get('intervalColumns',{}).values())
            notes=', '.join(x for x in (src.get('comparisonNote'),label_text,clause) if x)
            require(len(notes)<=384,'INTERVAL_LABEL_TOO_LONG')
            src['comparisonNote']=notes
    items=[]
    originals=[]
    for row in evidence['rows']:
        item=_row(row,evidence['unit'],len(groups)>1,sources,evidence.get('value_kind')=='text')
        if 'interval' in row:
            category=row['interval']['status']
            item.update(interval=interval_summary(row['interval']),interval_status=INTERVALS[category],
                        interval_review=category not in ('overlap','touching','separate'))
        items.append(item)
        for i,samples in enumerate(row['samples'],1):
            for cell in samples:
                # Use the original source row number, irrespective of cross-table order.
                label_text=CELL[cell['state']]
                if evidence.get('value_kind')=='text' and cell['state']=='missing':label_text='표기 없음'
                place=cell.get('location',cell['row'] if cell['row'] is not None else '본문')
                originals.append(dict(key=row['key'],source=i,row=place,
                                      raw=cell['raw'] or '',status=label_text))
                if 'interval' in cell:originals[-1]['interval']=original_range(cell['interval'])
    require(len(items)<=2000 and len(originals)<=8000,'REPORT_TOO_LARGE')
    decimals=max((item['decimals'] for item in items if not item['precision']),default=0)
    context={k:evidence[k] for k in ('basis','as_of','value_kind','interval_label') if k in evidence}
    if any('matrix' in src.get('local',{}) for src in sources):context['matrix']=True
    return dict(title=evidence['title'],dimensions=evidence['dimensions'],unit=evidence['unit'],
                measure=evidence['measure'],period=evidence['period'],summary=evidence['summary'],
                sources=sources,items=items,raw=originals,figures=images,decimals=decimals,**context)


def excerpt(model):
    """A short Word brief. Excel retains the complete source and item lists."""
    rows=model['items']
    if len(rows)<=18:return rows
    issues=[r for r in rows if r['status']!=STATUS['agree'] or r.get('interval_review')]
    return (issues or rows)[:12]


def word_table(model):
    names=[f'자료 {src["number"]}' for src in model['sources']]
    item_label=' / '.join(model['dimensions'])
    wide=len(names)>3
    heading='출처별 문구' if model.get('value_kind')=='text' else '출처별 수치'
    rows=[[item_label,*([heading] if wide else names),'판정']]
    for item in excerpt(model):
        cells=item['display']
        if wide:cells=['\n'.join(f'{n}   {v}' for n,v in zip(names,cells))]
        verdict=item['status']
        if item.get('interval_status'):verdict+='\n'+item['interval_status']
        rows.append([' / '.join(item['key']),*cells,verdict])
    return rows

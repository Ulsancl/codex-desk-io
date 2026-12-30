"""Compare an approved table image with one visible saved XLSX range, offline."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from decimal import Decimal,InvalidOperation
from pathlib import Path
import re
import sys
from unicodedata import normalize

HERE=Path(__file__).resolve().parent
if __package__ in ('',None):sys.path.insert(0,str(HERE))
from evidence import value_of
from local_files import MIB,decode,encode,read_local,require,safe_error
from package_io import Package
from picture import FORMATS,image_from_bytes
import read_cached as wb
import visual


def _rect(text):
    try:
        left,sep,right=text.upper().partition(':')
        x,y=wb.coordinates(left)
        r,b=wb.coordinates(right) if sep else (x,y)
    except wb.ReadError:raise ValueError('BAD_CELL_RANGE') from None
    require(1<=x<=r and 1<=y<=b,'BAD_CELL_RANGE')
    return x,y,r,b


def _saved_decimal(text):
    # Parsing the saved XML instead of a binary float preserves the stored digits.
    require(type(text) is str and re.fullmatch(
        r'[+-]?(?:[0-9]{1,32}(?:\.[0-9]{0,24})?|\.[0-9]{1,24})(?:[eE][+-]?[0-9]{1,3})?',text),
        'BAD_ENCODED_NUMBER')
    val=Decimal(text)
    require(val.is_finite() and -320<=val.adjusted()<=308,'VALUE_OUT_OF_RANGE')
    return val


def _plan(sheet,address,options):
    require(type(sheet) is str and sheet.strip() and len(sheet)<=31 and
            not re.search(r'[\x00-\x1f:\\/*?\[\]]',sheet),'BAD_SHEET_NAME')
    require(type(options) is dict and set(options)<={'grid','crop','masks','percent_columns'},
            'BAD_PLAN')
    l,t,r,b=_rect(address)
    grid=options.get('grid')
    require(type(grid) is dict and grid.get('shape')==[b-t+1,r-l+1],'GRID_RANGE_SIZE_MISMATCH')
    pcts=options.get('percent_columns',[])
    require(type(pcts) is list and all(type(col) is int and 0<=col<=r-l for col in pcts) and
            len(pcts)==len(set(pcts)),'BAD_PERCENT_COLUMNS')
    area={k:options[k] for k in ('grid','crop') if k in options}
    visual_plan={'regions':[dict(id='source',**area)],'masks':options.get('masks',[])}
    visual.validate(visual_plan)
    require(not set(pcts).intersection(grid.get('integer_columns',[])+grid.get('hangul_columns',[])),
            'CONFLICTING_FORMAT')
    return (l,t,r,b),visual_plan


def _visible(root,rect,*,allow_merges=False):
    x,y,r,b=rect
    for col in root.iter(wb.X+'col'):
        if col.get('hidden') in ('1','true') or col.get('width') in ('0','0.0'):
            require(int(col.get('max'))<x or int(col.get('min'))>r,'HIDDEN_SELECTION')
    for row in root.iter(wb.X+'row'):
        if row.get('hidden') in ('1','true') or row.get('ht') in ('0','0.0'):
            require(not y<=int(row.get('r'))<=b,'HIDDEN_SELECTION')
    if allow_merges:return
    for node in root.iter(wb.X+'mergeCell'):
        l,t,rr,bb=_rect(node.get('ref',''))
        require(rr<x or l>r or bb<y or t>b,'MERGED_SELECTION')


def _number_match(text,number,percent):
    raw=text.strip()
    if percent and not raw.endswith('%'):return None
    signless=raw.lstrip('+-−').replace(',','').rstrip('%')
    if len(signless)>1 and signless.startswith('0') and signless[1]!='.':return None
    try:
        parsed=value_of(raw,'%' if percent else 'number',-2 if percent else 0)
    except (InvalidOperation,ValueError):
        return None
    return Decimal(parsed)==number if parsed is not None else None


def _check(seen,stored,kind,percent):
    state=seen['state']
    if state!='text':
        if state=='uniform' and kind=='empty':return 'uniform_and_empty'
        return 'needs_review'
    if kind in ('missing_cache','error','unsupported'):return 'needs_review'
    if kind=='empty':return 'different'
    if kind=='number':
        match=_number_match(seen['text'],stored,percent)
        if match is None:return 'needs_review'
        return 'match' if match else 'different'
    if kind=='text':
        return 'match' if normalize('NFC',seen['text'])==normalize('NFC',stored) else 'different'
    return 'needs_review'


def _extract(cell,shared):
    kind=cell.get('t','n')
    has_formula=cell.find(wb.X+'f') is not None
    raw=cell.findtext(wb.X+'v')
    if has_formula and (raw=='' or raw is None):return None,'missing_cache',True
    if kind=='e':return None,'error',has_formula
    if kind=='n':
        if not raw:return None,'empty',has_formula
        return _saved_decimal(raw),'number',has_formula
    if kind not in ('str','inlineStr','s'):return None,'unsupported',has_formula
    val=wb.cached_value(cell,shared)
    if val is None or val=='':return None,'empty',has_formula
    return val,'text',has_formula


def _selected(package,name,rect,needed):
    wb.validate_package(package.zip)
    meta=package.xml('xl/workbook.xml')
    sheet=[s for s in meta.iter(wb.X+'sheet') if s.get('name')==name]
    require(len(sheet)==1 and sheet[0].get('state','visible')=='visible','HIDDEN_OR_UNKNOWN_SHEET')
    root=package.xml(wb.sheet_paths(package.zip,{name:None})[name])
    _visible(root,rect)
    selected={}
    shared=None
    for cell in root.iterfind(wb.X+'sheetData/'+wb.X+'row/'+wb.X+'c'):
        address=cell.get('r')
        if address not in needed:continue
        require(address not in selected,'AMBIGUOUS_CELL')
        if cell.get('t')=='s' and shared is None:
            shared=list(package.xml('xl/sharedStrings.xml').findall(wb.X+'si'))
        selected[address]=_extract(cell,shared)
    return selected


def check_image(image,data,sheet,address,options,*,details=False,reader=None):
    rect,plan=_plan(sheet,address,options)
    visual.validate(plan,image.size)
    l,t,r,b=rect
    with closing(Package(data)) as package:
        observed=visual.analyze(image,plan,reader=reader)['regions'][0]['grid']
        require(observed['status']=='ok',observed.get('reason','GRID_UNAVAILABLE'))
        slots=[]
        for dy,row in enumerate(observed['cells']):
            for dx,item in enumerate(row):
                pos=wb.column(l+dx)+str(t+dy)
                slots.append((pos,dx,item))
        needed={pos for pos,_,item in slots if item['state']!='masked'}
        selected=_selected(package,sheet,rect,needed)
    rows=[]
    for pos,dx,item in slots:
        row=dict(cell=pos,box=item['box'],observed_state=item['state'])
        if item['state']=='masked':
            row['state']='masked'
        else:
            value,kind,cached=selected.get(pos,(None,'empty',False))
            row.update(saved_type=kind,cached_formula=cached,
                       state=_check(item,value,kind,dx in options.get('percent_columns',[])))
            if details:
                if 'text' in item:row['observed']=item['text']
                if value is not None:
                    text=format(value,'f') if isinstance(value,Decimal) else value
                    require(len(text)<=1024,'SAVED_TEXT_TOO_LONG')
                    row['stored']=text
                for k in ('digit_check','digit_candidate','ocr_candidate','hangul_check','initial_state'):
                    if k in item:row[k]=item[k]
        rows.append(row)
    counts=Counter(row['state'] for row in rows)
    cached=sum(int(row.get('cached_formula',False)) for row in rows)
    output=dict(read_only=True,shape=[b-t+1,r-l+1],counts=dict(sorted(counts.items())),
                cached_formulas=cached,recalculated=False,
                review=[row['cell'] for row in rows if row['state'] in ('different','needs_review')],
                ocr_calls=observed['ocr_calls'])
    if details:output['cells']=rows
    return output


def main(argv=None):
    p=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    p.add_argument('image')
    p.add_argument('workbook')
    p.add_argument('sheet')
    p.add_argument('range')
    p.add_argument('plan')
    p.add_argument('--details',action='store_true')
    args=p.parse_args(argv)
    try:
        raw=sys.stdin.buffer.read(65537) if args.plan=='-' else read_local(args.plan,{'.json'},65536)
        require(len(raw)<=65536,'REQUEST_TOO_LARGE')
        plan=decode(raw)
        _plan(args.sheet,args.range,plan)
        image=image_from_bytes(read_local(args.image,FORMATS),Path(args.image).suffix.lower())
        result=check_image(image,read_local(args.workbook,{'.xlsx'}),args.sheet,args.range,plan,details=args.details)
        payload=encode(result)
        require(len(payload)<=MIB,'OUTPUT_TOO_LARGE')
        sys.stdout.buffer.write(payload+b'\n')
        return 0
    except Exception as exc:
        code='CHECK_WORKBOOK' if isinstance(exc,wb.ReadError) else safe_error(exc)
        sys.stderr.buffer.write(encode({'error':code})+b'\n')
        return 1


if __name__=='__main__':sys.exit(main())

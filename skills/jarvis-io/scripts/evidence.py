"""Reconcile selected public table values without web access or formula evaluation."""
from __future__ import annotations

import argparse
from collections import Counter,defaultdict
import csv
from datetime import date
from decimal import Decimal,localcontext
import io
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import urlsplit,urlunsplit

if __package__ in ('',None):
    sys.path.insert(0,str(Path(__file__).resolve().parent))
from local_files import MIB,decode,encode,read_local,require,safe_error


NUMBER=re.compile(r'(?P<sign>[+\-−]?)(?P<amount>(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?)(?P<percent>%?)')
ID=re.compile(r'[a-z][a-z0-9_-]{0,39}')
STATES=('agree','single_origin','partial','different','missing','duplicate','invalid','incompatible')
MAX_KEYS=4096
MAX_ROWS=12000


def schema(obj,required,optional=()):
    require(type(obj) is dict and set(required)<=obj.keys()<=set(required)|set(optional),'BAD_SCHEMA')


def label(text,limit=120,blank=False):
    require(type(text) is str and len(text)<=limit and (blank or text.strip()) and
            not re.search(r'[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ud800-\udfff\ufffe\uffff]',text),
            'INVALID_LABEL')
    return unicodedata.normalize('NFC',text).strip()


def link(value):
    """Only explicit, readable public citations. Never request or follow a URL."""
    value=label(value,512)
    require(value.isascii() and value.startswith('https://') and
            not re.search(r'''[\s@\\?<>"']|%(?:00|0[ad]|2f|5c|3f|40)''',value,re.I),
            'PUBLIC_CITATION_REQUIRED')
    try:parts=urlsplit(value)
    except ValueError:raise ValueError('PUBLIC_CITATION_REQUIRED') from None
    host=parts.netloc.lower()
    require(0<len(host)<=253 and re.fullmatch(
        r'(?:(?!-)[a-z0-9-]{1,63}(?<!-)\.)+[a-z]{2,63}',host)
        and not host.endswith(('.localhost','.local','.internal','.invalid','.test'))
        and not re.search(r'(?:^|/)(?:\.{1,2}|%2e(?:%2e)?)(?:/|$)',parts.path,re.I),
        'PUBLIC_CITATION_REQUIRED')
    return urlunsplit(('https',host,parts.path or '/', '',parts.fragment))


def as_date(value):
    require(type(value) is str and len(value)==10,'BAD_VERSION_DATE')
    try:valid=date.fromisoformat(value).isoformat()==value
    except ValueError:valid=False
    require(valid,'BAD_VERSION_DATE')
    return value


def value_of(text,unit,power=0):
    """Accept unambiguous decimal strings only. Preserve raw notation separately."""
    require(type(power) is int and -9<=power<=9,'BAD_POWER')
    text=label(text,96)
    match=NUMBER.fullmatch(text)
    if not match or (match['percent'] and unit!='%'):return None
    amount=match['amount'].replace(',','')
    if len(amount.replace('.',''))>28 or len(amount.partition('.')[2])>12:return None
    with localcontext() as ctx:
        ctx.prec=64
        val=Decimal(amount).scaleb(power)
        if match['sign'] in ('-','−'):val=-val
        if not val:return '0'
        return format(val.normalize(),'f')


def _headings(raw):
    require(type(raw) is list and 1<=len(raw)<=64,'BAD_HEADERS')
    paths=[]
    for path in raw:
        require(type(path) is list and 1<=len(path)<=8,'BAD_HEADER_PATH')
        paths.append(tuple(label(x,256,True) for x in path))
    return paths


def _simple(headers,rows):
    require(type(headers) is list and type(rows) is list,'BAD_TABLE')
    paths=_headings([[text] for text in headers])
    return paths,[{'index':i,'section':'TBODY','values':r,'rowHeaders':[]} for i,r in enumerate(rows,1)],[]


def _table(table):
    if type(table) is dict and 'columns' in table:
        schema(table,('columns','data','spans'),('caption',))
        label(table.get('caption',''),512,True)
        return _headings(table['columns']),table['data'],table['spans']
    if type(table) is dict and 'delimited' in table:
        schema(table,('delimited','delimiter'))
        content,sep=table['delimited'],table['delimiter']
        require(type(content) is str and len(content)<=MIB and sep in (',','\t',';'),'BAD_DELIMITED')
        try:
            reader=csv.reader(io.StringIO(content.lstrip('\ufeff'),newline=''),delimiter=sep,strict=True)
            headers=next(reader,None)
            rows=[]
            for row in reader:
                require(len(rows)<MAX_ROWS,'TOO_MANY_ROWS')
                rows.append(row)
        except csv.Error:
            raise ValueError('BAD_DELIMITED') from None
        return _simple(headers,rows)
    schema(table,('headers','rows'))
    return _simple(table['headers'],table['rows'])


def _selector(value,columns):
    schema(value,('index','path'))
    i=value['index']
    require(type(i) is int and 0<=i<len(columns) and _headings([value['path']])[0]==columns[i],
            'HEADER_CHANGED')
    return i


def _validate_rows(rows,columns,spans):
    require(type(rows) is list and 1<=len(rows)<=MAX_ROWS and type(spans) is list and
            len(spans)<=4096,'BAD_ROW_COUNT')
    width=len(columns)
    indexed={}
    for row in rows:
        schema(row,('index','values','section','rowHeaders'))
        n=row['index']
        require(type(n) is int and 1<=n<=MAX_ROWS+8 and
                (not indexed or n==next(reversed(indexed))+1) and
                row['section'] in ('TBODY','TFOOT'),'ROW_SEQUENCE')
        require(type(row['values']) is list and len(row['values'])==width and
                type(row['rowHeaders']) is list and len(row['rowHeaders'])<=width,'BAD_ROW_WIDTH')
        for v in row['values']:
            if v is not None:label(v,512,True)
        for v in row['rowHeaders']:label(v,512,True)
        indexed[n]=row
    first=next(iter(indexed))
    require(first<=8,'BAD_HEADER_DEPTH')
    merged={}
    used=set()
    for sp in spans:
        require(type(sp) is list and len(sp)==4 and all(type(x) is int for x in sp),'BAD_SPAN')
        r,c,h,w=sp
        require(1<=h<=400 and 1<=w<=64 and h*w>1 and 0<=r<r+h<=first+len(rows)
                and 0<=c<c+w<=width and not r<first<r+h,'BAD_SPAN')
        for y in range(r,r+h):
            for x in range(c,c+w):
                require((y,x) not in used and len(used)<8192,'BAD_SPAN')
                used.add((y,x))
                if y<first:continue
                origin=y==r and x==c
                require(indexed[y]['section']==indexed[r]['section'] and
                        (indexed[y]['values'][x] is not None)==origin,'BAD_SPAN')
                merged[y,x]=(r,c,h,w)
    for y,row in indexed.items():
        for x,v in enumerate(row['values']):
            require(v is not None or (y,x) in merged,'MISSING_MERGE_ORIGIN')
    return indexed,merged


def _key(row,indices,indexed,merged):
    key=[]
    for x in indices:
        val=row['values'][x]
        span=merged.get((row['index'],x))
        if span:
            r,c,_,w=span
            initial=indexed[r]['values'][c]
            # Reuse only an explicitly scoped row header, never a data value.
            require(w==1 and initial in row['rowHeaders'] and initial in indexed[r]['rowHeaders'],
                    'AMBIGUOUS_MERGED_KEY')
            val=initial
        key.append(label(val,128))
    return tuple(key)


def _matrix_metadata(local,rows,spans,columns,plan):
    spec=local['matrix']
    is_image=local['format']=='image'
    schema(spec,('rows','columns','first_column','x','y','header_check','masks') if is_image else
           ('rows','columns','first_column'))
    require(not spans and len(plan['dimensions'])==2 and len(columns)==3 and
            all(type(spec[k]) is int and spec[k]>=1 for k in ('rows','columns','first_column')) and
            spec['rows']*spec['columns']==len(rows)<=MAX_KEYS and
            local['first_row']+spec['rows']-1<=1048576 and
            spec['first_column']+spec['columns']-1<=(16384 if local['format'] in ('xlsx','ods') else 1048576),
            'BAD_MATRIX_METADATA')
    if is_image:
        require(plan.get('value_kind')=='text' and spec['header_check'] in ('ocr','reviewed') and
                spec['columns']<=24 and spec['rows']<=48 and len(rows)<=144 and
                local['first_row']==spec['first_column']==1,'BAD_MATRIX_METADATA')
        require(type(spec['masks']) is list and len(spec['masks'])<=24 and all(
                type(mask) is list and len(mask)==4 and all(type(n) is int and 0<=n<=65536 for n in mask)
                and min(mask[2:])>0 for mask in spec['masks']),'BAD_MATRIX_METADATA')
        for seq,count in ((spec['x'],spec['columns']),(spec['y'],spec['rows'])):
            require(type(seq) is list and len(seq)==count+1 and
                    all(type(v) is int and 0<=v<=65536 for v in seq) and
                    all(u<v for u,v in zip(seq,seq[1:])),'BAD_MATRIX_METADATA')


def _position(local,order):
    spec=local['matrix']
    dy,dx=divmod(order,spec['columns'])
    row=local['first_row']+dy
    column=spec['first_column']+dx
    cell=dict(row=row,column=column,location=f'{row}행 {column}열')
    if local['format'] in ('xlsx','ods'):
        import read_cached
        cell['location']=read_cached.column(column)+str(row)
    if local['format']=='image':
        x,y=spec['x'],spec['y']
        cell['box']=[x[dx],y[dy],x[dx+1]-x[dx],y[dy+1]-y[dy]]
    return cell


INTERVAL_STATES=('overlap','touching','separate','unavailable','invalid','incompatible','shared_origin')


def _interval_columns(source,plan,columns,used):
    if 'interval' not in source:return None
    require('interval_label' in plan and not source.get('local',{}).get('matrix'),'INTERVAL_LABEL_REQUIRED')
    spec=source['interval']
    fields=('radius',) if type(spec) is dict and 'radius' in spec else ('lower','upper')
    schema(spec,('label',*fields))
    values={k:_selector(spec[k],columns) for k in fields}
    require(len(set(used+list(values.values())))==len(used)+len(fields),'COLUMN_OVERLAP')
    return dict(label=label(spec['label'],100),fields=values)


def _fixed_decimal(number):
    return format(number.normalize(),'f') if number else '0'


def _interval_reading(cell,row,n,merged,missing,source,plan,rule):
    if not rule:return dict(status='unavailable',raw={})
    columns=rule['fields']
    raw={k:row['values'][v] for k,v in columns.items()}
    def state(status):return dict(status=status,raw=raw)
    if rule['label']!=plan['interval_label'] or not source['compatible']:return state('incompatible')
    if any((n,col) in merged for col in columns.values()):return state('invalid')
    if cell['state']!='number' or any(not s.strip() or label(s,512) in missing for s in raw.values()):
        return state('unavailable')
    parsed={k:value_of(text,source['unit'],source['power']) if len(text)<=96 else None
            for k,text in raw.items()}
    if any(v is None for v in parsed.values()):return state('invalid')
    center=Decimal(cell['value'])
    with localcontext() as ctx:
        ctx.prec=90
        if 'radius' in parsed:
            radius=Decimal(parsed['radius'])
            if radius<0:return state('invalid')
            lo,hi=center-radius,center+radius
        else:lo,hi=Decimal(parsed['lower']),Decimal(parsed['upper'])
        if not lo<=center<=hi:return state('invalid')
        return dict(status='observed',raw=raw,lower=_fixed_decimal(lo),upper=_fixed_decimal(hi))


def _intersection(entries,sources):
    """Mechanical intersection of declared closed intervals. No probability model."""
    if any(not src['compatible'] for src in sources):return dict(status='incompatible')
    if any(len(group)>1 for group in entries):return dict(status='invalid')
    readings=[group[0]['interval'] for group in entries if group]
    for state in ('incompatible','invalid','unavailable'):
        if any(v['status']==state for v in readings):return dict(status=state)
    if len(readings)!=len(sources):return dict(status='unavailable')
    if len({src['group'] for src in sources})!=len(sources):return dict(status='shared_origin')
    lower=max(Decimal(v['lower']) for v in readings)
    upper=min(Decimal(v['upper']) for v in readings)
    with localcontext() as ctx:
        ctx.prec=90
        if lower>upper:return dict(status='separate',gap=_fixed_decimal(lower-upper))
        return dict(status='touching' if lower==upper else 'overlap',
                    lower=_fixed_decimal(lower),upper=_fixed_decimal(upper))


def _source(source,plan):
    schema(source,('id','origin','title','accessed','period','unit','keys','value','table'),
           ('missing','power','conversion','locator','url','local','basis','version_date','source_rows','interval'))
    for k in ('id','origin'):
        require(type(source[k]) is str and ID.fullmatch(source[k]),'BAD_SOURCE_ID')
    meta={k:label(source[k],160) for k in ('id','origin','title','period','unit','accessed')}
    require('url' in source or 'local' in source,'CITATION_REQUIRED')
    meta['url']=link(source['url']) if 'url' in source else None
    meta['locator']=label(source.get('locator',''),120,True)
    offset=0
    if 'local' in source:
        selected=source['local']
        schema(selected,('sha256','first_row','format','formula_count'),('matrix',))
        require(type(selected['sha256']) is str and re.fullmatch('[a-f0-9]{64}',selected['sha256']) and
                type(selected['first_row']) is int and 1<=selected['first_row']<=1048576 and
                type(selected['formula_count']) is int and 0<=selected['formula_count']<=20000 and
                (selected['format'] in ('xlsx','docx','pptx','hwpx','hwp','csv','tsv','pdf','odt','odp','ods') or
                 selected['format']=='image' and 'matrix' in selected) and
                meta['locator'],'BAD_LOCAL_EVIDENCE')
        meta['local']=dict(selected)
        offset=selected['first_row']-1
    try:valid=date.fromisoformat(meta['accessed']).isoformat()==meta['accessed']
    except ValueError:valid=False
    require(valid,'BAD_ACCESS_DATE')
    power=source.get('power',0)
    text_mode=plan.get('value_kind')=='text'
    if text_mode:require('power' not in source and 'conversion' not in source,'TEXT_NO_CONVERSION')
    require(type(power) is int and -9<=power<=9,'BAD_POWER')
    if power:
        require(meta['unit']!=plan['unit'] and 'conversion' in source and
                '%' not in (meta['unit'],plan['unit']),'CHECK_CONVERSION')
        meta['conversion']=label(source['conversion'],120)
    else:require('conversion' not in source,'CHECK_CONVERSION')
    meta['power']=power
    reasons=[]
    if meta['period']!=plan['period']:reasons.append('period')
    if meta['unit']!=plan['unit'] and not power:reasons.append('unit')
    if 'basis' in source:
        require('basis' in plan,'TARGET_BASIS_REQUIRED')
        meta['basis']=label(source['basis'],120)
    if 'basis' in plan and meta.get('basis')!=plan['basis']:reasons.append('basis')
    if 'version_date' in source:
        meta['version_date']=as_date(source['version_date'])
        require(meta['version_date']<=meta['accessed'],'VERSION_AFTER_ACCESS')
    if 'as_of' in plan:
        if 'version_date' not in meta:reasons.append('undated')
        elif meta['version_date']>plan['as_of']:reasons.append('newer_version')
    if 'basis' in plan or 'as_of' in plan or 'version_date' in meta:meta['reasons']=reasons
    compatible=not reasons
    meta['compatible']=compatible
    missing=source.get('missing',[])
    require(type(missing) is list and len(missing)<=20,'BAD_MISSING_CODES')
    missing={label(v,40) for v in missing}
    require(all(value_of(v,meta['unit'])!='0' for v in missing),'ZERO_IS_DATA')
    columns,rows,spans=_table(source['table'])
    indexed,merged=_validate_rows(rows,columns,spans)
    matrix='matrix' in meta.get('local',{})
    if matrix:_matrix_metadata(meta['local'],rows,spans,columns,plan)
    locations=source.get('source_rows')
    if 'source_rows' in source:
        require('local' not in source and type(locations) is list and len(locations)==len(rows) and
                all((i is None and meta['locator']) or (type(i) is int and 1<=i<=10000000)
                    for i in locations),'BAD_SOURCE_ROWS')
        numbered=[v for v in locations if v is not None]
        require(len(numbered)==len(set(numbered)),'DUPLICATE_SOURCE_ROW')
    require(type(source['keys']) is list and len(source['keys'])==len(plan['dimensions']),'BAD_KEY_COLUMNS')
    ids=[_selector(item,columns) for item in source['keys']]
    selected=_selector(source['value'],columns)
    require(len(set(ids+[selected]))==len(ids)+1,'COLUMN_OVERLAP')
    rule=_interval_columns(source,plan,columns,ids+[selected])
    if rule:
        meta['intervalColumns']={field:dict(index=i,path=list(columns[i])) for field,i in rule['fields'].items()}
        meta['interval_label']=rule['label']
    meta.update(keyColumns=[dict(index=i,path=list(columns[i])) for i in ids],
                valueColumn=dict(index=selected,path=list(columns[selected])),footerRows=0)
    records=defaultdict(list)
    for order,(n,row) in enumerate(indexed.items()):
        if row['section']=='TFOOT':
            meta['footerRows']+=1
            continue
        key=_key(row,ids,indexed,merged)
        raw=row['values'][selected]
        cell={'row':locations[order] if locations else n+1+offset,'raw':raw}
        if matrix:cell.update(_position(meta['local'],order))
        if (n,selected) in merged:
            cell['state']='merged'
        elif not raw.strip() or label(raw,512) in missing:
            cell['state']='missing'
        elif not compatible:
            cell['state']='incompatible'
        elif text_mode:
            value=label(raw,512)
            if len(value)<=160:cell.update(state='text',value=value)
            else:cell['state']='invalid'
        else:
            val=value_of(raw,meta['unit'],power) if len(raw)<=96 else None
            if val is not None:cell.update(state='number',value=val)
            else:cell['state']='invalid'
        if 'interval_label' in plan:
            cell['interval']=_interval_reading(cell,row,n,merged,missing,meta,plan,rule)
        records[key].append(cell)
    require(records,'NO_BODY_ROWS')
    return meta,records,len(rows)


def _groups(sources):
    # Different anchors on the same page and declared republications never count twice.
    ids={}
    for i,src in enumerate(sources):
        label_id=src['origin']
        candidates={label_id}
        for old in sources[:i]:
            same_link=(old['url'] and src['url'] and old['url'].split('#')[0]==src['url'].split('#')[0])
            same_file=('local' in old and 'local' in src and old['local']['sha256']==src['local']['sha256'])
            if old['origin']==src['origin'] or same_link or same_file:
                candidates.add(ids[old['id']])
        common=min(candidates)
        ids={k:(common if v in candidates else v) for k,v in ids.items()}
        ids[src['id']]=common
    return ids


def _evaluate(samples,meta,groups):
    problems=[]
    values=set()
    lineage=set()
    for entries,source in zip(samples,meta):
        if len(entries)>1:problems.append('duplicate')
        if not source['compatible']:problems.append('incompatible')
        for cell in entries:
            if cell['state'] in ('number','text'):
                values.add(cell['value'])
                lineage.add(groups[source['id']])
            elif cell['state'] in ('merged','invalid'):problems.append('invalid')
    present=sum(1 for records in samples if any(c['state'] in ('number','text') for c in records))
    if len(values)>1:problems.append('different')
    missing=sum(not entries or all(v['state']=='missing' for v in entries) for entries in samples)
    if missing==len(samples):problems.append('missing')
    elif missing:problems.append('partial')
    if present and len(lineage)==1:problems.append('single_origin')
    problems=list(dict.fromkeys(problems))
    state=next((s for s in ('duplicate','invalid','incompatible','different','missing','partial','single_origin')
                if s in problems),'agree')
    return dict(status=state,issues=problems,sourcesWithValues=present,origins=len(lineage),
                agreedValue=next(iter(values)) if state=='agree' else None)


def reconcile(plan):
    schema(plan,('title','measure','dimensions','period','unit','sources'),('expected','basis','as_of','value_kind','interval_label'))
    info={k:label(plan[k],140) for k in ('title','measure','period','unit')}
    require(plan.get('value_kind','number') in ('number','text'),'BAD_VALUE_KIND')
    if plan.get('value_kind')=='text':info['value_kind']='text'
    if 'interval_label' in plan:
        require('value_kind' not in info,'NUMERIC_INTERVAL_REQUIRED')
        info['interval_label']=label(plan['interval_label'],100)
    if 'basis' in plan:info['basis']=label(plan['basis'],120)
    if 'as_of' in plan:info['as_of']=as_date(plan['as_of'])
    require(type(plan['dimensions']) is list and 1<=len(plan['dimensions'])<=3,'BAD_DIMENSIONS')
    info['dimensions']=[label(v,48) for v in plan['dimensions']]
    require(len(set(info['dimensions']))==len(info['dimensions']),'BAD_DIMENSIONS')
    require(type(plan['sources']) is list and 2<=len(plan['sources'])<=8,'BAD_SOURCE_COUNT')
    if 'interval_label' in info:
        require(any(type(s) is dict and 'interval' in s for s in plan['sources']),'INTERVAL_COLUMNS_REQUIRED')
    expected=plan.get('expected',[])
    require(type(expected) is list and len(expected)<=MAX_KEYS,'BAD_EXPECTATIONS')
    order={}
    for item in expected:
        require(type(item) is list and len(item)==len(info['dimensions']),'BAD_EXPECTATIONS')
        key=tuple(label(s,128) for s in item)
        require(key not in order,'DUPLICATE_EXPECTATION')
        order[key]=True
    sources=[]
    records=[]
    total=0
    for source in plan['sources']:
        meta,items,count=_source(source,info)
        total+=count
        require(total<=MAX_ROWS,'TOO_MANY_ROWS')
        require(not any(s['id']==meta['id'] for s in sources),'DUPLICATE_SOURCE')
        sources.append(meta)
        records.append(items)
        for key in items:order.setdefault(key,False)
        require(len(order)<=MAX_KEYS,'TOO_MANY_KEYS')
    groups=_groups(sources)
    for src in sources:src['group']=groups[src['id']]
    rows=[]
    for key,wanted in order.items():
        entries=[rec.get(key,[]) for rec in records]
        verdict=_evaluate(entries,sources,groups)
        if 'interval_label' in info:verdict['interval']=_intersection(entries,sources)
        if expected and not wanted:
            verdict['issues'].append('unexpected')
            verdict['status']='unexpected'
            verdict['agreedValue']=None
        rows.append(dict(key=list(key),samples=entries,**verdict))
    tally=Counter(r['status'] for r in rows)
    counts={state:tally[state] for state in (*STATES,'unexpected')}
    summary={'keys':len(rows),'review':len(rows)-counts['agree'],'counts':counts}
    if 'interval_label' in info:
        census=Counter(row['interval']['status'] for row in rows)
        summary['interval_counts']={k:census[k] for k in INTERVAL_STATES}
        summary['interval_review']=len(rows)-census['overlap']-census['touching']-census['separate']
        summary['review_either']=sum(row['status']!='agree' or
            row['interval']['status'] not in ('overlap','touching','separate') for row in rows)
    return dict(**info,read_only=True,sources=sources,rows=rows,summary=summary)


def load_request(raw):
    data=sys.stdin.buffer.read(4*MIB+1) if raw=='-' else read_local(raw,{'.json'},4*MIB)
    require(len(data)<=4*MIB,'REQUEST_TOO_LARGE')
    return decode(data)


def main(argv=None):
    parser=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    parser.add_argument('plan')
    parser.add_argument('--details',action='store_true')
    args=parser.parse_args(argv)
    try:
        result=reconcile(load_request(args.plan))
        payload=encode(result if args.details else result['summary'])
        require(len(payload)<=8*MIB,'OUTPUT_TOO_LARGE')
        sys.stdout.buffer.write(payload+b'\n')
        return 0
    except Exception as exc:
        sys.stderr.buffer.write(encode({'error':safe_error(exc)})+b'\n')
        return 1


if __name__=='__main__':sys.exit(main())

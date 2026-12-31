"""Reconcile multiple metrics from scoped Jarvis table exports. Never navigates a browser."""
from __future__ import annotations
from collections import Counter
from decimal import Decimal,localcontext
from hashlib import sha256
import re
import unicodedata

from evidence import as_date,label,schema,_groups
from goal_graph import name
from local_files import encode,MIB,require
from page_bridge import page_data,public_url

# Ratios to one base unit per dimension. Do not conflate sidereal and solar
# periods. Scientific definitions belong in each series' explicit basis.
UNITS={
    'number':('count','1'),'ratio':('ratio','1'),'%':('ratio','.01'),
    'm':('length','1'),'km':('length','1000'),'million_km':('length','1000000000'),
    'mi':('length','1609.344'),'au':('length','149597870700'),
    'km³':('volume','1'),'mi³':('volume','4.168181825440579584'),'m³':('volume','0.000000001'),
    's':('time','1'),'min':('time','60'),'h':('time','3600'),'d':('time','86400'),
    'Julian_year':('time','31557600'),'m/s':('speed','1'),'km/s':('speed','1000'),
    'kg/m³':('density','1'),'g/cm³':('density','1000'),
    'earth_mass':('earth_mass','1'),'earth_radius':('earth_radius','1'),
    'kg':('mass','1'),'t':('mass','1000'),'g':('mass','.001'),
}
SCALES={'':1,'thousand':1000,'million':1000000,'billion':1000000000}
NUMBER=re.compile(r'([+\-−]?)([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.([0-9]*))?'
                  r'(?: (thousand|million|billion))?(%)?')
STATES=('exact','one_origin','rounding','different','different_basis','missing','ambiguous','invalid')


def clean(value):
    return ' '.join(unicodedata.normalize('NFC',value).split())


def string(n):
    if not n:return '0'
    return format(n.normalize(),'f')


def numeric(raw,source,target,*,scales=False,suffix='',absolute=False):
    """A formatting half-step is not a statistical uncertainty."""
    token=clean(raw)
    if suffix:
        if not token.endswith(' '+suffix):return None
        token=token[:-len(suffix)-1]
    match=NUMBER.fullmatch(token)
    if not match or (match[4] and not scales) or (match[5] and source!='%'):return None
    integer=match[2].replace(',','')
    fraction=match[3] or ''
    if len(integer)>20 or len(fraction)>12:return None
    with localcontext() as ctx:
        ctx.prec=50
        numerator=Decimal(UNITS[source][1])*SCALES[match[4] or '']
        denominator=Decimal(UNITS[target][1])
        n=Decimal(integer+'.'+fraction)
        if match[1] in ('-','−'):n=-n
        value=(abs(n) if absolute else n)*numerator/denominator
        half=Decimal('0.5').scaleb(-len(fraction))*numerator/denominator
        return dict(value=string(value),half_step=string(half),sign='negative' if n<0 else 'nonnegative')


def alias_path(value,axis):
    if type(value) is not dict:
        label(value,160)
        return []
    require(axis=='rows','ANCHOR_REQUIRES_ROWS')
    schema(value,('name','after'))
    label(value['name'],160)
    labels=value['after'] if type(value['after']) is list else [value['after']]
    require(1<=len(labels)<=6,'CHECK_ROW_ANCHORS')
    return [clean(label(v,160)) for v in labels]


def validate_sources(sources,urls):
    require(type(sources) is dict and 1<=len(sources)<=12 and sources.keys()==urls.keys(),'BIND_STUDY_PAGES')
    for key,src in sources.items():
        name(key)
        schema(src,('title','url','origin','accessed'),('heading','sha256'))
        require(public_url(src['url'])==urls[key],'WRONG_PAGE')
        label(src['title'],140)
        label(src['origin'],80)
        as_date(src['accessed'])
        if 'heading' in src:label(src['heading'],180)
        if 'sha256' in src:
            require(type(src['sha256']) is str and re.fullmatch('[a-f0-9]{64}',src['sha256']),'BAD_TABLE_DIGEST')


def validate(plan,urls):
    schema(plan,('schema','title','sources','metrics'),('overview','word_layout'))
    require(plan.get('word_layout','paragraphs') in ('paragraphs','tables'),'BAD_WORD_LAYOUT')
    require(type(plan['schema']) is int and plan['schema']==1,'BAD_STUDY_SCHEMA')
    label(plan['title'],140)
    if 'overview' in plan:label(plan['overview'],300)
    sources=plan['sources']
    validate_sources(sources,urls)
    metrics=plan['metrics']
    require(type(metrics) is list and 1<=len(metrics)<=32,'CHECK_STUDY_METRICS')
    seen=set()
    used=set()
    count=0
    for m in metrics:
        schema(m,('id','title','unit','subjects','series'),('rounding','absolute','note'))
        require(name(m['id']) not in seen,'DUPLICATE_METRIC')
        seen.add(m['id'])
        label(m['title'],110)
        if 'note' in m:label(m['note'],300)
        require(type(m['unit']) is str and m['unit'] in UNITS,'BAD_UNITS')
        require(type(m.get('rounding',False)) is bool and type(m.get('absolute',False)) is bool,'CHECK_NORMALIZATION')
        subjects=m['subjects']
        require(type(subjects) is list and 1<=len(subjects)<=128 and
                len({clean(label(x,120)) for x in subjects})==len(subjects),'CHECK_SUBJECTS')
        specs=m['series']
        require(type(specs) is list and 2<=len(specs)<=8,'CHECK_SERIES_COUNT')
        count+=len(subjects)*len(specs)
        require(count<=4096,'REDUCE_STUDY')
        for s in specs:
            schema(s,('page','key','field','unit','basis'),('axis','aliases','scale_words','suffix','label','relative_to','sum_of'))
            require(name(s['page']) in sources,'UNKNOWN_PAGE')
            used.add(s['page'])
            require(type(s['unit']) is str and s['unit'] in UNITS,'INCOMPATIBLE_UNITS')
            if 'relative_to' in s:
                import study_ratio
                study_ratio.validate(s,m,sources,used)
            else:require(UNITS[s['unit']][0]==UNITS[m['unit']][0],'INCOMPATIBLE_UNITS')
            require(s.get('axis','rows') in ('rows','columns') and type(s.get('scale_words',False)) is bool,
                    'CHECK_SERIES_LAYOUT')
            for k in ('field','key','basis'):label(s[k],160)
            if 'label' in s:label(s['label'],60)
            if 'suffix' in s:
                label(s['suffix'],32)
                require(not re.search(r'[0-9,\-+.]',s['suffix']),'INVALID_SUFFIX')
            aliases=s.get('aliases',{})
            require(type(aliases) is dict and set(aliases)<=set(subjects),'UNKNOWN_ALIAS')
            for value in aliases.values():alias_path(value,s.get('axis','rows'))
            if 'sum_of' in s:
                import study_sum
                count+=study_sum.validate(m,s)-len(subjects)
                require(count<=4096,'REDUCE_STUDY')
    require(used==set(sources),'UNUSED_STUDY_SOURCE')


def _header(heads,label_text):
    indices=[i for i,h in enumerate(heads) if clean(h)==clean(label_text)]
    require(len(indices)==1,'HEADER_CHANGED')
    return indices[0]


def observation(m,s,info):
    literal=info['raw']
    if clean(literal) in ('','--','…','—','N/A'):
        return info|dict(status='missing')
    value=numeric(literal,s['unit'],m['unit'],scales=s.get('scale_words',False),
                  suffix=s.get('suffix',''),absolute=m.get('absolute',False))
    return info|dict(status='invalid') if value is None else info|value|dict(status='ok')


def gather(m,s,table):
    headers=table['headers']
    rows=table['rows']
    lookup=_header(headers,s['key'])
    by_row=s.get('axis','rows')=='rows'
    if by_row:
        value_index=_header(headers,s['field'])
        require(lookup!=value_index,'CHECK_VALUE_COLUMN')
    else:matches=[i for i,row in enumerate(rows) if clean(row[lookup])==clean(s['field'])]
    used=set()
    readings=[]
    for subject in m['subjects']:
        alias=s.get('aliases',{}).get(subject,subject)
        if by_row:
            ref=alias['name'] if type(alias) is dict else alias
            selected=[i for i,row in enumerate(rows) if clean(row[lookup])==clean(ref)]
            if type(alias) is dict:
                path=alias_path(alias,'rows')
                selected=[i for i in selected if i>=len(path) and
                          [clean(x[lookup]) for x in rows[i-len(path):i]]==path]
            coords=[(i,value_index) for i in selected]
        else:
            col=[i for i,h in enumerate(headers) if i!=lookup and clean(h)==clean(alias)]
            coords=[(r,c) for c in col for r in matches]
        if len(coords)!=1:
            readings.append(dict(status='missing' if not coords else 'ambiguous'))
            continue
        r,c=coords[0]
        require((r,c) not in used,'SAME_CELL_REUSED')
        used.add((r,c))
        literal=rows[r][c]
        info=dict(row=r+1,column=c+1,row_label=rows[r][lookup],header=headers[c],raw=literal)
        if type(alias) is dict and type(alias['after']) is list:
            info['preceding']=[x[lookup] for x in rows[r-len(path):r]]
        readings.append(observation(m,s,info))
    return readings


def interval(value,reading):
    if 'lower' in reading:return Decimal(reading['lower']),Decimal(reading['upper'])
    half=Decimal(reading['half_step'])
    return value-half,value+half


def compare(readings,specs,independent,rounding):
    for problem in ('ambiguous','invalid','missing'):
        if any(s['status']==problem for s in readings):return dict(status=problem)
    if len({clean(s['basis']) for s in specs})!=1:return dict(status='different_basis')
    with localcontext() as ctx:
        ctx.prec=50
        values=[Decimal(r['value']) for r in readings]
        gap=max(values)-min(values)
        if not gap:state='exact' if independent else 'one_origin'
        elif rounding:
            limits=[interval(x,r) for x,r in zip(values,readings)]
            state='rounding' if max(a for a,b in limits)<=min(b for a,b in limits) else 'different'
        else:state='different'
        return dict(status=state,spread=string(gap))


def amounts(metric,series,table):
    if 'sum_of' in series:
        import study_sum
        return study_sum.collect(metric,series,table)
    return gather(metric,series,table)


def analyze(plan,pages,check=lambda:None):
    validate(plan,{k:v.get('url') for k,v in pages.items()})
    sources={}
    for k,v in plan['sources'].items():
        check()
        page=page_data(pages[k],v['url'])
        if 'heading' in v:require(clean(v['heading'])==clean(page['heading']),'HEADING_CHANGED')
        mark=sha256(encode([page['table']['headers'],page['table']['rows']])).hexdigest()
        require(v.get('sha256',mark)==mark,'TABLE_CHANGED')
        sources[k]=v|dict(sha256=mark,layout=page.get('layout',[]))
    def columns(m):
        import study_ratio
        return [study_ratio.collect(m,s,pages) if 'relative_to' in s else
                amounts(m,s,pages[s['page']]['table']) for s in m['series']]
    return assemble(plan,sources,columns,check)


def assemble(plan,sources,read_series,check):
    groups=_groups([dict(id=k,origin=clean(v['origin']).casefold(),url=v['url'],
                         local=dict(sha256=v['sha256'])) for k,v in sources.items()])
    result=[]
    tally=Counter()
    for m in plan['metrics']:
        check()
        contributing=[{groups[s['page']],groups[s.get('relative_to',s)['page']]} for s in m['series']]
        independent=any(a.isdisjoint(b) for i,a in enumerate(contributing) for b in contributing[:i])
        columns=read_series(m)
        require(len(columns)==len(m['series']) and all(len(c)==len(m['subjects']) for c in columns),
                'INCOMPLETE_MEASUREMENTS')
        rows=[]
        for name,items in zip(m['subjects'],zip(*columns)):
            check()
            decision=compare(items,m['series'],independent,m.get('rounding',False))
            rows.append(dict(subject=name,readings=list(items),**decision))
            tally[decision['status']]+=1
        result.append(dict(id=m['id'],title=m['title'],unit=m['unit'],series=m['series'],rows=rows,note=m.get('note'),
                           independent=independent,absolute=m.get('absolute',False),rounding=m.get('rounding',False)))
    total=sum(tally.values())
    summary=dict(metrics=len(result),sources=len(sources),comparisons=total,review=total-tally['exact'],
                 counts={k:tally[k] for k in STATES})
    data=dict(schema=1,title=plan['title'],overview=plan.get('overview'),summary=summary,sources=sources,metrics=result)
    if plan.get('word_layout')=='tables':data['word_layout']='tables'
    require(len(encode(data))<=6*MIB,'REDUCE_STUDY')
    return data

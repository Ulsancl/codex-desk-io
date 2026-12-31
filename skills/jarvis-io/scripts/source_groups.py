"""Offline evidence overlap and comparable coverage. No names, URLs or cell contents in output."""
from __future__ import annotations
from hashlib import sha256
from collections import defaultdict
import re
import unicodedata
from urllib.parse import urlsplit

from evidence import _groups
from local_files import encode,require


def normalized(text):
    return ' '.join(unicodedata.normalize('NFC',text).split())


def minimum(request):
    if 'minimum_sources' not in request:return None
    target=request['minimum_sources']
    require(type(target) is int and 2<=target<=8,'CHECK_MINIMUM_SOURCES')
    return target


def signature(table):
    """Reordering complete header-column pairs or rows cannot create another source."""
    headers=[normalized(s) for s in table['headers']]
    # Do not move duplicate columns relative to each other.
    order=sorted(range(len(headers)),key=headers.__getitem__)
    rows=sorted(tuple(normalized(row[j]) for j in order) for row in table['rows'])
    return sha256(encode(['table-layout-v1',[headers[j] for j in order],rows])).hexdigest()


def mark_copies(sources,pages,check):
    """Only add evidence for copies whose raw tables differ."""
    possible=defaultdict(list)
    for key in sources:
        check()
        table=pages[key]['table']
        possible[(len(table['headers']),len(table['rows']))].append(key)
    out={k:dict(v) for k,v in sources.items()}
    for candidates in possible.values():
        if len({sources[k]['sha256'] for k in candidates})<2:continue
        groups=defaultdict(list)
        for key in candidates:
            check()
            groups[signature(pages[key]['table'])].append(key)
        for mark,members in groups.items():
            if len({sources[k]['sha256'] for k in members})>1:
                for k in members:out[k]['table_group']=mark
    return out


def validate_copies(sources):
    by_raw={}
    by_group=defaultdict(set)
    for s in sources.values():
        if 'table_group' in s:
            key=s['table_group']
            require(type(key) is str and re.fullmatch('[0-9a-f]{64}',key),'CHECK_TABLE_GROUP')
            by_group[key].add(s['sha256'])
        require(by_raw.setdefault(s['sha256'],s.get('table_group'))==s.get('table_group'),'CHECK_TABLE_GROUP')
    require(all(len(group)>=2 for group in by_group.values()),'CHECK_TABLE_GROUP')


def grouped(sources):
    entries=[]
    for k,v in sources.items():
        entry=dict(id=k,origin=normalized(v['origin']).casefold(),url=v['url'])
        if 'sha256' in v:
            # Keep table content signatures and normalized signatures in separate namespaces.
            tag=('normalized:'+v['table_group']) if 'table_group' in v else 'raw:'+v['sha256']
            entry['local']=dict(sha256=tag)
        entries.append(entry)
    return _groups(entries)


def masks(series,groups):
    tags={val:1<<i for i,val in enumerate(dict.fromkeys(groups.values()))}
    return tuple(tags[groups[s['page']]] | tags[groups[s.get('relative_to',s)['page']]] for s in series)


def disjoint(items):
    """At most eight series. Exhaustive dynamic programming avoids order-dependent counts."""
    best={0:0}
    for mask in items:
        for used,n in tuple(best.items()):
            if not used&mask:
                key=used|mask
                best[key]=max(best.get(key,0),n+1)
    return max(best.values())


def partition(values):
    parts=defaultdict(list)
    for i,v in enumerate(values,1):parts[v].append(i)
    return [members for members in parts.values() if len(members)>1]


def summarize(data,*,stage,required=None):
    """Plan capacity or observed coverage. Different bases cannot corroborate each other."""
    sources=data['sources']
    groups=grouped(sources)
    width=len(set(groups.values()))
    metrics=[]
    gaps=0
    floor=width
    weak=0
    for no,m in enumerate(data.get('metrics',()),1):
        specs=m['series']
        links=masks(specs,groups)
        bases=[normalized(s['basis']) for s in specs]
        memo={}
        def available(included):
            if included not in memo:
                by_basis=defaultdict(list)
                for j,allowed in enumerate(included):
                    if allowed:by_basis[bases[j]].append(links[j])
                memo[included]=max((disjoint(items) for items in by_basis.values()),default=0)
            return memo[included]
        capacity=available((True,)*len(specs))
        if 'rows' in m:
            status=[available(tuple(v['status']=='ok' for v in row['readings'])) for row in m['rows']]
        else:status=[capacity]*len(m['subjects'])
        low=min(status)
        floor=min(floor,low)
        weak+=sum(k<2 for k in status)
        below=[idx for idx,k in enumerate(status,1) if required and k<required]
        gaps+=len(below)
        detail=dict(metric=no,series=len(specs),bases=len(set(bases)),capacity=capacity,
                    minimum=low,rows=len(status),below_minimum=len(below))
        if below:detail['first_gap']=below[0]
        metrics.append(detail)
    return dict(stage=stage,sites=len({urlsplit(s['url']).netloc for s in sources.values()}),
                addresses=len({s['url'] for s in sources.values()}),tables=len(sources),
                declared_origins=len({normalized(s['origin']).casefold() for s in sources.values()}),
                source_groups=width,overlap=partition(groups.values()),
                reordered_or_normalized=partition(s.get('table_group',i) for i,s in enumerate(sources.values())),
                minimum_comparable=floor,rows_with_fewer_than_two=weak,metrics=metrics,
                minimum_sources=required,below_minimum=gaps,
                meets_minimum=None if required is None else floor>=required)


def enforce(coverage):
    require(coverage['meets_minimum'] is not False,'INSUFFICIENT_DISTINCT_SOURCES')

"""Explicit table sums with traceable included and excluded cells. No expressions."""
from __future__ import annotations
from decimal import Decimal,localcontext
from typing import NamedTuple

from evidence import label,schema
from local_files import require
from study import UNITS,alias_path,clean,gather,string


class Term(NamedTuple):
    alias:object
    included:bool
    distance:int=0


def terms(entries,axis):
    require(type(entries) is list and 1<=len(entries)<=64,'CHECK_SUM_MEMBERS')
    result=[]
    seen=set()

    def add(alias,included,offset=0):
        path=alias_path(alias,axis)
        name=alias['name'] if type(alias) is dict else alias
        key=clean(name),tuple(path)
        require(key not in seen,'DUPLICATE_SUM_MEMBER')
        seen.add(key)
        if path:alias={'name':name,'after':path}
        result.append(Term(alias,included,offset))
        require(len(result)<=64,'REDUCE_SUM')

    for entry in entries:
        if type(entry) is not dict or 'total' not in entry:
            add(entry,True)
            continue
        schema(entry,('total','parts','use'))
        parent=label(entry['total'],160)
        parts=entry['parts']
        require(axis=='rows' and entry['use'] in ('total','parts')
                and type(parts) is list and 2<=len(parts)<=6,'CHECK_SUM_GROUP')
        require(len({clean(label(n,160)) for n in [parent,*parts]})==len(parts)+1,'DUPLICATE_SUM_MEMBER')
        add(parent,entry['use']=='total')
        for i,part in enumerate(parts):
            add(dict(name=part,after=[parent,*parts[:i]]),entry['use']=='parts',i+1)
    require(sum(r.included for r in result)>=2,'CHECK_SUM_MEMBERS')
    return result


def validate(metric,series):
    spec=series['sum_of']
    require(type(spec) is dict and spec.keys()==set(metric['subjects']) and 'aliases' not in series,
            'CHECK_SUM_BINDINGS')
    require(not metric.get('absolute') and UNITS[series['unit']][0] in
            ('count','length','mass','time','volume','earth_mass'),'NONADDITIVE_UNIT')
    return sum(len(terms(entries,series.get('axis','rows'))) for entries in spec.values())


def calculate(selected,observations,source_unit,target_unit):
    require(len(selected)==len(observations),'INCOMPLETE_SUM')
    evidence=[]
    used=set()
    addends=[]
    for i,(item,v) in enumerate(zip(selected,observations)):
        name=item.alias['name'] if type(item.alias) is dict else item.alias
        evidence.append(dict(name=name,included=item.included,reading=v))
        if 'row' in v:
            key=v['row'],v['column']
            require(key not in used,'DUPLICATE_SUM_MEMBER')
            used.add(key)
            if item.distance:
                parent=observations[i-item.distance]
                if 'row' in parent:
                    require(v['row']==parent['row']+item.distance and v['column']==parent['column'],
                            'SUM_GROUP_CHANGED')
        if item.included:addends.append(v)
    data=dict(terms=evidence,contributors=len(addends))
    # Omitted components may have dashes, but their labels and locations
    # must still be present to establish which part of a group we excluded.
    for state in ('ambiguous','invalid','missing'):
        if any(v['status']==state and (item.included or 'row' not in v)
               for item,v in zip(selected,observations)):
            return data|dict(status=state)
    require(len(addends)>=2 and all(v['status']=='ok' for v in addends),'INCOMPLETE_SUM')
    with localcontext() as ctx:
        ctx.prec=50
        value=sum(Decimal(v['value']) for v in addends)
        half=sum(Decimal(v['half_step']) for v in addends)
        scale,base=Decimal(UNITS[source_unit][1]),Decimal(UNITS[target_unit][1])
        value=value*scale/base
        half=half*scale/base
        return data|dict(status='ok',value=string(value),half_step=string(half),
                         sign='negative' if value<0 else 'nonnegative')


def collect(metric,series,table):
    selections=[terms(series['sum_of'][s],series.get('axis','rows')) for s in metric['subjects']]
    flat=[term for row in selections for term in row]
    aliases={str(i):term.alias for i,term in enumerate(flat)}
    # Use one gather pass so the same physical coordinate cannot appear twice
    # through two labels or in two different buckets of the same series.
    values=gather(dict(subjects=list(aliases),unit=series['unit']),series|dict(aliases=aliases),table)
    rows=[]
    pos=0
    for selected in selections:
        rows.append(calculate(selected,values[pos:pos+len(selected)],series['unit'],metric['unit']))
        pos+=len(selected)
    return rows


def replay(series,subject,record,unit,read):
    selected=terms(series['sum_of'][subject],series.get('axis','rows'))
    require(type(record) is dict and type(record.get('terms')) is list and
            len(record['terms'])==len(selected),'INCOMPLETE_SUM')
    checked=[]
    for spec,entry in zip(selected,record['terms']):
        schema(entry,('name','included','reading'))
        require(entry['included'] is spec.included,'SUM_MEMBERS_CHANGED')
        checked.append(read(entry['reading'],spec.alias))
    return calculate(selected,checked,series['unit'],unit)


def separate_total(series,part,total):
    if ('terms' in part and series['page']==series['relative_to']['page'] and 'row' in total):
        key=total['row'],total['column']
        for term in part['terms']:
            entry=term['reading']
            if term['included'] and 'row' in entry:
                require((entry['row'],entry['column'])!=key,'TOTAL_INCLUDED_AS_PART')

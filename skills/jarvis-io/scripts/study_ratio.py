"""A single auditable part-to-total operation. Both original observations are retained."""
from decimal import Decimal,localcontext
import re

from evidence import label,schema
from goal_graph import name
from local_files import require
from study import UNITS,alias_path,gather,string,amounts


def validate(series,metric,sources,used):
    denom=series['relative_to']
    schema(denom,('page','key','field','unit','subject'),('axis','scale_words','suffix'))
    require(name(denom['page']) in sources,'UNKNOWN_PAGE')
    used.add(denom['page'])
    require(metric['unit'] in ('%','ratio') and not metric.get('absolute') and
            type(denom['unit']) is str and denom['unit'] in UNITS and
            UNITS[denom['unit']][0]==UNITS[series['unit']][0]!='ratio','INCOMPATIBLE_UNITS')
    for k in ('key','field'):label(denom[k],160)
    require(denom.get('axis','rows') in ('rows','columns') and type(denom.get('scale_words',False)) is bool,
            'CHECK_SERIES_LAYOUT')
    if 'suffix' in denom:
        require(not re.search(r'[0-9,\-+.]',label(denom['suffix'],32)),'INVALID_SUFFIX')
    alias_path(denom['subject'],denom.get('axis','rows'))


def calculate(part,total,source_unit,target):
    data={'part':part,'total':total,'common_unit':source_unit}
    for state in ('ambiguous','invalid','missing'):
        if state in (part['status'],total['status']):return data|dict(status=state)
    require(target in ('%','ratio') and part['status']==total['status']=='ok','BAD_RATIO')
    with localcontext() as ctx:
        ctx.prec=50
        a,b=Decimal(part['value']),Decimal(total['value'])
        x,y=Decimal(part['half_step']),Decimal(total['half_step'])
        if b<=0 or b<=y:return data|dict(status='invalid',detail='TOTAL_NOT_POSITIVE')
        if a<0 or a>b:return data|dict(status='invalid',detail='PART_OUT_OF_RANGE')
        scale=Decimal(100 if target=='%' else 1)
        value=a*scale/b
        # Source formatting intervals are bounded by the domain [0, total].
        # Retain both asymmetric bounds rather than inventing a decimal place.
        lower=max(Decimal(0),a-x)*scale/(b+y)
        upper=min(scale,(a+x)*scale/(b-y))
        return data|dict(status='ok',value=string(value),lower=string(lower),upper=string(upper))


def collect(m,s,pages):
    base=s['relative_to']
    unit=s['unit']
    parts=amounts(dict(subjects=m['subjects'],unit=unit),s,pages[s['page']]['table'])
    ref=base|dict(aliases={'denominator':base['subject']})
    total=gather(dict(subjects=['denominator'],unit=unit),ref,pages[base['page']]['table'])[0]
    if 'sum_of' in s:
        from study_sum import separate_total
        for part in parts:separate_total(s,part,total)
    return [calculate(observed,total,unit,m['unit']) for observed in parts]

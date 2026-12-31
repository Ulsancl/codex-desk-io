"""Strict task and evidence validation for same-page public web controls."""
from __future__ import annotations
import re
from evidence import label
from local_files import require

EXTRA={'expand':None,'collapse':None,'select':None,'radio':None,'toggle':'pressed',
       'check':'checked','choose':'option','fill':'value'}
FIELDS=('fill','check','radio','choose')
KINDS=('text','textarea','search','number','date','time','month','week','checkbox','list','radio','tab','disclosure','toggle')
REF=re.compile(r'[0-9a-f]{20}')


def text(value,limit=100):
    require(type(value) is str and len(value.encode('utf-16-le',errors='surrogatepass'))<=2*limit
            and label(value,limit)==value and value.strip(),'CHECK_WEB_STRING')


def validate(task):
    require(type(task.get('catalog',False)) is bool and type(task.get('ocr',False)) is bool and
            not ('ocr' in task and not task.get('images')) and
            not (task.get('catalog') and 'action' in task),'CHECK_WEB_TASK')
    if 'steps' not in task:return
    steps=task['steps']
    require('action' not in task and type(steps) is list and 1<=len(steps)<=12,'CHECK_WEB_STEPS')
    for step in steps:
        require(type(step) is dict and type(step.get('kind')) is str and step['kind'] in EXTRA,'CHECK_WEB_STEP')
        extra=EXTRA[step['kind']]
        keys={'kind','label'}|({extra} if extra else set())
        require(keys<=step.keys()<=keys|{'ref','section'},'CHECK_WEB_STEP')
        text(step['label'])
        if 'section' in step:text(step['section'])
        if 'ref' in step:require(type(step['ref']) is str and REF.fullmatch(step['ref']),'CHECK_WEB_REFERENCE')
        if extra=='value':
            text(step[extra],160)
            require(not re.search(r'[<>@\\]|(?:https?:|www\.)|(?:\d[ .-]?){8,}',step[extra],re.I),'CHECK_WEB_VALUE')
        elif extra=='option':text(step[extra])
        elif extra:require(type(step[extra]) is bool,'CHECK_WEB_STATE')


def catalog(result):
    require(type(result) is dict and set(result)=={'items','truncated'} and
            type(result['truncated']) is bool and type(result['items']) is list and
            len(result['items'])<=80,'CHECK_CATALOG')
    for item in result['items']:
        require(type(item) is dict and item.get('kind') in KINDS,'CHECK_CATALOG')
        shape={'kind','section','label'}
        if 'via_label' in item:
            require(item['via_label'] is True and item['kind'] in ('checkbox','radio'),'CHECK_CATALOG')
            shape.add('via_label')
        if item['kind']=='list':
            vals=item.get('options')
            require(type(vals) is list and len(vals)<=30 and type(item.get('limited')) is bool,'CHECK_OPTIONS')
            for v in vals:text(v)
            shape|={'options','limited'}
        else:
            k='active' if item['kind'] in ('checkbox','radio','disclosure','toggle','tab') else 'empty'
            require(type(item.get(k)) is bool,'CHECK_CATALOG')
            shape.add(k)
        require(shape<=item.keys()<=shape|{'ref'},'CHECK_CATALOG')
        text(item['label'])
        if item['section']!='':text(item['section'])
        if 'ref' in item:
            require(type(item['ref']) is str and REF.fullmatch(item['ref']),'CHECK_CATALOG')


def workflow(result,steps,sent):
    require(type(result) is dict and type(result.get('complete')) is bool and
            type(result.get('review')) is bool,'CHECK_WEB_RECEIPT')
    complete=result['complete']
    keys={'complete','form_confirmed','review','receipts'}
    if not complete:
        keys.add('problem')
        require(type(result.get('problem')) is str and re.fullmatch('[A-Z_]{2,50}',result['problem']),
                'CHECK_WEB_RECEIPT')
    receipts=result.get('receipts')
    require(set(result)==keys and type(receipts) is list and 1<=len(receipts)<=len(steps)
            and type(result.get('form_confirmed')) is int,'CHECK_WEB_RECEIPT')
    for i,(item,step) in enumerate(zip(receipts,steps),1):
        require(type(item) is dict and set(item)-{'panel','ms'}=={'number','kind','delivery','verified'}
                and type(item['number']) is int and item['number']==i and item['kind']==step['kind']
                and type(item['verified']) is bool and item['delivery'] in ('not_sent','sent','unknown'),
                'CHECK_WEB_RECEIPT')
        if 'ms' in item:require(type(item['ms']) is int and 0<=item['ms']<=40000,'CHECK_WEB_RECEIPT')
        if 'panel' in item:
            require(item['verified'] and item['kind'] in ('expand','collapse','select') and
                    ((item['kind']=='collapse' and item['panel']=='hidden') or
                     (item['kind']=='expand' and item['panel']=='visible') or
                     (item['kind']=='select' and item['panel'] in ('visible','background'))),'CHECK_PANEL')
        require(not item['verified'] or item['delivery']!='unknown','UNKNOWN_DELIVERY')
        if i<len(receipts) or complete:require(item['verified'],'CHECK_WEB_RECEIPT')
    require(sent is any(item['delivery']=='sent' for item in receipts),'CHECK_WEB_EFFECT')
    if complete:
        require(not result['review'] and len(receipts)==len(steps) and
                result['form_confirmed']==sum(s['kind'] in FIELDS for s in steps),'CHECK_WEB_RECEIPT')
    else:
        require(result['form_confirmed']==0 and
                (result['review'] or all(item['delivery']=='not_sent' for item in receipts)),'CHECK_WEB_RECEIPT')

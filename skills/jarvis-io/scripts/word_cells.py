"""Closed-form addressing for plain Word table cells and surrounding main-story paragraphs."""
from __future__ import annotations

from contextlib import closing
import re

from batch_records import Item,Plan,Problem,Snapshot,W,MAX_ITEMS,digest,text,word_structure
from local_files import require,encode
from package_io import Package

POS=re.compile(r'T([1-9][0-9]?)R([1-9][0-9]{0,2})C([1-9][0-9]?)')


def cell_pos(table,row,column):
    require(all(type(n) is int for n in (table,row,column)) and
            1<=table<=64 and 1<=row<=500 and 1<=column<=63,'BAD_WORD_CELL')
    return f'T{table}R{row}C{column}'


def parse_position(value):
    m=POS.fullmatch(value) if type(value) is str else None
    require(m,'BAD_WORD_CELL')
    t,r,c=map(int,m.groups())
    require(cell_pos(t,r,c)==value,'BAD_WORD_CELL')
    return t,r,c


def plan(raw):
    require(raw.get('app')=='word' and {'schema','app','items'}<=raw.keys()<=
            {'schema','app','items','checkpoint_every'},'CHECK_WORD_PLAN')
    every=raw.get('checkpoint_every',4)
    require(type(every) is int and 1<=every<=32,'CHECK_INTERVAL')
    require(type(raw['items']) is list and 1<=len(raw['items'])<=MAX_ITEMS,'CHECK_BATCH_LENGTH')
    seen=set()
    items=[]
    for v in raw['items']:
        require(type(v) is dict,'INVALID_BATCH_ITEM')
        if set(v)=={'paragraph','value'}:
            key=v['paragraph']
            require(type(key) is int and 1<=key<=10000,'BAD_POSITION')
        else:
            require(set(v)=={'table','row','column','value'},'INVALID_BATCH_ITEM')
            key=cell_pos(v['table'],v['row'],v['column'])
        require(key not in seen,'DUPLICATE_POSITION')
        seen.add(key)
        items.append(Item(key,text(v['value'],512)))
    require(any(type(i) is str for i in seen),'WORD_CELL_REQUIRED')
    return Plan('word',None,tuple(items),every,word_cells=True)


def segment(layout,n):
    """Return (number of tables before this paragraph, segment count, local one-based index)."""
    gaps,sizes=layout
    require(type(n) is int and 1<=n<=sum(gaps) and len(gaps)==len(sizes)+1,'MISSING_PARAGRAPH')
    for i,count in enumerate(gaps):
        if n<=count:return i,count,n
        n-=count
    raise ValueError('MISSING_PARAGRAPH')


def table_snapshot(plan,raw):
    with closing(Package(raw)) as package:
        body=package.xml('word/document.xml').find(W+'body')
        require(body is not None and all(node.tag in (W+'p',W+'tbl',W+'sectPr') for node in body),
                'SIMPLE_BODY_REQUIRED')
        targets={v.position for v in plan.items}
        paras=[]
        labels=[]
        values={}
        gaps=[0]
        sizes=[]
        number=0
        used=0
        unsafe={W+t for t in ('vanish','webHidden','del','ins','moveFrom','moveTo','fldSimple','instrText',
            'txbxContent','sdt','altChunk','drawing','fldChar','object','br','cr','tab','sym','hyperlink',
            'pPrChange','sectPr','commentRangeStart','commentRangeEnd')}
        def inspect(p,key):
            require(len(paras)<14096 and not any(t.tag in (W+'txbxContent',W+'del',W+'ins') for t in p.iter()),
                    'SIMPLE_BODY_REQUIRED')
            paras.append(p)
            value=''.join(t.text or '' for t in p.iter(W+'t'))
            if key in targets:
                if any(t.tag in unsafe for t in p.iter()):raise Problem('COMPLEX_WORD_TARGET',key)
                values[key]=value
            else:
                name=key if type(key) is str else 'P'+str(key)
                labels.append((name,value))
        for node in body:
            if node.tag==W+'p':
                number+=1
                require(number<=10000,'TOO_MANY_PARAGRAPHS')
                gaps[-1]+=1
                inspect(node,number)
            elif node.tag==W+'tbl':
                t=len(sizes)+1
                require(t<=64 and all(k.tag in (W+'tblPr',W+'tblGrid',W+'tr') for k in node),
                        'SIMPLE_TABLE_REQUIRED')
                grids=node.findall(W+'tblGrid')
                require(len(grids)==1,'WORD_GRID_REQUIRED')
                width=len(grids[0].findall(W+'gridCol'))
                rows=node.findall(W+'tr')
                require(1<=len(rows)<=500 and 1<=width<=63,'WORD_TABLE_LIMIT')
                used+=len(rows)*width
                require(used<=4096,'WORD_TABLE_LIMIT')
                sizes.append((len(rows),width))
                gaps.append(0)
                for r,row in enumerate(rows,1):
                    cells=row.findall(W+'tc')
                    require(len(cells)==width and all(k.tag in (W+'trPr',W+'tblPrEx',W+'tc') for k in row)
                            and not any(x.tag in (W+'gridBefore',W+'gridAfter',W+'hidden',W+'hMerge',W+'vMerge')
                                        or x.tag==W+'gridSpan' and x.get(W+'val')!='1' for x in row.iter()),
                            'SIMPLE_TABLE_REQUIRED')
                    for c,cell in enumerate(cells,1):
                        address=cell_pos(t,r,c)
                        group=cell.findall(W+'p')
                        if len(group)!=1 or any(k.tag not in (W+'p',W+'tcPr') for k in cell):
                            raise Problem('SINGLE_CELL_PARAGRAPH_REQUIRED',address)
                        inspect(group[0],address)
        for entry in plan.items:
            if entry.position not in values:raise Problem('MISSING_WORD_POSITION',entry.position)
        layout=tuple(gaps),tuple(sizes)
        styles,_=word_structure(package,body,paras,set())
        return Snapshot(tuple(values[v.position] for v in plan.items),digest(encode([layout,labels])),
                        {k:digest(encode(v)) for k,v in labels},paragraph_styles=styles,word_layout=layout)

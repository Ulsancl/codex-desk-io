"""Select rectangular local table data. No formula evaluation, URL or app access."""
from __future__ import annotations

from contextlib import closing
import csv
from decimal import localcontext
from hashlib import sha256
import io
import re

import evidence
from grid_check import _extract,_rect,_visible
from office_read import READERS,open_package
from local_files import MIB,encode,require
from package_io import Package
import read_cached as wb

FORMATS={'.xlsx','.docx','.pptx','.hwpx','.hwp','.csv','.tsv','.pdf','.ods','.odt','.odp'}
W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
X=wb.X
LIMIT=20000


def _interval(value):
    require(type(value) is list and len(value)==2 and all(type(v) is int for v in value) and
            1<=value[0]<=value[1]<=1048576,'BAD_TABLE_INTERVAL')
    return value


def validate(kind,plan):
    require(kind in FORMATS,'UNSUPPORTED_TABLE_SOURCE')
    required={'rows','columns'}
    optional={'header_rows','row_headers','source_sha256'}
    if kind in ('.xlsx','.ods'):
        required={'sheet','range'}
        optional.add('percent_columns')
    if kind=='.ods':
        optional.add('currency')
        if type(plan) is dict and 'currency' in plan:
            require(type(plan['currency']) is str and re.fullmatch('[A-Z]{3}',plan['currency']),
                    'CHECK_CURRENCY')
    if kind in ('.hwpx','.hwp','.pptx','.docx','.odt','.odp'):
        required.add('table')
        if kind not in ('.docx','.odt'):required.add('part')
    if kind=='.pdf':
        from pdf_table import validate as pdf_grid
        l,t,r,b=pdf_grid(plan)
        required=set()
    else:evidence.schema(plan,required,optional)
    for k in ('part','table'):
        if k in required:
            require(type(plan[k]) is int and 1<=plan[k]<=2000,'BAD_TABLE_ADDRESS')
    if kind in ('.xlsx','.ods'):
        require(type(plan['range']) is str and len(plan['range'])<=26 and
                type(plan['sheet']) is str and 1<=len(plan['sheet'])<=31 and
                not re.search(r'[\x00-\x1f:\\/*?\[\]]',plan['sheet']),'BAD_SHEET_SELECTION')
        l,t,r,b=_rect(plan['range'])
    elif kind!='.pdf':
        t,b=_interval(plan['rows'])
        l,r=_interval(plan['columns'])
    h,w=b-t+1,r-l+1
    depth=plan.get('header_rows',1)
    require(w<=64 and h<=4097 and w*h<=LIMIT,'TABLE_SELECTION_LIMIT')
    require(type(depth) is int and 1<=depth<=8 and depth<h,'BAD_HEADER_DEPTH')
    for key in ('row_headers','percent_columns'):
        cols=plan.get(key,[])
        require(type(cols) is list and len(cols)<=w and all(type(i) is int and 0<=i<w for i in cols)
                and len(set(cols))==len(cols),'BAD_COLUMN_SELECTION')
    require(not set(plan.get('row_headers',[])).intersection(plan.get('percent_columns',[])),
            'CONFLICTING_FORMAT')
    if 'source_sha256' in plan:
        require(type(plan['source_sha256']) is str and re.fullmatch('[0-9a-f]{64}',plan['source_sha256']),
                'BAD_SOURCE_HASH')
    return (l,t,r,b),depth


def _scalar(raw):
    require(type(raw) is str and len(raw)<=512,'CELL_TOO_LONG')
    return evidence.label(re.sub(r'[\t\r\n]+',' ',raw),512,True)


def _select_spans(spans,rect,matrix):
    l,t,r,b=rect
    seen=set()
    kept=[]
    for y,x,h,w in spans:
        if y+h<=t or x+w<=l or x>r or y>b:continue
        require(l<=x<=x+w-1<=r and t<=y<=y+h-1<=b,'PARTIAL_MERGE')
        require(1<=h<=400 and 1<=w<=64 and len(kept)<4096,'BAD_SPAN')
        kept.append([y-t,x-l,h,w])
        for row in range(y-t,y-t+h):
            for col in range(x-l,x-l+w):
                require((row,col) not in seen,'OVERLAPPING_CELLS')
                seen.add((row,col))
                if (row,col)==(y-t,x-l):continue
                require(matrix[row][col] in (None,''),'HIDDEN_MERGED_VALUE')
                matrix[row][col]=None
    return kept


def _delimited(data,kind,rect):
    l,t,r,b=rect
    try:
        text=data.decode('utf-8-sig')
        reader=csv.reader(io.StringIO(text,newline=''),delimiter=',' if kind=='.csv' else '\t',strict=True)
        matrix=[]
        for index,row in enumerate(reader,1):
            if index>=t:
                require(len(row)>=r,'SHORT_SOURCE_ROW')
                matrix.append([_scalar(value) for value in row[l-1:r]])
            if index==b:break
    except (UnicodeError,csv.Error):raise ValueError('BAD_DELIMITED') from None
    require(len(matrix)==b-t+1,'ROW_NOT_FOUND')
    return matrix,[],0


def _xlsx(archive,plan,rect,depth,text_columns=()):
    l,t,r,b=rect
    name=plan['sheet']
    wb.validate_package(archive.zip)
    root=archive.xml('xl/workbook.xml')
    matches=[s for s in root.iter(X+'sheet') if s.get('name')==name]
    require(len(matches)==1 and matches[0].get('state','visible')=='visible','HIDDEN_OR_UNKNOWN_SHEET')
    table=archive.xml(wb.sheet_paths(archive.zip,{name:None})[name])
    _visible(table,rect,allow_merges=True)
    values=[['']*(r-l+1) for _ in range(b-t+1)]
    addresses={wb.column(x)+str(y):(y-t,x-l) for x in range(l,r+1) for y in range(t,b+1)}
    seen=set()
    formulas=0
    shared=None
    for row in table.iterfind(X+'sheetData/'+X+'row'):
        for cell in row.findall(X+'c'):
            pos=cell.get('r','')
            if pos not in addresses:continue
            require(pos not in seen,'AMBIGUOUS_CELL')
            seen.add(pos)
            y,x=addresses[pos]
            require(int(row.get('r',0))==t+y,'INVALID_ROW_ADDRESS')
            if cell.get('t')=='s' and shared is None:
                shared=list(archive.xml('xl/sharedStrings.xml').findall(X+'si'))
            value,kind,cached=_extract(cell,shared)
            require(kind not in ('missing_cache','error'),'CHECK_FORMULA_CACHE')
            if y>=depth and x in text_columns:
                require(kind in ('text','empty'),'XLSX_TEXT_REQUIRED')
            formulas+=int(cached)
            if kind=='number':
                percent=y>=depth and x in plan.get('percent_columns',[])
                with localcontext() as ctx:
                    ctx.prec=72
                    raw=format(value.scaleb(2) if percent else value,'f')+('%' if percent else '')
            elif kind=='text':raw=value
            elif kind=='empty':raw=''
            elif cell.get('t')=='d':raw=cell.findtext(X+'v') or ''
            elif cell.get('t')=='b':
                raw='TRUE' if wb.cached_value(cell,shared) else 'FALSE'
            else:raise ValueError('UNSUPPORTED_CELL_TYPE')
            values[y][x]=_scalar(raw)
    spans=[]
    for merge in table.iter(X+'mergeCell'):
        x,y,u,v=_rect(merge.get('ref',''))
        spans.append((y,x,v-y+1,u-x+1))
    return values,_select_spans(spans,rect,values),formulas


def _cell_text(cell):
    disallowed=('tbl','fldSimple','instrText','fldChar','del','ins','moveFrom','moveTo','sdt',
                'vanish','webHidden','drawing','pict','object','sym','footnoteReference','endnoteReference')
    require(not any(el.tag in (W+tag for tag in disallowed) for el in cell.iter()),'COMPLEX_WORD_CELL')
    paragraphs=[]
    for p in cell.findall(W+'p'):
        text=''.join((e.text or '') if e.tag==W+'t' else ' ' if e.tag in (W+'br',W+'tab') else ''
                     for e in p.iter())
        paragraphs.append(text)
    return _scalar(' '.join(paragraphs))


def _docx(package,plan,rect):
    l,t,r,b=rect
    doc=package.xml('word/document.xml')
    tables=doc.findall(W+'body/'+W+'tbl')
    require(plan['table']<=len(tables),'TABLE_NOT_FOUND')
    table=tables[plan['table']-1]
    width=len(table.findall(W+'tblGrid/'+W+'gridCol'))
    rows=table.findall(W+'tr')
    require(r<=width and b<=len(rows) and len(rows)*width<=150000,'WORD_GRID_LIMIT')
    values=[['']*(r-l+1) for _ in range(b-t+1)]
    spans=[]
    pending={}
    for y,tr in enumerate(rows,1):
        cursor=1
        current={}
        for tc in tr.findall(W+'tc'):
            prop=tc.find(W+'tcPr')
            grid=prop.find(W+'gridSpan') if prop is not None else None
            vmerge=prop.find(W+'vMerge') if prop is not None else None
            if prop is not None:require(prop.find(W+'hMerge') is None,'LEGACY_MERGE')
            span=int(grid.get(W+'val',0)) if grid is not None else 1
            require(1<=span<=width and cursor+span-1<=width,'BAD_WORD_SPAN')
            selected=t<=y<=b and l<=cursor<=r
            if vmerge is not None and vmerge.get(W+'val','continue')=='continue':
                require(cursor in pending and pending[cursor][3]==span,'ORPHAN_MERGE')
                box=pending[cursor]
                box[2]+=1
                current[cursor]=box
                if selected:require(not _cell_text(tc),'HIDDEN_MERGED_VALUE')
            else:
                if vmerge is not None:require(vmerge.get(W+'val')=='restart','BAD_WORD_SPAN')
                if span>1 or vmerge is not None:
                    box=[y,cursor,1,span]
                    spans.append(box)
                    if vmerge is not None:current[cursor]=box
                if selected:values[y-t][cursor-l]=_cell_text(tc)
            cursor+=span
        require(cursor==width+1,'INCOMPLETE_TABLE')
        pending=current
    return values,_select_spans((s for s in spans if s[2]*s[3]>1),rect,values),0


def _package(archive,plan,rect,kind):
    l,t,r,b=rect
    reader=READERS[kind](archive)
    i,index=plan.get('part',1),plan['table']
    require(i<=len(reader.parts),'PART_NOT_FOUND')
    tables=reader.load(i)['tables']
    require(index<=len(tables),'TABLE_NOT_FOUND')
    grid=tables[index-1]
    require(r<=grid.columns and b<=grid.rows,'OUTSIDE_TABLE')
    if kind=='.hwp':
        require(not any(t<=y<=b and l<=x<=r for y,x in grid.unverified),'CHECK_HWP_FIELD')
    values=[[_scalar(grid.data[y,x]) if (y,x) in grid.data else None for x in range(l,r+1)]
            for y in range(t,b+1)]
    return values,_select_spans(grid.spans,rect,values),0


def _matrix(data,kind,plan,rect,depth,text_columns=()):
    if kind in ('.csv','.tsv'):return _delimited(data,kind,rect)
    with closing(open_package(data,kind)) as archive:
        if kind=='.xlsx':return _xlsx(archive,plan,rect,depth,text_columns)
        if kind=='.ods':
            from odf_reader import Content
            matrix,spans,count=Content(archive,kind).selected_sheet(plan,rect,depth,text_columns)
            return [[_scalar(v) if v is not None else None for v in row] for row in matrix],spans,count
        if kind=='.docx':return _docx(archive,plan,rect)
        return _package(archive,plan,rect,kind)


def _fold(matrix,spans,depth,headers):
    anchors={}
    for r,c,h,w in spans:
        require(not r<depth<r+h,'HEADER_BODY_MERGE')
        for i in range(r,r+h):
            for j in range(c,c+w):anchors[i,j]=(r,c)
    def ref(row,col):return anchors.get((row,col),(row,col))
    def at(row,col):
        i,j=ref(row,col)
        return matrix[i][j]
    columns=[]
    for j in range(len(matrix[0])):
        parts=[]
        for i in range(depth):
            if i==0 or ref(i,j)!=ref(i-1,j):parts.append(at(i,j))
        columns.append(parts)
    require(any(v for path in columns for v in path),'MISSING_HEADERS')
    data=[dict(index=i,section='TBODY',values=matrix[i],
               rowHeaders=[at(i,j) for j in headers]) for i in range(depth,len(matrix))]
    return dict(columns=columns,data=data,spans=spans)


def inspect(data,kind,plan,*,text_columns=()):
    rect,depth=validate(kind,plan)
    digest=sha256(data).hexdigest()
    require(digest==plan.get('source_sha256',digest),'SOURCE_CHANGED')
    if kind=='.pdf':
        from pdf_table import extract
        cells,xs,ys=extract(data,plan)
        matrix=[[_scalar(v) for v in row] for row in cells]
        spans,count=[],0
    else:matrix,spans,count=_matrix(data,kind,plan,rect,depth,text_columns)
    table=_fold(matrix,spans,depth,plan.get('row_headers',[]))
    require(len(encode(table))<=2*MIB,'RESULT_TOO_LARGE')
    l,t,r,b=rect
    if kind in ('.xlsx','.ods'):locator=f"{plan['sheet']} {plan['range'].upper()}"
    elif kind=='.pdf':
        locator=(f"{plan['page']}쪽 표, {plan.get('dpi',120)}dpi, "
                 f"x {xs[0]}~{xs[-1]}, y {ys[0]}~{ys[-1]}")
    else:
        key={'.hwpx':'구역','.hwp':'구역','.pptx':'슬라이드','.odp':'슬라이드'}.get(kind)
        first=f"{key} {plan['part']}, " if key else ''
        if 'table' in plan:first+=f"표 {plan['table']}, "
        locator=f'{first}{t}~{b}행, {l}~{r}열'
    if count:locator+=f', 수식 저장값 {count}칸'
    if 'currency' in plan:locator+=', 통화 '+plan['currency']
    result=dict(table=table,locator=locator,local=dict(sha256=digest,first_row=t,
                format=kind[1:],formula_count=count))
    if kind=='.pdf':result.update(x=xs,y=ys)
    return result

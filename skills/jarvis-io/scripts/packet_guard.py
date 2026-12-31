"""Check the declared observations, fixed labels, links and allowed difference formulas."""
from __future__ import annotations

from contextlib import closing

from batch_records import A1,Problem,W,note_lines
from evidence import label,schema
from local_files import MIB,decode,encode,read_local,require
from package_io import Package,tag
from page_bridge import public_url
import study
import study_report
import study_templates
import source_groups

REL='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'


def unpack(data):
    """Recover only the typed source selectors and original measurement rows."""
    schema(data,('schema','title','overview','summary','sources','metrics'),('word_layout',))
    sources=data['sources']
    require(type(sources) is dict and 1<=len(sources)<=12 and type(data['metrics']) is list
            and 1<=len(data['metrics'])<=32,'CHECK_STUDY_SIZE')
    spec=dict(schema=data['schema'],title=data['title'],sources={},metrics=[])
    if data['overview'] is not None:spec['overview']=data['overview']
    if 'word_layout' in data:spec['word_layout']=data['word_layout']
    for key,src in sources.items():
        schema(src,('title','origin','accessed','url','sha256','layout'),('heading','table_group'))
        require(type(src['layout']) is list and len(src['layout'])<=3 and all(
            v in ('reference_footer','blank_corner','styled_header') for v in src['layout']),'BAD_LAYOUT_METADATA')
        spec['sources'][key]={k:v for k,v in src.items() if k not in ('layout','table_group')}
    observations={}
    for metric in data['metrics']:
        schema(metric,('id','title','series','unit','rows','note','absolute','rounding','independent'))
        rows=metric['rows']
        require(type(rows) is list and 1<=len(rows)<=128 and type(metric['id']) is str,'CHECK_STUDY_SIZE')
        observations[metric['id']]=rows
        params={k:metric[k] for k in ('id','title','series','unit','absolute','rounding')}
        params['subjects']=[row['subject'] for row in rows]
        if metric['note'] is not None:params['note']=metric['note']
        spec['metrics'].append(params)
    study.validate(spec,{k:public_url(s['url']) for k,s in sources.items()})
    source_groups.validate_copies(sources)
    return spec,observations


def replay(data):
    """Recompute from the recorded source cells. This is not a fresh web read."""
    spec,observations=unpack(data)
    sources=data['sources']
    witnesses={}
    def reading(v,s,subject,metric,used):
        if 'row' not in v:
            require(v in ({'status':'missing'},{'status':'ambiguous'}),'INCOMPLETE_MEASUREMENTS')
            return v
        r,c=v['row'],v['column']
        require(type(r) is int and type(c) is int and 1<=r<=250 and 1<=c<=32
                and (r,c) not in used,'BAD_SOURCE_POSITION')
        used.add((r,c))
        label(v['raw'],240,True)
        label(v['header'],120)
        label(v['row_label'],240,True)
        signature=(v['header'],v['raw'])
        require(witnesses.setdefault((s['page'],r,c),signature)==signature,'EVIDENCE_CHANGED')
        alias=subject['name'] if type(subject) is dict else subject
        h,key=(s['field'],alias) if s.get('axis','rows')=='rows' else (alias,s['field'])
        require(study.clean(v['header'])==study.clean(h)
                and study.clean(v['row_label'])==study.clean(key),'BAD_SOURCE_POSITION')
        source={k:v[k] for k in ('row','column','row_label','header','raw')}
        if type(subject) is dict and type(subject['after']) is list:
            path=study.alias_path(subject,'rows')
            require(type(v.get('preceding')) is list and r>len(path)
                    and [study.clean(label(x,240)) for x in v['preceding']]==path,'BAD_SOURCE_POSITION')
            source['preceding']=v['preceding']
        return study.observation(metric,s,source)

    def read_series(m):
        rows=observations[m['id']]
        columns=[]
        for j,s in enumerate(m['series']):
            group=[]
            used=set()
            previous=None
            for item in rows:
                values=item['readings']
                require(type(values) is list and len(values)==len(m['series']),'INCOMPLETE_MEASUREMENTS')
                v=values[j]
                def amount(value,context):
                    if 'sum_of' in s:
                        from study_sum import replay as sum_replay
                        return sum_replay(s,item['subject'],value,context['unit'],
                              lambda cell,key:reading(cell,s,key,{'unit':s['unit']},used))
                    subject=s.get('aliases',{}).get(item['subject'],item['subject'])
                    return reading(value,s,subject,context,used)
                if 'relative_to' not in s:
                    group.append(amount(v,m))
                    continue
                from study_ratio import calculate
                spec=s['relative_to']
                context={'unit':s['unit']}
                part=amount(v['part'],context)
                total=reading(v['total'],spec,spec['subject'],context,set())
                if 'sum_of' in s:
                    from study_sum import separate_total
                    separate_total(s,part,total)
                require(previous is None or total==previous,'DENOMINATOR_CHANGED')
                previous=total
                group.append(calculate(part,total,s['unit'],m['unit']))
            columns.append(group)
        return columns
    expected=study.assemble(spec,sources,read_series,lambda:None)
    require(encode(data)==encode(expected),'EVIDENCE_CHANGED')
    return expected


def prepared(root):
    try:
        data=replay(decode(read_local(root/'evidence.json',{'.json'},6*MIB+1)))
        require(study_report.render(data)==read_local(root/'report.html',{'.html'},16*MIB),'REPORT_CHANGED')
        plans,model,_=study_templates.prepare(data)
        for app,plan in plans.items():
            require(encode(plan)+b'\n'==read_local(root/(app+'.json'),{'.json'},MIB),'STUDY_PLAN_CHANGED')
        return model
    except (TypeError,KeyError,IndexError,AttributeError,OverflowError,ArithmeticError):
        raise ValueError('INVALID_EVIDENCE') from None


def expected_cells(model):
    def literal(text):return "'"+text if text.strip().startswith(('=','+','-','@',"'")) else text
    def entry(row,values):
        return {chr(65+j)+str(row):literal(v) for j,v in enumerate(values) if v}
    fixed={'A1':literal(model['title']),'A2':model['note']}
    formulas={}
    for block in model['groups']:
        n=block['start']
        fixed['A'+str(n)]=literal(block['title'])
        blanks=['']*(model['maxSeries']-len(block['labels']))
        fixed.update(entry(n+1,['항목',*block['labels'],*blanks,block.get('diff_label','첫 값 − 둘째 값'),'대조 결과']))
        for j,item in enumerate(block['rows'],n+2):
            fixed['A'+str(j)]=literal(item['subject'])
            if item['diff']:formulas[chr(66+model['maxSeries'])+str(j)]=f'B{j}-C{j}'
        if block['note']:fixed['A'+str(n+2+len(block['rows']))]=literal(block['note'])
    ref={'A1':'자료의 출처와 열람일',**entry(3,['번호','출처','원출처 구분','열람일','원문 링크'])}
    for i,values in enumerate(model['sources'],4):ref.update(entry(i,values))
    ref['A'+str(len(model['sources'])+5)]='표의 원문과 위치는 함께 생성한 report.html 또는 evidence.json에서 확인할 수 있습니다.'
    return fixed,formulas,ref


def book(p,model,plan):
    import read_cached as wb
    from grid_check import _extract
    fixed,formulas,ref=expected_cells(model)
    meta=p.xml('xl/workbook.xml')
    names=[s.get('name') for s in meta.iter(wb.X+'sheet') if s.get('state','visible')=='visible']
    require(names==['비교','출처'] and len(list(meta.iter(wb.X+'sheet')))==2 and
            not any(True for _ in meta.iter(wb.X+'definedName')),'STUDY_SHEETS_CHANGED')
    paths=wb.sheet_paths(p.zip,dict.fromkeys(names))
    shared=list(p.xml('xl/sharedStrings.xml').findall(wb.X+'si')) if 'xl/sharedStrings.xml' in p.paths else None
    for name,expected,fx,skip in (('비교',fixed,formulas,{i.position for i in plan.items}),('출처',ref,{},set())):
        found={}
        actual={}
        addresses=set()
        sheet=p.xml(paths[name])
        from batch_formula import expanded
        resolved=expanded(sheet)
        for cell in sheet.iter(wb.X+'c'):
            addr=cell.get('r')
            require(addr and A1.fullmatch(addr) and addr not in addresses,'AMBIGUOUS_CELL')
            addresses.add(addr)
            expr=cell.find(wb.X+'f')
            if expr is not None:
                if expr.attrib and addr not in resolved:raise Problem('STUDY_FORMULA_CHANGED',addr)
                actual[addr]=resolved.get(addr,expr.text)
            elif addr not in skip:
                value,kind,_=_extract(cell,shared)
                require(kind in ('text','empty'),'STUDY_LABELS_CHANGED')
                if kind=='text':found[addr]=value
        for seen,wanted,reason in ((actual,fx,'STUDY_FORMULA_CHANGED'),(found,expected,'STUDY_LABELS_CHANGED')):
            if seen==wanted:continue
            for addr in sorted(seen.keys()|wanted.keys(),key=lambda a:wb.coordinates(a)[::-1]):
                if addr not in seen or addr not in wanted or seen[addr]!=wanted[addr]:
                    raise Problem(reason,addr if name=='비교' else '출처!'+addr)


def citations(p,model,plan):
    sources=model['sources']
    rels={}
    for rel in p.xml('word/_rels/document.xml.rels'):
        if rel.get('TargetMode','').lower()=='external':
            require(rel.get('Type','').endswith('/hyperlink') and rel.get('Id') not in rels,'STUDY_LINK_CHANGED')
            rels[rel.get('Id')]=public_url(rel.get('Target'))
    body=p.xml('word/document.xml').find(W+'body')
    require(body is not None and not any(tag(t) in ('fldChar','fldSimple','instrText','object','altChunk',
        'del','ins','txbxContent','sdt','vanish','webHidden','drawing') for t in body.iter()),'SIMPLE_BODY_REQUIRED')
    n=sum(type(v.position) is int for v in plan.items)
    rest=body.findall(W+'p')[n:]
    text=lambda p:''.join(t.text or '' for t in p.iter(W+'t'))
    if plan.word_cells:
        expected=model['word_tables']
        body_items=list(body)
        require(len(body_items)>=len(expected),'WORD_LAYOUT_CHANGED')
        for spec,item in zip(expected,body_items):
            if 'style' in spec:
                require(item.tag==W+'p','WORD_LAYOUT_CHANGED')
                continue
            require(item.tag==W+'tbl','WORD_LAYOUT_CHANGED')
            rows=item.findall(W+'tr')
            require(len(rows)==spec['rows'] and
                    all(len(row.findall(W+'tc'))==len(spec['headers']) for row in rows),
                    'WORD_TABLE_DIMENSIONS_CHANGED')
            for col,(head,val) in enumerate(zip(rows[0].findall(W+'tc'),spec['headers']),1):
                if text(head)!=val:raise Problem('STUDY_LABELS_CHANGED',f"T{spec['table']}R1C{col}")
        require(not any(e.tag==W+'tbl' for e in body_items[len(expected):]),'WORD_LAYOUT_CHANGED')
    require(len(rest)==len(sources)+1 and text(rest[0])=='원문과 열람일','STUDY_LABELS_CHANGED')
    require(len(list(body.iter(W+'hyperlink')))==len(sources)
            and set(rels.values())=={s[4] for s in sources},'STUDY_LINK_CHANGED')
    for pos,(p,(num,title,origin,date,url)) in enumerate(zip(rest[1:],sources),n+2):
        links=list(p.iter(W+'hyperlink'))
        if len(links)!=1 or rels.get(links[0].get(REL))!=url or text(links[0])!=title:
            raise Problem('STUDY_LINK_CHANGED',pos)
        if text(p)!=num+'  '+title+'  '+origin+', '+date:raise Problem('STUDY_LABELS_CHANGED',pos)


def validate(model,plan,raw):
    if plan.app=='notepad':
        require(len(note_lines(raw))==len(plan.items),'STUDY_LINES_CHANGED')
        return
    with closing(Package(raw)) as p:
        if plan.app=='excel':book(p,model,plan)
        else:citations(p,model,plan)

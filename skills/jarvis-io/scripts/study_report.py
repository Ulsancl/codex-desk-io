"""A deterministic, script-free comparison with source coordinates and checked replay."""
from __future__ import annotations
from decimal import Decimal
from tempfile import TemporaryDirectory
from hashlib import sha256
from html import escape
import os
from pathlib import Path

from batch_store import publish
from local_files import MIB,checked_path,decode,encode,read_local,require

TITLES={'exact':'값 일치','one_origin':'같은 출처의 값 일치','rounding':'표시 정밀도 확인',
        'different':'값 차이','different_basis':'기준 다름','ambiguous':'중복 항목',
        'invalid':'표기 확인','missing':'자료 없음'}
STYLE="""
*{box-sizing:border-box}body{margin:0;color:#172e40;background:#edf3f4;line-height:1.65;
font-family:system-ui,"Malgun Gothic",sans-serif;font-variant-numeric:tabular-nums;word-break:keep-all}
main{max-width:1150px;background:white;margin:auto;padding:38px clamp(18px,4.5vw,58px)}
header{padding-top:14px;border-top:6px solid #076557}h1{font-size:clamp(25px,4.5vw,39px)}
h1,h2{line-height:1.38;letter-spacing:-.035em;margin:14px 0;break-after:avoid}
h2{font-size:22px;margin-top:32px}small,.note,summary{font-size:14px;color:#415965}
small{display:block;font-weight:400}a{color:#075e54;overflow-wrap:anywhere}
table{border-collapse:collapse;width:100%;font-size:15px;min-width:570px}th,td{padding:13px;text-align:start;
vertical-align:top;border-bottom:1px solid #d5e2e7;overflow-wrap:anywhere}thead{background:#173449;color:white}
thead small{color:#c6dbe8}thead th{font-weight:600}tbody th{min-width:108px}
tr:nth-child(even){background:#f3f7f8}td.number{text-align:right;min-width:135px}
.num{font-weight:650}td.finding{min-width:130px}td.need{color:#844916}td.match{color:#006246}
.links{display:flex;gap:1rem;flex-wrap:wrap}.scroll{overflow:auto}li{margin:8px 0}details{margin-top:8px}
summary{cursor:pointer;text-decoration:underline}header p{font-size:18px}footer{margin-top:26px;border-top:1px solid #b8c9d3}
@media print{main{padding:0}body{background:white}table{min-width:0;font-size:9pt}tr{break-inside:avoid}
th,td{padding:5px}td.number,td.finding,tbody th{min-width:0}.links{display:none}.scroll{overflow:visible}}
"""


def _number(value):
    n=Decimal(value)
    if not n:return '0'
    if not -6<=n.adjusted()<=14:
        short=format(n,'.7g')
        return ('≈ ' if Decimal(short)!=n else '')+short
    text=format(n,',.'+str(max(2,min(10,5-n.adjusted())))+'f').rstrip('0').rstrip('.')
    return ('≈ ' if Decimal(text.replace(',',''))!=n else '')+text


def series_label(s,m,sources):
    if 'label' in s:return s['label']
    if 'sum_of' in s:return '합계로 계산' if 'relative_to' in s else '항목 합계'
    if 'relative_to' in s:return '원문으로 계산'
    if any('relative_to' in v for v in m['series']):return '원문 표기'
    if any('sum_of' in v for v in m['series']):return '원문 표기'
    if len({v['basis'] for v in m['series']})>1:return s['basis']
    if len({v['unit'] for v in m['series']})>1:
        return s['unit']+(' 환산' if s['unit']!=m['unit'] else ' 표기')
    if sum(1 for v in m['series'] if v['page']==s['page'])>1:return s['field']
    return sources[s['page']]['title']


def describe(meta):
    c=meta['counts']
    groups=[(n,description) for n,description in (
        (c['exact'],'서로 다른 출처에서 일치'),(c['one_origin'],'같은 출처에서 일치'),
        (c['rounding'],'표시 정밀도 확인'),(c['different'],'값 차이'),(c['different_basis'],'기준 다름'),
        (c['missing']+c['invalid']+c['ambiguous'],'미확인')) if n]
    return f"표 {meta['sources']}개에서 {meta['metrics']}개 지표를 대조했다. "+', '.join(
        label+' '+str(n)+'건' for n,label in groups)+'.'


def attribution(series,ids):
    base=f'[{ids.index(series["page"])+1}]'
    if 'relative_to' in series:
        base+=f' ÷ [{ids.index(series["relative_to"]["page"])+1}]'
    return base


def _terms(reading,series):
    chosen=reading['contributors']
    excluded=len(reading['terms'])-chosen
    title=f'합산 대상 {chosen}개'
    if excluded:title+=f' · 제외 {excluded}개'
    lines=[]
    for term in reading['terms']:
        value=term['reading']
        role='포함' if term['included'] else '제외'
        part=role+' · '+escape(term['name'])
        if 'row' in value:
            part+=' ('+str(value['row'])+'행 '+str(value['column'])+'열)'
            part+=' · '+(escape(value['raw']) or '빈칸')+' '+escape(series['unit'])
            if value.get('preceding'):
                part+=' · 앞선 행 '+escape(' → '.join(value['preceding']))
        else:part+=' · '+TITLES[value['status']]
        lines.append('<small>'+part+'</small>')
    return '<details><summary>'+title+'</summary>'+''.join(lines)+'</details>'


def _cell(reading,series,ids):
    number=_number(reading['value']) if reading['status']=='ok' else TITLES[reading['status']]
    cell='<td class="number"><span class="num">'+number+'</span>'
    if 'terms' in reading:cell+=_terms(reading,series)
    if 'part' in reading:
        detail=[]
        for role,key,src in [('분자','part',series),('분모','total',series['relative_to'])]:
            value=reading[key]
            caption=role+f' [{ids.index(src["page"])+1}] '
            if 'terms' in value:
                shown=_number(value['value'])+' '+escape(src['unit']) if value['status']=='ok' else TITLES[value['status']]
                cell+='<small>'+caption+shown+'</small>'+_terms(value,src)
                continue
            if 'row' not in value:
                cell+='<small>'+caption+TITLES[value['status']]+'</small>'
                continue
            cell+='<small>'+caption+(escape(value['raw']) or '빈칸')+' '+escape(src['unit'])+'</small>'
            detail.append('<small>'+caption+f'본문 {value["row"]}행 {value["column"]}열 · '+
                          escape(value['row_label'])+' / '+escape(value['header'])+'</small>')
        if detail:cell+='<details><summary>계산에 쓴 위치</summary>'+''.join(detail)+'</details>'
        if 'detail' in reading:
            why='분모가 양수가 아님' if reading['detail']=='TOTAL_NOT_POSITIVE' else '부분이 허용 범위를 벗어남'
            cell+='<small>'+why+'</small>'
    if 'row' in reading:
        source=escape(reading['raw']) or '빈칸'
        place=f"본문 {reading['row']}행 {reading['column']}열"
        cell+=f'<small>원문 {source}</small><small>{place}</small>'
        cell+=('<details><summary>머리글과 원래 단위</summary><small>'+
               escape(reading['row_label'])+' / '+escape(reading['header'])+
               ' ('+escape(series['unit'])+')</small></details>')
    return cell+'</td>'


def render(data):
    meta=data['summary']
    ids=list(data['sources'])
    blocks=['<!doctype html><html lang="ko"><head><meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width,initial-scale=1">',
            '''<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">''',
            '<meta name="referrer" content="no-referrer"><title>'+escape(data['title'])+'</title>',
            '<style>'+STYLE+'</style></head><body><main><header>',
            '<small>JARVIS IO &nbsp; / &nbsp; 공개 자료 비교</small><h1>'+escape(data['title'])+'</h1>',
            ('<p>'+escape(data['overview'])+'</p>' if data.get('overview') else ''),
            '<p>'+escape(describe(meta))+'</p></header>',
            '<nav class="links" aria-label="지표 목록">']
    for m in data['metrics']:
        blocks.append('<a href="#m-'+m['id']+'">'+escape(m['title'])+'</a>')
    blocks.append('<a href="#sources">출처와 해석</a></nav>')
    for metric in data['metrics']:
        blocks.append('<section id="m-'+metric['id']+'"><h2>'+escape(metric['title'])+
                      ' ('+escape(metric['unit'])+')</h2>')
        if metric.get('note'):blocks.append('<p>'+escape(metric['note'])+'</p>')
        if metric['absolute']:blocks.append('<p class="note">방향을 나타내는 부호는 원문에 남기고 절댓값을 비교했습니다.</p>')
        blocks.append('<div class="scroll" tabindex="0"><table><thead><tr><th scope="col">항목</th>')
        for s in metric['series']:
            title=escape(series_label(s,metric,data['sources']))
            blocks.append(f'<th scope="col">{attribution(s,ids)} {title}<small>'+escape(s['basis'])+'</small></th>')
        blocks.append('<th scope="col">대조 결과</th></tr></thead><tbody>')
        for row in metric['rows']:
            blocks.append('<tr><th scope="row">'+escape(row['subject'])+'</th>')
            blocks.extend(_cell(o,s,ids) for o,s in zip(row['readings'],metric['series']))
            css='match' if row['status']=='exact' else 'need'
            blocks.append('<td class="finding '+css+'">'+TITLES[row['status']])
            if 'spread' in row:blocks.append('<small>최대 차이 '+_number(row['spread'])+'</small>')
            blocks.append('</td></tr>')
        blocks.append('</tbody></table></div></section>')
    blocks.append('<footer id="sources"><h2>출처와 해석</h2><ol>')
    for src in data['sources'].values():
        blocks.append('<li><a target="_blank" rel="noreferrer noopener" href="'+escape(src['url'],quote=True)+'">'+
                      escape(src['title'])+'</a> &nbsp; '+escape(src['origin'])+
                      '<small>열람일 '+src['accessed']+' &nbsp; 표 검증값 앞 12자리 '+src['sha256'][:12]+'</small></li>')
    blocks.append('</ol><p>같은 출처, 같은 주소 또는 동일한 표를 공유하면 하나의 근거로 묶었습니다. '
                  '행 번호는 머리글을 제외한 본문을 기준으로 하며 열은 왼쪽부터 1로 셉니다.</p>')
    if any('table_group' in s for s in data['sources'].values()):
        blocks.append('<p>행과 열의 순서나 공백만 다른 표는 보수적으로 같은 근거로 분류했습니다. '
                      '원래 표와 입력 위치는 그대로 보존했습니다.</p>')
    if any('sum_of' in s for m in data['metrics'] for s in m['series']):
        blocks.append('<p>합계 옆의 합산 대상을 펼치면 포함하거나 제외한 항목을 볼 수 있습니다. '
                      '총량과 세부 항목의 관계는 조사 계획에서 지정합니다. 선택한 값이 빠지면 0으로 대체하지 않습니다.</p>')
    if any('relative_to' in s for m in data['metrics'] for s in m['series']):
        blocks.append('<p>비율은 분자와 분모의 단위를 맞춘 뒤 나누어 계산했습니다. 백분율은 그 값에 100을 곱합니다. '
                      '분모를 공유하는 두 값은 별개의 근거로 세지 않습니다. 표시 범위는 분자와 분모의 끝자리에서 각각 계산합니다.</p>')
    if any(m['rounding'] for m in data['metrics']):
        blocks.append('<p>‘표시 정밀도 확인’은 마지막 표시 자리의 절반만큼 양쪽으로 넓혔을 때 값의 범위가 겹친다는 뜻입니다. '
                  '통계적 신뢰구간이나 두 값이 같다는 증거로 해석하지 마세요. 끝자리가 0인 정수는 실제 반올림 단위가 더 클 수 있습니다.</p>')
    blocks.append('<p class="note">≈ 기호는 보고서 표시를 위해 수치를 줄여 썼음을 나타냅니다. 자세한 값과 비교 근거는 같은 폴더의 evidence.json에 있습니다.</p></footer></main></body></html>')
    return ''.join(blocks).encode('utf8')


def write(data,goal,ctx,step):
    step('compose')
    ctx.check()
    target=ctx.journal.root/('study-'+goal.key)
    existing=ctx.resume and os.path.lexists(target)
    held=getattr(ctx,'held_templates',None)
    if held is not None:
        require(not ctx.resume and goal.key=='draft' and callable(getattr(ctx,'stage_report',None)),
                'REVIEW_INCOMPLETE_ANALYSIS')
    sealed=goal.key in ctx.journal.published
    if sealed:require(existing,'MISSING_VERIFIED_OUTPUT')
    if existing or held is not None and os.path.lexists(target):checked_path(target,directory=True)
    else:checked_path(target,directory=True,destination=True)
    assets={'evidence.json':encode(data)+b'\n','report.html':render(data)}
    completed=existing and os.path.lexists(target/'verified.json')
    require(not existing or completed,'MISSING_VERIFIED_OUTPUT')
    sizes={}
    if goal.spec.get('prepare_documents'):
        import study_templates as docs
        plans,model,lines=docs.prepare(data)
        sizes={k:len(plan['items']) for k,plan in plans.items()}
        for k,plan in plans.items():assets[k+'.json']=encode(plan)+b'\n'
        if completed:
            manifest=decode(read_local(target/'verified.json',{'.json'},8192))
            require(type(manifest) is dict,'STUDY_CHANGED')
            for filename in docs.TEMPLATES:
                path=target/filename
                require(os.path.lexists(path),'MISSING_VERIFIED_OUTPUT')
                payload=read_local(path,{path.suffix},16*MIB)
                require(sha256(payload).hexdigest()==manifest.get(filename),'STUDY_CHANGED')
                assets[filename]=payload
            docs.verify(plans,assets)
        elif held is not None:
            import packet_guard
            require(set(held)==set(docs.TEMPLATES),'ANALYSIS_PAYLOAD_CHANGED')
            assets.update(held)
            docs.verify(plans,assets)
            for request in plans.values():
                plan=docs.Plan.parse(request)
                packet_guard.validate(model,plan,assets['template'+plan.ext])
        else:
            assets.update(docs.build(plans,model,lines,ctx.check,pending=getattr(ctx,'pending_sheet',None)))
    require(sum(map(len,assets.values()))<=20*MIB,'REDUCE_STUDY')
    proof={key:sha256(value).hexdigest() for key,value in assets.items()}
    assets['verified.json']=encode(proof)+b'\n'
    if not existing and getattr(ctx,'stage_report',None):
        ctx.stage_report(target,assets)
    elif not existing:
        # Publish all linked outputs together. A stopped builder must never
        # expose half an input set as a completed result.
        with TemporaryDirectory(prefix='.compose-',dir=ctx.journal.root) as tmp:
            stage=Path(tmp)/'ready'
            stage.mkdir(mode=0o700)
            for filename,raw in assets.items():
                ctx.check()
                file=stage/filename
                publish(file,raw)
                require(read_local(file,{file.suffix},20*MIB)==raw,'STUDY_CHANGED')
            ctx.check()
            checked_path(target,directory=True,destination=True)
            os.rename(stage,target)
    step('reopen')
    initial=checked_path(target,directory=True).stat()
    for filename,raw in assets.items():
        ctx.check()
        path=target/filename
        require(os.path.samestat(initial,checked_path(target,directory=True).stat()),'OUTPUT_CHANGED')
        require(os.path.lexists(path),'MISSING_VERIFIED_OUTPUT')
        require(read_local(path,{path.suffix},20*MIB)==raw,'STUDY_CHANGED')
    return dict(verified=True,reused=existing,prepared=sizes,outputs=[target.name+'/'+k for k in assets])

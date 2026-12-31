"""Describe first-seen public tables. Interpret them offline against the exact reviewed capture."""
from __future__ import annotations
import argparse
from html import escape
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from batch_records import digest
from batch_store import publish
from evidence import as_date,schema
from local_files import MIB,checked_path,decode,encode,read_local,require,safe_error
from run_state import Progress,exclusive
import study
import study_report
import source_groups
import study_index

FOLDER='catalog'
MAX_REPORT=32*MIB


def packed(data):return encode(data)+b'\n'


def inventory(session):
    """Only describe data returned for the exact selected addresses and table indices."""
    title=session.job.plan['title']
    fields={}
    sources={}
    for i,record in enumerate(session.records,1):
        for j,entry in enumerate(record['pages'],1):
            key=entry['key']
            page=session.pages[key]
            original=session.job.plan['sources'][key]
            src=original|dict(accessed=session.times[key],sha256=entry['table'])
            if page['heading']:src['heading']=page['heading']
            sources[key]=src
            fields[key]=dict(table=entry['index'],rows=entry['rows'],columns=entry['columns'],
                             headers=page['table']['headers'],layout=page.get('layout',[]),
                             file=f'tables-{i:02}/page-{j}.json',sha256=entry['sha256'],captured=record['captured'])
    keys=list(session.job.plan['sources'])
    return dict(schema=1,title=title,sources={k:sources[k] for k in keys},tables={k:fields[k] for k in keys})


def render(meta,pages):
    h=escape(meta['title'])
    out=['<!doctype html><html lang="ko"><head><meta charset="utf-8">',
         '<meta name="viewport" content="width=device-width,initial-scale=1">',
         '''<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">''',
         '<meta name="referrer" content="no-referrer"><title>'+h+'</title><style>'+study_report.STYLE,
         'td{min-width:120px;max-width:400px}.scroll{max-height:70vh}.scroll th{position:sticky;top:0;background:#173449}'+
         '.scroll td:first-child{min-width:55px;color:#546b75}.scroll tbody th{background:none}'+
         '@media print{.scroll{max-height:none}.scroll th{position:static}td{min-width:0}}',
         '</style></head><body><main><header><small>JARVIS IO &nbsp; / &nbsp; 원표 확인</small><h1>'+h+'</h1>',
         f'<p>선택한 표 {len(pages)}개에서 행과 열의 배치, 측정 단위와 비교 기준을 확인하세요. ',
         '왼쪽 번호는 머리글을 제외한 표의 행입니다. 빈칸은 그대로 남겼습니다.</p></header>',
         '<nav class="links" aria-label="자료 목록">']
    for key,src in meta['sources'].items():
        out.append('<a href="#s-'+key+'">'+escape(src['title'])+'</a>')
    out.append('</nav>')
    for key,src in meta['sources'].items():
        ref=meta['tables'][key]
        out.append('<section id="s-'+key+'"><h2>'+escape(src['title'])+'</h2>')
        if 'heading' in src:out.append('<p>'+escape(src['heading'])+'</p>')
        out.append('<p><a href="'+escape(src['url'],quote=True)+'" target="_blank" rel="noreferrer noopener">'+
                   escape(src['origin'])+' 원문</a> &nbsp; <code>'+key+'</code> &nbsp; '+
                   f'표 {ref["table"]}번 · 본문 {ref["rows"]}행 {ref["columns"]}열</p>')
        out.append('<small>수집 시각 '+escape(ref['captured'])+' &nbsp; 표 검증값 앞 12자리 '+src['sha256'][:12]+'</small>')
        if ref['layout']:
            flags={'reference_footer':'표 아래의 출처 링크 제외','blank_corner':'비어 있던 첫 머리글을 [row]로 표시',
                   'styled_header':'표의 첫 줄을 서식으로 식별'}
            out.append('<p class="note">'+escape(', '.join(flags[k] for k in ref['layout']))+'</p>')
        out.append('<div class="scroll" tabindex="0" role="region" aria-label="'+escape(src['title'],quote=True)+'">'+
                   '<table><thead><tr><th scope="col">행</th>')
        out.extend('<th scope="col">'+escape(v)+'</th>' for v in ref['headers'])
        out.append('</tr></thead><tbody>')
        for n,row in enumerate(pages[key]['table']['rows'],1):
            out.append(f'<tr><td>{n}</td>')
            out.extend('<td>'+escape(v)+'</td>' for v in row)
            out.append('</tr>')
        out.append('</tbody></table></div></section>')
    out.append('<footer><p>측정 단위와 자료의 기준은 원문에서 확인하세요. 동일 자료를 인용하는 기관이나 같은 표는 독립된 근거로 셀 수 없습니다.</p></footer></main></body></html>')
    return ''.join(out).encode('utf8')


def write(session):
    session.check()
    data=inventory(session)
    assets={'inventory.json':packed(data),'tables.html':render(data,session.pages)}
    require(len(assets['tables.html'])<=MAX_REPORT,'REDUCE_RESEARCH')
    assets['verified.json']=packed({n:digest(v) for n,v in assets.items()})
    target=session.root/FOLDER
    if not os.path.lexists(target):
        require(not session.done and not session.verify,'MISSING_VERIFIED_OUTPUT')
        with TemporaryDirectory(prefix='.compose-',dir=session.root) as folder:
            stage=Path(folder)/'ready'
            stage.mkdir(mode=0o700)
            for k,v in assets.items():
                session.check()
                publish(stage/k,v)
            session.check()
            os.rename(stage,checked_path(target,directory=True,destination=True))
    identity=checked_path(target,directory=True).stat()
    for k,v in assets.items():
        session.check()
        require(os.path.samestat(identity,checked_path(target,directory=True).stat()),'OUTPUT_CHANGED')
        require(read_local(target/k,{Path(k).suffix},MAX_REPORT)==v,'CATALOG_CHANGED')
    return data


def selected(questions,meta,*,study_receipt=None):
    schema(questions,('schema','title','evidence','metrics'),('overview','word_layout','prepare_documents',
                                                          'require_agreement','minimum_sources','capture_kind',
                                                          'captured_since'))
    source_groups.minimum(questions)
    require(type(questions['schema']) is int and questions['schema']==1 and
            type(questions['metrics']) is list and 1<=len(questions['metrics'])<=32,'CHECK_QUESTIONS')
    catalog=study_receipt is None
    require(questions.get('capture_kind','catalog')==('catalog' if catalog else 'study'),'CHECK_CAPTURE_KIND')
    require(questions['evidence']==study_index.binding(meta,study_receipt,catalog),
            'WRONG_CATALOG' if catalog else 'WRONG_STUDY_CAPTURE')
    require(all(type(questions.get(k,False)) is bool for k in
                ('prepare_documents','require_agreement')),'CHECK_RESEARCH_OPTIONS')
    used=set()
    for m in questions['metrics']:
        require(type(m) is dict and type(m.get('series')) is list and 2<=len(m['series'])<=8,'CHECK_SERIES_COUNT')
        for s in m['series']:
            require(type(s) is dict and type(s.get('page')) is str and s['page'] in meta['sources'],'UNKNOWN_PAGE')
            used.add(s['page'])
            if 'relative_to' in s:
                ref=s['relative_to']
                require(type(ref) is dict and type(ref.get('page')) is str and
                        ref['page'] in meta['sources'],'UNKNOWN_PAGE')
                used.add(ref['page'])
    plan={k:v for k,v in questions.items() if k in ('schema','title','metrics','overview','word_layout')}
    plan['sources']={k:v for k,v in meta['sources'].items() if k in used}
    study.validate(plan,{k:v['url'] for k,v in plan['sources'].items()})
    if 'captured_since' in questions:
        since=as_date(questions['captured_since'])
        require(all(v['accessed']>=since for v in plan['sources'].values()),'CAPTURE_TOO_OLD')
    return plan


def analyze(args,cancelled=None):
    import research,analysis_delivery
    t0=time.perf_counter()
    require(args.mode in research.ANALYSES and args.capture and args.questions and args.reviewed is None,'CHECK_ANALYSIS_FIELDS')
    check_only=args.mode=='verify-analysis'
    capture=checked_path(args.capture,directory=True)
    new=args.mode=='analyze'
    out=checked_path(args.out,directory=True,destination=new)
    questions_file=checked_path(args.questions)
    require(not capture.is_relative_to(out) and not out.is_relative_to(capture)
            and not questions_file.is_relative_to(out) and not Path(args.request).absolute().is_relative_to(out),
            'SEPARATE_RESEARCH_FOLDER')
    original=read_local(questions_file,{'.json'},MIB)
    questions=decode(original)
    source=argparse.Namespace(**(vars(args)|dict(mode='verify',out=str(capture),capture=None,questions=None)))
    job=research.Request(source)
    require(type(questions) is dict and questions.get('capture_kind','catalog')==
            ('catalog' if job.catalog else 'study'),'CHECK_CAPTURE_KIND')
    with exclusive(capture,True) as root,Progress(len(job.items)+4,show=not args.headless and not check_only,
                                              timeout=args.timeout,cancelled=cancelled) as progress:
        session=research.Session(job,root,progress)
        coverage=None
        try:
            info=session.run()
            require(info['status']=='verified',info.get('reason','UNVERIFIED_CAPTURE'))
            meta=inventory(session)
            plan=selected(questions,meta,study_receipt=None if job.catalog else info['receipt'])
            keys=list(plan['sources'])
            session.step('compare')
            data=study.analyze(plan,{k:session.pages[k] for k in keys},session.check)
            coverage=source_groups.summarize(data,stage='tables',required=source_groups.minimum(questions))
            source_groups.enforce(coverage)
            if questions.get('require_agreement'):require(data['summary']['review']==0,'REVIEW_REQUIRED')
            require(read_local(questions_file,{'.json'},MIB)==original,'QUESTIONS_CHANGED')
            with exclusive(out,not new) as folder:
                marker=folder.stat()
                def check():
                    session.check()
                    require(os.path.samestat(marker,checked_path(folder,directory=True).stat()),'OUTPUT_CHANGED')
                    require(read_local(questions_file,{'.json'},MIB)==original,'QUESTIONS_CHANGED')
                check()
                scope=(job.job,info['receipt'],str(questions_file),digest(original),digest(packed(data)))
                delivery=analysis_delivery.Delivery(folder,args.mode,scope,check,
                                                    boundary=getattr(args,'analysis_boundary',None))
                check_only=delivery.finished
                def step(name):session.step('review_report' if name=='compose' and delivery.reused else name)
                built=delivery.build(data,questions.get('prepare_documents',False),step)
                session.recheck_files()
                require(session.report()['receipt']==info['receipt'],'CAPTURE_CHANGED')
                session.clock.mark('verify_receipt' if check_only else 'publish')
                def confirm():
                    session.recheck_files()
                    study_index.confirm(session,info)
                if job.catalog:
                    fields=dict(schema=1,catalog=info['evidence'],questions=digest(original),capture=info['receipt'])
                else:
                    fields=dict(schema=2,source_study=info['evidence'],index=questions['evidence'],
                                questions=digest(original),capture=info['receipt'])
                receipt,proof=delivery.commit(fields,confirm)
            result=dict(status='verified',verified=True,receipt=digest(receipt),report=research.STUDY,
                        evidence=digest(packed(data)),study_sha256=digest(proof),prepared=built['prepared'],summary=data['summary'],
                        sources_used=keys,skipped=len(job.items)-len(keys),capture_kind='catalog' if job.catalog else 'study',
                        source_receipt=info['receipt'],captured_dates=study_index.dates(meta,keys),
                        reused_report=delivery.kept>=2,reused_templates=delivery.reused_templates,
                        existing_files=delivery.kept,report_files=len(delivery.files),
                        recovery_point=delivery.point if args.mode=='resume-analysis' else None)
            progress.done=progress.total
            progress.stage='complete'
        except Exception as exc:
            progress.stage='blocked'
            result=dict(status='stopped',reason=progress.reason or safe_error(exc),automatic_retry=False)
    return result|session.clock.result()|dict(opens_browser=False,opens_app=False,coverage=coverage,read_only=check_only,reused=session.reused,
                       collected=0,ms=round((time.perf_counter()-t0)*1000,2))

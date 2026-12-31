"""Capture approved Chrome tables in a bounded study. Re-read all evidence before using it."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from datetime import datetime
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
from urllib.parse import urlsplit

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent/'windows/scripts')]

import chrome_link
import study
import study_report
import source_groups
from batch_records import digest
from batch_store import publish
from evidence import label,schema
from local_files import MIB,checked_path,decode,encode,read_local,require,safe_error
from page_bridge import page_data,public_url
from run_state import Progress,exclusive
from phase_clock import Phases

MODES=('plan','collect','resume','verify')
ANALYSES=('analyze','verify-analysis','resume-analysis')
COMMANDS=MODES+ANALYSES+('index',)
HEADER='scope.json'
FINAL='complete.json'
STUDY='study-research'
PROOF='capture.json'
HEX=re.compile('[a-f0-9]{64}')
CAPTURE_ADVICE={
    'TABLE_OVERVIEW':'이 페이지에 표가 있지만 현재 표시되지 않습니다. 공개 표가 실제로 보이는지 확인하세요.',
    'TABLE_POSITION':'보이는 표의 순서가 요청과 다릅니다. 주소와 표 번호를 확인하세요.',
    'TABLE_MISSING':'요청한 표가 나타나지 않았습니다. 페이지의 공개 표 구성을 확인하세요.',
    'PAGE_TIMEOUT':'선택한 페이지가 제시간에 준비되지 않았습니다. 수집 결과와 보류된 페이지를 구분하세요.',
    'SITE_PERMISSION_REQUIRED':'접근 권한을 확인하지 못한 사이트가 있습니다. 승인 범위를 확인하세요.',
    'TAB_CHANGED':'작업용 탭이 선택되거나 다른 곳으로 이동했습니다. 사용자가 선택한 탭은 닫지 않습니다.',
    'TAB_GUARD_UNAVAILABLE':'작업용 탭의 전환을 확인할 수 없어 열기 전에 중단했습니다.',
    'EXTENSION_FILES_DIFFER':'Chrome 확장의 등록 범위와 파일 조합을 확인하세요. 업데이트 중이라면 먼저 완료하거나 이전 버전으로 복원하세요.',
    'TAB_CLEANUP_UNCONFIRMED':'작업용 탭이 닫혔는지 확인할 수 없습니다. 자료를 완료로 처리하지 않습니다.',
    'DOCUMENT_CHANGED':'같은 주소의 문서가 바뀌었습니다. 앞선 판독과 섞지 않고 중단했습니다.',
    'DOCUMENT_UNAVAILABLE':'브라우저에서 대상 문서를 식별할 수 없습니다.',
    'CHROME_WORKER_DISCONNECTED':'확장과의 연결이 끊겼습니다. 저장된 묶음과 현재 확장 상태를 먼저 확인하세요.',
}


def group(selections,maximum,*,by_page=False):
    """Retain request order in the evidence. Group repeated URLs when possible."""
    buckets={}
    for item in selections:buckets.setdefault(item['url'],[]).append(item)
    groups=[]
    current=[]
    for bucket in buckets.values():
        require(len(bucket)<=maximum,'KEEP_URL_TOGETHER')
        if current and (by_page or len(bucket)+len(current)>maximum):
            groups.append(current)
            current=[]
        current.extend(bucket)
    if current:groups.append(current)
    return groups


def stamp():
    return datetime.now().astimezone().isoformat(timespec='milliseconds')


def parsed(value):
    require(type(value) is str and len(value)<=38,'CAPTURE_TIME_INVALID')
    try:dt=datetime.fromisoformat(value)
    except ValueError:raise ValueError('CAPTURE_TIME_INVALID') from None
    require(dt.tzinfo is not None and dt.isoformat(timespec='milliseconds')==value,'CAPTURE_TIME_INVALID')
    return dt


def freshness(first,last,window_s):
    elapsed=(parsed(last)-parsed(first)).total_seconds()
    require(0<=elapsed<=window_s,'CAPTURE_WINDOW_EXPIRED')


def with_dates(plan,dates):
    return plan|dict(sources={k:src|dict(accessed=dates[k]) for k,src in plan['sources'].items()})


def packed(value):return encode(value)+b'\n'


class Request:
    def __init__(self,args):
        self.args=args
        self.path=checked_path(args.request)
        self.raw=read_local(self.path,{'.json'},MIB)
        data=decode(self.raw)
        schema(data,('schema','tables'),('study','catalog','max_tables','window_minutes','prepare_documents',
                                      'require_agreement','minimum_sources','by_page'))
        self.minimum=source_groups.minimum(data)
        self.catalog='catalog' in data
        require(self.catalog!=('study' in data),'SELECT_CAPTURE_KIND')
        require(type(data['schema']) is int and data['schema']==1 and args.mode in MODES,'CHECK_RESEARCH')
        self.prepare=data.get('prepare_documents',False)
        self.strict=data.get('require_agreement',False)
        minutes=data.get('window_minutes',15)
        maximum=data.get('max_tables',3)
        require(type(self.prepare) is bool and type(self.strict) is bool and type(minutes) is int and 1<=minutes<=90
                and type(maximum) is int and 1<=maximum<=3 and type(args.timeout) is int
                and 15<=args.timeout<=300,'CHECK_RESEARCH_OPTIONS')
        self.window=minutes*60
        self.plan=data['catalog' if self.catalog else 'study']
        if self.catalog:
            schema(self.plan,('title','sources'))
            label(self.plan['title'],140)
            require(not self.prepare and not self.strict,'CATALOG_ONLY')
        tables=data['tables']
        require(type(self.plan) is dict and type(self.plan.get('sources')) is dict and type(tables) is dict
                and tables.keys()==self.plan['sources'].keys() and 1<=len(tables)<=12,'BIND_STUDY_PAGES')
        sources=self.plan['sources']
        require(all(type(x) is dict and x.get('accessed')=='capture' for x in sources.values()),
                'USE_CAPTURE_DATE')
        urls={k:public_url(x.get('url')) for k,x in sources.items()}
        bound=with_dates(self.plan,dict.fromkeys(sources,stamp()[:10]))
        if self.catalog:study.validate_sources(bound['sources'],urls)
        else:study.validate(bound,urls)
        self.items=[dict(key=k,url=u,index=tables[k]) for k,u in urls.items()]
        require(all(type(i['index']) is int and 1<=i['index']<=30 for i in self.items),'TABLE_NUMBER')
        require(len({(i['url'],i['index']) for i in self.items})==len(self.items),'DUPLICATE_SELECTION')
        self.sites=list(dict.fromkeys('https://'+urlsplit(url).netloc for url in urls.values()))
        require(len(self.sites)<=8,'SELECT_SITES')
        self.by_page=data.get('by_page',False)
        require(type(self.by_page) is bool,'CHECK_RESEARCH_OPTIONS')
        self.groups=group(self.items,maximum,by_page=self.by_page)
        sequence={src['key']:i for i,src in enumerate(self.items,1)}
        self.layout=[dict(number=i,positions=[sequence[v['key']] for v in g],
                          pages=len({v['url'] for v in g})) for i,g in enumerate(self.groups,1)]
        self.coverage=source_groups.summarize(bound,stage='plan',required=self.minimum)
        self.out=checked_path(args.out,directory=True,destination=not os.path.lexists(args.out))
        require(not self.path.is_relative_to(self.out),'SEPARATE_RESEARCH_FOLDER')
        self.job=digest(encode(['research-v1',str(self.path),digest(self.raw),str(self.out)]))
        if args.mode in ('collect','resume'):
            require(args.reviewed is not None,'RESEARCH_PLAN_REQUIRED')
            require(args.reviewed==self.job,'RESEARCH_SCOPE_CHANGED')
        else:require(args.reviewed is None,'CHECK_RESEARCH_OPTIONS')

    def check(self):
        require(read_local(self.path,{'.json'},MIB)==self.raw,'RESEARCH_SCOPE_CHANGED')

    def describe(self):
        return dict(status='planned',opens_browser=False,opens_app=False,reviewed=self.job,
                    sources=len(self.items),sites=self.sites,groups=len(self.groups),
                    by_page=self.by_page,capture_groups=self.layout,
                    prepare_documents=self.prepare,require_agreement=self.strict,window_seconds=self.window,
                    checks_live_permissions=len(self.sites)>1,catalog=self.catalog,coverage=self.coverage)


def parts(group):
    return [dict(url=item['url'],index=item['index']) for item in group]


def verify_table(src,page):
    page_data(page,src['url'])
    if 'heading' in src:require(study.clean(page['heading'])==study.clean(src['heading']),'HEADING_CHANGED')
    table=page['table']
    mark=digest(encode([table['headers'],table['rows']]))
    require(src.get('sha256',mark)==mark,'TABLE_CHANGED')
    return mark


def reading(directory,job,number,chain):
    """Validate every file, selection, time, row count and header in one published group."""
    root=checked_path(directory,directory=True)
    before=root.stat()
    expected=job.groups[number]
    meta=read_local(root/PROOF,{'.json'},16384)
    record=decode(meta)
    schema(record,('schema','job','number','previous','opened','captured','pages'))
    require(type(record['schema']) is int and record['schema']==1 and record['job']==job.job
            and record['previous']==chain and type(record['number']) is int and record['number']==number+1
            and type(record['pages']) is list and len(record['pages'])==len(expected),'CAPTURE_CHANGED')
    freshness(record['opened'],record['captured'],job.window)
    allowed={PROOF,*('page-'+str(i+1)+'.json' for i in range(len(expected)))}
    require({f.name for f in root.iterdir()}==allowed,'CAPTURE_FILES_CHANGED')
    pages={}
    for index,(spec,saved) in enumerate(zip(expected,record['pages']),1):
        page=read_local(root/f'page-{index}.json',{'.json'},MIB)
        data=decode(page)
        key=spec['key']
        mark=verify_table(job.plan['sources'][key],data)
        fields=dict(key=key,index=spec['index'],sha256=digest(page),table=mark,
                    rows=len(data['table']['rows']),columns=len(data['table']['headers']))
        require(encode(saved)==encode(fields),'CAPTURE_CHANGED')
        pages[key]=data
    require(os.path.samestat(before,checked_path(root,directory=True).stat()),'CAPTURE_CHANGED')
    return pages,record,digest(meta)


class Session:
    def __init__(self,job,root,progress):
        self.job=job
        self.clock=Phases(getattr(job.args,'timing',False))
        self.root=root
        self.progress=progress
        self.identity=root.stat()
        self.resume=job.args.mode!='collect'
        self.verify=job.args.mode=='verify'
        self.final=root/FINAL
        self.done=os.path.lexists(self.final)
        self.seal=packed(dict(schema=1,job=job.job,groups=len(job.groups)))
        self.journal=SimpleNamespace(root=root,published={'research'} if self.done or self.verify else set())
        self.pages={}
        self.times={}
        self.records=[]
        self.chain=digest(self.seal)
        self.origin=None
        self.browser_ms=[]
        self.reused=0
        self.connection=None
        self.summary=None
        self.coverage=None
        self.pending_sheet=None
        if not self.resume:publish(root/HEADER,self.seal)
        self.check()

    def check(self):
        self.progress.check()
        self.job.check()
        require(os.path.samestat(self.identity,checked_path(self.root,directory=True).stat()),'OUTPUT_CHANGED')
        require(read_local(self.root/HEADER,{'.json'},8192)==self.seal,'RESEARCH_SCOPE_CHANGED')

    def step(self,phase):
        self.progress.stage=phase
        if phase not in ('complete','blocked'):
            self.clock.mark('verify_capture' if phase=='verify' else phase)

    def path(self,i):return self.root/('tables-'+str(i+1).zfill(2))

    def absorb(self,index,*,reused=False):
        self.check()
        pages,record,chain=reading(self.path(index),self.job,index,self.chain)
        if not self.records:self.origin=record['opened']
        else:freshness(self.records[-1]['captured'],record['opened'],self.job.window)
        freshness(self.origin,record['captured'],self.job.window)
        self.pages.update(pages)
        self.times.update(dict.fromkeys(pages,record['captured'][:10]))
        self.records.append(record)
        self.chain=chain
        if reused:self.reused+=len(pages)
        self.progress.done=len(self.pages)
        self.check()

    def inspect(self):
        self.step('verify')
        # A lost process may leave an unconfirmed in-flight group. Never
        # start another browser read while its disposition is unknown.
        require(not any(p.name.startswith(('.capture-','.compose-')) for p in self.root.iterdir()),
                'PENDING_CAPTURE_REVIEW')
        missing=False
        for i in range(len(self.job.groups)):
            if not os.path.lexists(self.path(i)):missing=True
            else:
                require(not missing,'CAPTURE_GAP')
                self.absorb(i,reused=True)
        if missing:
            require(not self.done and not self.verify and not os.path.lexists(self.root/STUDY)
                    and not os.path.lexists(self.root/'catalog'),'INCOMPLETE_RESEARCH')
            if self.origin:freshness(self.origin,stamp(),self.job.window)
        if self.verify:require(self.done,'INCOMPLETE_RESEARCH')

    def connect(self):
        self.check()
        self.step('connect')
        cfg=chrome_link.load_config(chrome_link.home())
        for group in self.job.groups:
            chrome_link.validate_requests(parts(group),cfg['sites'],optional=cfg.get('optional_https') is True)
        if len(self.job.sites)>1:
            status=chrome_link.status(cfg,self.job.sites,live=True,cancelled=self.progress.stopped)
            grants=status.get('granted')
            require(status.get('connected') is True and type(grants) is list
                    and len(grants)==len(self.job.sites) and all(type(v) is bool for v in grants),
                    'UNCONFIRMED_PERMISSIONS')
            self.connection=dict(verified=True,version=status['version'],sites=len(self.job.sites),
                                 granted=grants,ready=all(grants))
            require(all(grants) and status.get('ready') is True,'SITE_PERMISSION_REQUIRED')
        self.check()
        return cfg

    def capture(self,cfg,index):
        self.check()
        self.step('capture')
        require(chrome_link.load_config(chrome_link.home())==cfg,'CHROME_CONFIGURATION_CHANGED')
        selection=self.job.groups[index]
        self.recheck_files()
        opened=stamp()
        if self.origin:freshness(self.origin,opened,self.job.window)
        with TemporaryDirectory(prefix='.capture-',dir=self.root) as scratch:
            stage=Path(scratch)/'ready'
            result=chrome_link.collect(cfg,parts(selection),stage,cancelled=self.progress.stopped)
            captured=stamp()
            self.clock.mark('verify_capture')
            require(chrome_link.load_config(chrome_link.home())==cfg,'CHROME_CONFIGURATION_CHANGED')
            require(result.get('connected') and result.get('verified') and len(result['pages'])==len(selection),
                    'UNCONFIRMED_CAPTURE')
            self.browser_ms.append(result['ms'])
            info=[]
            for k,(item,verified) in enumerate(zip(selection,result['pages']),1):
                self.check()
                raw=read_local(stage/f'page-{k}.json',{'.json'},MIB)
                require(digest(raw)==verified['sha256'],'CAPTURE_CHANGED')
                page=decode(raw)
                src=self.job.plan['sources'][item['key']]
                table=verify_table(src,page)
                info.append(dict(key=item['key'],index=item['index'],sha256=verified['sha256'],table=table,
                                 rows=verified['rows'],columns=verified['columns']))
            freshness(self.origin or opened,captured,self.job.window)
            record=dict(schema=1,job=self.job.job,number=index+1,previous=self.chain,opened=opened,
                        captured=captured,pages=info)
            publish(stage/PROOF,packed(record))
            reading(stage,self.job,index,self.chain)
            self.check()
            checked_path(self.path(index),directory=True,destination=True)
            os.rename(stage,self.path(index))
        self.absorb(index)
        if self.job.args.events:
            sys.stderr.buffer.write(packed(dict(stage='captured',group=index+1,
                tables=len(self.pages),requested=len(self.job.items),ms=result['ms'])))
            sys.stderr.buffer.flush()

    def recheck_files(self):
        chain=digest(self.seal)
        for i,row in enumerate(self.records):
            self.check()
            pages,actual,chain=reading(self.path(i),self.job,i,chain)
            require(row==actual and all(pages[k]==self.pages[k] for k in pages),'CAPTURE_CHANGED')
        require(chain==self.chain,'CAPTURE_CHANGED')

    def report(self):
        self.check()
        self.recheck_files()
        require(len(self.pages)==len(self.job.items),'INCOMPLETE_RESEARCH')
        self.step('compare')
        if self.job.catalog:
            import research_catalog
            self.step('review_catalog' if os.path.lexists(self.root/research_catalog.FOLDER) else 'catalog')
            meta=research_catalog.inventory(self)
            origins=source_groups.mark_copies(meta['sources'],self.pages,self.check)
            self.coverage=source_groups.summarize(dict(sources=origins),stage='tables',required=self.job.minimum)
            source_groups.enforce(self.coverage)
            data=research_catalog.write(self)
            self.summary=dict(tables=len(data['tables']),sources=len(data['sources']))
            self.progress.done+=1
            report=research_catalog.FOLDER
            prepared={}
        else:
            data=study.analyze(with_dates(self.job.plan,self.times),self.pages,self.check)
            self.summary=data['summary']
            self.coverage=source_groups.summarize(data,stage='tables',required=self.job.minimum)
            source_groups.enforce(self.coverage)
            self.progress.done+=1
            if self.job.strict:require(data['summary']['review']==0,'REVIEW_REQUIRED')
            goal=SimpleNamespace(key='research',spec=dict(prepare_documents=self.job.prepare))
            checking=os.path.lexists(self.root/STUDY)
            def step(name):self.step('review_report' if name=='compose' and checking else name)
            prepared=study_report.write(data,goal,self,step)['prepared']
            report=STUDY
        self.clock.mark('verify_receipt' if self.done else 'publish')
        self.recheck_files()
        proof=read_local(self.root/report/'verified.json',{'.json'},8192)
        seal=packed(dict(schema=1,job=self.job.job,chain=self.chain,study=digest(proof)))
        if not self.done:
            require(not self.verify,'INCOMPLETE_RESEARCH')
            self.check()
            publish(self.final,seal)
        require(read_local(self.final,{'.json'},8192)==seal,'RESEARCH_RESULT_CHANGED')
        self.check()
        self.progress.done+=1
        self.step('complete')
        return dict(status='verified',summary=self.summary,report=report,catalog=self.job.catalog,
                    study_sha256=digest(proof),evidence=digest(packed(data)),
                    receipt=digest(seal),tables=len(self.pages),urls=len({p['url'] for p in self.pages.values()}),
                    rows=sum(len(p['table']['rows']) for p in self.pages.values()),
                    sites=len(self.job.sites),capture_started=self.origin,capture_ended=self.records[-1]['captured'],
                    prepared=prepared,verified=True,read_only=self.verify)

    def run(self):
        extra={}
        active=None
        try:
            self.inspect()
            with ExitStack() as stack:
                if len(self.pages)<len(self.job.items):
                    require(not self.verify,'INCOMPLETE_RESEARCH')
                    cfg=self.connect()
                    if self.job.prepare:
                        from study_templates import during_capture
                        self.pending_sheet=stack.enter_context(during_capture(self.check))
                    for i in range(len(self.records),len(self.job.groups)):
                        active=i
                        self.capture(cfg,i)
                        active=None
                result=self.report()
        except Exception as exc:
            self.step('blocked')
            if active is not None:extra['incomplete_group']=self.job.layout[active]
            reason=self.progress.reason or safe_error(exc)
            if reason in CAPTURE_ADVICE:extra['advice']=CAPTURE_ADVICE[reason]
            result=dict(status='stopped',reason=reason,summary=self.summary,
                        automatic_retry=False)
        finally:
            if self.pending_sheet and self.clock.enabled:extra['sheet_overlap']=self.pending_sheet.timing()
            self.pending_sheet=None
        return result|extra|dict(permission_check=self.connection,completed_tables=len(self.pages),coverage=self.coverage,
                           by_page=self.job.by_page,completed_groups=len(self.records),group_count=len(self.job.groups),
                           collected=len(self.pages)-self.reused,reused=self.reused,chrome_ms=self.browser_ms)


def run(args,cancelled=None):
    start=time.perf_counter()
    require(not cancelled or not cancelled.is_set(),'REQUEST_CANCELLED')
    if args.mode=='index':
        from study_index import report
        return report(args,cancelled)
    if args.mode in ANALYSES:
        from research_catalog import analyze
        return analyze(args,cancelled)
    require(not args.capture and not args.questions,'CHECK_RESEARCH_FIELDS')
    job=Request(args)
    if args.mode=='plan':return job.describe()
    if job.coverage['meets_minimum'] is False:
        return dict(status='stopped',reason='INSUFFICIENT_DISTINCT_SOURCES',coverage=job.coverage,
                    opens_browser=False,opens_app=False,automatic_retry=False,completed_tables=0,collected=0,
                    read_only=True,ms=round((time.perf_counter()-start)*1000,2))
    with exclusive(job.out,args.mode!='collect') as root:
        with Progress(len(job.items)+2,show=not args.headless and args.mode!='verify',
                      timeout=args.timeout,cancelled=cancelled) as progress:
            source=Session(job,root,progress)
            result=source.run()|source.clock.result()
    return result|dict(overlay=progress.overlay,ms=round((time.perf_counter()-start)*1000,2))


def from_mcp(data,cancelled=None,*,timing=False):
    require(type(data) is dict and data.get('mode') in COMMANDS,'CHECK_RESEARCH_FIELDS')
    paths={'request','out'}
    if data['mode'] in ANALYSES:
        paths.update(('questions','capture'))
        require(set(data)==paths|{'mode'},'CHECK_ANALYSIS_FIELDS')
    else:require(paths|{'mode'}<=data.keys()<=paths|{'mode','reviewed'},'CHECK_RESEARCH_FIELDS')
    require(all(type(data[k]) is str and Path(data[k]).is_absolute() for k in paths),
            'ABSOLUTE_BINDINGS_REQUIRED')
    require('reviewed' not in data or type(data['reviewed']) is str and HEX.fullmatch(data['reviewed']),
            'CHECK_RESEARCH_FIELDS')
    fields=dict(reviewed=None,capture=None,questions=None,timeout=270,headless=False,events=False,timing=timing)|data
    return run(argparse.Namespace(**fields),cancelled)


def parse(argv):
    cli=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    cli.add_argument('mode',choices=COMMANDS)
    cli.add_argument('request')
    cli.add_argument('--out',required=True)
    cli.add_argument('--reviewed')
    cli.add_argument('--capture')
    cli.add_argument('--questions')
    cli.add_argument('--timeout',type=int,default=270)
    cli.add_argument('--headless',action='store_true')
    cli.add_argument('--events',action='store_true')
    cli.add_argument('--timing',action='store_true')
    return cli.parse_args(argv)


if __name__=='__main__':
    try:answer=run(parse(sys.argv[1:]))
    except Exception as e:answer=dict(status='rejected',reason=safe_error(e))
    sys.stdout.buffer.write(packed(answer))
    sys.exit(0 if answer['status'] in ('verified','planned') else 2)

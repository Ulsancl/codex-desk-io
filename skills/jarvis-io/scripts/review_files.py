"""Verify exported results at new local paths. Never open a UI or create a run record."""
from __future__ import annotations
from pathlib import Path
import argparse
import re
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent/'windows/scripts')]

from batch_records import APPS,Plan,Problem,digest,snapshot
import desktop_goal
from local_files import MIB,checked_path,decode,encode,read_local,require,safe_error
import packet_guard
import study
import study_report
import study_templates
import source_groups

ROLES={'evidence':('.json',6*MIB+1),'tables':('.json',16*MIB),'report':('.html',32*MIB),
       **{a:(ext,32*MIB) for a,(ext,_) in APPS.items()},
       'word_pdf':('.pdf',32*MIB),'reference_pdf':('.pdf',32*MIB)}


def positions(plan,raw,model):
    desktop_goal.check_document(plan.app,raw)
    packet_guard.validate(model,plan,raw)
    output=snapshot(plan,raw,audit=True)
    n=output.prefix(plan)
    if n<len(plan.items):raise Problem('MISSING_VALUE',plan.items[n].position)
    if output.formula_problem:raise output.formula_problem
    if plan.app=='excel':
        required=len(packet_guard.expected_cells(model)[1])
        require(output.formulas==dict(checked=required,unsupported=0,no_cache=0),'INCOMPLETE_FORMULA_CHECK')
    return dict(positions=n,formulas=output.formulas)


def review(files,expected=None,cancelled=None,pages=None,minimum_sources=None):
    """Only use bindings explicitly supplied by the caller, never paths in a document."""
    begin=time.perf_counter()
    require(type(files) is dict and 'evidence' in files and (len(files)>1 or pages) and
            files.keys()<=ROLES.keys(),'REVIEW_FILES_REQUIRED')
    require(expected is None or type(expected) is str and re.fullmatch('[0-9a-f]{64}',expected),'CHECK_RECEIPT')
    require(('word_pdf' not in files or 'word' in files) and
            ('reference_pdf' not in files or 'word_pdf' in files),'PAIR_WORD_PDF')
    if minimum_sources is not None:
        source_groups.minimum(dict(minimum_sources=minimum_sources))
        require(pages or 'tables' in files,'ORIGINAL_TABLES_REQUIRED')
    roles=ROLES.copy()
    files=files.copy()
    if pages is not None:
        from goal_graph import name
        require('tables' not in files and type(pages) is dict and 1<=len(pages)<=12,'CHECK_PAGE_BINDINGS')
        for key,path in pages.items():
            role='page_'+name(key)
            roles[role]=('.json',MIB)
            files[role]=path
    paths={}
    hashes={}
    total=0
    docs={}
    current='evidence'
    coverage=None
    def check():require(not cancelled or not cancelled.is_set(),'REQUEST_CANCELLED')
    def read(role):
        nonlocal current
        current='tables' if role.startswith('page_') else role
        check()
        ext,limit=roles[role]
        return read_local(paths[role],{ext},limit)
    try:
        check()
        for key in roles:
            if key not in files:continue
            current='tables' if key.startswith('page_') else key
            path=checked_path(files[key])
            require(path not in paths.values(),'REPEATED_FILE')
            paths[key]=path
            total+=path.lstat().st_size
            require(total<=128*MIB,'REVIEW_TOO_LARGE')
        if 'reference_pdf' in paths:
            require(not paths['reference_pdf'].samefile(paths['word_pdf']),'REPEATED_FILE')
        for role in paths:hashes[role]=digest(read(role))

        def confirmed(role):
            raw=read(role)
            require(digest(raw)==hashes[role],'REVIEW_INPUT_CHANGED')
            return raw
        data=packet_guard.replay(decode(confirmed('evidence')))
        count=0
        if 'tables' in paths or pages:
            sources=({k:decode(confirmed('page_'+k)) for k in pages} if pages else decode(confirmed('tables')))
            require(type(sources) is dict and sources.keys()==data['sources'].keys() and
                    all(type(v) is dict for v in sources.values()),'BIND_STUDY_PAGES')
            spec,_=packet_guard.unpack(data)
            recalculated=study.analyze(spec,sources,check)
            require(encode(data)==encode(recalculated),'RAW_EVIDENCE_MISMATCH')
            count=len(sources)
        current='sources'
        coverage=source_groups.summarize(data,stage='tables' if count else 'evidence',required=minimum_sources)
        source_groups.enforce(coverage)
        if 'report' in paths:
            require(confirmed('report')==study_report.render(data),'REPORT_CHANGED')
        if set(paths)&APPS.keys():
            current='evidence'
            plans,model,_=study_templates.prepare(data)
            for app in APPS:
                if app in paths:
                    docs[app]=positions(Plan.parse(plans[app]),confirmed(app),model)
        printed=None
        if 'word_pdf' in paths:
            from print_compare import verify_study
            word=confirmed('word')
            actual=confirmed('word_pdf')
            baseline=confirmed('reference_pdf') if 'reference_pdf' in paths else None
            current='word_pdf'
            printed=verify_study(word,actual,baseline,check)
        for role in paths:confirmed(role)
        check()
        receipt=digest(encode(['jarvis-review-v1',sorted(hashes.items())]))
        current='receipt'
        matched=None if expected is None else receipt==expected
        result=dict(status='verified' if matched is not False else 'stopped',consistent=True,
                    receipt=receipt,receipt_matches=matched,files=[k for k in ROLES if k in paths]+(['pages'] if pages else []),
                    documents=docs,
                    positions=sum(v['positions'] for v in docs.values()),source_tables=count,
                    comparisons=data['summary']['comparisons'],review=data['summary']['review'])
        if printed is not None:result['print_check']=printed
        if matched is False:result['reason']='FILE_BYTES_CHANGED'
    except Exception as exc:
        reason=str(exc) if isinstance(exc,Problem) else safe_error(exc)
        result=dict(status='stopped',reason=reason,role=current,automatic_retry=False)
        if isinstance(exc,Problem):result['position']=exc.position
    return result|dict(verified=result['status']=='verified',read_only=True,coverage=coverage,
                       opens_browser=False,opens_app=False,ms=round((time.perf_counter()-begin)*1000,2))


def from_mcp(req,cancelled=None):
    require(type(req) is dict and 'evidence' in req and req.keys()<=ROLES.keys()|{'expected','pages','minimum_sources'},
            'CHECK_REVIEW_FIELDS')
    pages=None
    if 'pages' in req:
        entries=req['pages']
        require(type(entries) is list and 1<=len(entries)<=12,'CHECK_PAGE_BINDINGS')
        pages={}
        for e in entries:
            require(type(e) is dict and set(e)=={'id','path'} and type(e['id']) is str
                    and e['id'] not in pages and type(e['path']) is str and Path(e['path']).is_absolute(),
                    'CHECK_PAGE_BINDINGS')
            pages[e['id']]=e['path']
    files={k:v for k,v in req.items() if k in ROLES}
    require(all(type(path) is str and Path(path).is_absolute() for path in files.values()),
            'ABSOLUTE_BINDINGS_REQUIRED')
    return review(files,req.get('expected'),cancelled,pages,source_groups.minimum(req))


def main():
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument('evidence')
    for role in ROLES:
        if role!='evidence':p.add_argument('--'+role.replace('_','-'),action='append')
    p.add_argument('--expected',action='append')
    p.add_argument('--minimum-sources',type=int,action='append')
    p.add_argument('--page',action='append',nargs=2,metavar=('ID','JSON'))
    args=p.parse_args()
    try:
        files={'evidence':args.evidence}
        for role in list(ROLES)[1:]:
            values=getattr(args,role)
            if values is not None:
                require(len(values)==1,'REPEATED_FILE')
                files[role]=values[0]
        require(not args.expected or len(args.expected)==1,'CHECK_RECEIPT')
        pages=None
        if args.page:
            pages=dict(args.page)
            require(len(pages)==len(args.page),'CHECK_PAGE_BINDINGS')
        require(not args.minimum_sources or len(args.minimum_sources)==1,'CHECK_MINIMUM_SOURCES')
        result=review(files,args.expected[0] if args.expected else None,pages=pages,
                      minimum_sources=args.minimum_sources[0] if args.minimum_sources else None)
    except Exception as e:result=dict(status='rejected',reason=safe_error(e))
    sys.stdout.buffer.write(encode(result)+b'\n')
    return 0 if result['status']=='verified' else 2


if __name__=='__main__':sys.exit(main())

"""A read-only, capture-specific question binding, without exporting any table cells."""
from __future__ import annotations
import time

from batch_records import digest
from local_files import encode,read_local,require,safe_error
from run_state import Progress,exclusive


def binding(meta,receipt,catalog):
    index=digest(encode(meta)+b'\n')
    if catalog:return index
    return digest(encode(['verified-study-tables-v1',receipt,index]))


def dates(meta,keys):
    values=sorted({meta['sources'][key]['accessed'] for key in keys})
    return dict(earliest=values[0],latest=values[-1])


def confirm(source,info):
    """Do not return an index or seal a follow-up after either receipt changed."""
    source.check()
    manifest=source.root/info['report']/'verified.json'
    require(digest(read_local(manifest,{'.json'},8192))==info['study_sha256'] and
            digest(read_local(source.final,{'.json'},8192))==info['receipt'],'CAPTURE_CHANGED')
    source.check()


def inspect(path,request,cancelled,*,timeout=270,timing=False):
    import research
    from research_catalog import inventory
    require(not cancelled or not cancelled.is_set(),'REQUEST_CANCELLED')
    config=research.parse(['verify',str(request),'--out',str(path),'--headless'])
    config.timeout=timeout
    config.timing=timing
    job=research.Request(config)
    with exclusive(job.out,True) as folder,Progress(len(job.items)+2,timeout=timeout,cancelled=cancelled) as progress:
        source=research.Session(job,folder,progress)
        result=source.run()
        require(result.get('status')=='verified',result.get('reason','UNVERIFIED_CAPTURE'))
        require(result['read_only'] and not result['collected'] and result['reused']==len(job.items),'UNVERIFIED_CAPTURE')
        meta=inventory(source)
        proof=binding(meta,result['receipt'],job.catalog)
        if job.catalog:require(proof==result['evidence'],'CATALOG_CHANGED')
        source.recheck_files()
        confirm(source,result)
        return meta,proof,result


def report(args,cancelled):
    start=time.perf_counter()
    require(args.reviewed is None and args.capture is None and args.questions is None,'CHECK_INDEX_FIELDS')
    try:
        meta,evidence,original=inspect(args.out,args.request,cancelled,timeout=args.timeout,timing=args.timing)
        kind='catalog' if original['catalog'] else 'study'
        scope=[dict(id=key,number=v['table'],rows=v['rows'],columns=v['columns'],captured=v['captured'],
                    file=v['file']) for key,v in meta['tables'].items()]
        result=dict(status='verified',verified=True,operation='index',capture_kind=kind,
                    receipt=original['receipt'],question_binding=dict(capture_kind=kind,evidence=evidence),
                    captured_dates=dates(meta,meta['sources']),selections=scope,coverage=original['coverage'],
                    reused=original['reused'])
    except Exception as exc:
        result=dict(status='stopped',verified=False,reason=safe_error(exc),automatic_retry=False)
    return result|dict(read_only=True,opens_browser=False,opens_app=False,collected=0,
                       ms=round(1000*(time.perf_counter()-start),3))

"""One scoped study job, with distinct reviews before collecting and before opening editors."""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import re
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent/'windows/scripts')]

import packet
import packet_steps
import research
import source_groups
from batch_records import APPS,digest
from batch_store import publish
from local_files import MIB,checked_path,decode,encode,read_local,require,safe_error
from run_state import exclusive

MODES=('plan','prepare','resume-prepare','inspect','create','resume','step','verify')
OPTIONS=('recover_app','close_copy','recover_worker_once','recover_editor_once')
PATHS=('request','out','capture','questions')
META='workflow.json'
READY='prepared.json'
FINAL='verified.json'
CONTENT='research'
DOCS='documents'


class CaptureReviewError(ValueError):
    """A previously recorded source could not be verified before opening the workflow."""


def checkpoint(path,value,*,allow_new=False):
    raw=encode(value)+b'\n'
    if not os.path.lexists(path):
        require(allow_new,'WORKFLOW_INCOMPLETE')
        publish(path,raw)
    require(read_local(path,{'.json'},16384)==raw,'WORKFLOW_CHECKPOINT_CHANGED')
    return digest(raw)


def validate_options(options,apps):
    require(type(options) is dict and set(OPTIONS)<=options.keys()<=(set(OPTIONS)|{'recover_prepare_once'})
            and ('recover_prepare_once' not in options or options['recover_prepare_once'] is True)
            and type(options['recover_app']) is int and 0<=options['recover_app']<=3
            and all(type(options[key]) is bool for key in OPTIONS[1:]),'CHECK_WORKFLOW_OPTIONS')
    if options['recover_worker_once']:
        require(options['close_copy'] and len(apps)>1,'WORKER_REQUIRES_CLOSED_COPIES')
    if options['recover_editor_once']:require(options['recover_worker_once'],'CHECK_EDITOR_WATCH')


class Job:
    def __init__(self,args,cancelled):
        self.args=args
        self.start=time.perf_counter()
        self.cancelled=cancelled
        self.stage='scope'
        self.times={}
        self.apps=args.apps
        self.operation=args.mode
        require(self.operation in MODES and type(self.apps) is list and 1<=len(self.apps)<=len(APPS)
                and all(type(k) is str and k in APPS for k in self.apps)
                and len(set(self.apps))==len(self.apps),'SELECT_APPS')
        require((args.capture is None)==(args.questions is None),'PAIR_CAPTURE_AND_QUESTIONS')
        self.offline=args.capture is not None
        self.read_only=self.operation in ('plan','inspect','verify')
        require(args.reviewed is None if self.read_only else
                type(args.reviewed) is str and re.fullmatch('[0-9a-f]{64}',args.reviewed),
                'CHECK_WORKFLOW_REVIEW')
        self.root=checked_path(args.out,directory=True,destination=not os.path.lexists(args.out))
        self.material=self.root/CONTENT
        self.docs=self.root/DOCS
        self.source=self.material/research.STUDY
        self.identity=None
        self.saved={}
        self.options={k:getattr(args,k) for k in OPTIONS}
        watch=getattr(args,'recover_prepare_once',False)
        require(type(watch) is bool and (not watch or self.offline),'OFFLINE_ANALYSIS_REQUIRED')
        if watch:self.options['recover_prepare_once']=True
        validate_options(self.options,self.apps)
        self.step=getattr(args,'step_app',None)
        if self.operation=='step':
            require(type(self.step) is str and self.step in self.apps and
                    len(self.apps)>1 and self.options['close_copy'],'CHECK_STEP_APP')
        else:require(self.step is None,'CHECK_STEP_APP')
        self.options_from_record=self.operation in ('inspect','verify')
        if self.options_from_record:require(not any(self.options.values()),'READ_ONLY_WORKFLOW')
        self.request=self.bind(args.request)
        self.capture=None
        self.questions=None
        cfg=research.parse(['plan',str(self.request),'--out',str(self.root)])
        intent=research.Request(cfg)
        require(intent.raw==self.saved[self.request],'WORKFLOW_INPUT_CHANGED')
        self.origins=intent.sites
        self.layout=intent.layout
        self.by_page=intent.by_page
        self.tables=len(intent.items)
        self.requires_agreement=intent.strict
        self.coverage=intent.coverage
        self.provenance={}
        self.window=intent.window
        if self.offline:
            self.capture=checked_path(args.capture,directory=True)
            require(not self.capture.is_relative_to(self.root) and not self.root.is_relative_to(self.capture),
                    'SEPARATE_RESEARCH_FOLDER')
            self.questions=self.bind(args.questions)
            question=decode(self.saved[self.questions])
            require(type(question) is dict and question.get('prepare_documents') is True,
                    'PREPARE_DOCUMENTS_REQUIRED')
            require(question.get('capture_kind','catalog')==('catalog' if intent.catalog else 'study'),
                    'CHECK_CAPTURE_KIND')
            receipt_file=self.bind(self.capture/research.FINAL)
            self.requires_agreement=question.get('require_agreement',False)
            import study_index
            try:
                meta,_,info=self.trial('review_capture',lambda:study_index.inspect(
                    self.capture,self.request,self.cancelled))
            except Exception as error:
                self.check()
                raise CaptureReviewError(safe_error(error)) from None
            require(digest(self.saved[receipt_file])==info['receipt'],'WORKFLOW_INPUT_CHANGED')
            original=None
            if intent.catalog:
                inventory=self.bind(self.capture/'catalog/inventory.json')
                require(digest(self.saved[inventory])==info['evidence'],'WORKFLOW_INPUT_CHANGED')
            else:
                proof=self.bind(self.capture/research.STUDY/'verified.json')
                original=info['receipt']
                require(digest(self.saved[proof])==info['study_sha256'],'WORKFLOW_INPUT_CHANGED')
            from research_catalog import selected
            chosen=selected(question,meta,study_receipt=original)
            self.provenance=dict(uses_capture=True,capture_kind='catalog' if intent.catalog else 'study',
                                 captured_dates=study_index.dates(meta,chosen['sources']),collected=0,opens_browser=False)
            self.coverage=source_groups.summarize(chosen,stage='plan',required=source_groups.minimum(question))
        else:require(not intent.catalog and intent.prepare,'PREPARE_DOCUMENTS_REQUIRED')
        self.key=digest(encode(['study-job-v1',str(self.root),self.apps,
                                [[str(p),digest(raw)] for p,raw in self.saved.items()]]))
        self.stage='scope'
        self.check()

    def bind(self,raw):
        path=checked_path(raw)
        require(not path.is_relative_to(self.root) and path not in self.saved,'SEPARATE_RESEARCH_FOLDER')
        self.saved[path]=read_local(path,{'.json'},MIB)
        return path

    def check(self):
        require(not self.cancelled or not self.cancelled.is_set(),'REQUEST_CANCELLED')
        if self.identity is not None:
            require(os.path.samestat(self.identity,checked_path(self.root,directory=True).stat()),'OUTPUT_CHANGED')
        for file,raw in self.saved.items():
            require(read_local(file,{'.json'},MIB)==raw,'WORKFLOW_INPUT_CHANGED')

    def scope(self):
        return digest(encode(['study-scope-v1',self.key,self.options]))

    def header(self):
        if self.options_from_record:
            record=decode(read_local(self.root/META,{'.json'},16384))
            require(type(record) is dict,'WORKFLOW_CHECKPOINT_CHANGED')
            self.options=record.get('options')
            validate_options(self.options,self.apps)
            require(self.offline or 'recover_prepare_once' not in self.options,'OFFLINE_ANALYSIS_REQUIRED')
        return checkpoint(self.root/META,dict(schema=1,job=self.key,apps=self.apps,options=self.options),
                          allow_new=self.operation=='prepare')

    def trial(self,name,command):
        self.stage=name
        self.check()
        t=time.perf_counter()
        try:result=command()
        finally:self.times[name]=round(self.times.get(name,0)+(time.perf_counter()-t)*1000,3)
        self.check()
        return result

    def read(self,mode):
        req=dict(mode=mode,request=str(self.request),out=str(self.material))
        if self.offline:
            req.update(capture=str(self.capture),questions=str(self.questions))
        elif mode in ('collect','resume'):
            bound=research.Request(research.parse(['plan',str(self.request),'--out',str(self.material)]))
            require(bound.raw==self.saved[self.request],'WORKFLOW_INPUT_CHANGED')
            req['reviewed']=bound.job
        fields=dict(reviewed=None,capture=None,questions=None,timeout=270,headless=self.args.headless,
                    events=False,timing=self.args.timing)|req
        config=argparse.Namespace(**fields)
        if mode=='analyze' and self.operation=='prepare' and self.options.get('recover_prepare_once'):
            from analysis_watch import supervisor
            return supervisor(config,self.cancelled,self.check)
        return research.run(config,self.cancelled)

    def editors(self,mode,*,manual=False,reviewed=None,step=None):
        params=dict(mode=mode,apps=self.apps,source=str(self.source),out=str(self.docs))
        if step is not None:params['step_app']=step
        if mode!='verify':
            params.update({k:self.options[k] for k in OPTIONS})
            # A manual resume cannot re-arm a consumed watcher or reuse a live editor.
            if manual:params.update(recover_worker_once=False,recover_editor_once=False)
        if reviewed is not None:params['reviewed']=reviewed
        cfg=packet.parse([mode,str(self.source),'--out',str(self.docs),
                         *[a for name in self.apps for a in ('--app',name)]])
        for k,v in params.items():setattr(cfg,k,v)
        cfg.timing=self.args.timing
        cfg.headless=self.args.headless
        return packet.run(cfg,self.cancelled)

    def prepared(self,research_result,*,allow_new=False):
        proposal=self.trial('document_plan',lambda:self.editors('plan'))
        self.stage='check_plan'
        require(proposal['status']=='planned' and proposal['evidence']==research_result['evidence']
                and proposal['study_sha256']==research_result['study_sha256'],
                'WORKFLOW_EVIDENCE_CHANGED')
        seal=checkpoint(self.root/READY,dict(schema=1,job=self.key,scope=self.scope(),
                        source_receipt=research_result['receipt'],study=research_result['study_sha256'],
                        evidence=proposal['evidence'],plan=proposal['reviewed'],positions=proposal['positions']),
                        allow_new=allow_new)
        return proposal,digest(encode(['document-review-v1',self.key,seal]))

    def verify_source(self,phase):
        return self.trial(phase,lambda:self.read('verify-analysis' if self.offline else 'verify'))

    def inspect_progress(self):
        import document_progress
        return self.trial('check_progress',lambda:document_progress.from_mcp(dict(
                source=str(self.source),out=str(self.docs),apps=self.apps),self.cancelled))

    def offer(self,review,progress):
        if len(self.apps)<2 or not self.options['close_copy']:return None
        app=self.apps[0]
        if progress is not None:
            if (progress['state']=='check_set_receipt' or progress['state']=='complete'
                    and not os.path.lexists(self.root/FINAL)):app=self.apps[-1]
            elif progress['state']=='waiting':app=progress['pending_app']
            else:return None
        return dict(step_app=app,reviewed=packet_steps.review(review,app))

    def paused(self,source,review,result):
        limit=self.apps.index(self.step)+1
        require(limit<len(self.apps) and result.get('step_app')==self.step
                and result.get('next_app')==self.apps[limit] and result.get('completed')==self.apps[:limit],
                'UNEXPECTED_CHECKPOINT')
        final=self.verify_source('final_source')
        if final.get('status')!='verified':return self.stop(final)
        require(source['receipt']==final['receipt'],'WORKFLOW_EVIDENCE_CHANGED')
        self.header()
        require(self.prepared(final)[1]==review,'DOCUMENT_REVIEW_CHANGED')
        status=self.inspect_progress()
        if status['status']!='inspected':return self.stop(status)
        require(status['pending_app']==result['next_app'] and status['state']=='waiting'
                and status['recorded']==result['positions']==status['matched_on_disk']
                and not os.path.lexists(self.root/FINAL),'UNEXPECTED_CHECKPOINT')
        for row in result['documents']:
            app=row['app']
            ext=APPS[app][0]
            require(digest(read_local(self.docs/app/('result'+ext),{ext}))==row['sha256'],'FINAL_CHANGED')
        self.check()
        return dict(status='checkpoint',complete=False,verified=False,progress=status,
                    completed=result['completed'],positions=result['positions'],total=result['total'],
                    next_step=self.offer(review,status),execution=result)

    def check_results(self,verification):
        self.check()
        rows=verification['documents']
        require([r['app'] for r in rows]==self.apps,'PACKET_ORDER_CHANGED')
        require(digest(read_local(self.docs/packet.FINAL,{'.json'},8192))==verification['receipt'],
                'PACKET_RESULT_CHANGED')
        for row in rows:
            name=row['app']
            extension=APPS[name][0]
            file=self.docs/name/('result'+extension)
            require(row['output']==name+'/'+file.name and digest(read_local(file,{extension}))==row['sha256'],
                    'FINAL_CHANGED')

    def stop(self,report):
        return dict(status='stopped',phase=self.stage,reason=report.get('reason','WORKFLOW_INCOMPLETE'),
                    automatic_retry=False,completed=report.get('completed',[]),coverage=report.get('coverage'),
                    completed_groups=report.get('completed_groups'),incomplete_group=report.get('incomplete_group'),
                    advice=report.get('advice'),
                    completed_tables=report.get('completed_tables'),app=report.get('app'),
                    position=report.get('position'),
                    verified_positions=report.get('verified_positions',report.get('verified_checkpoint')),
                    app_stage=report.get('app_stage',report.get('stage')),
                    opening_rechecks=report.get('opening_rechecks'),
                    focus_review=report.get('focus_review'),
                    prepare_recovery=report.get('prepare_recovery'),
                    app_restarts=report.get('app_restarts'))

    def execute(self):
        initial=self.operation in ('prepare','resume-prepare')
        if initial:require(self.scope()==self.args.reviewed,'WORKFLOW_SCOPE_CHANGED')
        if initial and self.coverage['meets_minimum'] is False:
            return self.stop(dict(reason='INSUFFICIENT_DISTINCT_SOURCES',coverage=self.coverage,
                                  completed_tables=0))|dict(read_only=True,opens_browser=False,opens_app=False)
        with exclusive(self.root,self.operation!='prepare') as folder:
            self.identity=folder.stat()
            self.check()
            self.header()
            first=None
            if initial:
                require(not os.path.lexists(self.docs) and not os.path.lexists(self.root/FINAL),
                        'DOCUMENTS_ALREADY_STARTED')
                available=os.path.lexists(self.material/research.FINAL)
                if os.path.lexists(self.root/READY):require(available,'WORKFLOW_INCOMPLETE')
                if not available:
                    if self.offline:
                        mode='resume-analysis' if os.path.lexists(self.material) else 'analyze'
                    else:mode='resume' if os.path.lexists(self.material) else 'collect'
                    first=self.trial('research',lambda:self.read(mode))
                    if first.get('status')!='verified':return self.stop(first)
            source=self.verify_source('verify_source')
            if source.get('status')!='verified':return self.stop(source)
            if first:require(first['receipt']==source['receipt'],'WORKFLOW_EVIDENCE_CHANGED')
            plan,review=self.prepared(source,allow_new=initial)
            self.check()
            if initial or self.operation=='inspect':
                progress=None
                if self.operation=='inspect' and os.path.lexists(self.docs):
                    progress=self.inspect_progress()
                    if progress.get('status')!='inspected':return self.stop(progress)
                if os.path.lexists(self.root/FINAL):
                    require(progress and progress['complete'],'WORKFLOW_INCOMPLETE')
                    checkpoint(self.root/FINAL,dict(schema=1,job=self.key,source=source['receipt'],
                               plan=review,documents=progress['set_receipt']))
                self.check()
                return dict(status='prepared',reviewed=review,opens_app=False,
                            document_plan={k:v for k,v in plan.items() if k!='reviewed'},
                            research=first or source,output=CONTENT+'/'+research.STUDY,
                            read_only=not initial,progress=progress,next_step=self.offer(review,progress),
                            started=os.path.lexists(self.docs),complete_record=os.path.lexists(self.root/FINAL))
            before=os.path.lexists(self.root/FINAL)
            if self.operation=='verify':require(before,'WORKFLOW_INCOMPLETE')
            else:
                require(packet_steps.review(review,self.step)==self.args.reviewed,'DOCUMENT_REVIEW_CHANGED')
                require(self.operation!='create' or not before,'DOCUMENTS_ALREADY_STARTED')
            result=None
            if self.operation!='verify' and not before:
                manual=self.operation=='resume'
                if manual:
                    require(os.path.lexists(self.docs),'NOTHING_TO_RESUME')
                    previous=plan
                    plan=self.trial('resume_plan',lambda:self.editors('plan',manual=True))
                    require(packet.watch_review(plan['reviewed'],self.options['recover_worker_once'],
                                                self.options['recover_editor_once'])==previous['reviewed'],
                            'WORKFLOW_EVIDENCE_CHANGED')
                mode=self.operation
                if self.step:mode='resume' if os.path.lexists(self.docs) else 'create'
                scoped=packet_steps.review(plan['reviewed'],self.step)
                result=self.trial('documents',lambda:self.editors(mode,manual=manual,step=self.step,reviewed=scoped))
                if self.step and result.get('status')=='checkpoint':return self.paused(source,review,result)
                if result.get('status')!='verified':return self.stop(result)
            verification=self.trial('verify_documents',lambda:self.editors('verify'))
            if verification.get('status')!='verified':return self.stop(verification)
            if result:require(result['receipt']==verification['receipt'],'PACKET_RESULT_CHANGED')
            final=self.verify_source('final_source')
            if final.get('status')!='verified':return self.stop(final)
            require(final['receipt']==source['receipt'],'WORKFLOW_EVIDENCE_CHANGED')
            self.check()
            self.header()
            require(self.prepared(final)[1]==review,'DOCUMENT_REVIEW_CHANGED')
            self.stage='seal'
            self.check_results(verification)
            proof=checkpoint(self.root/FINAL,dict(schema=1,job=self.key,source=final['receipt'],
                             plan=review,documents=verification['receipt']),
                             allow_new=not before and self.operation!='verify')
            self.check_results(verification)
            return dict(status='verified',verified=True,receipt=proof,positions=verification['positions'],
                        source_receipt=source['receipt'],summary=source['summary'],coverage=source['coverage'],
                        reports=verification['documents'],
                        reused=(result or verification)['reused'],read_only=self.operation=='verify' or before,
                        execution=result,output='documents')

    def run(self):
        if self.operation=='plan':
            return dict(status='planned',reviewed=self.scope(),opens_browser=False,opens_app=False,
                        uses_capture=self.offline,sites=self.origins,tables=self.tables,
                        by_page=self.by_page,capture_groups=self.layout,
                        apps=self.apps,options=self.options,require_agreement=self.requires_agreement,
                        coverage=self.coverage,capture_window_seconds=self.window)|self.provenance
        try:answer=self.execute()
        except Exception as e:
            answer=dict(status='stopped',reason=safe_error(e),phase=self.stage,automatic_retry=False)
        answer['ms']=round((time.perf_counter()-self.start)*1000,3)
        if self.args.timing:answer['phases_ms']=dict(self.times)
        return answer|self.provenance


def run(args,cancelled=None):
    require(not cancelled or not cancelled.is_set(),'REQUEST_CANCELLED')
    try:job=Job(args,cancelled)
    except CaptureReviewError as error:
        return dict(status='stopped',phase='verify_source',reason=str(error),automatic_retry=False,
                    read_only=True,opens_browser=False,opens_app=False,collected=0)
    return job.run()


def parse(argv):
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument('mode',choices=MODES)
    p.add_argument('request')
    p.add_argument('--capture')
    p.add_argument('--questions')
    p.add_argument('--out',required=True)
    p.add_argument('--app',dest='apps',action='append',required=True,choices=tuple(APPS))
    p.add_argument('--step-app',choices=tuple(APPS))
    p.add_argument('--reviewed')
    p.add_argument('--recover-app',type=int,default=0)
    for flag in ('close-copy','recover-worker-once','recover-editor-once','recover-prepare-once','timing','headless'):
        p.add_argument('--'+flag,action='store_true')
    return p.parse_args(argv)


def from_mcp(data,cancelled=None,*,timing=False):
    require(type(data) is dict and {'mode','request','out','apps'}<=data.keys()<=
            {'mode','apps','reviewed','step_app','recover_prepare_once',*PATHS,*OPTIONS},'CHECK_WORKFLOW_FIELDS')
    require('step_app' not in data or type(data['step_app']) is str,'CHECK_STEP_APP')
    require(all(type(data[k]) is str and Path(data[k]).is_absolute() for k in PATHS if k in data),
            'ABSOLUTE_BINDINGS_REQUIRED')
    config=dict(capture=None,questions=None,reviewed=None,recover_app=0,close_copy=False,
                recover_worker_once=False,recover_editor_once=False,headless=False,timing=timing)|data
    return run(argparse.Namespace(**config),cancelled)


if __name__=='__main__':
    try:out=run(parse(sys.argv[1:]))
    except Exception as exc:out=dict(status='rejected',reason=safe_error(exc))
    sys.stdout.buffer.write(encode(out)+b'\n')
    sys.exit(0 if out['status'] in ('verified','prepared','planned','checkpoint') else 2)

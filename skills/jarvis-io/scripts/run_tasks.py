"""Typed adapters for goal_graph. Untrusted page/table contents never become executable."""
from __future__ import annotations

from collections import Counter
import os
from pathlib import Path
import shutil
import subprocess

from local_files import MIB,checked_path,decode,encode,read_local,require

HERE=Path(__file__).resolve().parent


def sources(spec,inputs):
    return [(k,inputs.paths[v]) for k,v in spec.get('sources',{}).items()]


def search(spec,inputs,step):
    import search_scope
    step('scan')
    scope=search_scope.extract(inputs.json(spec['plan'],131072),sources(spec,inputs),reader=inputs.read,compact=True)
    data=encode(scope)
    require(len(data)<=32*MIB,'REDUCE_SEARCH_SCOPE')
    node=os.environ.get('JARVIS_IO_NODE') or shutil.which('node')
    require(node and Path(node).is_absolute() and Path(node).name.lower() in ('node','node.exe'),'NODE_REQUIRED')
    step('verify')
    # Same bounded SIMD/JS dispatcher and location checks as the standalone find command.
    result=subprocess.run([node,str(HERE/'search_worker.mjs')],input=data,timeout=30,
                          capture_output=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    require(result.returncode==0 and len(result.stdout)<=16*MIB,'SEARCH_FAILED')
    out=decode(result.stdout)
    states=Counter(r['status'] for term in out['terms'] for r in term['results'])
    return dict(matches=dict(states),backends=sorted({s['backend'] for s in out['sources']})),out


def visible_delta(old,new,options,check):
    """Rich observations only. A point lookup must not reveal changes elsewhere."""
    from PIL import ImageChops
    import visual,local_ocr
    require(old.size==new.size and old.mode==new.mode=='RGB','FRAME_SIZE_CHANGED')
    visual.validate(options,new.size)
    changes=[]
    sampled={}
    budget=2*visual.MAX_PIXELS
    for area in options['regions']:
        require(area.get('preview') or 'grid' in area or area.get('ocr') and 'find' not in area,
                'COMPARE_VISIBLE_REGIONS')
        check()
        rect=local_ocr.region(new.size,area.get('crop'))
        if rect not in sampled:
            l,t,r,b=rect
            budget-=(r-l)*(b-t)
            require(budget>=0,'COMPARE_BUDGET_EXCEEDED')
            left,right=(visual._masked(image,rect,options.get('masks',[]))[0] for image in (old,new))
            # Compare all three channels in Pillow's native loop. Keep no hashes between jobs.
            box=ImageChops.difference(left,right).getbbox()
            sampled[rect]=[l+box[0],t+box[1],box[2]-box[0],box[3]-box[1]] if box else None
        if sampled[rect]:changes.append(dict(id=area['id'],box=sampled[rect]))
    return changes


def check_visual(result):
    for area in result.get('regions',[]):
        require(area.get('ocr',{}).get('status','ok')=='ok','OCR_UNAVAILABLE')
        require(area.get('grid',{}).get('status','ok')=='ok','GRID_UNAVAILABLE')
        require(area.get('review',{}).get('status')!='unavailable','REVIEW_UNAVAILABLE')


def scene(spec,inputs,step,check):
    import picture,visual
    step('decode')
    def get(alias):
        path=inputs.paths[alias]
        return picture.image_from_bytes(inputs.read(path,picture.FORMATS),path.suffix.lower())
    image=get(spec['image'])
    options=inputs.json(spec['plan'])
    step('inspect')
    changed=None
    if 'previous' in spec:
        previous=get(spec['previous'])
        changed=visible_delta(previous,image,options,check)
        previous.close()
        ids={item['id'] for item in changed}
        # Do not change the OCR scale allocation when adaptive jobs share a budget.
        if not ids or not any(a.get('ocr') and a.get('scale','auto')=='auto' for a in options['regions']):
            options=options|dict(regions=[a for a in options['regions'] if a['id'] in ids])
    out=visual.analyze(image,options,check=check) if options['regions'] else dict(
        size=list(image.size),regions=[],ocr_calls=0,read_only=True)
    check_visual(out)
    result=dict(size=out['size'],analyzed=len(out['regions']),ocr_calls=out['ocr_calls'])
    if changed is not None:
        result.update(changed=len(changed),comparison='changed' if changed else 'unchanged')
        out['changes']=changed
    return result,out


def bind_pages(plan,pages,reads):
    if not pages:return plan
    resolved=[]
    seen=set()
    for item in plan['sources']:
        key=item['id']
        if key in pages:
            page=reads[pages[key]]
            require(item.get('url')==page['url'] and not set(item).intersection(
                ('table','select','local','layout')),'PAGE_SOURCE_MISMATCH')
            item=item|dict(table=page['table'])
            seen.add(key)
        resolved.append(item)
    require(seen==pages.keys(),'UNUSED_PAGE')
    return plan|dict(sources=resolved)


def verified_report(plan,summary,goal,ctx,step):
    import report
    from report_model import SceneFigure
    images=[]
    for item in goal.spec.get('figures',[]):
        scene=ctx.goals[item['scene']].spec
        path=ctx.inputs.paths[scene['image']]
        masks=ctx.inputs.json(scene['plan']).get('masks',[])
        figure=SceneFigure(ctx.inputs.data[path],path.suffix.lower(),tuple(masks))
        images.append((item['source'],figure,item['caption']))
    dest=ctx.journal.root/('report-'+goal.key)
    note=ctx.journal.root/('summary-'+goal.key+'.txt')
    check=ctx.check
    check()
    reuse=ctx.resume and os.path.lexists(dest)
    if goal.key in ctx.journal.published:
        require(reuse and os.path.lexists(note),'MISSING_VERIFIED_OUTPUT')
    if not reuse:
        step('compose')
        require(not os.path.lexists(note),'INCOMPLETE_OUTPUT')
        report.run(plan,dest,figures=images,before_save=check)
    step('reopen')
    verify=report.run(plan,dest,figures=images,verify=True)
    require(verify['verified'],'REPORT_MISMATCH')
    check()
    review=summary.get('review_either',summary['review'])
    content=(f"{plan['title']}\n대조 항목 {summary['keys']}건\n대표값 일치 {summary['counts']['agree']}건\n"
             f"확인 필요 {review}건\n세부 사항은 같은 작업의 Excel 및 Word 보고서를 확인하세요.\n").encode()
    if not (reuse and os.path.lexists(note)):
        with checked_path(note,destination=True).open('xb') as stream:stream.write(content)
    require(read_local(note,{'.txt'},65536)==content,'NOTE_CHANGED')
    return dict(verified=True,reused=reuse,figures=len(images),
                outputs=[dest.name+'/'+report.BOOK,dest.name+'/'+report.BRIEF,note.name])


def execute(goal,ctx):
    spec=goal.spec
    kind=goal.kind
    inputs=ctx.inputs
    def step(label):
        ctx.progress.check()
        ctx.progress.emit(goal.key,label)
    if kind=='web':
        from page_bridge import page_data
        step('validate')
        page=page_data(inputs.json(spec['page'],MIB),spec['url'])
        step('inspect')
        return dict(rows=len(page['table']['rows']),columns=len(page['table']['headers']),
                    captions=len(page['figures'])),page
    if kind=='find':
        result,details=search(spec,inputs,step)
        ctx.partial[goal.key]=result
        if spec.get('require_unique'):
            require(set(result['matches'])=={'unique'},'SEARCH_REVIEW_REQUIRED')
        return result,details
    if kind=='scene':return scene(spec,inputs,step,ctx.progress.check)
    if kind=='study':
        import study,study_report
        step('extract')
        pages={k:ctx.reads[v] for k,v in spec['pages'].items()}
        plan=inputs.json(spec['plan'],MIB)
        step('compare')
        data=study.analyze(plan,pages,ctx.progress.check)
        result=dict(summary=data['summary'])
        ctx.partial[goal.key]=result
        if spec.get('require_agreement'):require(not data['summary']['review'],'REVIEW_REQUIRED')
        result.update(study_report.write(data,goal,ctx,step))
        return result,data
    if kind=='percentages':
        import percent_labels,picture
        step('decode')
        path=inputs.paths[spec['image']]
        image=picture.image_from_bytes(inputs.read(path,picture.FORMATS),path.suffix.lower())
        step('inspect')
        details=percent_labels.analyze(image,inputs.json(spec['plan']),ctx.progress.check)
        states=Counter(row['status'] for row in details['regions'])
        result=dict(ocr_calls=details['ocr_calls'],counts=dict(states),readings=details['regions'])
        ctx.partial[goal.key]=result
        require(not states['conflict'] and not states['unreadable'] and
                not (spec.get('require_literal',True) and states['check_unit']),'PERCENT_REVIEW_REQUIRED')
        return result,None
    if kind=='confirm':
        from confirm import confirm
        step('reopen')
        result=confirm(inputs.json(spec['plan']),*(inputs.paths[spec[k]] for k in ('xlsx','docx','txt')),
                       reader=inputs.read)
        ctx.partial[goal.key]=result
        require(result['verified'],'DOCUMENT_MISMATCH')
        return result,None
    if kind=='window':
        from desktop_goal import observe
        step('locate')
        ctx.check()
        result=observe(inputs.json(spec['target']),goal.key in ctx.focus,ctx.opening.get(goal.key),ctx.progress,
                       lambda:step('inspect'))
        check_visual(result.get('visual',{}))
        return dict(app=result['app'],launched=result['launched'],foreground=result['foreground'],
                    controls=len(result.get('controls',[])),regions=len(result.get('visual',{}).get('regions',[]))),result
    require(kind in ('report','compare'),'UNKNOWN_GOAL')
    import evidence,tables
    step('extract')
    plan=bind_pages(inputs.json(spec['plan']),spec.get('pages',{}),ctx.reads)
    paths=sources(spec,inputs)
    if paths:plan=tables.collect(plan,paths,reader=inputs.read)
    step('compare')
    data=evidence.reconcile(plan)
    summary=data['summary']
    result=dict(summary=summary)
    ctx.partial[goal.key]=result
    if spec.get('require_agreement'):
        require(not summary.get('review_either',summary['review']) and
                not summary.get('interval_counts',{}).get('separate'),'REVIEW_REQUIRED')
    if kind=='report':result.update(verified_report(plan,summary,goal,ctx,step))
    return result,data

"""Authenticated disposable web observations. No CSS, script, password or cookie inputs."""
from __future__ import annotations
import base64
import io
import re
from urllib.parse import urlsplit

import chrome_access as access
import web_grid
import web_steps
from evidence import label
from local_files import encode,require


def indexes(items):
    require(type(items) is list and len(items)<=3 and
            all(type(i) is int and 1<=i<=32 for i in items) and len(set(items))==len(items),'CHECK_WEB_INDEX')


def public_text(value,limit=100):
    require(type(value) is str and value.strip()==value and label(value,limit)==value,'CHECK_WEB_STRING')


def validate(request):
    require(type(request) is dict,'CHECK_WEB_TASK')
    if request.get('op')=='login':
        require(set(request)=={'op','url','return_url','marker'},'CHECK_AUTH_SCOPE')
        start,end=(access.url(request[k]) for k in ('url','return_url'))
        require(start!=end and urlsplit(start).netloc==urlsplit(end).netloc,'CHECK_AUTH_SCOPE')
        public_text(request['marker'],72)
        require(re.fullmatch(r'[\w .!-]{2,72}',request['marker']),'CHECK_AUTH_SCOPE')
        return
    require(set(request)=={'op','tasks'} and request['op']=='explore','CHECK_WEB_TASK')
    items=request['tasks']
    require(type(items) is list and 1<=len(items)<=3,'CHECK_WEB_TASK')
    actions=images=0
    for task in items:
        require(type(task) is dict and {'url'}<=task.keys()<=
                {'url','action','images','tables','steps','catalog','ocr'},'CHECK_WEB_TASK')
        access.url(task['url'])
        for name in ('images','tables'):indexes(task.get(name,[]))
        web_steps.validate(task)
        if 'steps' in task:actions+=1
        images+=len(task.get('images',[]))
        if 'action' not in task:continue
        actions+=1
        a=task['action']
        require(type(a) is dict and a.get('kind') in ('expand','select','filter','search'),'CHECK_WEB_ACTION')
        key='label' if a['kind'] in ('expand','select') else 'query'
        require(set(a)=={'kind',key},'CHECK_WEB_ACTION')
        public_text(a[key])
        if key=='query':require(a[key][0].isalnum() and re.fullmatch(r"[\w .,'()_-]+",a[key]),'CHECK_SEARCH')
    require(len(set(t['url'] for t in items))==len(items) and actions<=1 and images<=3 and
            len(encode(request))<7800,'CHECK_WEB_TASK')


def code(reason):
    require(type(reason) is str and re.fullmatch('[A-Z_]{2,50}',reason),'CHECK_WEB_RESULT')


def check_pixels(item):
    from PIL import Image
    require(set(item)=={'index','width','height','png'} and
            type(item['width']) is int and 1<=item['width']<=880 and
            type(item['height']) is int and 1<=item['height']<=700 and
            type(item['png']) is str and len(item['png'])<=950000,'CHECK_IMAGE')
    raw=base64.b64decode(item['png'],validate=True)
    with Image.open(io.BytesIO(raw)) as im:
        require(im.format=='PNG' and im.size==(item['width'],item['height']) and
                not getattr(im,'is_animated',False),'CHECK_IMAGE')
        im.verify()


def check_scene(scene,task):
    require(type(scene) is dict and scene.get('url')==task['url'],'WRONG_PAGE')
    if 'problem' in scene:
        require(set(scene)=={'url','problem'},'CHECK_WEB_RESULT')
        code(scene['problem'])
        return
    fields={'url','sent','effect','title','heading','controls','searches','blocks','images','pixels','tables','data'}
    kind=task.get('action',{}).get('kind')
    if task.get('catalog'):
        fields.add('catalog')
        web_steps.catalog(scene.get('catalog'))
    if 'steps' in task:
        fields.add('workflow')
        kind='sequence'
        web_steps.workflow(scene.get('workflow'),task['steps'],scene.get('sent'))
    if kind=='filter':fields.update(['beforeRows','afterRows'])
    require(set(scene)==fields and type(scene['sent']) is bool,'CHECK_WEB_RESULT')
    modes={None:{'observed':False},'expand':{'already_met':False,'state_changed':True},
           'select':{'already_met':False,'state_changed':True},'filter':{'input_matched':True},
           'search':{'search_result':True}}
    if kind=='sequence':require(scene['effect']=='sequence','CHECK_WEB_EFFECT')
    else:require(modes[kind].get(scene['effect']) is scene['sent'],'CHECK_WEB_EFFECT')
    if kind=='filter':
        require(all(type(scene[n]) is int and 0<=scene[n]<=350 for n in ('beforeRows','afterRows')),'CHECK_WEB_RESULT')
    for k in ('title','heading'):label(scene[k],200,True)
    for field,limit in [('controls',30),('searches',8),('images',32),('pixels',3),('tables',32),('data',3),('blocks',26)]:
        require(type(scene[field]) is list and len(scene[field])<=limit,'CHECK_WEB_RESULT')
    for record in scene['blocks']:
        require(type(record) is dict and set(record)=={'kind','text'} and record['kind'] in
                ('h1','h2','h3','p','figcaption'),'CHECK_WEB_RESULT')
        label(record['text'],500)
    for r in scene['controls']:
        require(type(r) is dict and set(r)=={'kind','active','label'} and type(r['active']) is bool
                and r['kind'] in ('expand','select'),'CHECK_WEB_RESULT')
        label(r['label'],100)
    for r in scene['searches']:
        require(type(r) is dict and set(r)=={'kind','label'} and r['kind'] in
                ('filter','search','unavailable'),'CHECK_WEB_RESULT')
        label(r['label'],130,True)
    for i,r in enumerate(scene['images'],1):
        require(type(r) is dict and set(r)=={'index','kind','width','height','label'} and
                type(r['index']) is int and r['index']==i and r['kind'] in ('img','canvas','svg') and
                all(type(r[k]) is int and 0<=r[k]<=1000000 for k in ('width','height')),'CHECK_IMAGE')
        label(r['label'],130,True)
    for i,r in enumerate(scene['tables'],1):
        require(type(r) is dict and set(r)=={'index','rows','caption'} and type(r['index']) is int and
                r['index']==i and type(r['rows']) is int and r['rows']>=0,'CHECK_TABLE')
        label(r['caption'],130,True)
    for name,key in (('pixels','images'),('data','tables')):
        items=scene[name]
        require([r.get('index') for r in items]==task.get(key,[]),'CHECK_WEB_INDEX')
        for position,r in enumerate(items):
            require(type(r['index']) is int,'CHECK_WEB_INDEX')
            if 'problem' in r:
                require(set(r)=={'index','problem'},'CHECK_WEB_RESULT')
                code(r['problem'])
            elif name=='pixels':check_pixels(r)
            elif 'groups' in r:
                items[position]=web_grid.decode(r)
            else:
                require(set(r)=={'index','rows','truncated'} and type(r['rows']) is list and
                        len(r['rows'])<=80 and type(r['truncated']) is bool,'CHECK_TABLE')
                for row in r['rows']:
                    require(type(row) is list and 1<=len(row)<=16,'CHECK_TABLE')
                    for v in row:label(v,180,True)


def check(result,request):
    if request['op']=='login':
        require(type(result) is dict and set(result)=={'login_seen','return_confirmed','credential_input','user_tab_open'}
                and result['login_seen'] is True and result['return_confirmed'] is True and
                result['credential_input'] is False and result['user_tab_open'] is True,'CHECK_AUTH_RESULT')
        return result
    require(type(result) is dict and set(result)=={'scenes'} and type(result['scenes']) is list and
            len(result['scenes'])==len(request['tasks']),'CHECK_WEB_RESULT')
    for scene,task in zip(result['scenes'],request['tasks']):check_scene(scene,task)
    return result


def run(op,args,cancelled=None):
    import chrome_link as link
    require(type(args) is dict and 'op' not in args,'CHECK_WEB_TASK')
    payload=dict(op=op,**args)
    validate(payload)
    cfg=link.load_config(link.home())
    require(cfg.get('optional_https') and cfg.get('interactive_web'),'WEB_EXTENSION_23_REQUIRED')
    exchange=link.Exchange(cfg,payload)
    result=link._exchange(exchange,150 if op=='login' else 40,cancelled)
    require(exchange.authenticated and exchange.finished and result==exchange.result and not exchange.error,
            'UNVERIFIED_RESPONSE')
    if op=='login':return dict(status='returned',**result)
    previews=[]
    ocr_jobs=[]
    details={}
    incomplete=False
    for n,(scene,task) in enumerate(zip(result['scenes'],payload['tasks']),1):
        if scene.get('problem'):
            incomplete=True
            continue
        if 'workflow' in scene:
            run_details=scene['workflow']
            if not run_details['complete']:incomplete=True
            run_details['panel_review']=[r['number'] for r in run_details['receipts'] if r.get('panel')=='background']
            if run_details['panel_review']:incomplete=True
        for item in scene['pixels']:
            if 'png' in item:
                import web_vision
                raw=base64.b64decode(item['png'],validate=True)
                if not web_vision.rendered(raw):
                    item.pop('png')
                    item['problem']='IMAGE_NOT_RENDERED'
                    incomplete=True
                    continue
                item['source']=next((im['kind'] for im in scene['images'] if im['index']==item['index']),'unknown')
                if task.get('ocr'):ocr_jobs.append((item,raw))
                item['preview_id']=f"page{n}.image{item['index']}"
                previews.append(dict(id=item['preview_id'],png=item.pop('png')))
            else:incomplete=True
        if any('problem' in item or item['truncated'] or not item['rows'] for item in scene['data']):incomplete=True
    if ocr_jobs:
        from request_metrics import phase
        phase('image_ocr')
        readings,details['image_processing']=web_vision.recognize_many(
            [raw for _,raw in ocr_jobs],cancelled=cancelled)
        require(len(readings)==len(ocr_jobs),'CHECK_IMAGE_BATCH')
        for (item,_),reading in zip(ocr_jobs,readings):
            item['ocr']=reading
            if reading['status']!='read' or reading.get('sign_review',{}).get('conflicts'):incomplete=True
        phase('verify')
    require(cancelled is None or not cancelled.is_set(),'REQUEST_CANCELLED')
    return dict(status='review' if incomplete else 'observed',untrusted_content=True,automatic_retry=False,
                previews=previews,preview_ids=[p['id'] for p in previews],**details,**result)

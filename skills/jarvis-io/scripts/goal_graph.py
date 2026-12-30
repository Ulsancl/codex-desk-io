"""Compile declarative, bounded goals. No paths, commands, grants or UI actions in a plan."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re

from local_files import MIB,checked_path,decode,encode,read_local,require

# Names of required file bindings, allowed options, and engine-owned stages.
KINDS={
    'report':('plan','sources pages figures require_agreement','extract compare compose reopen'),
    'compare':('plan','sources pages require_agreement','extract compare'),
    'study':('plan','pages require_agreement prepare_documents','extract compare compose reopen'),
    'scene':('image plan','previous','decode inspect'),
    'percentages':('image plan','require_literal','decode inspect'),
    'confirm':('plan xlsx docx txt','','reopen'),
    'web':('page','url','validate inspect'),
    'window':('target','','locate inspect'),
    'find':('plan','sources require_unique','scan verify'),
}
EXTENSIONS={'.json','.csv','.tsv','.pdf','.ods','.xlsx','.docx','.pptx','.hwp','.hwpx',
            '.odt','.odp','.txt','.md','.png','.bmp','.jpg','.jpeg','.webp','.tif','.tiff'}


def name(value):
    require(type(value) is str and re.fullmatch('[a-z][a-z0-9_-]{0,31}',value)
            and not re.fullmatch(r'aux|prn|nul|con|com[0-9]|lpt[0-9]',value),'INVALID_ALIAS')
    return value


def digest(data):
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Goal:
    spec:dict
    needs:tuple
    inputs:tuple
    stages:tuple

    @property
    def key(self):return self.spec['id']

    @property
    def kind(self):return self.spec['kind']

    def describe(self):
        return dict(id=self.key,kind=self.kind,needs=self.needs,inputs=self.inputs,stages=self.stages,
                    lane='desktop' if self.kind=='window' else 'local')


def compile_goals(plan):
    require(type(plan) is dict and set(plan)=={'schema','goals'} and type(plan['schema']) is int
            and plan['schema']==1 and type(plan['goals']) is list and 1<=len(plan['goals'])<=32,
            'CHECK_GOALS')
    goals={}
    for g in plan['goals']:
        require(type(g) is dict and type(g.get('kind')) is str and g['kind'] in KINDS,'UNKNOWN_GOAL')
        key=name(g.get('id'))
        require(key not in goals,'DUPLICATE_GOAL')
        required,options,stages=KINDS[g['kind']]
        required=required.split()
        require(set(required)<=g.keys() and set(g)<={'id','kind','needs',*required,*options.split()},
                'CHECK_GOAL_FIELDS')
        needs=g.get('needs',[])
        require(type(needs) is list and len(needs)<=31 and len(set(map(name,needs)))==len(needs),
                'INVALID_DEPENDENCIES')
        deps=list(needs)
        inputs=[name(g[field]) for field in required]
        if 'previous' in g:inputs.append(name(g['previous']))
        for field in ('sources','pages'):
            refs=g.get(field,{})
            require(type(refs) is dict and len(refs)<=16,'CHECK_SOURCES')
            for source,alias in refs.items():
                name(source)
                if field=='sources':inputs.append(name(alias))
                elif name(alias) not in deps:deps.append(alias)
        require(not set(g.get('sources',{})).intersection(g.get('pages',{})),'DUPLICATE_SOURCE')
        figures=g.get('figures',[])
        require(type(figures) is list and len(figures)<=4,'CHECK_FIGURES')
        for item in figures:
            from evidence import label
            require(type(item) is dict and set(item)=={'source','scene','caption'},'CHECK_FIGURES')
            name(item['source'])
            label(item['caption'],180)
            if name(item['scene']) not in deps:deps.append(item['scene'])
        require(type(g.get('require_agreement',False)) is bool,'CHECK_AGREEMENT')
        require(type(g.get('require_unique',False)) is bool,'CHECK_UNIQUE')
        require(type(g.get('require_literal',False)) is bool,'CHECK_LITERAL')
        if g['kind']=='web':
            from page_bridge import public_url
            public_url(g.get('url'))
        if g['kind']=='find':require(g.get('sources'),'CHECK_SOURCES')
        if g['kind']=='study':
            require(g.get('pages'),'BIND_STUDY_PAGES')
            require(type(g.get('prepare_documents',False)) is bool,'CHECK_PREPARATION')
        goals[key]=Goal(g,tuple(deps),tuple(dict.fromkeys(inputs)),tuple(stages.split()))
    for goal in goals.values():
        require(set(goal.needs)<=goals.keys(),'UNKNOWN_DEPENDENCY')
        require(all(goals[k].kind=='web' for k in goal.spec.get('pages',{}).values()),'PAGE_GOAL_REQUIRED')
        for item in goal.spec.get('figures',[]):
            scene=goals[item['scene']]
            require(scene.kind=='scene' and 'previous' not in scene.spec and
                    goal.spec.get('sources',{}).get(item['source'])==scene.spec['image'],'SCENE_SOURCE_MISMATCH')
    pending=set(goals)
    while pending:
        ready={k for k in pending if not pending.intersection(goals[k].needs)}
        require(ready,'CYCLIC_DEPENDENCIES')
        pending-=ready
    return goals


class Inputs:
    """Bounded immutable snapshot. Recheck identities before publishing or resuming a job."""
    def __init__(self,plan,goals,pairs):
        aliases={k for goal in goals.values() for k in goal.inputs}
        names=[name(k) for k,_ in pairs]
        require(len(names)==len(aliases)<=64 and set(names)==aliases,'BIND_EXACT_INPUTS')
        self.paths={}
        self.data={}
        self.stamps={}
        self.hashes={}
        remaining=128*MIB
        for key,raw in sorted(pairs):
            path=checked_path(raw)
            require(path.suffix.lower() in EXTENSIONS,'UNEXPECTED_FILE_TYPE')
            self.paths[key]=path
            if path not in self.data:
                info=path.stat()
                data=read_local(path,EXTENSIONS,min(remaining,32*MIB))
                remaining-=len(data)
                self.stamps[path]=self.stamp(info)
                self.data[path]=data
                self.hashes[path]=digest(data)
        self.check()
        self.signature=digest(encode([plan,[[k,str(p),self.hashes[p]] for k,p in sorted(self.paths.items())]]))

    @staticmethod
    def stamp(info):
        return (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)

    def check(self):
        for path,stamp in self.stamps.items():
            require(self.stamp(checked_path(path).stat())==stamp,'INPUT_CHANGED')

    def read(self,path,extensions,limit=32*MIB):
        path=Path(path)
        require(path in self.data and path.suffix.lower() in extensions,'UNEXPECTED_FILE_TYPE')
        require(len(self.data[path])<=limit,'FILE_TOO_LARGE')
        return self.data[path]

    def json(self,key,limit=4*MIB):
        return decode(self.read(self.paths[key],{'.json'},limit))

"""Bounded search over explicitly authorized state transitions. No Windows or I/O dependency."""
from collections import deque
from dataclasses import dataclass
import re
import unicodedata

from window_frame import require

STATES={'checkbox':('off','on'),'radio':('clear','selected'),'tab_item':('clear','selected'),
        'button':('enabled','disabled'),'text':('shown',)}
MAX_STEPS=8
MAX_NODES=4096
IDENTIFIER=re.compile(r'[A-Za-z][A-Za-z0-9_-]{0,35}')


def label(s):
    require(type(s) is str and 0<len(s)<=128 and s==s.strip() and
            all(unicodedata.category(v) not in ('Cc','Cf','Cs','Zl','Zp') for v in s),'CHECK_CONTROL_LABEL')


def key(s):
    require(type(s) is str and IDENTIFIER.fullmatch(s),'CHECK_CONTROL_ID')
    return s


def satisfies(actual,wanted):
    return all(actual.get(k)==v for k,v in wanted.items())


@dataclass(frozen=True)
class Action:
    name:str
    press:str
    when:dict
    expect:dict


class Model:
    def __init__(self,selectors,goal=None,actions=None,limit=6,settle_ms=1400,*,via=None):
        require(type(selectors) is list and 1<=len(selectors)<=12,'CHECK_TARGETS')
        require(type(limit) is int and 1<=limit<=MAX_STEPS and
                type(settle_ms) is int and 250<=settle_ms<=2500,'CHECK_GOAL_LIMIT')
        self.limit=limit
        self.settle=settle_ms
        self.targets={}
        unique=set()
        for v in selectors:
            require(type(v) is dict and {'id','role','name_is'}<=v.keys()<=
                    {'id','role','name_is','within'},'CHECK_TARGETS')
            tag=key(v['id'])
            label(v['name_is'])
            require(type(v['role']) is str and v['role'] in STATES,'CHECK_CONTROL_ROLE')
            signature=(v['role'],v['name_is'])
            require(tag not in self.targets and signature not in unique,'DUPLICATE_TARGET')
            unique.add(signature)
            if 'within' in v:
                rect=v['within']
                require(type(rect) is list and len(rect)==4 and all(type(x) is int and 0<=x<=65536 for x in rect)
                        and min(rect[2:])>0,'BAD_REGION')
            self.targets[tag]=dict(v)
        self.goals=self.facts(goal) if goal is not None else {}
        self.via=[]
        self.previews={}
        if via is not None:
            require(self.goals and actions is not None and type(via) is list and 1<=len(via)<=5,
                    'CHECK_INTERMEDIATE_GOALS')
            for item in via:
                require(type(item) is dict and {'id','goal'}<=item.keys()<={'id','goal','preview_controls'},
                        'CHECK_INTERMEDIATE_GOALS')
                tag=key(item['id'])
                facts=self.facts(item['goal'])
                require(facts!=self.goals and all(tag!=v for v,_ in self.via)
                        and all(facts!=v for _,v in self.via),'DUPLICATE_INTERMEDIATE_GOAL')
                self.via.append((tag,facts))
                if 'preview_controls' in item:
                    from control_images import resolve
                    self.previews[tag]=resolve(item['preview_controls'],facts,self.targets)
                    require(sum(map(len,self.previews.values()))<=6,'CHECK_INTERMEDIATE_PREVIEW')
        self.actions=[]
        if actions is None:
            # A requested checkbox or selected item describes a single reversible
            # state change. A push button never gets an inferred side effect.
            for tag,state in self.goals.items():
                role=self.targets[tag]['role']
                if role=='checkbox' or (role in ('radio','tab_item') and state=='selected'):
                    current=next(x for x in STATES[role] if x!=state)
                    self.actions.append(Action(tag,tag,{tag:current},{tag:state}))
        else:
            require(self.goals and type(actions) is list and 1<=len(actions)<=12,'CHECK_GOAL_ACTIONS')
            names=set()
            buttons=set()
            for rule in actions:
                require(type(rule) is dict and set(rule)=={'id','press','when','expect'},'CHECK_GOAL_ACTION')
                who=key(rule['press'])
                name=key(rule['id'])
                require(who in self.targets and name not in names and who not in buttons,'DUPLICATE_ACTION')
                names.add(name)
                buttons.add(who)
                role=self.targets[who]['role']
                require(role!='text','CONTROL_READ_ONLY')
                before=self.facts(rule['when'])
                after=self.facts(rule['expect'])
                require(not satisfies(before,after),'NO_OBSERVABLE_EFFECT')
                if role=='checkbox':
                    require(who in before and who in after and before[who]!=after[who],'EXPLICIT_TOGGLE_REQUIRED')
                if role in ('radio','tab_item'):
                    require(before.get(who)=='clear' and after.get(who)=='selected','EXPLICIT_SELECTION_REQUIRED')
                if role=='button':require(before.get(who,'enabled')=='enabled','CONTROL_DISABLED')
                self.actions.append(Action(name,who,before,after))

    def facts(self,facts):
        require(type(facts) is dict and 1<=len(facts)<=len(self.targets),'CHECK_GOAL_FACTS')
        for tag,v in facts.items():
            require(type(tag) is str and tag in self.targets and type(v) is str
                    and v in STATES[self.targets[tag]['role']],'CHECK_GOAL_FACTS')
        return facts.copy()

    def advance(self,state,reached):
        """Count a prefix of ordered observations. Missing facts never satisfy a goal."""
        require(type(reached) is int and 0<=reached<=len(self.via),'CHECK_INTERMEDIATE_PROGRESS')
        while reached<len(self.via) and satisfies(state,self.via[reached][1]):reached+=1
        return reached

    def complete(self,state,reached):
        return reached==len(self.via) and satisfies(state,self.goals)

    def route(self,screen,used=frozenset(),*,reached=0):
        """Find a shortest admissible plan. Only its first edge may be dispatched."""
        initial=values(screen)
        reached=self.advance(initial,reached)
        if self.complete(initial,reached):return []
        seen=set()
        queue=deque([(initial,(),frozenset(used),reached)])
        while queue:
            state,path,spent,prefix=queue.popleft()
            if len(spent)>=self.limit:continue
            for action in self.actions:
                who=action.press
                if who in spent or not satisfies(state,action.when) or satisfies(state,action.expect):continue
                if not path:
                    hit=screen.get(who)
                    if not hit or hit.get('enabled') is not True or hit['state']=='unknown':continue
                updated=state|action.expect
                step=path+(action,)
                possible=self.advance(updated,prefix)
                if self.complete(updated,possible):return list(step)
                visited=spent|{who}
                ident=tuple(sorted(updated.items())),visited,possible
                if ident in seen:continue
                seen.add(ident)
                require(len(seen)<=MAX_NODES,'GOAL_SEARCH_LIMIT')
                queue.append((updated,step,visited,possible))
        return None


def values(view):
    return {name:v['state'] for name,v in view.items() if v.get('state') not in ('unknown',None)}


def delta(before,after):
    return dict(appeared=sorted(after.keys()-before.keys()),gone=sorted(before.keys()-after.keys()),
                moved=sorted(k for k in before.keys()&after.keys() if before[k]['box']!=after[k]['box']),
                state_changed=sorted(k for k in before.keys()&after.keys()
                   if (before[k]['state'],before[k]['enabled'])!=(after[k]['state'],after[k]['enabled'])))

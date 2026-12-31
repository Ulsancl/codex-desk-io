"""Short-lived visual references for the next plan. Store hashes and geometry only."""
from __future__ import annotations
from dataclasses import dataclass
from freshness import remaining,stamp
from window_frame import require
import native,semantic_controls


@dataclass(frozen=True)
class Landmark:
    role:str
    box:tuple
    state:str
    pixels:str


@dataclass(frozen=True)
class Scope:
    binding:object
    created:dict
    area:tuple
    marks:dict

    @classmethod
    def collect(cls,win,b,area,rows,images):
        require(len(rows)==len(images),'CONTROL_CHANGED')
        marks={}
        for item,img in zip(rows,images):
            if (item.get('visual_text')!='matched' or not item.get('unique_in_area') or
                not item.get('enabled') or item['state']=='unknown'):continue
            code=native.digest((item['role'],item['label']))
            require(code not in marks,'AMBIGUOUS_CONTROL')
            marks[code]=Landmark(item['role'],tuple(item['box']),item['state'],native.framehash(img))
        return cls(b,stamp(win),tuple(area),marks)

    def select(self,model):
        chosen={}
        for name,spec in model.targets.items():
            require('within' not in spec,'USE_ORIGINAL_SCAN_AREA')
            code=native.digest((spec['role'],spec['name_is']))
            mark=self.marks.get(code)
            require(mark and spec['role']==mark.role,'NOT_CONFIRMED_IN_SCAN')
            chosen[name]=mark
        for spec in model.targets.values():spec['within']=list(self.area)
        return chosen

    def verify(self,win,b,model,chosen):
        remaining(win,self.created)
        require(self.binding==b and chosen.keys()==model.targets.keys(),'SCAN_STALE')
        previous={name:dict(box=list(mark.box)) for name,mark in chosen.items()}
        current=semantic_controls.refresh(win,b,model.targets,previous)
        require(current and current.keys()==chosen.keys(),'SCAN_STALE')
        x,y,width,height=self.area
        frame=native.stable_frame(win,b,(x,y,x+width,y+height))
        for name,mark in chosen.items():
            item=current[name]
            l,t,w,h=mark.box
            require(item['state']==mark.state and item['enabled'] and tuple(item['box'])==mark.box and
                    native.framehash(frame.crop((l,t,l+w,t+h)))==mark.pixels,'SCAN_STALE')
        remaining(win,self.created)
        return current

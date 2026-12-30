"""One-use, session-local comparison of authorized, masked read-only regions."""
from __future__ import annotations

from hashlib import sha256
import json
import re
import secrets
import time
from typing import NamedTuple

from local_ocr import region
from window_frame import require
import visual
import field_review
import preview_tiles
from frame_digest import rgb_digest


TTL=45_000


class Baseline(NamedTuple):
    token:str
    tick:int
    request:bytes
    identity:str
    pixels:tuple[bytes,...]
    wall_ms:int


def _request_key(plan):
    # Keep no paths, filenames, text, OCR output or image data between requests.
    fields={k:v for k,v in plan.items() if k not in ('wait_for_target_ms','op')}
    return sha256(json.dumps(fields,ensure_ascii=True,sort_keys=True,
                             separators=(',',':')).encode('ascii')).digest()


def _fingerprints(image,options,check,*,tiles=False):
    """Only visible pixels influence comparison, including at mask boundaries."""
    visual.validate(options,image.size)
    seen={}
    hashes=[]
    remaining=2*visual.MAX_PIXELS
    worst_ocr=0
    blocks=0
    for area in options['regions']:
        check()
        rect=region(image.size,area.get('crop'))
        l,t,r,b=rect
        pixels=(r-l)*(b-t)
        if area.get('ocr'):
            scale=area.get('scale','auto')
            worst_ocr+=pixels*(9 if scale=='auto' else scale*scale)
            if area.get('review'):worst_ocr+=field_review.reserve(r-l,b-t)
        if rect not in seen:
            remaining-=pixels
            require(remaining>=0,'COMPARE_BUDGET_EXCEEDED')
            part,_=visual._masked(image,rect,options.get('masks',[]))
            if tiles:
                blocks+=preview_tiles.count(*part.size)
                require(blocks<=preview_tiles.MAX_BLOCKS,'COMPARE_BUDGET_EXCEEDED')
                seen[rect]=preview_tiles.fingerprints(part,check)
            else:
                seen[rect]=rgb_digest(part,check=check)
        hashes.append(seen[rect])
    # Preserve adaptive scale allocation if several OCR jobs share a tight budget.
    return tuple(hashes),worst_ocr<=2*visual.MAX_PIXELS


class Comparison:
    def __init__(self,mode,plan,previous,resume,*,change_preview=False):
        require(type(mode) is str and re.fullmatch(r'start|frame_[0-9a-f]{32}',mode),
                'INVALID_COMPARISON')
        require('regions' in plan and 'hwnd' in plan and not plan.get('prepare')
                and (plan['app']=='calculator' or 'document' in plan),'COMPARE_NAMED_REGIONS')
        # A question about a single pixel or predicate must not create a change
        # detector for the rest of a potentially sensitive field.
        require(all(a.get('preview') or 'grid' in a or a.get('ocr') and 'find' not in a for a in plan['regions']),
                'COMPARE_VISIBLE_REGIONS')
        self.focus=change_preview
        if change_preview:
            require(all(a.get('preview') and set(a)<={'id','crop','preview','max_edge'}
                        for a in plan['regions']),'PREVIEW_REGIONS_ONLY')
        self.key=_request_key(plan|{'change_preview':change_preview})
        self.previous=None
        self.new=None
        if mode!='start':
            require(not resume and previous and secrets.compare_digest(previous.token,mode),
                    'COMPARISON_EXPIRED_OR_USED')
            require(previous.request==self.key,'COMPARISON_SCOPE_CHANGED')
            self.previous=previous

    def check_target(self,identity,tick):
        previous=self.previous
        if previous:
            wall=time.time_ns()//1_000_000-previous.wall_ms
            require(0<=tick-previous.tick<TTL and -2000<wall<TTL,'COMPARISON_EXPIRED_OR_USED')
            require(previous.identity==identity,'COMPARISON_TARGET_CHANGED')

    def measure(self,image,options,identity,tick,check):
        self.check_target(identity,tick)
        return _fingerprints(image,options,check,tiles=self.focus)

    def wait(self,image,options,identity,tick,check,refresh,timeout,*,clock=time.perf_counter,pause=time.sleep):
        """Sample just the pinned regions. Analyze once after an unchanged pair of new states."""
        require(self.previous and type(timeout) is int and 120<=timeout<=2500,'CHANGE_WAIT_SCOPE')
        start=clock()
        deadline=start+timeout/1000
        candidate=None
        seen=False
        first=0.
        frames=0
        while True:
            check()
            measurement=self.measure(image,options,identity,tick,check)
            hashes=measurement[0]
            frames+=1
            now=clock()
            changed=hashes!=self.previous.pixels
            if not changed:candidate=None
            else:
                seen=True
                if hashes!=candidate:first,candidate=now,hashes
                elif now-first>=.075 and now<=deadline:
                    state='settled'
                    break
            if now>=deadline or frames>=24:
                state='unstable' if changed else 'transient' if seen else 'timeout'
                break
            # Back off on unchanged frames. Check Escape/cancellation while waiting.
            interval=(max(.012,.075-(now-first)) if changed else min(.12,.03*(1+(frames-1)//2)))
            until=min(deadline,now+interval)
            for _ in range(10):
                check()
                delay=until-clock()
                if delay<=0:break
                pause(min(.016,delay))
            check()
            if clock()>=deadline:
                state='unstable' if changed else 'transient' if seen else 'timeout'
                break
            image,identity,tick=refresh()
        waited=round((clock()-start)*1000,3)
        if state=='unstable':
            self.new=None
            result=dict(size=list(image.size),regions=[],ocr_calls=0,read_only=True,
                        comparison='unstable',comparison_stopped='NO_STABLE_FRAME')
        else:
            result=self.analyze(image,options,identity,tick,check,measured=measurement)
        result['change_wait']=dict(status=state,samples=frames,elapsed_ms=waited)
        check()
        return result

    def analyze(self,image,options,identity,tick,check,*,measured=None):
        previous=self.previous
        self.new=None
        hashes,partial=measured or self.measure(image,options,identity,tick,check)
        areas=options['regions']
        changed=[a for i,a in enumerate(areas) if not previous or hashes[i]!=previous.pixels[i]]
        selected=changed if partial or not changed else areas
        details={}
        if self.focus and previous and changed:
            selected=[]
            for i,area in enumerate(areas):
                if hashes[i]==previous.pixels[i]:continue
                rect=region(image.size,area.get('crop'))
                crop,details[area['id']]=preview_tiles.focus(rect,previous.pixels[i],hashes[i])
                selected.append(area|{'crop':crop})
        if selected:
            out=visual.analyze(image,dict(options,regions=selected),check=check)
            if details:
                for row in out['regions']:row['change_preview']=details[row['id']]
        else:
            out={'size':list(image.size),'regions':[],'ocr_calls':0,'read_only':True}
        if previous:
            out.update(comparison='changed' if changed else 'unchanged',
                       changed_regions=[a['id'] for a in changed])
            if len(selected)!=len(changed):out['full_analysis']=True
        else:out.update(comparison='initial')
        # Missing OCR is not a reusable observation even for unchanged pixels.
        if all(row.get('ocr',{}).get('status','ok')=='ok' and
               row.get('grid',{}).get('status','ok')=='ok' and
               row.get('review',{}).get('status')!='unavailable' for row in out['regions']):
            self.new=Baseline('frame_'+secrets.token_hex(16),tick,self.key,identity,hashes,time.time_ns()//1_000_000)
        else:out['comparison_stopped']=('GRID_UNAVAILABLE' if any(
            row.get('grid',{}).get('status','ok')!='ok' for row in out['regions']) else 'OCR_UNAVAILABLE')
        check()
        return out

    def finish(self,now,result):
        if self.new:
            age=now-self.new.tick
            if 0<=age<TTL:
                result.update(frame_id=self.new.token,frame_ttl_ms=TTL-age)
                return self.new
            result['comparison_stopped']='EXPIRED'
        return None

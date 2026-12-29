"""One-use, session-local comparison of authorized, masked read-only regions."""
from __future__ import annotations

from hashlib import sha256
import json
import re
import secrets
from typing import NamedTuple

from local_ocr import region
from window_frame import require
import visual
import field_review


TTL=45_000


class Baseline(NamedTuple):
    token:str
    tick:int
    request:bytes
    identity:str
    pixels:tuple[bytes,...]


def _request_key(plan):
    # Keep no paths, filenames, text, OCR output or image data between requests.
    fields={k:v for k,v in plan.items() if k not in ('wait_for_target_ms','op')}
    return sha256(json.dumps(fields,ensure_ascii=True,sort_keys=True,
                             separators=(',',':')).encode('ascii')).digest()


def _fingerprints(image,options,check):
    """Only visible pixels influence comparison, including at mask boundaries."""
    visual.validate(options,image.size)
    seen={}
    hashes=[]
    remaining=2*visual.MAX_PIXELS
    worst_ocr=0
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
            # Avoid constructing one large packed copy of a high-resolution frame.
            digest=sha256()
            rows=max(1,1048576//(part.width*3))
            if rows>=part.height:
                digest.update(part.tobytes())
            else:
                for i in range(0,part.height,rows):
                    check()
                    digest.update(part.crop((0,i,part.width,min(i+rows,part.height))).tobytes())
            seen[rect]=digest.digest()
        hashes.append(seen[rect])
    # Preserve adaptive scale allocation if several OCR jobs share a tight budget.
    return tuple(hashes),worst_ocr<=2*visual.MAX_PIXELS


class Comparison:
    def __init__(self,mode,plan,previous,resume):
        require(type(mode) is str and re.fullmatch(r'start|frame_[0-9a-f]{32}',mode),
                'INVALID_COMPARISON')
        require('regions' in plan and 'hwnd' in plan and not plan.get('prepare')
                and (plan['app']=='calculator' or 'document' in plan),'COMPARE_NAMED_REGIONS')
        # A question about a single pixel or predicate must not create a change
        # detector for the rest of a potentially sensitive field.
        require(all(a.get('preview') or 'grid' in a or a.get('ocr') and 'find' not in a for a in plan['regions']),
                'COMPARE_VISIBLE_REGIONS')
        self.key=_request_key(plan)
        self.previous=None
        self.new=None
        if mode!='start':
            require(not resume and previous and secrets.compare_digest(previous.token,mode),
                    'COMPARISON_EXPIRED_OR_USED')
            require(previous.request==self.key,'COMPARISON_SCOPE_CHANGED')
            self.previous=previous

    def analyze(self,image,options,identity,tick,check):
        previous=self.previous
        if previous:
            require(0<=tick-previous.tick<TTL,'COMPARISON_EXPIRED_OR_USED')
            require(previous.identity==identity,'COMPARISON_TARGET_CHANGED')
        hashes,partial=_fingerprints(image,options,check)
        areas=options['regions']
        changed=[a for i,a in enumerate(areas) if not previous or hashes[i]!=previous.pixels[i]]
        selected=changed if partial or not changed else areas
        if selected:
            out=visual.analyze(image,dict(options,regions=selected),check=check)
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
            self.new=Baseline('frame_'+secrets.token_hex(16),tick,self.key,identity,hashes)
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

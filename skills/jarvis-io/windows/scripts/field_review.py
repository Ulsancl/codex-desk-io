"""Bounded second looks at a single approved line. Never infer or repair characters."""
from __future__ import annotations

import unicodedata

import local_ocr
from window_frame import require


MAX_AREA=2048*128
MAX_FIELDS=4
MAX_TEXT=256


def validate(area,width,height):
    require(area.get('ocr') and 'find' not in area and area.get('scale','auto')=='auto',
            'FIELD_REQUIRES_AUTO_OCR')
    if 'reference' in area:
        ref=area['reference']
        require(type(ref) is str and ref.strip() and len(ref)<=MAX_TEXT and
                all(unicodedata.category(c) not in ('Cc','Cf','Cs','Zl','Zp') for c in ref),
                'INVALID_REFERENCE')
    if width is not None:
        require(4<=width<=2048 and 4<=height<=256 and width*height<=MAX_AREA,
                'SINGLE_LINE_REGION_REQUIRED')


def reserve(width,height):
    # Both extra probes can be at most 3x, with a small canvas for short fields.
    return 2*max(48,width*3)*max(48,height*3)


def _variants(selected,height):
    if selected>=3:return (2,2.5)
    if selected>=2:return (2.5,3)
    if selected>=1.5:return (1.125,2)
    return (.75,1.125) if height>=60 else (1.25,1.75)


def _scale(image,ratio):
    from PIL import Image
    dims=tuple(max(1,round(n*ratio)) for n in image.size)
    view=image.resize(dims,Image.Resampling.LANCZOS)
    size=tuple(max(48,n) for n in dims)
    if dims==size:return view
    # Use only data from this masked, authorized crop for the background.
    colors=[view.getpixel(p) for p in ((0,0),(dims[0]-1,0),(0,dims[1]-1),(dims[0]-1,dims[1]-1))]
    bg=max(colors,key=colors.count)
    canvas=Image.new('RGB',size,bg)
    canvas.paste(view,tuple((n-m)//2 for n,m in zip(size,dims)))
    return canvas


def _normalize(value):
    # Keep internal spaces, case, currency, decimal punctuation, I/l/1 and O/0 separate.
    return unicodedata.normalize('NFC',value).strip()


def review(image,lang,selected,original,read,check):
    """Return observations only. An expected value has no effect on recognition."""
    reads=0
    observations=[(selected,original)]
    for factor in _variants(selected,image.height):
        check()
        view=_scale(image,factor)
        reads+=1
        try:
            lines=(read or local_ocr.read)(view,None,lang,1)
        except (ImportError,OSError,RuntimeError,ValueError):
            check()
            return dict(status='unavailable',reason='OCR_FAILED'),reads
        check()
        observations.append((factor,lines))
    candidates={}
    for factor,lines in observations:
        if len(lines)>1:
            return dict(status='inconclusive',reason='MULTIPLE_LINES'),reads
        text=_normalize(lines[0]['text']) if lines else ''
        if len(text)>MAX_TEXT:
            return dict(status='inconclusive',reason='FIELD_TOO_LONG'),reads
        if text:candidates.setdefault(text,[]).append(factor)
    found=sum(map(len,candidates.values()))
    state='conflict' if len(candidates)>1 else 'consistent' if found==3 else 'inconclusive'
    values=[dict(text=text,scales=scales) for text,scales in candidates.items()]
    return dict(status=state,attempts=3,blank=3-found,candidates=values),reads


def compare(observed,reference):
    out=dict(observed)
    if reference is not None:
        ref=_normalize(reference)
        values=observed.get('candidates',[])
        matches=sum(len(v['scales']) for v in values if v['text']==ref)
        out['reference_matches']=matches
        out['reference_status']=('consistent' if matches==3 else
                                 'conflict' if any(v['text']!=ref for v in values) else 'inconclusive')
    return out

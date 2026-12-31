"""Read only images the caller selected. OCR is local and opt-in."""
from __future__ import annotations

from io import BytesIO
import re
import unicodedata

_NUMBER=re.compile(r'[-+−±]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?%?')


def _clean(text):
    value=unicodedata.normalize('NFC',text).strip()
    if len(value)>120 or any(unicodedata.category(c) in ('Cc','Cf','Cs','Zl','Zp') for c in value):return ''
    return value


def tokens(lines,scale,size):
    width,height=size
    for line in lines:
        for word in line['words']:
            text=_clean(word['text'])
            x,y,w,h=word['box']
            if not text or min(w,h)<=0:continue
            a=max(0,x//scale)
            b=max(0,y//scale)
            right=min(width,(x+w+scale-1)//scale)
            bottom=min(height,(y+h+scale-1)//scale)
            if a<right and b<bottom:
                yield {'text':text,'box':[a,b,right-a,bottom-b]}


def similar(a,b):
    x,y,w,h=a['box']
    i,j,u,v=b['box']
    dx=max(0,min(x+w,i+u)-max(x,i))
    dy=max(0,min(y+h,j+v)-max(y,j))
    # Location and exact text are required. Do not match a nearby repeated
    # value or silently change punctuation to improve apparent agreement.
    return dx*dy*2>=max(w*h,u*v)


def reconcile(a,b):
    values=[]
    for token in a:
        options=[v for v in b if similar(token,v)]
        agrees=(len(options)==1 and token['text']==options[0]['text'] and
                sum(similar(options[0],item) for item in a)==1)
        number=bool(_NUMBER.fullmatch(token['text']))
        values.append(dict(token,agreement=agrees,numeric=number))
    return dict(status='read' if values else 'unreadable',words=values,
                agreeing_numbers=sum(v['agreement'] and v['numeric'] for v in values),
                unmatched_second=sum(not any(similar(item,t) for t in a) for item in b))


def _isolate(image,box,*,isolated=False):
    """Two local readings at different scales. Reject cropped/compound words."""
    import local_ocr
    from PIL import Image,ImageOps
    x,y,w,h=box
    margin=max(2,round(h/4))
    rect=(x-margin,y-margin,x+w+margin,y+h+margin)
    if rect[0]<0 or rect[1]<0 or rect[2]>image.width or rect[3]>image.height:return None
    if w*h>29000 or h<5 or w<3:return None
    patch=image.crop(rect)
    def make(factor,method):
        zoom=patch.resize((patch.width*factor,patch.height*factor),method)
        return ImageOps.expand(zoom,border=20,fill=patch.getpixel((0,0)))
    a,b=local_ocr.paired_words(make(2,Image.Resampling.BICUBIC),make(3,Image.Resampling.LANCZOS),None,
                              isolated=isolated)
    def one(lines):
        words=[word['text'] for line in lines for word in line['words']]
        return _clean(words[0]) if len(words)==1 else None
    first,second=one(a),one(b)
    return first if first and first==second and _NUMBER.fullmatch(first) else None


def refine(result,second,image,*,isolated=False):
    """A numeric disagreement stays unresolved unless exactly one whole-page
    candidate and both isolated readings agree. No substitution or rounding."""
    reviewed=resolved=0
    for item in result['words']:
        if reviewed>=12:break
        if item['agreement']:continue
        matches=[other for other in second if similar(item,other)]
        if len(matches)!=1:continue
        peer=matches[0]
        if sum(similar(other,peer) for other in result['words'])!=1:continue
        numeric={s for s in (item['text'],peer['text']) if _NUMBER.fullmatch(s)}
        if len(numeric)!=1:continue
        reviewed+=1
        try:candidate=_isolate(image,item['box'],isolated=isolated)
        except (OSError,ValueError,RuntimeError):continue
        if candidate not in numeric:continue
        item.update(text=candidate,numeric=True,agreement=True,confirmed_by_crop=True)
        resolved+=1
    result['agreeing_numbers']+=resolved
    result['numeric_review']={'checked':reviewed,'confirmed':resolved}
    return result


def recognize(raw,*,isolated=False):
    from PIL import Image
    import local_ocr
    try:
        with Image.open(BytesIO(raw)) as im:
            im.load()
            if im.mode!='RGBA':im=im.convert('RGBA')
            image=Image.new('RGB',im.size,'white')
            image.paste(im,mask=im.getchannel('A'))
        w,h=image.size
        large,small=(4,3) if w*h*25<=8_000_000 else (3,2)
        first=image.resize((w*large,h*large),Image.Resampling.BICUBIC)
        second=image.resize((w*small,h*small),Image.Resampling.LANCZOS)
        left,right=local_ocr.paired_words(first,second,None,isolated=isolated)
        a,b=list(tokens(left,large,(w,h))),list(tokens(right,small,(w,h)))
        # Keep the result compact. Never call a truncated match unique.
        if len(a)>240 or len(b)>240:
            return {'status':'too_dense','words':[],'agreeing_numbers':0}
        from web_symbol import inspect_labels
        data=refine(reconcile(a,b),b,image,isolated=isolated)
        result=inspect_labels(data,b,image,similar,_NUMBER,isolated=isolated)
        for word in result['words']:
            if word['numeric'] and word['text'].startswith('±'):word['value_kind']='plus_minus'
        return result|{'scales':[large,small],'width':w,'height':h}
    except (OSError,ImportError,ValueError,RuntimeError):
        return {'status':'unavailable','words':[],'agreeing_numbers':0}


def recognize_many(frames,*,cancelled=None,workers=2):
    """OCR only this signed response. Bound native memory and never share a
    WinRT engine between simultaneous calls. No URLs, tabs or disk cache."""
    from concurrent.futures import ThreadPoolExecutor
    from copy import deepcopy
    from local_files import require
    from PIL import Image

    require(type(frames) is list and len(frames)<=3 and
            type(workers) is int and workers in (1,2),'CHECK_IMAGE_BATCH')
    def check():
        require(cancelled is None or not cancelled.is_set(),'REQUEST_CANCELLED')
    check()
    indexes=[]
    unique=[]
    for raw in frames:
        require(type(raw) is bytes and 0<len(raw)<=720000,'CHECK_IMAGE')
        with Image.open(BytesIO(raw)) as im:
            require(im.format=='PNG' and im.width<=880 and im.height<=700 and
                    not getattr(im,'is_animated',False),'CHECK_IMAGE')
        # Equal images still need independent page and permission proofs.
        # Only their local character readings can be reused, within this call.
        if raw not in unique:unique.append(raw)
        indexes.append(unique.index(raw))
    lanes=min(workers,len(unique))
    fallback=0
    def read(raw):
        check()
        value=recognize(raw,isolated=lanes>1)
        check()
        return value
    if lanes<2:
        results=[read(raw) for raw in unique]
    else:
        # Each pair stays within eight million scaled pixels. At most two
        # pairs and four native operations are in flight in this request.
        with ThreadPoolExecutor(max_workers=lanes,thread_name_prefix='Jarvis-OCR') as pool:
            results=list(pool.map(read,unique))
        check()
        for i,result in enumerate(results):
            if result.get('status')=='unavailable':
                check()
                fallback+=1
                results[i]=recognize(unique[i])
    check()
    return [deepcopy(results[i]) for i in indexes],dict(images=len(frames),distinct=len(unique),
             max_workers=lanes,local_fallbacks=fallback,within_request_reuse=len(frames)-len(unique))


def rendered(raw):
    """A syntactically valid PNG may contain only transparent pixels."""
    from PIL import Image
    with Image.open(BytesIO(raw)) as im:
        rgba=im.convert('RGBA')
        if not rgba.getchannel('A').getbbox():return False
        return any(lo!=hi for lo,hi in rgba.getextrema())

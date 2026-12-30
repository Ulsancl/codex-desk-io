"""Local OCR for explicitly selected, unsigned percentage labels on a chart."""
from __future__ import annotations

from decimal import Decimal
import re
from local_files import require
from goal_graph import name

TOKEN=re.compile(r'((?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,5})?)(%|0/0)')


def label(text):
    # A slash-shaped OCR result is only a candidate, never independent evidence
    # of a percent sign. Never correct digits, signs or missing decimal points.
    match=TOKEN.fullmatch(text.strip().replace('％','%'))
    if match and Decimal(match[1])<=100:
        return Decimal(match[1]),match[2]=='%'


def choose(samples):
    votes=[v for v in map(label,samples) if v is not None]
    numbers={v for v,_ in votes}
    if len(numbers)!=1 or len(votes)<2:
        return dict(status='conflict' if len(numbers)>1 else 'unreadable')
    exact=sum(good for _,good in votes)
    return dict(status='consistent' if exact else 'check_unit',value=format(votes[0][0],'f'),
                votes=len(votes),literal_percent=exact)


def validate(plan,size=(65536,65536)):
    from local_ocr import region
    require(type(plan) is dict and set(plan)=={'regions'} and type(plan['regions']) is list
            and 1<=len(plan['regions'])<=24,'CHECK_PERCENT_REGIONS')
    keys=set()
    for area in plan['regions']:
        require(type(area) is dict and set(area)=={'id','crop'} and name(area['id']) not in keys
                and type(area['crop']) is list,'CHECK_PERCENT_REGIONS')
        keys.add(area['id'])
        x,y,r,b=region(size,area['crop'])
        require(8<=r-x<=400 and 8<=b-y<=120,'CHECK_LABEL_SIZE')


def batch(image,regions,scale,threshold,check,read):
    from PIL import Image,ImageOps
    width=max(165,max(area['crop'][2] for area in regions)+20)
    height=max(52,max(area['crop'][3] for area in regions))
    step=round(height*scale+28)
    sheet=Image.new('RGB',(round(width*scale),step*len(regions)),'white')
    for i,area in enumerate(regions):
        check()
        x,y,w,h=area['crop']
        patch=ImageOps.autocontrast(image.crop((x,y,x+w,y+h)).convert('L'))
        if threshold:patch=patch.point(lambda p:0 if p<110 else 255)
        patch=patch.resize((int(w*scale),int(h*scale)),Image.Resampling.LANCZOS)
        sheet.paste(patch,((sheet.width-patch.width)//2,i*step+(step-patch.height)//2))
    check()
    rows=[[] for _ in regions]
    for line in read(sheet,None,'ko',1):
        _,y,_,h=line['box']
        i=y//step
        if 0<=i<len(rows) and h>0 and y+h<=(i+1)*step:rows[i].append(line['text'])
    return [r[0] if len(r)==1 else '' for r in rows]


def analyze(image,plan,check,*,reader=None):
    import local_ocr
    validate(plan,image.size)
    areas=plan['regions']
    passes=[]
    for scale,threshold in ((1,False),(1.5,True),(1.5,False)):
        passes.append(batch(image,areas,scale,threshold,check,reader or local_ocr.read))
    check()
    votes=list(zip(*passes))
    readings=[choose(tokens) for tokens in votes]
    retry=[i for i,r in enumerate(readings) if r['status'] in ('check_unit','unreadable')]
    if retry:
        more=batch(image,[areas[i] for i in retry],3,True,check,reader or local_ocr.read)
        for i,extra in zip(retry,more):readings[i]=choose((*votes[i],extra))
    check()
    return dict(read_only=True,regions=[area|r for area,r in zip(areas,readings)],ocr_calls=len(passes)+bool(retry))

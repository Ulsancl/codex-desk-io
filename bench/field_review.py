"""Korean OCR benchmark with a separate evaluation set. No screen or user files."""
from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

from PIL import Image,ImageDraw,ImageFont

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/windows/scripts'))
import visual


def fixtures():
    cases=['Q4 2025','세입 합계','등록 51명','-7.05%','A0I3','09:25','₩178,000','2,419.03',
           '2024-12-23','자료 02','신청 마감','B4-650','지출 6,580원','준비 완료','48.9 kg',
           '10월 8일','작업 03','NO. 517','18 / 25','14.8°C']
    fonts=Path(os.environ['WINDIR'])/'Fonts'
    for j,size in enumerate((13,16,19,23,28,31,34,42,50,56,65,72)):
        for i,text in enumerate(cases):
            face='malgunbd.ttf' if (i+j)%2 else 'malgun.ttf'
            font=ImageFont.truetype(str(fonts/face),size)
            x0,y0,x1,y1=font.getbbox(text)
            dark=(i+j)%3==0
            w,h=x1-x0+2*size,round(size*1.8)
            pic=Image.new('RGB',(w,h),'#202740' if dark else '#FAFAFA')
            pen=ImageDraw.Draw(pic)
            pen.text((size-x0,(h-(y1-y0))//2-y0),text,font=font,fill='#F5F5F9' if dark else '#132654')
            yield text,pic


def run():
    stats=Counter()
    times=[[],[]]
    area=dict(id='value',ocr=True)
    for index,(expected,image) in enumerate(fixtures()):
        result={}
        if index==0:
            visual.analyze(image,dict(regions=[area]))
        for k in (index%2,1-index%2):
            start=perf_counter()
            request=dict(area,review=True,reference=expected) if k else area
            response=visual.analyze(image,dict(regions=[request]))
            times[k].append((perf_counter()-start)*1000)
            row=response['regions'][0]
            if row['ocr']['status']!='ok':raise RuntimeError('Korean OCR is required')
            result[k]=row
        if result[0]['ocr']!=result[1]['ocr']:raise RuntimeError('primary OCR drift')
        lines=result[0]['ocr']['lines']
        baseline=len(lines)==1 and lines[0]['text'].strip()==expected
        look=result[1]['review']
        status=look['status']
        candidates=look.get('candidates',[])
        found=any(v['text']==expected for v in candidates)
        stats['total']+=1
        stats['primaryExact']+=baseline
        stats['representedInCandidates']+=found
        stats['additionalCandidatesExact']+=not baseline and found
        stats[status]+=1
        if status=='consistent':
            stats['consistentCorrect']+=baseline
            stats['consistentWrong']+=not baseline
        stats['missFlaggedByReview']+=not baseline and status!='consistent'
        stats['missFlaggedWithSource']+=not baseline and look.get('reference_matches')!=3
    return dict(label='ko',cases=dict(sorted(stats.items())),medianMs=[round(median(v),3) for v in times])


if __name__=='__main__':print(json.dumps(run(),indent=2))

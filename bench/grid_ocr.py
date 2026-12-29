"""Compare isolated vs packed OCR on fixed, generated tables. Windows Korean OCR."""
from __future__ import annotations

import json
import os
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

from PIL import Image,ImageDraw,ImageFont

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/windows/scripts'))
import visual


def fixture(px,bold,dark,*,independent=False,final=False):
    values=[['지점','판매','반품','재고'],['울산','105','0','48'],['포항','32','1','17'],
            ['서울','225','14','201'],['부산','991','15','302'],['광주','82','3','9'],
            ['강릉','90','','231'],['인천','1','0','0'],['대전','348','93','72']]
    if independent:
        values=[['과목','신청','대기','참여'],['국어','76','9','58'],['과학','39','2','32'],
                ['체육','37','0','30'],['음악','167','61','105'],['미술','412','280','97'],
                ['통계','161','','153'],['수학','84','8','56'],['영어','322','75','160']]
    if final:
        # New words and numbers, including zeros. Kept out of scale selection.
        values=[['작업','목표','진행','잔여'],['포장','180','0','180'],['정리','265','12','253'],
                ['점검','703','17','686'],['배송','908','378','530'],['조립','5','5','0'],
                ['분류','231','','227'],['인쇄','560','38','522'],['검사','643','572','71']]
    font=ImageFont.truetype(str(Path(os.environ['WINDIR'])/'Fonts'/('malgunbd.ttf' if bold else 'malgun.ttf')),px)
    image=Image.new('RGB',(790,560),'#202537' if dark else 'white')
    pen=ImageDraw.Draw(image)
    if independent:pen.rectangle((11,9,779,69),fill='#193455')
    for i in range(5):pen.line((11+i*192,9,11+i*192,549),fill='#A7B4C0',width=2)
    for i in range(10):pen.line((11,9+i*60,779,9+i*60),fill='#A7B4C0',width=2)
    for i,row in enumerate(values):
        for j,label in enumerate(row):
            l,t,r,b=font.getbbox(label)
            dx=(192-(r-l))//2 if not independent else (18 if not j else 168-(r-l))
            pen.text((11+192*j+dx-l,9+60*i+(60-(b-t))//2-t),label,font=font,
                     fill='#FAFAFC' if dark or independent and not i else '#14263B')
    return image,values


def read(image,expected,method,guide):
    start=perf_counter()
    options=dict(shape=[9,4],method=method,integer_columns=[1,2,3],header_rows=1,guide=guide)
    grid=visual.analyze(image,dict(regions=[dict(id='matrix',grid=options)]))['regions'][0]['grid']
    elapsed=round(1000*(perf_counter()-start),3)
    if grid['status']!='ok' or (guide=='auto' and grid['guide']!='ko'):raise ValueError('CHECK_KOREAN_OCR')
    count=correct=number=number_correct=uniform=review=wrong=coverage=0
    for i,row in enumerate(grid['cells']):
        for j,item in enumerate(row):
            known=expected[i][j]
            if not known:
                uniform+=int(item['state']=='uniform')
                continue
            count+=1
            exact=item.get('text')==known
            correct+=exact
            if i and j:
                number+=1
                number_correct+=exact
                coverage+=exact or item.get('digit_candidate')==known
                review+=item['state']=='review'
                wrong+='text' in item and not exact
    return dict(ms=elapsed,texts=count,correct=correct,integers=number,exactIntegers=number_correct,
                wrongIntegersReturned=wrong,integersInTextOrCandidate=coverage,review=review,
                calls=grid['ocr_calls'],uniform=uniform)


def run(independent=True,final=True):
    samples=[]
    read(*fixture(20,False,False),'batch','auto')
    configs={'individual':('cells','auto'),'packed':('batch','auto'),'plain':('batch','none'),
             'mixed':('auto','auto')}
    orders=[('individual','packed','plain','mixed'),('packed','mixed','individual','plain'),
            ('mixed','plain','packed','individual'),('plain','individual','mixed','packed')]
    trials=([(15,True,False),(19,False,False),(22,True,True),(26,False,True),
             (29,True,False),(33,False,False)] if independent else
            [(16,False,False),(20,True,False),(23,False,True),
             (25,True,True),(28,False,False),(31,True,False)])
    if final:
        trials=[(14,False,False),(17,True,True),(19,False,True),(21,True,False),
                (24,False,False),(27,True,True),(30,True,False),(32,False,True)]
    for k,args in enumerate(trials):
        image,truth=fixture(*args,independent=independent,final=final)
        sample={'fontPx':args[0],'bold':args[1],'dark':args[2]}
        for key in orders[k%len(orders)]:
            sample[key]=read(image,truth,*configs[key])
        samples.append(sample)
    totals={}
    for key in configs:
        totals[key]={k:sum(row[key][k] for row in samples) for k in samples[0][key] if k!='ms'}
        totals[key]['medianMs']=round(median(row[key]['ms'] for row in samples),3)
    return dict(independent=independent,final=final,totals=totals,samples=samples)


if __name__=='__main__':print(json.dumps(run(),indent=2))

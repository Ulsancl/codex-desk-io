"""Compare short-label readings on generated Korean tables. No font files leave this PC."""
from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns

from PIL import Image,ImageDraw,ImageFont

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'bench'),str(ROOT/'skills/jarvis-io/windows/scripts')]
import grid_ocr
import visual

DEVELOPMENT=['날씨','한낮','시작','인쇄','건물','주소','지도','배치','학교','체험','걸음','접수','방문','도착','시내','반납','복사','완료','출발','식사','취소','연락','일자','교실','대강당','도서실','대여','합격','지역','분류','운동','휴관','개관','발표','본관','회의실','세금','합산','안전','대기','지원','종료','참여','제출','계획','기록','현황','지정']
SEPARATE=('기획 공연 우편 전시 예약 고정 입장 출구 지도실 수령 보관 편성 인원 배정 마감 이름 '
          '계약금 원본 공지 제출처 변경 주문 우산 자료실 열람 배송료 대표 개설 점검표 배포 좌석 담당 '
          '수입 이월 시설 도면 사본 지점 귀가 결제 신청서 납부 총액 수량 정산 확정 준비물 작성').split()


def sample(size,group,labels):
    fonts=Path(os.environ['WINDIR'])/'Fonts'
    names=labels[group:group+8]
    rows=len(names)
    im=Image.new('RGB',(294,rows*70),'white')
    draw=ImageDraw.Draw(im)
    for i,name in enumerate(names):
        bold=(group+i+size)%3==0
        face=ImageFont.truetype(str(fonts/('malgunbd.ttf' if bold else 'malgun.ttf')),size)
        dark=(i+group)%2
        draw.rectangle((1,i*70+1,202,i*70+68),fill='#182B4E' if dark else 'white')
        draw.text((102,35+i*70),name,anchor='mm',font=face,fill='#fafafb' if dark else '#192648')
        draw.text((249,35+i*70),str(i+1),anchor='mm',font=face,fill='#192648')
    spec=dict(shape=[rows,2],x=[0,204,294],y=[i*70 for i in range(rows+1)],
              integer_columns=[1],header_rows=0)
    return im,[[s] for s in names],spec


def compare(cases,headers):
    count={mode:Counter() for mode in ('default','pixel_check')}
    times={mode:[] for mode in count}
    for i,(img,truth,spec) in enumerate(cases):
        for mode in (('default','pixel_check') if i%2 else ('pixel_check','default')):
            opt=spec if mode=='default' else spec|{'hangul_columns':[0],'hangul_headers':headers}
            start=perf_counter_ns()
            grid=visual.analyze(img,dict(regions=[dict(id='panel',grid=opt)]))['regions'][0]['grid']
            times[mode].append((perf_counter_ns()-start)/1e6)
            if grid['status']!='ok' or grid['guide']!='ko':raise ValueError('CHECK_KOREAN_OCR')
            for n,line in enumerate(truth):
                for col,expected in enumerate(line):
                    cell=grid['cells'][n][col]
                    if not expected:
                        if cell['state']!='uniform':raise ValueError('unexpected ink')
                        continue
                    count[mode]['readings']+=1
                    state=('correct' if cell.get('text')==expected else
                           'wrong' if 'text' in cell else 'review')
                    count[mode][state]+=1
                    if 'initial_state' in cell:count[mode]['second_look']+=1
                    if cell.get('hangul_check')=='rendered_alternative':
                        count[mode]['alternative']+=1
    out={}
    for mode,totals in count.items():
        out[mode]=dict(totals,wrong=totals['wrong'],review=totals['review'],
                       median_per_table_ms=round(median(times[mode]),3))
    return out


def run():
    compare([sample(22,0,DEVELOPMENT)],False)
    trials=[(14,False,False),(17,True,True),(19,False,True),(21,True,False),
            (24,False,False),(27,True,True),(30,True,False),(32,False,True)]
    base=[(*grid_ocr.fixture(*args,independent=True,final=True),dict(
              shape=[9,4],integer_columns=[1,2,3],header_rows=1)) for args in trials]
    results=dict(tables=compare(base,True))
    for key,labels in [('development',DEVELOPMENT),('separate',SEPARATE)]:
        cases=(sample(size,i,labels) for size in (12,13,15,17,19,21,24,27,31,38,43,49)
               for i in range(0,len(labels),8))
        results[key]=compare(cases,False)
    return dict(synthetic=True,fonts='Malgun Gothic and Malgun Gothic Bold',results=results)


if __name__=='__main__':print(json.dumps(run(),indent=2))

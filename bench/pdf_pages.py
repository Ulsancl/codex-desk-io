"""Page batching and mixed text/scan benchmark. All source data is generated locally."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

from PIL import Image,ImageDraw,ImageFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import ImageReader

READER=Path(__file__).resolve().parents[1]/'skills/jarvis-io/scripts/pdf_reader.py'


def create(folder,korean=False):
    path=folder/'packet.pdf'
    c=Canvas(str(path),pagesize=(612,792),invariant=True)
    c.setTitle('Jarvis IO local fixture')
    c.setAuthor('')
    font='Helvetica'
    if korean:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        import os
        ttf=str(Path(os.environ['WINDIR'])/'Fonts/malgun.ttf')
        pdfmetrics.registerFont(TTFont('Korean',ttf))
        font='Korean'
    for index in range(1,13):
        c.setFillColorRGB(.06,.20,.34)
        c.setFont('Helvetica-Bold',15)
        c.drawString(48,743,'JARVIS IO     /     LOCAL SAMPLE')
        c.drawRightString(564,743,f'{index:02}   /   12')
        c.setFont(font,28)
        c.drawString(48,682,(f'월별 자료 확인 {index:02}' if korean else f'Monthly records {index:02}'))
        c.setFont(font,13)
        c.drawString(48,648,'현장 조사 실습용 가상 자료' if korean else 'Simulated counts for a visual reading test')
        c.setFillColorRGB(.10,.35,.48)
        c.roundRect(48,557,516,55,7,stroke=0,fill=1)
        c.setFillColorRGB(1,1,1)
        c.setFont('Helvetica-Bold',17)
        c.drawString(63,578,f'Batch {index:02}    /    Review {400+index}')
        for i in range(12):
            y=514-i*37
            if not i%2:
                c.setFillColorRGB(.93,.97,.98)
                c.rect(48,y-11,516,35,stroke=0,fill=1)
            c.setFillColorRGB(.09,.21,.31)
            c.setFont(font,13)
            c.drawString(62,y,('항목 ' if korean else 'Item ')+f'{i+1:02}')
            amount=index+i*2+(i%4)*4
            c.drawRightString(545,y,str(amount))
            c.setFillColorRGB(.06,.50,.55)
            c.rect(159,y-1,amount*6.6,12,stroke=0,fill=1)
        c.showPage()
    scan=Image.new('RGB',(1224,1584),'white')
    d=ImageDraw.Draw(scan)
    d.rectangle((80,90,1144,1500),outline='#CCE3E9',width=3)
    def font_at(size):return ImageFont.truetype(ttf,size) if korean else ImageFont.load_default(size=size)
    phrase='자료 확인 417' if korean else 'Review 417'
    d.text((150,215),phrase,font=font_at(55),fill='#173750')
    d.text((150,355),'문서 스캔 시험' if korean else 'Scanned page',font=font_at(44),fill='#285266')
    d.line((150,480,1074,480),fill='#138593',width=7)
    c.drawImage(ImageReader(scan),0,0,612,792)
    c.showPage()
    c.save()
    return path,phrase


def test(path,phrase,korean):
    def read(pages):
        args=[sys.executable,'-I','-B','-X','utf8',str(READER),str(path),'-']
        proc=subprocess.run(args,input=json.dumps({'dpi':144,'pages':pages}).encode('utf-8'),
                            capture_output=True,check=True,timeout=25)
        return json.loads(proc.stdout)['pages']
    plan=[{'page':n,'find':[f'Review {400+n}'],'text':True,'limit':75} for n in (1,4,7,10,11,12)]
    methods=[lambda:[read([row])[0] for row in plan],lambda:read(plan)]
    times=[[],[]]
    expected=None
    for turn in range(4):
        for k in (turn%2,1-turn%2):
            start=time.perf_counter_ns()
            pages=methods[k]()
            times[k].append(round((time.perf_counter_ns()-start)/1e6,3))
            if expected is None:expected=pages
            assert pages==expected and len(pages)==len(plan)
            assert all(p['text_source']=='pdf_layer' and p['matches'][0]['status']=='unique' for p in pages)
            if korean:assert all('월별 자료 확인' in p['text'] for p in pages)
    final=read([{'page':13,'find':[phrase],**({'ocr_if_empty':True,'lang':'ko'} if korean else {})}])[0]
    scan=final['matches'][0]['status']
    if korean:assert final['text_source']=='ocr' and scan=='unique'
    else:assert final['text_source']=='no_text_layer' and scan=='unavailable'
    return {'synthetic':True,'pages':len(plan),'separateMs':times[0],'batchMs':times[1],
            'mediansMs':list(map(statistics.median,times)),'sameResults':True,
            'ocr':korean,'imageOnlyMatch':scan}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ko-ocr',action='store_true')
    opts=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='jarvis-pages-') as tmp:
        path,phrase=create(Path(tmp).resolve(),opts.ko_ocr)
        print(json.dumps(test(path,phrase,opts.ko_ocr)))

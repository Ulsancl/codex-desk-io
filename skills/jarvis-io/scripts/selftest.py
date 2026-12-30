"""Isolated generated-file checks. Does not read any user-selected document or UI."""
from __future__ import annotations

import io
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory,gettempdir
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from local_files import checked_path,encode,require,safe_error


def _run(output,name,test):
    start=time.perf_counter()
    try:
        info=test()
        status='skipped' if info.get('unavailable') else 'review' if info.get('review') else 'passed'
    except (ImportError,ModuleNotFoundError):
        info={'unavailable':'DEPENDENCY_MISSING'}
        status='skipped'
    except Exception as exc:
        info={'error':safe_error(exc)}
        status='failed'
    output[name]={'status':status,'ms':round((time.perf_counter()-start)*1000,2),**info}


def _pdf():
    from reportlab.pdfgen.canvas import Canvas
    from pdf_reader import inspect_pdf
    stream=io.BytesIO()
    c=Canvas(stream,pagesize=(360,240),invariant=True)
    c.setAuthor('Jarvis IO')
    c.drawString(30,160,'Example 1246')
    c.save()
    result=inspect_pdf(stream.getvalue(),{'pages':[dict(page=1,find=['Example 1246','absent'])]})
    statuses=[q['status'] for q in result['pages'][0]['matches']]
    require(statuses==['unique','missing'],'PDF_CHECK_FAILED')
    return {'matched':2}


def _vision():
    from PIL import Image
    from picture import analyze
    image=Image.new('RGB',(160,120),'white')
    image.paste('#155777',(12,21,39,91))
    settings=dict(kind='bars',scale='linear',ticks=[[90,0],[20,70]],baseline=90,
                  samples=[{'id':'sample','color':'#155777','band':[5,50],'reference':'69'}])
    plan={'regions':[dict(id='chart',plot=settings,points=[[21,35],[99,40]])],'masks':[[95,39,8,8]]}
    result=analyze(image,plan)
    row=result['regions'][0]
    require(row['points'][1]['hex']=='#000000' and row['points'][0]['hex']=='#155777' and
            row['plot']['samples'][0]['value']=='69' and result.get('read_only'),'VISUAL_CHECK_FAILED')
    marks=analyze(image,dict(regions=[dict(id='corner',markers=[
        dict(id='mark',sample=[8,17,9,9],within=[0,0,160,120])])]))
    require(marks['regions'][0]['markers'][0].get('boxes')==[[8,17,9,9]],'MARKER_CHECK_FAILED')
    return {'masked':True,'measured':True,'markers':True}


def _korean():
    if os.name!='nt':return {'unavailable':'WINDOWS_REQUIRED'}
    from PIL import Image,ImageDraw,ImageFont
    import picture  # place the installed visual module directory on sys.path
    import local_ocr
    root=Path(os.environ.get('WINDIR',''))
    if not root.is_absolute() or root.drive.startswith('\\\\'):return {'unavailable':'FONT_UNAVAILABLE'}
    try:
        font=ImageFont.truetype(str(root/'Fonts/malgun.ttf'),32)
        local_ocr.engine('ko')
    except (OSError,ValueError):
        return {'unavailable':'CHECK_KOREAN_OCR'}
    image=Image.new('RGB',(490,92),'white')
    ImageDraw.Draw(image).text((28,18),'화면 확인 417',fill='#13284B',font=font)
    words=local_ocr.read(image,None,'ko')
    matched=any(local_ocr.normal(line['text'])=='화면 확인 417' for line in words)
    return dict(language='ko',exact=matched,**({} if matched else {'review':'OCR_DIFFERENT'}))


def _evidence():
    import evidence
    value=evidence.value_of('123,456,789,012,345,678.125','units')
    require(value=='123456789012345678.125' and evidence.value_of('1,20','units') is None,
            'DECIMAL_CHECK_FAILED')
    return dict(exact_decimal=True)


def _office():
    import tables,report
    parent=checked_path(gettempdir(),directory=True)
    with TemporaryDirectory(prefix='jarvis-verify-',dir=parent) as tmp:
        root=checked_path(tmp,directory=True)
        paths=[]
        plan=dict(title='표 검증 예시',measure='인원',dimensions=['구역'],period='시험',unit='명',sources=[])
        for i,(key,data) in enumerate([('left','가,0\n나,3\n다,1'),('right','다,\n나,4\n가,0')]):
            path=root/(key+'.csv')
            with path.open('xb') as file:file.write(('구역,인원\n'+data).encode('utf8'))
            paths.append((key,path))
            plan['sources'].append(dict(id=key,title=f'예시 {i+1}',origin=key,accessed='2000-01-01',
                period='시험',unit='명',keys=[dict(index=0,path=['구역'])],value=dict(index=1,path=['인원']),
                select=dict(rows=[1,4],columns=[1,2])))
        data=tables.collect(plan,paths)
        out=root/'result'
        built=report.run(data,out)
        current=report.run(tables.collect(plan,paths),out,verify=True)
        require(built['verified'] and current['verified'] and built['recalculation_probe'] and
                current['workbook']['rows']==current['brief']['rows']==3,'REPORT_CHECK_FAILED')
        require(tables.read(out/report.BRIEF,dict(table=1,rows=[1,4],columns=[1,4]))['rows']==3,
                'BRIEF_CHECK_FAILED')
        require(tables.read(out/report.BOOK,dict(sheet='대조',range='B8:E11'))['rows']==3,
                'WORKBOOK_CHECK_FAILED')
        try:report.run(data,out)
        except ValueError as exc:require(str(exc)=='DESTINATION_EXISTS','EXISTING_OUTPUT_CHECK')
        else:raise ValueError('EXISTING_OUTPUT_CHECK')
    require(not root.exists(),'CHECK_TEMP_CLEANUP')
    return {'xlsx':True,'docx':True,'compared':True,'overwrite_refused':True,'cleaned':True}


def main():
    output={}
    if sys.argv[1:]==['documents']:
        for name,fn in [('decimal',_evidence),('pdf',_pdf),('documents',_office)]:_run(output,name,fn)
    elif sys.argv[1:]==['images']:
        _run(output,'image',_vision)
        _run(output,'korean_ocr',_korean)
    else:raise SystemExit('Use node jarvis.mjs selftest')
    sys.stdout.buffer.write(encode(output)+b'\n')


if __name__=='__main__':main()

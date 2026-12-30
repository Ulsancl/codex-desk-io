"""Read only checks for exact Jarvis IO outputs. No office process or link resolution."""
from __future__ import annotations

from base64 import b64decode
from contextlib import closing
from decimal import Decimal
from hashlib import sha256

from local_files import require
from package_io import Package
from report_model import word_table
from report_word import overview,interval_note
import read_cached as book

W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
R='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
X=book.X


def _parts(archive,model,word):
    images=[]
    allowed={i['url'] for i in model['sources'] if i['url']} if word else set()
    for name in sorted(archive.paths):
        low=name.lower()
        require(not low.endswith(('.bin','.ole','.vml')) and
                not any(x in low for x in ('/embeddings/','/externallinks/','/activex/','/macrosheets/')),
                'UNEXPECTED_CONTENT')
        if low.endswith('.rels'):
            for rel in archive.xml(name):
                if rel.get('TargetMode')=='External':
                    require(rel.get('Type','').endswith('/hyperlink') and rel.get('Target') in allowed and
                            name=='word/_rels/document.xml.rels','UNEXPECTED_LINK')
        if name.startswith('word/media/' if word else 'xl/media/'):
            images.append(sha256(archive.get(name)).digest())
    expected=[sha256(b64decode(i['png'],validate=True)).digest() for i in model['figures']]
    # The writer may store repeated identical pictures only once.
    require(set(images)==set(expected),'FIGURE_MISMATCH')


def _text(node):
    return ''.join(e.text or '' if e.tag==W+'t' else '\n' if e.tag==W+'br' else '' for e in node.iter())


def verify_word(data,model):
    with closing(Package(data)) as package:
        _parts(package,model,True)
        doc=package.xml('word/document.xml')
        body=doc.find(W+'body')
        require(body is not None,'NO_BODY')
        require(not any(e.tag in {W+'instrText',W+'altChunk',W+'del',W+'ins',W+'fldSimple'}
                        for e in body.iter()),'UNEXPECTED_CONTENT')
        paragraphs=[_text(p) for p in body.findall(W+'p')]
        require(paragraphs[:2]==[model['title'],overview(model)],'BRIEF_HEADER_MISMATCH')
        if model.get('interval_label'):require(interval_note(model) in paragraphs,'BRIEF_INTERVAL_MISMATCH')
        rels={r.get('Id'):r.get('Target') for r in package.xml('word/_rels/document.xml.rels')
              if r.get('TargetMode')=='External'}
        links=[(_text(h),rels.get(h.get(R+'id'))) for h in body.iter(W+'hyperlink')]
        require(links==[(src['title'],src['url']) for src in model['sources'] if src['url']],
                'BRIEF_LINK_MISMATCH')
        for i,src in enumerate(model['sources'],2):
            require(i<len(paragraphs) and paragraphs[i].startswith(f'자료 {i-1}  '+src['title']+'  ')
                    and src['locator'] in paragraphs[i] and src.get('comparisonNote','') in paragraphs[i],
                    'BRIEF_SOURCE_MISMATCH')
        tables=body.findall(W+'tbl')
        require(len(tables)==1,'BRIEF_TABLE_COUNT')
        rows=[[_text(cell) for cell in row.findall(W+'tc')] for row in tables[0].findall(W+'tr')]
        require(rows==word_table(model),'BRIEF_TABLE_MISMATCH')
        require(len(list(body.iter(W+'drawing')))==len(model['figures']),'BRIEF_FIGURE_COUNT')
        for img in model['figures']:
            require(f'{img["caption"]} (자료 {img["index"]+1})' in paragraphs,'BRIEF_CAPTION_MISMATCH')
        return {'rows':len(rows)-1,'citations':len(model['sources']),'figures':len(model['figures'])}


def _read_cells(package,path,shared):
    sheet=package.xml(path)
    for name in ('sheetData','sheetViews','pageMargins','pageSetup','printOptions','hyperlinks'):
        require(len(sheet.findall(X+name))<=1,'BAD_SHEET_STRUCTURE')
    for view in sheet.iter(X+'sheetView'):
        require(len(view.findall(X+'pane'))<=1,'BAD_SHEET_STRUCTURE')
    cells={}
    formulas={}
    for c in sheet.iter(X+'c'):
        pos=c.get('r')
        require(pos and pos not in cells and len(cells)<115000,'BAD_CELL_COUNT')
        require(c.get('t')!='e','WORKBOOK_ERROR')
        value=book.cached_value(c,shared)
        cells[pos]=value
        node=c.find(X+'f')
        if node is not None:formulas[pos]=node.text
    return cells,formulas


def _expect(value,actual):
    if type(value) in (int,float):
        require(type(actual) in (int,float) and Decimal(str(value))==Decimal(str(actual)),
                'SAVED_NUMBER_MISMATCH')
    elif value in ('',None):require(actual in ('',None),'SAVED_BLANK_MISMATCH')
    else:require(value==actual,'SAVED_TEXT_MISMATCH')


def _row(values,n,cells):
    for j,value in enumerate(values,2):_expect(value,cells.get(book.column(j)+str(n)))


def _formulae(model):
    n=len(model['sources'])
    start=len(model['dimensions'])+2
    last=8+len(model['items'])
    status=book.column(start+n)
    change=book.column(start+n+1)
    expected={'C6':f'COUNTA(B9:B{last})','E6':f'COUNTIF({status}9:{status}{last},"일치")','G6':'C6-E6'}
    for i,item in enumerate(model['items'],9):
        refs=[book.column(c)+str(i) for c in range(start,start+n)]
        block=refs[0]+':'+refs[-1]
        if item['method']=='number':
            expected[status+str(i)]=(f'IF(COUNT({block})={n},IF(MAX({block})=MIN({block}),'
                 f'"일치","값 차이"),IF(COUNT({block})=0,"자료 없음","일부 누락"))')
            spread=(refs[-1]+'-'+refs[0] if n==2 else f'MAX({block})-MIN({block})')
            factor='*100' if model['unit']=='%' else ''
            expected[change+str(i)]=(f'IF(COUNT({block})={n},ROUND(({spread}){factor},'
                                     f'{item["decimals"]}),"미계산")')
        elif item['method']=='exact':
            valid=','.join(f'ISTEXT({v})' for v in refs)
            equal=','.join(f'EXACT("v"&{refs[0]},"v"&{v})' for v in refs[1:])
            expected[status+str(i)]=(f'IF(AND({valid}),IF(AND({equal}),"일치","값 차이"),"원문 확인")')
    return expected


def verify_book(data,model):
    with closing(Package(data)) as package:
        _parts(package,model,False)
        z=package.zip
        book.validate_package(z)
        names=['대조','원문']+(['그림'] if model['figures'] else [])
        root=package.xml('xl/workbook.xml')
        require([node.get('name') for node in root.iter(X+'sheet')]==names,'WORKSHEET_MISMATCH')
        require(all(v.get('activeTab','0')=='0' for v in root.iter(X+'workbookView')),'BAD_OPENING_TAB')
        paths=book.sheet_paths(z,dict.fromkeys(names))
        shared=list(package.xml('xl/sharedStrings.xml')) if 'xl/sharedStrings.xml' in package.paths else []
        main,formulas=_read_cells(package,paths[names[0]],shared)
        require(formulas==_formulae(model),'WORKBOOK_FORMULA_MISMATCH')
        require(main.get('B2')==model['title'] and main.get('B3')==names[0],'WORKBOOK_TITLE_MISMATCH')
        summary=model['summary']
        for ref,value in (('C6',summary['keys']),('E6',summary['counts']['agree']),('G6',summary['review'])):
            _expect(value,main.get(ref))
        n=len(model['sources'])
        delta=('자료 2 − 자료 1' if n==2 else '최댓값 − 최솟값')+(' (%p)' if model['unit']=='%' else '')
        if model.get('value_kind')=='text':delta='비교 방법'
        place='원문 위치 또는 사유' if model.get('matrix') else '원문 행 또는 사유'
        labels=[*model['dimensions'],*(f'자료 {i+1}' for i in range(n)),'판정',delta,place]
        interval='interval_label' in model
        if interval:
            labels.append(f"{model['interval_label']} ({model['unit']}, 작성 시점)")
            _expect('구간 보류',main.get('H6'))
            _expect(summary['interval_review'],main.get('I6'))
        _row(labels,8,main)
        for i,row in enumerate(model['items'],9):
            change=row['spread'] if row['spread'] is not None else '미계산'
            if model.get('value_kind')=='text':
                change='문구 대조' if row['method']=='exact' else '자료 확인'
            expected_row=[*row['key'],*row['values'],row['status'],change,row['note']]
            if interval:expected_row.append(row['interval'])
            _row(expected_row,i,main)
        raw,links=_read_cells(package,paths[names[1]],shared)
        require(raw.get('B2')==model['title'] and raw.get('B3')==names[1],'WORKBOOK_TITLE_MISMATCH')
        expected={}
        for i,src in enumerate(model['sources'],7):
            title=f'자료 {src["number"]}   {src["title"]}'
            safe=title.replace('"','""')
            if src['url']:expected[f'B{i}']=f'HYPERLINK("{src["url"]}","{safe}")'
            _row([title,src['accessed']+'T00:00:00.000Z',src['period'],src['unit'],
                  f'계통 {src["originGroup"]}',' / '.join(src['valueColumn']['path']),
                  src['locator'],', '.join(t for t in (src.get('conversion'),src.get('comparisonNote')) if t)],i,raw)
        require(links==expected,'WORKBOOK_LINK_MISMATCH')
        titles=[*model['dimensions'],'자료 번호','원문 위치' if model.get('matrix') else '원문 행','원문 표기','구분']
        if interval:titles.append('원문 구간')
        _row(titles,9+n,raw)
        for i,entry in enumerate(model['raw'],10+n):
            raw_row=[*entry['key'],entry['source'],entry['row'],entry['raw'],entry['status']]
            if interval:raw_row.append(entry['interval'])
            _row(raw_row,i,raw)
        if model['figures']:
            captions,f=_read_cells(package,paths[names[2]],shared)
            require(not f,'WORKBOOK_FORMULA_MISMATCH')
            for img in model['figures']:
                require(f'{img["caption"]} (자료 {img["index"]+1})' in captions.values(),'CAPTION_MISMATCH')
        return dict(rows=len(model['items']),originals=len(model['raw']),formulas=len(formulas),citations=n,
                    figures=len(model['figures']),sheets=len(names))


def verify_pair(workbook,brief,model):
    return {'workbook':verify_book(workbook,model),'brief':verify_word(brief,model),'matched':True}

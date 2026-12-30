"""Read selected parts of a trusted office archive without opening its application."""
from __future__ import annotations

import argparse
from contextlib import closing
from pathlib import Path
import re
import sys
import unicodedata

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from hwpx_reader import Hwpx
from hwp_binary import Hwp,NOTICE
from compound_storage import Compound
from pptx_reader import Pptx
from odf_reader import Odp,Odt
from local_files import MIB,checked_path,decode,encode,read_local,require,safe_error
from package_io import Package

READERS={'.hwpx':Hwpx,'.pptx':Pptx,'.hwp':Hwp,'.odt':Odt,'.odp':Odp}


def open_package(data,extension):
    return Compound(data) if extension=='.hwp' else Package(data)


def sequence(pair,maximum=50000):
    require(type(pair) is list and len(pair)==2 and all(type(p) is int for p in pair) and
            1<=pair[0]<=pair[1]<=maximum,'INVALID_RANGE')
    return pair[1]-pair[0]+1


def index(item,seen):
    require(type(item) is dict and type(item.get('index')) is int and
            1<=item['index']<=10000 and item['index'] not in seen,'BAD_OBJECT_INDEX')
    seen.add(item['index'])


def validate(plan):
    require(type(plan) is dict,'EXPECTED_PLAN')
    if set(plan)=={'info'} and plan['info'] is True:return 0
    require(set(plan)=={'parts'} and type(plan['parts']) is list and 1<=len(plan['parts'])<=32,'SELECT_PARTS')
    numbers=set()
    cells=paragraphs=images=previews=0
    for row in plan['parts']:
        require(type(row) is dict and set(row)<={'number','outline','text','find','tables','images','charts'},
                'UNKNOWN_PART_FIELD')
        n=row.get('number')
        require(type(n) is int and 1<=n<=10000 and n not in numbers,'UNIQUE_PART_REQUIRED')
        numbers.add(n)
        require(type(row.get('outline',False)) is bool and
                any(row.get(k) for k in ('outline','text','find','tables','images','charts')),'EMPTY_PART')
        if 'text' in row:
            paragraphs+=sequence(row['text'])
            require(paragraphs<=1000,'TEXT_LIMIT')
        if 'find' in row:
            terms=row['find']
            require(type(terms) is list and 1<=len(terms)<=32 and
                    all(type(term) is str and term.strip() and len(term)<=200 and
                        not re.search(r'[\x00-\x1f\ud800-\udfff]',term) for term in terms),'BAD_SEARCH_TERMS')
        if 'tables' in row:
            group=row['tables']
            require(type(group) is list and 1<=len(group)<=16,'TABLE_LIMIT')
            seen=set()
            for t in group:
                index(t,seen)
                require(set(t)=={'index','rows','columns'},'BAD_TABLE_SELECTION')
                cells+=sequence(t['rows'])*sequence(t['columns'])
                require(cells<=5000,'CELL_LIMIT')
        if 'charts' in row:
            selection=row['charts']
            require(type(selection) is list and 1<=len(selection)<=16,'BAD_CHART_SELECTION')
            used=set()
            for chart in selection:
                require(type(chart) is dict and set(chart)=={'index','series','points'} and
                        all(type(chart[k]) is int and 1<=chart[k]<=1000 for k in ('index','series')),
                        'BAD_CHART_SELECTION')
                key=(chart['index'],chart['series'])
                require(key not in used,'AMBIGUOUS_CHART_SELECTION')
                used.add(key)
                cells+=2*sequence(chart['points'])
                require(cells<=5000,'CELL_LIMIT')
        if 'images' in row:
            import picture
            import visual
            group=row['images']
            require(type(group) is list and group,'IMAGE_SELECTION_REQUIRED')
            seen=set()
            images+=len(group)
            require(images<=8,'IMAGE_LIMIT')
            for im in group:
                index(im,seen)
                require(im.get('original') is True and set(im)<={'index','original','regions','masks'},
                        'ORIGINAL_IMAGE_SCOPE_REQUIRED')
                previews+=visual.validate({k:im[k] for k in ('regions','masks') if k in im})
                require(previews<=12,'TOO_MANY_PREVIEWS')
    return previews


def normalize(text):
    return ' '.join(unicodedata.normalize('NFC',text).split())


def _locations(content):
    for pos,text in enumerate(content['paragraphs'],1):
        if text:yield text,{'paragraph':pos}
    for table,grid in enumerate(content['tables'],1):
        for (r,c),value in grid.data.items():
            if value:yield value,{'table':table,'row':r,'column':c}


def find_terms(content,terms):
    # Positions only. Never concatenate separate cells to create a match.
    needles=[normalize(text) for text in terms]
    hits=[[] for _ in needles]
    for text,location in _locations(content):
        value=normalize(text)
        for query,found in zip(needles,hits):
            start=0
            while len(found)<2:
                start=value.find(query,start)
                if start<0:break
                found.append({**location,'offset':start})
                start+=1
        if all(len(group)==2 for group in hits):break
    return [{'status':('missing','unique','multiple')[len(g)],'hits':g} for g in hits]


def part(spec,reader,frames,share):
    i=spec['number']
    content=reader.load(i)
    paragraphs=content['paragraphs']
    tables=content['tables']
    images=content['images']
    charts=content.get('charts',[])
    result={'number':i,'warnings':content['warnings']}
    if spec.get('outline'):
        result['outline']={'paragraphs':len(paragraphs),'images':len(images),'charts':len(charts),
            'tables':[{'rows':g.rows,'columns':g.columns,'merges':len(g.spans)} for g in tables]}
    if 'find' in spec:result['matches']=find_terms(content,spec['find'])
    if 'text' in spec:
        first,last=spec['text']
        require(last<=len(paragraphs),'OUTSIDE_TEXT')
        result['text']=[{'paragraph':k,'text':paragraphs[k-1]} for k in range(first,last+1)]
    for t in spec.get('tables',[]):
        j=t['index']
        require(j<=len(tables),'TABLE_NOT_FOUND')
        result.setdefault('tables',[]).append(tables[j-1].select(j,t['rows'],t['columns']))
    for choice in spec.get('charts',[]):
        j=choice['index']
        require(j<=len(charts),'CHART_NOT_FOUND')
        result.setdefault('charts',[]).append(reader.series(charts[j-1],choice))
    for request in spec.get('images',[]):
        import visual
        j=request['index']
        require(j<=len(images),'IMAGE_NOT_FOUND')
        plan={k:request[k] for k in ('regions','masks') if k in request}
        src=reader.image(images[j-1])
        try:
            evidence=visual.analyze(src,plan,encoded_limit=share)
        finally:
            src.close()
        previews=evidence.pop('previews',[])
        for reg in evidence['regions']:
            if 'preview' in reg:reg['preview']=dict(reg['preview'],index=reg['preview']['index']+len(frames))
        frames.extend(previews)
        result.setdefault('images',[]).append({'index':j,'source':'embedded_original',**evidence})
    return result


def inspect(data,extension,plan):
    previews=validate(plan)
    require(extension in READERS,'UNSUPPORTED_OFFICE_TYPE')
    with closing(open_package(data,extension)) as archive:
        reader=READERS[extension](archive)
        out={'format':reader.kind,'unit':reader.unit,'count':len(reader.parts),'read_only':True}
        if extension=='.hwp':
            require(not any('charts' in p or 'images' in p for p in plan.get('parts',[])),'HWP_TEXT_AND_TABLES_ONLY')
            out.update(notice=NOTICE,scope='body_paragraphs_and_top_level_tables',
                       excluded=['images','charts','headers','notes','layout'])
        if plan.get('info'):return out
        require(all(p['number']<=len(reader.parts) for p in plan['parts']),'PART_NOT_FOUND')
        frames=[]
        budget=MIB
        out['parts']=[]
        share=6*MIB//max(1,sum(1 for p in plan['parts'] for img in p.get('images',[])
                               if any(r.get('preview') for r in img['regions'])))
        for request in plan['parts']:
            selected=part(request,reader,frames,share)
            budget-=len(encode(selected))
            require(budget>=0,'OUTPUT_TOO_LARGE')
            out['parts'].append(selected)
        if frames:out['previews']=frames
        return out


def main(argv=None):
    p=argparse.ArgumentParser(allow_abbrev=False,description=__doc__,epilog=NOTICE)
    p.add_argument('file')
    p.add_argument('plan')
    group=p.add_mutually_exclusive_group()
    group.add_argument('--out-dir')
    group.add_argument('--inline',action='store_true')
    args=p.parse_args(argv)
    try:
        raw=sys.stdin.buffer.read(65537) if args.plan=='-' else read_local(args.plan,{'.json'},65536)
        require(len(raw)<=65536,'REQUEST_TOO_LARGE')
        plan=decode(raw)
        count=validate(plan)
        require(bool(count)==bool(args.inline or args.out_dir),'CHECK_PREVIEW_DESTINATION')
        if args.out_dir:checked_path(args.out_dir,destination=True,directory=True)
        src=read_local(args.file,READERS)
        result=inspect(src,Path(args.file).suffix.lower(),plan)
        if args.out_dir:
            from picture import write_previews
            write_previews(result,args.out_dir)
        sys.stdout.buffer.write(encode(result)+b'\n')
        return 0
    except Exception as exc:
        sys.stderr.buffer.write(encode({'error':safe_error(exc)})+b'\n')
        return 1


if __name__=='__main__':sys.exit(main())

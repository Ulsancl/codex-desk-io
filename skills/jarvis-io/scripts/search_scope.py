"""Internal decoder for bounded, user-selected source segments. No network access."""
from __future__ import annotations

import argparse
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import re
import sys
import unicodedata

HERE=Path(__file__).resolve().parent
if __package__ in ('',None):sys.path.insert(0,str(HERE))
from evidence import ID,schema
from local_files import MIB,decode,encode,read_local,require,safe_error
PLAIN={'.txt','.md'}
MAX_TEXT=1<<20
MAX_SEGMENTS=40000


def _clean(value,mode):
    require(type(value) is str and not re.search(
        r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]',value),'UNSAFE_TEXT')
    if mode=='nfc_spaces':return ' '.join(unicodedata.normalize('NFC',value).split())
    return value


def _bounds(v):
    require(type(v) is list and len(v)==2 and all(type(i) is int for i in v) and
            1<=v[0]<=v[1]<=10000000 and v[1]-v[0]<MAX_SEGMENTS,'BAD_TEXT_RANGE')


def _ids(v):
    require(type(v) is list and 1<=len(v)<=16 and all(type(i) is int and 1<=i<=10000 for i in v)
            and len(set(v))==len(v),'BAD_PART_LIST')


def validate(plan,files):
    schema(plan,('sources','terms'),('mode',))
    mode=plan.get('mode','literal')
    require(mode in ('literal','nfc_spaces'),'BAD_SEARCH_MODE')
    require(type(plan['terms']) is list and 1<=len(plan['terms'])<=64,'SELECT_TERMS')
    terms=[]
    names=set()
    for term in plan['terms']:
        schema(term,('id','text'),('match',))
        query=term['text']
        require(type(query) is str and query.strip() and not re.search(r'[\r\n]',query),'BAD_QUERY')
        text=_clean(query,mode)
        require(len(text.encode('utf-16-le'))<=512,'QUERY_LIMIT')
        require(type(term['id']) is str and ID.fullmatch(term['id']) and term['id'] not in names,'BAD_TERM_ID')
        names.add(term['id'])
        match=term.get('match','contains')
        require(match in ('contains','entire'),'BAD_MATCH_MODE')
        terms.append(dict(id=term['id'],text=text,match=match))
    require(type(plan['sources']) is list and 1<=len(plan['sources'])<=32,'SELECT_SOURCES')
    paths={}
    for key,path in files:
        require(ID.fullmatch(key) and key not in paths,'BAD_SOURCE_ID')
        paths[key]=path
    checked=[]
    seen=set()
    for entry in plan['sources']:
        require(type(entry) is dict,'BAD_SOURCE')
        key=entry.get('id')
        require(type(key) is str and key in paths and key not in seen,'SOURCE_MISMATCH')
        seen.add(key)
        path=paths[key]
        kind=Path(path).suffix.lower()
        if kind not in PLAIN:
            import table_source
            require(kind in table_source.FORMATS,'UNSUPPORTED_SOURCE')
        if 'select' in entry:
            require(kind not in PLAIN,'UNSUPPORTED_TABLE_SOURCE')
            table_source.validate(kind,entry['select'])
            field='select'
        elif kind in PLAIN:
            field='lines'
            _bounds(entry.get(field))
        elif kind=='.docx':
            field='paragraphs'
            _bounds(entry.get(field))
        elif kind in table_source.READERS or kind=='.pdf':
            field='parts' if kind in table_source.READERS else 'pages'
            _ids(entry.get(field))
        else:raise ValueError('TABLE_SELECTION_REQUIRED')
        schema(entry,('id',field),('origin','source_sha256'))
        require(type(entry.get('origin',key)) is str and ID.fullmatch(entry.get('origin',key)),'BAD_ORIGIN')
        if 'source_sha256' in entry:
            digest=entry['source_sha256']
            require(type(digest) is str and re.fullmatch('[a-f0-9]{64}',digest),'BAD_SOURCE_HASH')
        checked.append((path,kind,field,entry))
    require(seen==paths.keys(),'EXTRA_SOURCE')
    return mode,terms,checked


def _segments(data,kind,field,selection):
    if field=='select':
        import table_source
        result=table_source.inspect(data,kind,selection)
        base=result['local']['first_row']
        first_col=table_source.validate(kind,selection)[0][0]
        for entry in result['table']['data']:
            for column,value in enumerate(entry['values'],first_col):
                if value is not None:
                    yield value,dict(row=base+entry['index'],column=column,source='selected_table')
    elif field=='lines':
        first,last=selection
        # Physical LF lines only. Preserve CRLF as a single boundary.
        start=0
        for i in range(1,last+1):
            require(start<len(data),'LINE_OUT_OF_RANGE')
            end=data.find(b'\n',start)
            edge=len(data) if end<0 else end
            if i>=first:
                raw=data[start:edge]
                if end>=0:raw=raw.removesuffix(b'\r')
                try:text=raw.decode('utf-8-sig' if i==1 else 'utf-8')
                except UnicodeError:raise ValueError('BAD_UTF8') from None
                require('\r' not in text,'BAD_LINE_BREAK')
                yield text,dict(line=i)
            start=edge+1
    elif field=='paragraphs':
        import table_source
        from package_io import Package
        with closing(Package(data)) as pkg:
            W=table_source.W
            root=pkg.xml('word/document.xml')
            records=root.findall(W+'body/'+W+'p')
            first,last=selection
            require(last<=len(records),'PARAGRAPH_NOT_FOUND')
            skip={W+key for key in ('vanish','webHidden','del','ins','moveFrom','moveTo',
                                     'fldSimple','instrText','txbxContent','sdt','altChunk')}
            for i in range(first,last+1):
                p=records[i-1]
                require(not any(x.tag in skip for x in p.iter()),'COMPLEX_WORD_PARAGRAPH')
                text=''.join((e.text or '') if e.tag==W+'t' else '\t' if e.tag==W+'tab'
                             else '\n' if e.tag in (W+'br',W+'cr') else '' for e in p.iter())
                yield text,dict(paragraph=i)
    elif field=='parts':
        from office_read import READERS,_locations,open_package
        with closing(open_package(data,kind)) as pkg:
            doc=READERS[kind](pkg)
            for index in selection:
                require(index<=len(doc.parts),'PART_NOT_FOUND')
                content=doc.load(index)
                for text,location in _locations(content):
                    yield text,{doc.unit:index,**location}
    elif field=='pages':
        from pdf_reader import inspect_pdf
        view=inspect_pdf(data,dict(pages=[dict(page=i,text=True,limit=8000) for i in selection]))
        for page in view['pages']:
            require(page.get('text_source')=='pdf_layer' and not page.get('truncated'),
                    'CHECK_PDF_TEXT_LAYER')
            yield page['text'],dict(page=page['page'],source='pdf_layer')


def extract(plan,files,*,compact=False,reader=None):
    mode,terms,checked=validate(plan,files)
    result=[]
    bytes_left,units_left,records=64*MIB,8*MAX_TEXT,MAX_SEGMENTS
    files_seen={}
    selections={}
    for path,kind,field,entry in checked:
        data=(reader or read_local)(path,{kind},min(32*MIB,bytes_left))
        bytes_left-=len(data)
        digest=sha256(data).hexdigest()
        require(digest==entry.get('source_sha256',digest),'SOURCE_CHANGED')
        key=entry['id']
        item=dict(id=key,origin=entry.get('origin'),same_file_as=files_seen.get(digest),scope=field)
        files_seen.setdefault(digest,key)
        # Recheck each path and digest. Only the internal wire format may refer
        # to an earlier exact selection. IDs and origins remain independent.
        if compact:
            token=(digest,kind,field,encode(entry[field]))
            if token in selections:
                first,size,count=selections[token]
                units_left-=size
                records-=count
                require(units_left>=0 and records>=0,'REDUCE_SEARCH_SCOPE')
                result.append(dict(item,selection_ref=first))
                continue
        selected=[]
        size=0
        for block,location in _segments(data,kind,field,entry[field]):
            parts=block.replace('\r\n','\n').replace('\r','\n').split('\n')
            for subline,value in enumerate(parts,1):
                text=_clean(value,mode)
                if not text:continue
                units=len(text.encode('utf-16-le'))//2+int(bool(selected))
                size+=units
                units_left-=units
                records-=1
                require(size<=MAX_TEXT and units_left>=0 and records>=0,'REDUCE_SEARCH_SCOPE')
                point=location if len(parts)==1 else dict(location,subline=subline)
                selected.append([point,text])
        require(selected,'NO_SEARCHABLE_TEXT')
        result.append(dict(item,segments=selected))
        if compact:selections[token]=(key,size,len(selected))
    return dict(sources=result,terms=terms,mode=mode)


def main():
    p=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    p.add_argument('plan')
    p.add_argument('--source',action='append',required=True,nargs=2)
    args=p.parse_args()
    try:
        raw=sys.stdin.buffer.read(131073) if args.plan=='-' else read_local(args.plan,{'.json'},131072)
        require(len(raw)<=131072,'PLAN_TOO_LARGE')
        data=encode(extract(decode(raw),args.source,compact=True))
        require(len(data)<=32*MIB,'REDUCE_SEARCH_SCOPE')
        sys.stdout.buffer.write(data+b'\n')
        return 0
    except Exception as exc:
        sys.stderr.buffer.write(encode(dict(error=safe_error(exc)))+b'\n')
        return 1


if __name__=='__main__':sys.exit(main())

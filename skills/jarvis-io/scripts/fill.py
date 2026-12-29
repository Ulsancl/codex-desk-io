"""Create one checked, numbered local document per requested row of an approved table."""
from __future__ import annotations

import argparse
from contextlib import closing
from copy import copy
from datetime import date
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import sys
import time
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent
if __package__ in ('',None):sys.path.insert(0,str(HERE))
import evidence
from local_files import MIB,checked_path,decode,encode,read_local,require,safe_error
import office_edit
from package_io import Package
from report import _save
import table_source

TOKEN=re.compile(r'\{\{[A-Za-z가-힣][A-Za-z0-9가-힣_ -]{0,47}\}\}')
RECEIPT='copies.json'
MAX_COPIES=128


def _validate(plan,kind,suffix):
    require(kind in office_edit.READERS,'UNSUPPORTED_OFFICE_TYPE')
    evidence.schema(plan,('select','key','fields'),('keys','template_sha256'))
    table_source.validate(suffix,plan['select'])
    if 'template_sha256' in plan:
        digest=plan['template_sha256']
        require(type(digest) is str and re.fullmatch(r'[a-f0-9]{64}',digest),'BAD_TEMPLATE_HASH')
    if 'keys' in plan:
        values=plan['keys']
        require(type(values) is list and 1<=len(values)<=MAX_COPIES,'BAD_KEY_COUNT')
        names=[evidence.label(s,128) for s in values]
        require(len(set(names))==len(names),'DUPLICATE_REQUEST_KEY')
    fields=plan['fields']
    require(type(fields) is list and 1<=len(fields)<=128,'BAD_FIELD_COUNT')
    for field in fields:
        evidence.schema(field,('part','paragraph','token','from'),
                        ('row','column','table','format','if_empty','prefix','suffix'))
        require(type(field['token']) is str and TOKEN.fullmatch(field['token']),'BAD_TEMPLATE_TOKEN')
        require(field.get('format','plain') in ('plain','integer','ko_date'),'BAD_FIELD_FORMAT')
        for k in ('prefix','suffix','if_empty'):
            if k in field:
                value=field[k]
                require(office_edit._plain(value) and len(value)<=128 and
                        (k!='if_empty' or value.strip()),'BAD_FIELD_TEXT')
        office_edit.validate(dict(edits=[_edit(field,'test')]))


def _edit(field,value):
    return dict(before=field['token'],after=value,
                **{k:field[k] for k in ('part','paragraph','table','row','column') if k in field})


def _format(raw,field):
    require(raw is not None,'MERGED_DATA_FIELD')
    require(type(raw) is str,'UNSUPPORTED_FIELD_VALUE')
    if not raw.strip():
        require('if_empty' in field,'EMPTY_REQUIRED_FIELD')
        value=field['if_empty']
    else:
        mode=field.get('format','plain')
        value=raw
        if mode=='integer':
            require(re.fullmatch(r'-?(?:0|[1-9][0-9]{0,27}|[1-9][0-9]{0,2}(?:,[0-9]{3}){1,8})',raw),
                    'INTEGER_FIELD_REQUIRED')
            value=format(int(raw.replace(',','')),',')
        elif mode=='ko_date':
            try:day=date.fromisoformat(raw)
            except ValueError:raise ValueError('ISO_DATE_REQUIRED') from None
            require(day.isoformat()==raw,'ISO_DATE_REQUIRED')
            value=f'{day.year}년 {day.month}월 {day.day}일'
        value=field.get('prefix','')+value+field.get('suffix','')
    require(office_edit._plain(value) and value and '{{' not in value and '}}' not in value,
            'UNSAFE_FIELD_VALUE')
    return value


def _plans(selected,plan):
    table=selected['table']
    paths=evidence._headings(table['columns'])
    index=evidence._selector(plan['key'],paths)
    mapping=[(item,evidence._selector(item['from'],paths)) for item in plan['fields']]
    records={}
    for row in table['data']:
        key=evidence.label(row['values'][index],128)
        require(key not in records,'DUPLICATE_SOURCE_KEY')
        records[key]=row
    keys=[evidence.label(k,128) for k in plan['keys']] if 'keys' in plan else list(records)
    require(1<=len(keys)<=MAX_COPIES,'BAD_KEY_COUNT')
    require(all(name in records for name in keys),'KEY_NOT_FOUND')
    for key in keys:
        record=records[key]
        row=selected['local']['first_row']+record['index']
        edits=[_edit(field,_format(record['values'][column],field)) for field,column in mapping]
        yield row,dict(edits=edits)


def _no_pending(data,kind):
    """Reject unassigned template tokens in the supported main content."""
    with closing(Package(data)) as pkg:
        reader=office_edit.READERS[kind](pkg)
        prefix={'.docx':office_edit.docx_edit.W,'.hwpx':office_edit.H,'.pptx':office_edit.A}[kind]
        for part in reader.parts:
            root=pkg.xml(part)
            for paragraph in root.iter(prefix+'p'):
                text=''.join(element.text or '' for element in paragraph.iter(prefix+'t'))
                require('{{' not in text and '}}' not in text,'UNASSIGNED_TEMPLATE_FIELD')


def _source(template,source,plan):
    kind=Path(template).suffix.lower()
    suffix=Path(source).suffix.lower()
    _validate(plan,kind,suffix)
    data=read_local(template,{kind})
    digest=sha256(data).hexdigest()
    require(digest==plan.get('template_sha256',digest),'TEMPLATE_CHANGED')
    selection=table_source.inspect(read_local(source,{suffix}),suffix,plan['select'])
    edits=list(_plans(selection,plan))
    require(len(edits)*len(data)<=96*MIB,'COPIES_TOO_LARGE')
    return kind,data,digest,selection,edits


class Template:
    """Prepare common package parts once. Each row edits the original XML."""
    def __init__(self,data,kind,example,*,verify):
        self.kind=kind
        self.meta={}
        self.hashes={}
        self.base=None
        with closing(Package(data)) as archive:
            reader=office_edit.READERS[kind](archive)
            office_edit._safe_package(archive,kind)
            replacements,removed=office_edit._caches(archive,kind)
            indices=office_edit.validate(example)
            self.parts={i:office_edit.prepare_part(archive,reader,kind,i) for i in indices}
            selected={value[0] for value in self.parts.values()}
            buffer=BytesIO()
            with ZipFile(buffer,'w') as out:
                for item in archive.zip.filelist:
                    name=item.filename
                    if name in removed:continue
                    if name in selected:
                        self.meta[name]=copy(item)
                        continue
                    raw=replacements.get(name)
                    if raw is None:raw=archive.zip.read(item)
                    office_edit._dependent_preview(name,raw,removed)
                    if not item.is_dir():self.hashes[name]=sha256(raw).digest()
                    if not verify:out.writestr(copy(item),raw)
            if not verify:self.base=buffer.getvalue()
        require(selected==self.meta.keys(),'TEMPLATE_PART_MISSING')

    def render(self,request,saved=None):
        grouped=office_edit.validate(request)
        require(grouped.keys()==self.parts.keys(),'TEMPLATE_CHANGED')
        change={}
        hashes=self.hashes.copy()
        for index,edits in grouped.items():
            name,data,_=office_edit.patch_part(self.parts[index],self.kind,edits)
            hashes[name]=sha256(data).digest()
            change[name]=data
        if saved is None:
            require(self.base is not None,'TEMPLATE_NOT_READY')
            buffer=BytesIO(self.base)
            with ZipFile(buffer,'a') as out:
                for name,data in change.items():out.writestr(copy(self.meta[name]),data)
            saved=buffer.getvalue()
        office_edit._verify(saved,self.kind,grouped,hashes)
        _no_pending(saved,self.kind)
        return saved


def run(operation,template,source,plan,destination=None):
    start=time.perf_counter()
    require(operation in ('check','create','verify') and (operation=='check')==(destination is None),
            'BAD_OPERATION')
    dest=(checked_path(destination,directory=True,destination=operation=='create')
          if destination is not None else None)
    kind,data,digest,selection,edits=_source(template,source,plan)
    verify=operation=='verify'
    index={'schema':1,'template_sha256':digest,'source_sha256':selection['local']['sha256'],
           'plan_sha256':sha256(encode(plan)).hexdigest(),'copies':[]}
    bundle={}
    if verify:receipt=decode(read_local(dest/RECEIPT,{'.json'},MIB))
    master=Template(data,kind,edits[0][1],verify=verify)
    total=0
    for number,(row,request) in enumerate(edits,1):
        name=f'copy-{number:03}{kind}'
        result=master.render(request,read_local(dest/name,{kind}) if verify else None)
        total+=len(result)
        require(total<=96*MIB,'COPIES_TOO_LARGE')
        if not verify and dest is not None:bundle[name]=result
        index['copies'].append(dict(file=name,row=row,fields=len(request['edits']),sha256=sha256(result).hexdigest()))
    if verify:require(index==receipt,'COPY_SET_CHANGED')
    elif dest is not None:
        require(read_local(template,{kind})==data,'TEMPLATE_CHANGED')
        check=read_local(source,{Path(source).suffix.lower()})
        require(sha256(check).hexdigest()==index['source_sha256'],'SOURCE_CHANGED')
        bundle[RECEIPT]=encode(index)+b'\n'
        _save(dest,bundle)
    return dict(operation=operation,format=kind[1:],count=len(edits),fields_per_copy=len(plan['fields']),
                template_sha256=digest,source_sha256=selection['local']['sha256'],
                cached_formulas=selection['local']['formula_count'],saved_copies_verified=dest is not None,
                layout_checked=False,ms=round((time.perf_counter()-start)*1000,3))


def main():
    parser=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    parser.add_argument('operation',choices=('check','create','verify'))
    parser.add_argument('template')
    parser.add_argument('source')
    parser.add_argument('plan')
    parser.add_argument('output',nargs='?')
    args=parser.parse_args()
    try:
        data=run(args.operation,args.template,args.source,evidence.load_request(args.plan),args.output)
        sys.stdout.buffer.write(encode(data)+b'\n')
        return 0
    except Exception as exc:
        sys.stderr.buffer.write(encode(dict(error=safe_error(exc)))+b'\n')
        return 1


if __name__=='__main__':sys.exit(main())

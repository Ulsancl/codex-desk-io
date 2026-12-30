"""Read selected local tables and compare authorized sources without manual re-entry."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

HERE=Path(__file__).resolve().parent
if __package__ in ('',None):sys.path.insert(0,str(HERE))
import evidence
from local_files import MIB,encode,read_local,require,safe_error
import read_cached
import table_source
import matrix_source


def read(path,plan,*,values=False):
    kind=Path(path).suffix.lower()
    table_source.validate(kind,plan)
    value=table_source.inspect(read_local(path,{kind}),kind,plan)
    table=value['table']
    data={'format':kind[1:],'source_sha256':value['local']['sha256'],'locator':value['locator'],
          'columns':table['columns'],'rows':len(table['data']),'merges':len(table['spans']),
          'cached_formulas':value['local']['formula_count'],'recalculated':False,'read_only':True}
    if values:data['table']=table
    if kind=='.pdf':data.update(x=value['x'],y=value['y'],text_source='pdf_layer')
    return data


def collect(request,sources,*,reader=None):
    """Only command-line arguments can name files. No indirect files or URI loads."""
    evidence.schema(request,('title','measure','dimensions','period','unit','sources'),('expected','basis','as_of','value_kind','interval_label'))
    require(request.get('value_kind','number') in ('number','text'),'BAD_VALUE_KIND')
    text_mode=request.get('value_kind')=='text'
    if 'interval_label' in request:
        require(not text_mode,'NUMERIC_INTERVAL_REQUIRED')
        evidence.label(request['interval_label'],100)
    items=request['sources']
    require(type(items) is list and 2<=len(items)<=8,'BAD_SOURCE_COUNT')
    paths={}
    for key,path in sources:
        require(evidence.ID.fullmatch(key) and key not in paths,'BAD_SOURCE_ID')
        paths[key]=path
    selected=set()
    identifiers=set()
    for entry in items:
        require(type(entry) is dict and type(entry.get('id')) is str and evidence.ID.fullmatch(entry['id'])
                and entry['id'] not in identifiers,'BAD_SOURCE_ID')
        key=entry['id']
        identifiers.add(key)
        if text_mode:require(not {'power','conversion'}.intersection(entry),'TEXT_NO_CONVERSION')
        require('local' not in entry and ('select' in entry)!=('table' in entry),'CHECK_SOURCE_FORMAT')
        if 'layout' in entry:
            require('select' in entry,'BAD_MATRIX_LAYOUT')
            require(entry['select']!={'mapping':'external'},'MAPPING_REQUIRED')
        if 'select' not in entry:continue
        require(key in paths and 'locator' not in entry,'FILE_SELECTION_REQUIRED')
        selected.add(key)
        if type(entry['select']) is dict and 'currency' in entry['select']:
            require(not text_mode and entry['select']['currency']==entry.get('unit'),'CHECK_CURRENCY')
        if 'layout' in entry:
            matrix_source.validate(request,entry,Path(paths[key]).suffix.lower())
            continue
        table_source.validate(Path(paths[key]).suffix.lower(),entry['select'])
        if text_mode:
            require(not entry['select'].get('percent_columns'),'TEXT_NO_CONVERSION')
            _text_columns(entry)
    require(selected and selected==paths.keys(),'UNUSED_OR_MISSING_SOURCE')
    resolved=[]
    remaining=64*MIB
    for entry in items:
        if 'select' not in entry:
            resolved.append(entry)
            continue
        item=entry.copy()
        path=paths[item['id']]
        kind=Path(path).suffix.lower()
        source=(reader or read_local)(path,{kind},min(remaining,32*MIB))
        remaining-=len(source)
        if item.get('layout')=='matrix':
            fields=matrix_source.unpack(request,item,kind,source)
            del item['layout'],item['select']
        else:
            fields=table_source.inspect(source,kind,item.pop('select'),text_columns=_text_columns(item) if text_mode else ())
        for axis in ('x','y'):fields.pop(axis,None)
        resolved.append(item|fields)
    plan=request|{'sources':resolved}
    require(len(encode(plan))<=8*MIB,'RESULT_TOO_LARGE')
    return plan


def _text_columns(entry):
    keys=entry.get('keys')
    require(type(keys) is list and 1<=len(keys)<=3,'BAD_KEY_COLUMNS')
    items=[*keys,entry.get('value')]
    require(all(type(key) is dict and type(key.get('index')) is int and
                0<=key['index']<64 for key in items),'BAD_COLUMN_SELECTION')
    return tuple(key['index'] for key in items)


def main(argv=None):
    cli=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    actions=cli.add_subparsers(dest='action',required=True)
    extract=actions.add_parser('read',allow_abbrev=False)
    extract.add_argument('file')
    extract.add_argument('plan')
    extract.add_argument('--values',action='store_true')
    mapper=actions.add_parser('map',allow_abbrev=False)
    mapper.add_argument('file')
    mapper.add_argument('plan')
    mapper.add_argument('--values',action='store_true')
    mapper.add_argument('--draft')
    for name in ('compare','report','verify'):
        action=actions.add_parser(name,allow_abbrev=False)
        action.add_argument('plan')
        if name=='compare':action.add_argument('--details',action='store_true')
        else:
            action.add_argument('destination')
            action.add_argument('--figure',metavar=('SOURCE','FILE','CAPTION'),nargs=3,action='append',default=[])
            if name=='report':action.add_argument('--previews',action='store_true')
        action.add_argument('--source',nargs=2,metavar=('ID','FILE'),action='append',required=True)
        action.add_argument('--mapping',nargs=2,metavar=('ID','FILE'),action='append',default=[])
    args=cli.parse_args(argv)
    try:
        start=time.perf_counter()
        plan=evidence.load_request(args.plan)
        if args.action=='read':
            result=read(args.file,plan,values=args.values)
        elif args.action=='map':
            import marker_map
            result=marker_map.run(args.file,plan,args.draft,values=args.values)
        else:
            if args.mapping:
                import marker_map
                plan=marker_map.bind(plan,args.mapping)
            ready=collect(plan,args.source)
            if args.action=='compare':
                data=evidence.reconcile(ready)
                result=data if args.details else data['summary']
            else:
                import report
                result=report.run(ready,args.destination,figures=args.figure,
                                  verify=args.action=='verify',previews=getattr(args,'previews',False))
        result['elapsed_ms']=round(1000*(time.perf_counter()-start),3)
        payload=encode(result)
        require(len(payload)<=8*MIB,'OUTPUT_TOO_LARGE')
        sys.stdout.buffer.write(payload+b'\n')
        if args.action=='map' and args.draft and not result['saved']:return 2
        return 0
    except Exception as exc:
        code='CHECK_WORKBOOK' if isinstance(exc,read_cached.ReadError) else safe_error(exc)
        sys.stderr.buffer.write(encode({'error':code})+b'\n')
        return 1


if __name__=='__main__':sys.exit(main())

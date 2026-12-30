"""Produce or check a verified Excel and Word pair from one local comparison plan."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE=Path(__file__).resolve().parent
if __package__ in ('',None):sys.path.insert(0,str(HERE))
from evidence import load_request
from local_files import MIB,checked_path,decode,encode,read_local,require,safe_error
from report_model import BOOK,BRIEF,build
from report_word import build_word
from report_check import verify_pair

MANIFEST='verification.json'
BATCH='batch.json'


def _folder(number):
    return f'report-{number:02}'


def _workbook(model,previews):
    return _workbooks([model],previews)[0]


def _workbooks(models,previews):
    chosen=os.environ.get('JARVIS_IO_NODE')
    if chosen:
        require(Path(chosen).is_absolute() and Path(chosen).name.lower() in ('node','node.exe'),
                'CHECK_NODE_RUNTIME')
    node=chosen or shutil.which('node')
    require(node and Path(node).is_absolute() and Path(node).is_file(),'NODE_REQUIRED')
    request=encode(dict(models=models,render=previews))
    require(len(request)<=23*MIB,'MODEL_TOO_LARGE')
    with tempfile.TemporaryDirectory(prefix='jarvis-io-') as stage:
        path=checked_path(stage,directory=True)
        try:
            worker=subprocess.run([node,str(HERE/'report_book.mjs'),'--worker'],cwd=stage,
                        input=request,capture_output=True,timeout=150,check=False,
                        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except subprocess.TimeoutExpired:
            raise ValueError('BOOK_TIMEOUT') from None
        if worker.returncode:
            match=re.search(rb'\{"error":"([A-Z_]{2,50})"\}\s*$',worker.stderr[-512:])
            raise ValueError(match[1].decode('ascii') if match else 'BOOK_WORKER_FAILED')
        results=decode(worker.stdout)
        require(type(results) is list and len(results)==len(models),'BOOK_VERIFY_FAILED')
        items=[]
        remaining=128*MIB
        for index,(info,model) in enumerate(zip(results,models),1):
            require(info.get('verified') is True and info.get('sheets')==(3 if model['figures'] else 2),
                    'BOOK_VERIFY_FAILED')
            folder=checked_path(path/_folder(index),directory=True)
            files={BOOK:read_local(folder/BOOK,{'.xlsx'})}
            if previews:
                for i in range(info['sheets']):
                    name=f'sheet-{i+1}.png'
                    files[name]=read_local(folder/name,{'.png'},12*MIB)
            remaining-=sum(map(len,files.values()))
            require(remaining>=0,'BATCH_TOO_LARGE')
            items.append((files,info['recalculated']))
        return items


def _summary(model,files):
    result=verify_pair(files[BOOK],files[BRIEF],model)
    result.update(model=sha256(encode(model)).hexdigest(),schema=1,
                  sha256={name:sha256(files[name]).hexdigest() for name in (BOOK,BRIEF)})
    return result


def _stored(dest,model):
    folder=checked_path(dest,directory=True)
    manifest=decode(read_local(folder/MANIFEST,{'.json'},64*1024))
    files={name:read_local(folder/name,{Path(name).suffix}) for name in (BOOK,BRIEF)}
    info=_summary(model,files)
    require(manifest==info,'REPORT_OR_SOURCE_CHANGED')
    return info


def _save(dest,files):
    dest=checked_path(dest,directory=True,destination=True)
    dest.mkdir(mode=0o700)
    created=dest.lstat()
    for name,payload in files.items():
        _save_file(dest,created,name,payload)
    return created


def _save_file(dest,created,name,payload):
    folder=checked_path(dest,directory=True)
    require(os.path.samestat(created,folder.lstat()),'DESTINATION_CHANGED')
    path=checked_path(folder/name,destination=True)
    with path.open('xb') as stream:stream.write(payload)
    saved=read_local(path,{path.suffix})
    require(payload==saved,'SAVED_FILE_MISMATCH')


def run(plan,destination,*,figures=(),verify=False,previews=False,before_save=None):
    started=time.perf_counter()
    require(not verify or not previews,'CHECK_MODE')
    dest=checked_path(destination,directory=True,destination=not verify)
    model=build(plan,figures)
    prepared=time.perf_counter()
    if verify:
        info=_stored(dest,model)
        return dict(verified=info['matched'],workbook=info['workbook'],brief=info['brief'],
                    ms=round((time.perf_counter()-started)*1000,3))
    with ThreadPoolExecutor(max_workers=1) as pool:
        task=pool.submit(_workbook,model,previews)
        brief=build_word(model)
        files,recalculated=task.result()
    files[BRIEF]=brief
    compiled=time.perf_counter()
    info=_summary(model,files)
    files[MANIFEST]=encode(info)+b'\n'
    # No file is published until both formats were reopened and checked.
    # The manifest is written last. A partial output must not be reused.
    if before_save is not None:before_save()
    _save(dest,files)
    done=time.perf_counter()
    return dict(verified=True,recalculation_probe=recalculated,workbook=info['workbook'],brief=info['brief'],
                files=list(files),ms=round(1000*(done-started),3),
                timing_ms=dict(prepare=round(1000*(prepared-started),3),
                               generate=round(1000*(compiled-prepared),3),
                               verify_and_save=round(1000*(done-compiled),3)))


def _batch_models(plans,figures):
    require(type(plans) is list and 1<=len(plans)<=12,'BAD_REPORT_COUNT')
    scoped=[[] for _ in plans]
    for ref,path,caption in figures:
        match=re.fullmatch(r'([1-9]|1[0-2]):([a-z][a-z0-9_-]{0,39})',ref)
        require(match and int(match[1])<=len(plans),'REPORT_INDEX_REQUIRED')
        scoped[int(match[1])-1].append((match[2],path,caption))
    models=[]
    rows=originals=images=0
    for plan,assigned in zip(plans,scoped):
        model=build(plan,assigned)
        rows+=len(model['items'])
        originals+=len(model['raw'])
        images+=sum(len(f['png']) for f in model['figures'])
        require(rows<=4000 and originals<=12000 and images<=12*MIB,'BATCH_TOO_LARGE')
        models.append(model)
    return models


def batch(plans,destination,*,figures=(),verify=False,previews=False):
    started=time.perf_counter()
    require(not verify or not previews,'CHECK_MODE')
    dest=checked_path(destination,directory=True,destination=not verify)
    models=_batch_models(plans,figures)
    summaries=[]
    if verify:
        for i,model in enumerate(models,1):
            summaries.append(_stored(dest/_folder(i),model))
    else:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(_workbooks,models,previews)
            briefs=[build_word(model) for model in models]
            items=future.result()
        # Finish all cross-format checks before creating any public destination.
        for model,(files,_),brief in zip(models,items,briefs):
            files[BRIEF]=brief
            info=_summary(model,files)
            files[MANIFEST]=encode(info)+b'\n'
            summaries.append(info)
    index={'schema':1,'reports':[{'folder':_folder(i),'receipt':sha256(encode(info)).hexdigest()}
                                  for i,info in enumerate(summaries,1)]}
    if verify:
        require(decode(read_local(dest/BATCH,{'.json'},65536))==index,'BATCH_CHANGED')
    else:
        created=_save(dest,{})
        for i,(files,_) in enumerate(items,1):
            require(os.path.samestat(created,checked_path(dest,directory=True).lstat()),'DESTINATION_CHANGED')
            _save(dest/_folder(i),files)
        _save_file(dest,created,BATCH,encode(index)+b'\n')
    return dict(verified=True,ms=round((time.perf_counter()-started)*1000,3),count=len(models),
                reports=[dict(folder=_folder(i),workbook=info['workbook'],brief=info['brief'])
                         for i,info in enumerate(summaries,1)])


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument('operation',choices=('create','verify','batch','verify-batch'))
    parser.add_argument('plan')
    parser.add_argument('destination')
    parser.add_argument('--figure',metavar=('SOURCE','FILE','CAPTION'),action='append',nargs=3,default=[])
    parser.add_argument('--previews',action='store_true')
    args=parser.parse_args(argv)
    try:
        action=batch if args.operation.endswith('batch') else run
        result=action(load_request(args.plan),args.destination,figures=args.figure,
                      verify=args.operation.startswith('verify'),previews=args.previews)
        sys.stdout.buffer.write(encode(result)+b'\n')
        return 0
    except Exception as exc:
        reason='WORD_DEPENDENCY_REQUIRED' if isinstance(exc,ModuleNotFoundError) else safe_error(exc)
        sys.stderr.buffer.write(encode(dict(error=reason))+b'\n')
        return 1


if __name__=='__main__':sys.exit(main())

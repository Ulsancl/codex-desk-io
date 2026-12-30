"""Bounded, per-thread WinRT engines for independent, explicitly selected RGB crops."""
from __future__ import annotations

from threading import local

import local_ocr
from window_frame import require


LANES=4
WAVE_PIXELS=2_097_152
MAX_PIXELS=16_777_216
MAX_JOBS=144
_state=local()


def _workers(lang,count):
    # A WinRT recognizer accepts a single outstanding request. Keep engines
    # local to this thread, and retain no input or result in the pool.
    if getattr(_state,'lang',None)!=lang or not hasattr(_state,'pool'):
        _state.lang=lang
        _state.pool=[]
    while len(_state.pool)<count:
        _state.pool.append(local_ocr.create_engine(lang))
    return _state.pool


def _waves(jobs,limit):
    batches=[]
    group=[]
    pixels=total=0
    for image,box,scale in jobs:
        require(type(scale) is int and 1<=scale<=3,'BAD_SCALE')
        l,t,r,b=local_ocr.region(image.size,box)
        w,h=(r-l)*scale,(b-t)*scale
        cost=w*h
        total+=cost
        require(image.mode=='RGB' and cost<=MAX_PIXELS and max(w,h)<=10000 and
                total<=MAX_PIXELS,'REGION_TOO_LARGE')
        if group and (len(group)==limit or pixels+cost>WAVE_PIXELS):
            batches.append(group)
            group=[]
            pixels=0
        group.append((image,(l,t,r,b),scale))
        pixels+=cost
    if group:batches.append(group)
    return batches


async def _recognize(batches,lang,words_only,check):
    import asyncio
    results=[]
    for group in batches:
        check()
        workers=_workers(lang,len(group))
        async def work(worker,item):
            image,(l,t,r,b),scale=item
            frame=image if (l,t,r,b)==(0,0,*image.size) else image.crop((l,t,r,b))
            if scale!=1:frame=frame.resize((frame.width*scale,frame.height*scale))
            return await local_ocr._recognize(worker,frame,l,t,scale,words_only=words_only)
        answers=await asyncio.gather(*(work(engine,item) for engine,item in zip(workers,group)),
                                     return_exceptions=True)
        check()
        for answer in answers:
            if isinstance(answer,BaseException):raise answer
            results.append(answer)
    return results


def read(jobs,lang,*,words_only=False,check=lambda:None,limit=LANES):
    """Return lines for each input in order. Never combine pixels from different inputs."""
    import asyncio
    require(type(jobs) in (tuple,list) and 0<len(jobs)<=MAX_JOBS and type(limit) is int and
            1<=limit<=LANES and type(words_only) is bool,'BAD_OCR_BATCH')
    require(not words_only or all(box is None and scale==1 for _,box,scale in jobs),'BAD_OCR_BATCH')
    check()
    batches=_waves(jobs,limit)
    if len(jobs)==1:
        image,box,scale=jobs[0]
        one=local_ocr.word_boxes(image,lang) if words_only else local_ocr.read(image,box,lang,scale)
        check()
        return [one]
    try:
        return asyncio.run(_recognize(batches,lang,words_only,check))
    except BaseException:
        _state.pool=[]
        raise

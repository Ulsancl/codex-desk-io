"""Exclusive, restartable run state. Contains counters, codes and hashes only."""
from __future__ import annotations

import contextlib
import os
from pathlib import Path
import threading
import time

from local_files import checked_path,decode,encode,require
from state_write import Record

STATE='progress.json'


@contextlib.contextmanager
def exclusive(folder,resume):
    root=checked_path(folder,directory=True,destination=not resume)
    if not resume:root.mkdir(mode=0o700)
    path=checked_path(root/'.run.lock',destination=not resume)
    with path.open('r+b' if resume else 'x+b') as file:
        if not resume:
            file.write(b'1')
            file.flush()
        file.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(file.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(file,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:raise ValueError('RUN_BUSY') from None
        yield root


class Journal:
    def __init__(self,root,signature,resume):
        self.root=root
        self.identity=root.stat()
        self.signature=signature
        self.attempt=1
        self.published=set()
        self.file=Record(root/STATE,resume)
        if resume:
            record=decode(self.file.previous)
            require(type(record) is dict and record.get('schema')==1 and record.get('signature')==signature
                    and type(record.get('attempt')) is int and 1<=record['attempt']<1000
                    and type(record.get('goals')) is dict,'RUN_OR_INPUT_CHANGED')
            self.attempt+=record['attempt']
            saved=record.get('published',[])
            require(type(saved) is list and len(saved)<=32 and
                    all(type(k) is str and len(k)<=32 for k in saved),'INVALID_CHECKPOINT')
            self.published=set(saved)
        self.lock=threading.RLock()
        self.goals={}
        self.write('running')

    def check_root(self):
        current=checked_path(self.root,directory=True)
        require(os.path.samestat(self.identity,current.stat()),'DESTINATION_CHANGED')

    def write(self,status):
        with self.lock:
            self.check_root()
            raw=encode(dict(schema=1,signature=self.signature,attempt=self.attempt,status=status,
                            published=sorted(self.published),goals=self.goals))
            self.file.put(raw+b'\n',self.check_root)

    def record(self,key,status,ms=0,error=None,*,published=False):
        with self.lock:
            if published:self.published.add(key)
            self.goals[key]=dict(status=status,ms=ms)
            if error:self.goals[key]['error']=error
            self.write('running')


def badge(stage,done,total,elapsed):
    from PIL import Image,ImageDraw,ImageFont
    image=Image.new('RGBA',(324,74))
    draw=ImageDraw.Draw(image)
    fonts=Path(os.environ['SystemRoot'])/'Fonts'
    title=ImageFont.truetype(str(fonts/'segoeuib.ttf'),15)
    body=ImageFont.truetype(str(fonts/'malgun.ttf'),14)
    draw.rounded_rectangle((0,0,323,73),14,fill='#101C2DF5',outline='#476D8F')
    draw.ellipse((15,14,23,22),fill='#5AF1CD')
    draw.text((31,7),'Jarvis IO',font=title,fill='#F7FAFC')
    draw.text((307,8),f'{done}/{total}    {elapsed}s     Esc',font=title,anchor='ra',fill='#B5D7F0')
    app,_,stage=stage.rpartition('/')
    text={'batch_open':'작업 사본 열기','batch_write':'입력 위치와 내용 대조','batch_save':'저장본 확인 중',
          'batch_return':'작업 창 대기 · 입력과 빈칸 재확인',
          'review_capture':'수집 시점과 원표 대조','report_files':'보고서 파일 확인',
          'publish':'검증한 보고서 정리','verify_receipt':'완료 기록 대조',
          'recover_analysis':'보고서 준비 중단 · 남은 파일 복구',
          'batch_focus':'같은 작업 창이 준비되길 기다리는 중',
          'batch_recover':'앱 종료 감지 · 저장 위치 확인',
          'handoff':'저장 확인 · 다음 앱 준비',
          'editor_verify':'편집창과 미저장 입력 확인',
          'connect':'Chrome 연결 범위 확인','capture':'Chrome 공개 표 수집',
          'catalog':'표 구조와 출처 확인',
          'review_report':'기존 보고서 내용 확인','review_catalog':'저장한 표 목록 검증',
          'start':'준비 중','extract':'원본 표 읽기','compare':'자료 대조','compose':'보고서 작성',
          'reopen':'저장본 재검증','inspect':'화면과 자료 분석','decode':'그림 읽기','scan':'문구 검색',
          'verify':'원문 위치 확인','locate':'대상 창 확인','validate':'웹 자료 검증',
          'stop':'중지 중','complete':'검증 완료','blocked':'확인 필요'}.get(stage,'처리 중')
    prefix={'word':'Word','excel':'Excel','notepad':'메모장'}.get(app)
    if stage.startswith('word_grid_'):
        _,_,table,row,col=stage.split('_')
        prefix='Word'
        text=f'표 {table} · {row}행 {col}열 대조'
    if stage.startswith('sheet_write_'):
        _,_,ordinal,count=stage.split('_')
        prefix='Excel'
        text=f'시트 {ordinal}/{count} 입력과 대조'
    draw.text((15,30),(prefix+'  ·  ' if prefix else '')+text,font=body,fill='white')
    draw.rounded_rectangle((16,58,307,61),2,fill='#304356')
    draw.rounded_rectangle((16,58,20+int(287*done/total),61),2,fill='#5AF1CD')
    return image


class Progress:
    def __init__(self,total,*,show=False,events=None,timeout=180,cancelled=None):
        self.start=time.perf_counter()
        self.deadline=self.start+timeout
        self.cancelled=cancelled
        self.show=show
        self.send=events
        self.total=total
        self.done=0
        self.stage='start'
        self.stopped=threading.Event()
        self.close=threading.Event()
        self.lock=threading.RLock()
        self.reason=None
        self.overlay='pending' if show else 'off'
        self.thread=None

    def emit(self,key,stage):
        with self.lock:
            if stage=='done':self.done+=1
            else:self.stage=stage
            if self.send:self.send(dict(goal=key,stage=stage,done=self.done,total=self.total,
                                        ms=round((time.perf_counter()-self.start)*1000)))

    def cancel(self,reason='CANCELLED'):
        with self.lock:
            if not self.reason:self.reason=reason
            self.stopped.set()
            self.stage='stop'

    def check(self):
        if self.cancelled and self.cancelled.is_set():self.cancel('REQUEST_CANCELLED')
        if time.perf_counter()>=self.deadline:self.cancel('TIMEOUT')
        if self.stopped.is_set():raise ValueError(self.reason)

    def monitor(self):
        import ctypes
        layered=None
        last=None
        user=ctypes.windll.user32
        while not self.close.is_set():
            if user.GetAsyncKeyState(0x1B)&0x8000:self.cancel()
            if self.show:
                try:
                    if not layered:
                        from effects import _Windows
                        layered=_Windows()
                    layered.pump()
                    state=self.stage,self.done,self.total,int(time.perf_counter()-self.start)
                    if last!=state:
                        layered.paint('status',max(0,user.GetSystemMetrics(0)-348),24,badge(*state))
                        last=state
                        self.overlay='shown'
                except Exception:
                    self.overlay='unavailable'
                    self.show=False
            self.close.wait(.025)
        if layered:layered.clear()

    def __enter__(self):
        if os.name=='nt':
            self.thread=threading.Thread(target=self.monitor,daemon=True)
            self.thread.start()
        elif self.show:self.overlay='unavailable'
        return self

    def __exit__(self,*_):
        self.close.set()
        if self.thread:self.thread.join(2)

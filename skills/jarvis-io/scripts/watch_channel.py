"""Bounded private worker channel. A single parent acknowledgement gates each checkpoint."""
from __future__ import annotations

import errno
import os
from pathlib import Path
from queue import Empty,Queue
import subprocess
import sys
from threading import Event,Thread

from local_files import decode,encode,require,safe_error

HERE=Path(__file__).resolve().parent
MAX_LINE=65536


def signal(args,stage,**data):
    if args.events:
        sys.stderr.buffer.write(encode(dict(stage=stage,**data))+b'\n')
        sys.stderr.buffer.flush()


def send(out,body):
    line=encode(body)+b'\n'
    require(len(line)<=MAX_LINE,'WORKER_MESSAGE_TOO_LARGE')
    while line:
        n=out.write(line)
        require(n and n>0,'WORKER_DISCONNECTED')
        line=line[n:]
    out.flush()


def receive(inp,records):
    try:
        while True:
            line=inp.readline(MAX_LINE+1)
            if not line:break
            if len(line)>MAX_LINE or not line.endswith(b'\n'):
                records.put(b'invalid')
                break
            records.put(line)
    finally:records.put(None)


def launch(program,message,progress,events,handler):
    require(program in ('packet_watch.py','editor_watch.py','analysis_watch.py'),'UNKNOWN_WORKER')
    progress.check()
    payload=None
    error=None
    records=Queue(maxsize=8)
    with subprocess.Popen([sys.executable,'-I','-B','-X','utf8',str(HERE/program)],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=None if events else subprocess.DEVNULL,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),shell=False,close_fds=True,bufsize=0) as proc:
        thread=Thread(target=receive,args=(proc.stdout,records),daemon=True)
        thread.start()
        try:
            send(proc.stdin,message)
            while True:
                if not error:
                    try:progress.check()
                    except ValueError as exc:
                        error=safe_error(exc)
                        proc.stdin.close()
                try:line=records.get(timeout=.02)
                except Empty:continue
                if line is None:break
                if error:continue
                try:
                    data=decode(line)
                    require(payload is None and type(data) is dict,'INVALID_WORKER_MESSAGE')
                    if set(data)=={'answer'}:
                        payload=data['answer']
                        require(type(payload) is dict and (payload.get('status') in ('rejected','stopped','verified')
                                or payload.get('status')=='checkpoint' and program=='packet_watch.py'
                                and message.get('config',{}).get('step_app')),'INVALID_WORKER_MESSAGE')
                        continue
                    handler(data,proc.pid)
                    try:
                        require(proc.stdin.write(b'1')==1,'WORKER_DISCONNECTED')
                    except OSError as exc:
                        # A closed Windows anonymous pipe may report EINVAL.
                        # Accept no signal without observing our child exit.
                        if exc.errno not in (errno.EINVAL,errno.EPIPE):raise
                        try:proc.wait(timeout=1)
                        except subprocess.TimeoutExpired:
                            raise ValueError('WORKER_DISCONNECTED') from None
                except Exception as exc:
                    error=safe_error(exc)
                    proc.stdin.close()
        finally:
            if not proc.stdin.closed:proc.stdin.close()
        status=proc.wait()
        thread.join(1)
    if error:raise ValueError(error)
    progress.check()
    return status,payload


def controls(cancel,ack):
    # EOF or any control byte other than an acknowledgement means stop.
    try:
        while os.read(0,1)==b'1':ack.set()
    except OSError:pass
    cancel.set()


def open_channel():
    raw=sys.stdin.buffer.readline(MAX_LINE+1)
    require(len(raw)<=MAX_LINE and raw.endswith(b'\n'),'INVALID_WORKER_MESSAGE')
    request=decode(raw)
    cancel=Event()
    ack=Event()
    Thread(target=controls,args=(cancel,ack),daemon=True).start()
    def inform(message,check):
        ack.clear()
        send(sys.stdout.buffer,message)
        while not ack.wait(.02):check()
        check()
    return request,cancel,inform

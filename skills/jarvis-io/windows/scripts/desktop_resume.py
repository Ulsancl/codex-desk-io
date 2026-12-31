"""One reviewed continuation of a previously opted-in desktop goal. Never retry an uncertain click."""
from __future__ import annotations
import ctypes as c
import hmac
import os
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
import time

from control_model import satisfies,values
from desktop_progress import FILE,RESUME,Journal,inspect_record,scope,tag
from local_files import checked_path
from window_frame import require
import native


def policy(args,model):
    initial=args.get('recover_once',False)
    require(type(initial) is bool,'CHECK_DESKTOP_RECOVERY')
    if 'resume_from' in args:
        source=args['resume_from']
        require('recover_once' not in args and 'checkpoint' not in args and
                type(source) is dict and source.keys()=={'checkpoint','receipt_key'},
                'CHECK_DESKTOP_RECOVERY')
    elif not initial:return
    else:require('checkpoint' in args,'DESKTOP_RECORD_REQUIRED')
    require(model.goals and args.get('actions') and not model.previews and not args.get('use_scan') and
            all(s['role'] in ('checkbox','radio','tab_item') for s in model.targets.values()),
            'RECOVERY_NEEDS_EXPLICIT_SELECTIONS')


def anchor(key,path,delay):
    parent=checked_path(path.parent,directory=True)
    stamp=parent.lstat()
    # The absolute path and parent identity are bound, not written into the record.
    return tag(key,b'continuation',[os.path.normcase(str(path)),stamp.st_dev,stamp.st_ino,delay])


@contextmanager
def hold(win,guard):
    """The first controller and its possible successor cannot hold this lease together."""
    native.check(win)
    c.set_last_error(0)
    handle=win.mutex(None,True,'Local\\JarvisIO.DesktopReceipt.'+guard)
    require(handle,'LOCK_UNAVAILABLE')
    if c.get_last_error()==183:
        win.close(handle)
        raise ValueError('CONTROLLER_BUSY')
    try:yield
    finally:
        win.release(handle)
        win.close(handle)


class Source:
    def __init__(self,source,target,model,delay):
        self.request=deepcopy(source)
        key,data,raw=inspect_record(self.request)
        require(data['schema']==3 and data['state']=='active','RECORD_NOT_RESUMABLE')
        self.path=checked_path(self.request['checkpoint'])
        require(self.path.name==FILE and len(model.actions)==data['count'] and
                len(model.via)==data['required_via'] and
                hmac.compare_digest(data['scope'],tag(key,b'scope',scope(target,model))),'DESKTOP_SCOPE_CHANGED')
        self.key=key
        self.raw=raw
        self.data=data
        self.delay=delay
        self.guard=data['guard']
        self.reached=data['reached']
        self.new_path=self.path.with_name(RESUME)
        self.prior=list(data['confirmed'])
        if data['pending'] is not None:self.prior.append(data['pending'])
        require(self.prior and len(self.prior)<=model.limit,'NO_OBSERVED_PROGRESS')
        actions=[model.actions[n-1] for n in self.prior]
        self.spent=frozenset(op.press for op in actions)
        self.expected={}
        for op in actions:self.expected.update(op.expect)
        self.snapshot=None
        self.unchanged()

    def unchanged(self):
        require(hmac.compare_digest(anchor(self.key,self.path,self.delay),self.guard) and
                inspect_record(self.request)[2]==self.raw,'DESKTOP_RECORD_CHANGED')
        require(not os.path.lexists(self.new_path),'RECOVERY_USED')

    def target(self,driver):
        require(hmac.compare_digest(self.data['owner'],tag(self.key,b'owner',driver.identity)),'TARGET_CHANGED')

    def observe(self,driver):
        # Confirm the effects even when a crash fell between delivery and its log.
        self.target(driver)
        first=driver.read(full=True)
        time.sleep(.03)
        second=driver.read(full=True)
        require(first==second,'SCENE_CHANGED')
        require(satisfies(values(second),self.expected),'PREVIOUS_EFFECT_UNCONFIRMED')
        self.unchanged()
        self.snapshot=deepcopy(second)
        return second

    def summary(self):
        return dict(excluded_steps=self.prior.copy(),prior_pending=self.data['pending'],
                    previous_via=self.reached,remaining_file=RESUME,replay_permitted=False)


@contextmanager
def planning(win,source):
    if not source:
        yield
        return
    with hold(win,source.guard):
        source.unchanged()
        yield


def arm(driver,raw,target,source):
    if source is not None:
        receipt=Journal(str(source.new_path),target,driver,continuation=True)
        receipt.header.update(schema=4,required_via=len(driver.model.via),excluded=source.prior.copy(),
                              prior_pending=source.data['pending'])
        receipt.reached=source.reached
        driver.recovery_guard=source.guard
        driver.source_record=source
    else:
        receipt=Journal(raw,target,driver)
        guard=anchor(receipt.key,receipt.record.path,driver.return_wait_ms)
        require(not os.path.lexists(receipt.record.path.with_name(RESUME)),'RECOVERY_USED')
        receipt.header.update(schema=3,required_via=len(driver.model.via),guard=guard)
        driver.recovery_guard=guard
    driver.journal=receipt


@contextmanager
def running(driver):
    with hold(driver.win,driver.recovery_guard):
        source=getattr(driver,'source_record',None)
        if source is not None:
            source.unchanged()
            source.target(driver)
            require(driver.read(full=True)==source.snapshot,'SCENE_CHANGED')
            source.unchanged()
        else:
            driver.journal.guard()
            require(not os.path.lexists(driver.journal.record.path.with_name(RESUME)),'RECOVERY_USED')
        yield

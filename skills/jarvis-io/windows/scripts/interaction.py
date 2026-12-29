"""Per-request visual feedback and an Escape latch. No hooks, input logs or activation."""
from contextlib import contextmanager
import threading
import time

from window_frame import require


class Interaction:
    def __init__(self,win,effects=None):
        self.win=win
        self.effects=effects
        self.stopped=threading.Event()
        self._end=threading.Event()
        self._watcher=None
        self._until=0
        self._target=None
        self._guard=threading.RLock()
        self._phase=None
        self.rechecks=0
        self.cancelled=None
        self.delivery='not_sent'

    def _render(self,phase,point=None):
        if not self._target or self._phase==phase and point is None:
            return
        self._phase=phase
        if self.effects is None:
            try:
                from effects import Effects
                self.effects=Effects()
            except (ImportError,RuntimeError,OSError):
                self.effects=False
        if self.effects:
            try:
                self.effects.show(*self._target,phase,point)
            except Exception:
                # Rendering must never cause an action to be replayed.
                self.hide()

    def show(self,binding,phase,point=None):
        self.check()
        with self._guard:
            target=(binding.target.hwnd,binding.target.bounds)
            if target!=self._target:
                self._phase=None
            self._target=target
            if not self.stopped.is_set():
                self._render(phase,point)

    def hide(self):
        with self._guard:
            self._phase=None
            if self.effects:
                self.effects.hide()

    def _cancel(self):
        with self._guard:
            self.stopped.set()
            self._until=0
            self._render('stop')
            self._end.set()

    def check(self):
        require(not self.cancelled or not self.cancelled.is_set(),'REQUEST_CANCELLED')
        if not self.stopped.is_set() and self.win.get_key(0x1B)&0x8000:
            self._cancel()
        require(not self.stopped.is_set(),'ESC_STOPPED')

    def _poll(self,end):
        while not end.wait(.008):
            with self._guard:
                if end.is_set() or self._end is not end:
                    return
                if self._until and time.monotonic()>=self._until:
                    self._end.set()
                    self.hide()
                    return
                if self.win.get_key(0x1B)&0x8000:
                    self._cancel()
                    return

    def start(self,resume=False):
        with self._guard:
            self.delivery='not_sent'
            if resume:
                require(not self.win.get_key(0x1B)&0x8000,'ESC_STOPPED')
                self.stopped.clear()
            self.check()
            self._until=0
            self.rechecks=0
            if self._watcher is None or self._end.is_set() or not self._watcher.is_alive():
                self._end=threading.Event()
                self._watcher=threading.Thread(target=self._poll,args=(self._end,),daemon=True,name='JarvisIO-Esc')
                self._watcher.start()

    def finish(self,ttl_ms=0):
        with self._guard:
            if self.stopped.is_set():
                return
            if ttl_ms:
                self._until=time.monotonic()+ttl_ms/1000
                self._render('ready')
            else:
                self._end.set()
                self._render('done')

    def discard(self):
        with self._guard:
            self._end.set()
            if not self.stopped.is_set():
                self.hide()
            self._target=None

    def close(self):
        self._end.set()
        if self._watcher is not None:
            self._watcher.join(.12)
        if self.effects:
            self.effects.close()

    def settle(self,hwnd,deadline):
        """Wait only before acquiring a fresh frame. Never queue an input in the background."""
        self.rechecks+=1
        with self._guard:
            self._render('wait')
        if self.rechecks>1:
            # A persistent menu or window drag can be busy even with idle keys.
            # Avoid spinning the preflight loop against the window manager.
            self.stopped.wait(.025)
        while True:
            self.check()
            require(self.win.valid(hwnd),'TARGET_GONE')
            foreground=self.win.active()==hwnd
            require(time.monotonic()<deadline,'REVIEW_REQUIRED' if foreground else 'TARGET_NOT_FOREGROUND')
            if foreground and self.win.observation_ready():
                try:
                    activity=self.win.activity()
                except ValueError as exc:
                    if str(exc)!='USER_ACTIVE':raise
                else:
                    with self._guard:
                        self._phase=None
                    return activity
            time.sleep(.016)


def check(win):
    control=getattr(win,'control',None)
    if control:
        control.check()


def indicate(win,binding,phase,point=None):
    control=getattr(win,'control',None)
    if control:
        control.show(binding,phase,point)


@contextmanager
def active_request(win,resume=False):
    control=getattr(win,'control',None)
    if not control:
        yield
        return
    control.start(resume)
    try:
        yield
    except BaseException:
        control.discard()
        raise

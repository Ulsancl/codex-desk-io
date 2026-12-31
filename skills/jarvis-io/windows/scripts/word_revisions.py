"""A bounded, main-story revision check for one private Word write group."""
from __future__ import annotations
from contextlib import contextmanager
import time

from window_frame import require

MAX_NS=400_000_000


def count(client,target):
    with client.child(target,'Revisions') as group:
        value=client.scalar(group,'Count')
    require(type(value) is int and value>=0,'REVISION_COUNT_UNAVAILABLE')
    return value


class CleanBody:
    """Live only inside one checked document context. No text, geometry or result cache."""
    def __init__(self,editor,doc):
        self.editor=editor
        self.client=editor.client
        self.doc=doc
        self.active=False
        self.epoch=None
        self.at=None

    def refresh(self):
        self.editor.check()
        require(self.client.scalar(self.doc,'TrackRevisions') is False,'WORD_NOT_EDITABLE')
        before=self.editor.ctx.win.last_input_tick()
        self.at=time.perf_counter_ns()
        clean=count(self.client,self.doc)==0
        self.editor.check()
        self.epoch=before
        return clean

    def confirm(self,client,doc):
        require(self.active and self.client is client and self.doc is doc,'WORD_SCOPE_CHANGED')
        # Last input invalidates this observation. Check again while pinned.
        if (self.editor.ctx.win.last_input_tick()!=self.epoch or
                not 0<=time.perf_counter_ns()-self.at<MAX_NS):
            require(self.refresh(),'WORD_REVISIONS_CHANGED')


@contextmanager
def write_group(editor,doc,individual):
    """The document count covers the main story only. Other ranges are ineligible.
    The ordinary range checks still run during inspection and before every save.
    """
    if individual<4:
        yield None
        return
    require(not editor.excel and editor.ctx.plan.app=='word' and 4<=individual<=32,'WORD_SCOPE_CHANGED')
    guard=CleanBody(editor,doc)
    if not guard.refresh():
        # A revision elsewhere must not imply that a particular range is safe.
        yield None
        return
    guard.active=True
    try:
        yield guard
        require(guard.refresh(),'WORD_REVISIONS_CHANGED')
    finally:
        guard.active=False
        guard.epoch=None
        guard.doc=None


def target(client,r,guard,doc):
    if guard is None:
        require(count(client,r)==0,'COMPLEX_WORD_TARGET')
    else:
        story=client.scalar(r,'StoryType')
        require(type(story) is int and story==1,'MAIN_TEXT_REQUIRED')
        guard.confirm(client,doc)

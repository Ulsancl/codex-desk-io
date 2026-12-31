"""Live Word revision checks for the verified interval, not the whole application."""
from contextlib import ExitStack
from time import perf_counter_ns

from window_frame import require
from word_revisions import count,MAX_NS


class TableRevisions:
    def __init__(self):
        self.refs=ExitStack()
        self.span=None
        self.clean=None
        self.checks=0
        self.individual=0

    def attach(self,client,table,identity):
        require(self.span is None,'TABLE_ADDRESS_CHANGED')
        self.client=client
        self.identity=identity
        self.span=self.refs.enter_context(client.child(table,'Range'))
        self.clean=self.read()==0

    def read(self):
        client=self.client
        _,start,end=self.identity
        require(client.scalar(self.span,'Start')==start and client.scalar(self.span,'End')==end
                and client.scalar(self.span,'StoryType')==1,'TABLE_ADDRESS_CHANGED')
        self.at=perf_counter_ns()
        self.since=0
        self.checks+=1
        return count(client,self.span)

    def verify(self,client,identity,cell):
        require(self.span is not None and self.client is client and self.identity==identity,
                'TABLE_ADDRESS_CHANGED')
        if not self.clean:
            self.individual+=1
            require(count(client,cell)==0,'COMPLEX_WORD_TARGET')
            return
        if self.since>=16 or not 0<=perf_counter_ns()-self.at<MAX_NS:
            require(self.read()==0,'TABLE_REVISIONS_CHANGED')
        self.since+=1

    def finish(self):
        if self.span is None:return
        try:
            if self.clean:require(self.read()==0,'TABLE_REVISIONS_CHANGED')
        finally:self.close()

    def close(self):
        try:self.refs.close()
        finally:
            self.client=None
            self.span=None
            self.identity=None
            self.clean=None

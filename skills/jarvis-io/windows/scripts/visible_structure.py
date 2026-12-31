"""Structural checks confined to one open table read. Never serve a cached field or position."""
from window_frame import require
from visible_revisions import TableRevisions


class WordStructure:
    """Rebuild row membership for each pass. Compare table identity across both passes."""
    def __init__(self):
        self.shape=None
        self.current=None
        self.rows=set()
        self.full_checks=0
        self.row_checks=0
        self.spans={}
        self.revisions=TableRevisions()

    def start(self):
        self.revisions.finish()
        self.current=None
        self.rows.clear()

    def observe(self,client,document,table,cell,row,col):
        with client.child(table,'Range') as span:
            begin=client.scalar(span,'Start')
            end=client.scalar(span,'End')
            require(type(begin) is int and type(end) is int and 0<=begin<end,'TABLE_ADDRESS_CHANGED')
            origin=(document,begin,end)
            if self.current is None:
                uniform=client.scalar(table,'Uniform')
                require(type(uniform) is bool,'TABLE_GRID_UNCLEAR')
                with client.child(table,'Rows') as rows,client.child(table,'Columns') as columns:
                    height=client.scalar(rows,'Count')
                    width=client.scalar(columns,'Count')
                require(type(height) is int and type(width) is int and 1<=height<=500 and
                        1<=width<=63,'TABLE_GRID_UNCLEAR')
                with client.child(span,'Cells') as cells:
                    require(client.scalar(cells,'Count')==width*height,'TABLE_GRID_UNCLEAR')
                shape=(origin,height,width,uniform)
                require(self.shape is None or self.shape==shape,'TABLE_ADDRESS_CHANGED')
                self.shape=shape
                self.current=origin
                self.full_checks+=1
            require(self.current==origin,'TABLE_ADDRESS_CHANGED')
        return self.address(client,cell,row,col)

    def address(self,client,cell,row,col):
        _,height,width,_=self.shape
        require(type(row) is int and type(col) is int and 1<=row<=height and 1<=col<=width,
                'TABLE_ADDRESS_CHANGED')
        if row not in self.rows:
            with client.child(cell,'Row') as active,client.child(active,'Cells') as items:
                require(client.scalar(items,'Count')==width,'TABLE_GRID_UNCLEAR')
            self.rows.add(row)
            self.row_checks+=1
        return self.current[1]

    def cell(self,client,document,one,part,row,col):
        # The first RangeFromPoint of each pass establishes the table interval.
        # Other cells must prove the same document, story, depth and position.
        require(client.scalar(one,'NestingLevel')==1,'NESTED_TABLE')
        if self.current is None:
            with client.child(part,'Tables') as group:
                require(client.scalar(group,'Count')==1,'SINGLE_TABLE_REQUIRED')
                with client._object(group,'Item',(1,)) as table:
                    self.observe(client,document,table,one,row,col)
                    self.revisions.attach(client,table,self.current)
        else:self.address(client,one,row,col)
        origin,left,right=self.current
        start=client.scalar(part,'Start')
        end=client.scalar(part,'End')
        require(origin==document and type(start) is int and type(end) is int and left<=start<end<=right,
                'TABLE_ADDRESS_CHANGED')
        chosen=(row,col)
        for key,(a,b) in self.spans.items():
            if key==chosen:require((a,b)==(start,end),'TABLE_ADDRESS_CHANGED')
            elif key<chosen:require(b<=start,'TABLE_ADDRESS_CHANGED')
            else:require(a>=end,'TABLE_ADDRESS_CHANGED')
        self.spans[chosen]=(start,end)
        self.revisions.verify(client,self.current,part)
        return left

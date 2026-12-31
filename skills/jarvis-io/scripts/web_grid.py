"""Expand a visible HTML grid while retaining one value per source cell.
All coordinates in the public representation are one-based.
"""
from __future__ import annotations
from evidence import label
from local_files import require

HEIGHT=160
WIDTH=48
AREA=3840


def layout(groups):
    """Accept row groups containing rows of [text, row span, col span, role].
    Preserve intrinsic empty strings. Nulls denote coverage, never numeric zero.
    """
    require(type(groups) is list and 0<len(groups)<=HEIGHT,'BAD_ROW_GROUPS')
    require(all(type(g) is list and 0<len(g)<=HEIGHT for g in groups),'BAD_ROW_GROUPS')
    height=sum(map(len,groups))
    require(height<=HEIGHT,'TABLE_LIMIT')
    owner=[{} for _ in range(height)]
    values={}
    roles={}
    merges=[]
    width=offset=0
    for group in groups:
        end=offset+len(group)
        for local,row in enumerate(group):
            r=offset+local
            require(type(row) is list and len(row)<=WIDTH,'BAD_TABLE_ROW')
            cursor=0
            for item in row:
                require(type(item) is list and len(item)==4,'BAD_TABLE_CELL')
                text,down,across,role=item
                label(text,2048,True)
                require(type(role) is str and role in ('td','th','row','col','rowgroup','colgroup'),'BAD_HEADER')
                require(type(down) is int and type(across) is int and down>=0 and across>=1,'BAD_SPAN')
                if not down:down=end-r
                require(r+down<=end,'SPAN_CROSSES_GROUP')
                while cursor in owner[r]:cursor+=1
                require(cursor+across<=WIDTH,'TABLE_LIMIT')
                width=max(width,cursor+across)
                require(width*height<=AREA,'TABLE_LIMIT')
                coord=(r,cursor)
                values[coord]=text
                roles[coord]=role
                if down>1 or across>1:merges.append([r+1,cursor+1,down,across])
                for y in range(r,r+down):
                    for x in range(cursor,cursor+across):
                        require(x not in owner[y],'OVERLAPPING_SPANS')
                        owner[y][x]=coord
                cursor+=across
        offset=end
    require(width>0,'EMPTY_TABLE')
    require(all(len(line)==width for line in owner),'INCOMPLETE_GRID')
    rows=[[values.get((r,c)) for c in range(width)] for r in range(height)]
    # Infer only leading header bands. Explicitly scoped row labels are not
    # column titles, and ordinary body values are never promoted by guessing.
    heads=0
    for line in owner:
        if not all(roles[coord] in ('th','col','colgroup') or values[coord]==''
                   for coord in line.values()):break
        if not any(roles[coord] in ('th','col','colgroup') for coord in line.values()):break
        heads+=1
    paths=[]
    for c in range(width):
        anchors=[]
        for r in range(heads):
            coord=owner[r][c]
            if values[coord] and coord not in anchors:anchors.append(coord)
        paths.append([values[v] for v in anchors])
    return dict(rows=rows,merges=merges,header_rows=heads,column_headers=paths,
                source_cells=len(values),covered=width*height-len(values),truncated=False)


def decode(item):
    require(type(item) is dict and set(item)=={'index','groups'},'CHECK_TABLE')
    try:return dict(index=item['index'],**layout(item['groups']))
    except ValueError as exc:
        # Report a bounded per-table failure. Preserve other independent pages.
        allowed={'TABLE_LIMIT','SPAN_CROSSES_GROUP','OVERLAPPING_SPANS','INCOMPLETE_GRID','EMPTY_TABLE'}
        if str(exc) not in allowed:raise
        return dict(index=item['index'],problem=str(exc))

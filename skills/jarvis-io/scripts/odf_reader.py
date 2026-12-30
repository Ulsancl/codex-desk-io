"""Limited, read-only OpenDocument tables and text. No converters, links or macros."""
from __future__ import annotations

from decimal import localcontext
import re

from grid_check import _saved_decimal
from local_files import require
from package_io import Grid


def ns(name):return '{urn:oasis:names:tc:opendocument:xmlns:'+name+':1.0}'


O,T,B,D,S,P,M=map(ns,('office','text','table','drawing','style','presentation','manifest'))
LINK='{http://www.w3.org/1999/xlink}href'
IGNORED={O+'annotation',O+'annotation-end',P+'notes',T+'tracked-changes',T+'note',
         T+'bookmark',T+'bookmark-start',T+'bookmark-end',T+'soft-page-break'}
TYPES={'.odt':'text','.ods':'spreadsheet','.odp':'presentation'}
MIME='application/vnd.oasis.opendocument.'


def _count(value,limit):
    require(type(value) is str and re.fullmatch('[1-9][0-9]{0,6}',value) and
            int(value)<=limit,'INVALID_ODF_REPEAT')
    return int(value)


def _hidden(node):
    if node.get(B+'visibility','visible')!='visible' or node.get(P+'visibility','visible')!='visible':
        return True
    if any(node.get(name) in ('false','0','none','hidden','condition') for name in
           (B+'display',T+'display',D+'display')):return True
    if node.get(S+'cell-protect')=='hidden-and-protected':return True
    return any(re.fullmatch(r'0+(?:\.0+)?(?:cm|mm|pt|pc|in|px)?',node.get(S+key,''))
               for key in ('row-height','column-width'))


class Content:
    def __init__(self,archive,ext):
        self.archive=archive
        media=MIME+TYPES[ext]
        require(archive.get('mimetype',128)==media.encode('ascii'),'ODF_FILE_TYPE')
        manifest=archive.xml('META-INF/manifest.xml')
        roots=[e.get(M+'media-type') for e in manifest if e.get(M+'full-path')=='/']
        require(manifest.tag==M+'manifest' and roots==[media],'ODF_MANIFEST')
        require(not any(True for _ in manifest.iter(M+'encryption-data')),'PROTECTED_DOCUMENT')
        require(not any(k.casefold().startswith(('basic/','scripts/')) for k in archive.paths),
                'ACTIVE_CONTENT_UNSUPPORTED')
        root=archive.xml('content.xml')
        require(root.tag==O+'document-content','ODF_FILE_TYPE')
        require(root.get(O+'version') in ('1.1','1.2','1.3','1.4'),'ODF_VERSION')
        bodies=root.findall(O+'body')
        require(len(bodies)==1 and len(bodies[0])==1 and bodies[0][0].tag==O+TYPES[ext],'ODF_BODY_REQUIRED')
        self.body=bodies[0][0]
        require(not any(len(node) for node in root.findall(O+'scripts')) and
                not any(True for _ in root.iter(O+'event-listeners')),'ACTIVE_CONTENT_UNSUPPORTED')
        require(not any(node.tag in (T+'tracked-changes',B+'tracked-changes') and len(node) for node in root.iter()),
                'ODF_TRACKED_CHANGES')
        self.styles={}
        self.budget=150000
        self.characters=4*1024*1024
        roots=[root]
        if 'styles.xml' in archive.paths:roots.append(archive.xml('styles.xml'))
        for source in roots:
            for definition in source.iter(S+'style'):
                family=definition.get(S+'family')
                name=definition.get(S+'name')
                if not family or not name:continue
                key=family,name
                hidden=any(_hidden(p) for p in definition)
                parent=definition.get(S+'parent-style-name')
                self.styles.setdefault(key,set()).add((hidden,(family,parent) if parent else None))
        self.hidden={}
        for key in self.styles:self._resolve(key,0,set())

    def _resolve(self,key,depth,seen):
        if not key or key not in self.styles:return False
        if key in self.hidden:return self.hidden[key]
        require(depth<32 and key not in seen,'INVALID_ODF_STYLE')
        self.hidden[key]=any(hidden or self._resolve(parent,depth+1,seen|{key})
                             for hidden,parent in self.styles[key])
        return self.hidden[key]

    def visible(self,node):
        if _hidden(node):return False
        options=((T+'style-name','paragraph' if node.tag in (T+'p',T+'h') else 'text'),
                 (B+'style-name',node.tag[len(B):] if node.tag.startswith(B) else ''),
                 (B+'default-cell-style-name','table-cell'),
                 (D+'style-name','drawing-page' if node.tag==D+'page' else 'graphic'),
                 (P+'style-name','presentation'))
        return not any(self.hidden.get((family,node.get(attr)),False) for attr,family in options)

    def _inline(self,p,cell=False):
        parts=[]
        def add(text):
            if not text:return
            self.characters-=len(text)
            require(self.characters>=0,'ODF_TEXT_LIMIT')
            parts.append(text)
        def visit(node):
            require(self.visible(node),'HIDDEN_SELECTION')
            add(node.text)
            for child in node:
                if child.tag in IGNORED:pass
                elif child.tag==D+'frame' and not cell:add('\ufffc')
                elif child.tag in (T+'span',T+'a'):visit(child)
                elif child.tag==T+'s':add(' '*_count(child.get(T+'c','1'),4096))
                elif child.tag==T+'tab':add('\t')
                elif child.tag==T+'line-break':add('\n')
                else:raise ValueError('COMPLEX_ODF_TEXT')
                add(child.tail)
        visit(p)
        text=''.join(parts)
        require(len(text)<=32767,'CELL_TOO_LONG')
        return text

    def _strings(self,cell):
        parts=[]
        def walk(node):
            for child in node:
                if child.tag in IGNORED:continue
                if child.tag in (T+'p',T+'h'):parts.append(self._inline(child,True))
                elif child.tag in (T+'list',T+'list-item',T+'list-header') and self.visible(child):
                    walk(child)
                else:raise ValueError('COMPLEX_ODF_CELL')
        walk(cell)
        return '\n'.join(parts)

    def _nodes(self,table,axis,hidden=False):
        element=B+'table-'+axis
        wraps={element+'s',element+'-group',B+'table-header-'+axis+'s'}
        for child in table:
            if child.tag==element:yield child,hidden or not self.visible(child)
            elif child.tag in wraps:
                yield from self._nodes(child,axis,hidden or not self.visible(child))

    def _runs(self,table,axis,limit):
        cursor=1
        for node,hidden in self._nodes(table,axis):
            n=_count(node.get(B+'number-'+axis+'s-repeated','1'),limit)
            require(cursor+n-1<=limit,'ODF_GRID_LIMIT')
            yield node,hidden,cursor,cursor+n-1
            cursor+=n

    def _cells(self,row):
        x=1
        for cell in row:
            require(cell.tag in (B+'table-cell',B+'covered-table-cell'),'COMPLEX_ODF_ROW')
            n=_count(cell.get(B+'number-columns-repeated','1'),16384)
            require(x+n-1<=16384,'ODF_GRID_LIMIT')
            yield cell,x,x+n-1
            x+=n

    def _value(self,cell,percent,as_text,spreadsheet,currency=None):
        require(self.visible(cell),'HIDDEN_SELECTION')
        require(not any(B+k in cell.attrib for k in ('number-matrix-columns-spanned','number-matrix-rows-spanned')),
                'ARRAY_FORMULA_UNSUPPORTED')
        formula=B+'formula' in cell.attrib
        kind=cell.get(O+'value-type')
        if not spreadsheet:
            require(not formula,'CHECK_ODF_FORMULA')
            return self._strings(cell),0
        require(not formula or kind in ('percentage','float','currency','string','date','time','boolean'),'CHECK_FORMULA_CACHE')
        if kind in ('string',None):
            require(not any(tag in cell.attrib for tag in (O+'value',O+'date-value',O+'time-value',O+'boolean-value')),
                    'AMBIGUOUS_ODF_TEXT')
            displayed=self._strings(cell)
            raw=cell.get(O+'string-value',displayed)
            require(not formula or raw,'CHECK_FORMULA_CACHE')
            require(not displayed or raw==displayed,'AMBIGUOUS_ODF_TEXT')
            return raw,int(formula)
        require(not as_text,'ODS_TEXT_REQUIRED')
        if kind in ('float','percentage','currency'):
            value=cell.get(O+'value')
            require(value is not None,'CHECK_FORMULA_CACHE')
            if kind=='currency':
                require(currency and not percent and currency==cell.get(O+'currency'),'CHECK_CURRENCY')
            require(kind!='percentage' or percent,'CHECK_PERCENT_COLUMN')
            with localcontext() as ctx:
                ctx.prec=72
                number=_saved_decimal(value)
                return format(number.scaleb(2) if percent else number,'f')+('%' if percent else ''),int(formula)
        if kind in ('date','time','boolean'):
            raw=cell.get(O+kind+'-value')
            require(raw is not None,'CHECK_FORMULA_CACHE')
            if kind=='boolean':
                require(raw in ('true','false','1','0'),'BAD_ODF_BOOLEAN')
                raw='TRUE' if raw in ('true','1') else 'FALSE'
            return raw,int(formula)
        raise ValueError('UNSUPPORTED_ODF_VALUE')

    def table(self,table,*,rect=None,plan=None,depth=1,text_columns=()):
        require(self.visible(table),'HIDDEN_SELECTION')
        spreadsheet=rect is not None
        columns=list(self._runs(table,'column',16384))
        rows=list(self._runs(table,'row',1048576))
        require(rows,'EMPTY_TABLE')
        if spreadsheet:
            l,t,r,b=rect
        else:
            l=t=1
            b=rows[-1][3]
            first=list(self._cells(rows[0][0]))
            require(first,'EMPTY_TABLE')
            r=columns[-1][3] if columns else first[-1][2]
        require(b<=rows[-1][3] and (not columns or r<=columns[-1][3]),'OUTSIDE_TABLE')
        self.budget-=(b-t+1)*(r-l+1)
        require(self.budget>=0,'ODF_GRID_LIMIT')
        grid=Grid(b-t+1,r-l+1)
        for _,hidden,x1,x2 in columns:require(not hidden or x1>r or x2<l,'HIDDEN_SELECTION')
        formulas=0
        characters=0
        for row,hidden,y1,y2 in rows:
            if y2<t or y1>b:continue
            require(not hidden,'HIDDEN_SELECTION')
            last=0
            for cell,x1,x2 in self._cells(row):
                last=x2
                if x2<l or x1>r:continue
                middle=cell.tag==B+'covered-table-cell'
                if middle:
                    require(B+'formula' not in cell.attrib and not any(k.startswith(O) and k!=O+'value-type'
                            for k in cell.attrib) and not self._strings(cell),'HIDDEN_MERGED_VALUE')
                rs=_count(cell.get(B+'number-rows-spanned','1'),1048576)
                cs=_count(cell.get(B+'number-columns-spanned','1'),16384)
                if rs>1 or cs>1:
                    require(not middle and x1==x2 and y1==y2,'AMBIGUOUS_ODF_REPEAT')
                    require(y1+rs-1<=b and x1+cs-1<=r,'PARTIAL_MERGE')
                cache={}
                for y in range(max(t,y1),min(b,y2)+1):
                    for x in range(max(l,x1),min(r,x2)+1):
                        address=(y-t+1,x-l+1)
                        if middle:
                            require(address in grid.covered and address not in grid.data,'PARTIAL_MERGE')
                            continue
                        percent=bool(spreadsheet and y>=t+depth and x-l in plan.get('percent_columns',[]))
                        as_text=bool(spreadsheet and y>=t+depth and x-l in text_columns)
                        key=(percent,as_text)
                        if key not in cache:
                            cache[key]=self._value(cell,percent,as_text,spreadsheet,(plan or {}).get('currency'))
                        value,cached=cache[key]
                        characters+=len(value)
                        require(characters<=4*1024*1024,'ODF_TEXT_LIMIT')
                        grid.add(*address,rs,cs,value)
                        formulas+=cached
            require(last>=r if spreadsheet else last==r,'INCOMPLETE_TABLE')
        return grid.finish(),formulas

    def selected_sheet(self,plan,rect,depth,text_columns):
        matches=[v for v in self.body.findall(B+'table') if v.get(B+'name')==plan['sheet']]
        require(len(matches)==1 and self.visible(matches[0]),'HIDDEN_OR_UNKNOWN_SHEET')
        grid,count=self.table(matches[0],rect=rect,plan=plan,depth=depth,text_columns=text_columns)
        matrix=[[grid.data.get((r,c)) for c in range(1,grid.columns+1)] for r in range(1,grid.rows+1)]
        spans=[[y-1,x-1,h,w] for y,x,h,w in grid.spans]
        return matrix,spans,count


class Document(Content):
    def __init__(self,archive):
        super().__init__(archive,'.'+self.kind)
        self.parts=self.body.findall(D+'page') if self.kind=='odp' else [self.body]
        require(1<=len(self.parts)<=10000,'BAD_PART_LIST')

    def image(self,element):
        href=element.get(LINK,'').removeprefix('./')
        require(href.startswith('Pictures/') and href in self.archive.paths,'EMBEDDED_IMAGE_REQUIRED')
        return self.archive.image(href)

    def load(self,index):
        require(1<=index<=len(self.parts),'PART_NOT_FOUND')
        root=self.parts[index-1]
        require(self.visible(root),'HIDDEN_SELECTION')
        paragraphs=[]
        tables=[]
        images=[]
        warnings=set()
        def visit(node):
            if node.tag in IGNORED:return
            if not self.visible(node):
                require(node.tag!=B+'table' and not any(True for _ in node.iter(B+'table')),
                        'HIDDEN_SELECTION')
                warnings.add('hidden_content_excluded')
                return
            if node.tag in (T+'h',T+'p'):
                paragraphs.append(self._inline(node))
                require(len(paragraphs)<=50000,'TEXT_LIMIT')
                for frame in node.findall(D+'frame'):visit(frame)
            elif node.tag==B+'table':
                require(len(tables)<256,'TABLE_LIMIT')
                tables.append(self.table(node)[0])
            elif node.tag==D+'image':
                if node.get(LINK,'').removeprefix('./').startswith('Pictures/'):images.append(node)
                else:warnings.add('external_or_inline_image_excluded')
            elif node.tag in (O+'text',D+'page',T+'section',T+'list',T+'list-item',T+'list-header',
                              D+'frame',D+'text-box',D+'g',D+'custom-shape'):
                for child in node:visit(child)
        visit(root)
        return dict(paragraphs=paragraphs,tables=tables,images=images,charts=[],warnings=sorted(warnings))


class Odt(Document):
    kind='odt'
    unit='document'


class Odp(Document):
    kind='odp'
    unit='slide'

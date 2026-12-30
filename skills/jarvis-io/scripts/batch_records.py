"""Typed batch plans and independent on-disk verification. No desktop APIs."""
from __future__ import annotations
from contextlib import closing
from dataclasses import dataclass,field
from decimal import Decimal
from hashlib import sha256
import re
import unicodedata

from local_files import MIB,encode,require
from package_io import Package

APPS={'excel':('.xlsx','cell'),'word':('.docx','paragraph'),'notepad':('.txt','line')}
MAX_ITEMS=512
W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
A1=re.compile(r'[A-Z]{1,3}[1-9][0-9]{0,6}')


def digest(data):return sha256(data).hexdigest()


class Problem(ValueError):
    """A location is safe to return. Never include cell values or paragraph text."""
    def __init__(self,reason,position):
        super().__init__(reason)
        self.position=position


def text(value,limit):
    require(type(value) is str and value and value==value.strip() and
            all(unicodedata.category(c) not in ('Cc','Cs','Cf','Zl','Zp') for c in value)
            and len(value.encode('utf-16-le'))<=limit*2,'SINGLE_LINE_LITERAL_REQUIRED')
    return value


def normal_number(value):
    n=Decimal(str(value))
    require(n.is_finite() and -10<=n.adjusted()<=13 and len(n.as_tuple().digits)<=15,
            'CHECK_NUMERIC_PRECISION')
    return n


@dataclass(frozen=True)
class Item:
    position:str|int
    value:str|float|int

    def matches(self,observed):
        if isinstance(self.value,str):return type(observed) is str and observed==self.value
        # Excel serializes the same binary64 number with up to 17 decimal
        # digits. Require exact binary equality, never a configured epsilon.
        return type(observed) in (Decimal,int,float) and float(normal_number(self.value))==float(observed)


@dataclass(frozen=True)
class Plan:
    app:str
    sheet:str|None
    items:tuple[Item,...]
    every:int

    @property
    def ext(self):return APPS[self.app][0]

    @classmethod
    def parse(cls,raw):
        require(type(raw) is dict and type(raw.get('schema')) is int and raw['schema']==1 and
                type(raw.get('app')) is str and raw['app'] in APPS,'CHECK_BATCH_SCHEMA')
        app=raw['app']
        field=APPS[app][1]
        required={'schema','app','items'}
        if app=='excel':required.add('sheet')
        require(required<=raw.keys()<=required|{'checkpoint_every'},'CHECK_BATCH_FIELDS')
        every=raw.get('checkpoint_every',4)
        require(type(every) is int and 1<=every<=32,'CHECK_INTERVAL')
        data=raw['items']
        require(type(data) is list and 1<=len(data)<=MAX_ITEMS,'CHECK_BATCH_LENGTH')
        if app=='excel':
            sheet=text(raw['sheet'],31)
            require(not re.search(r'[:\\/*?\[\]]',sheet) and not sheet.startswith("'")
                    and not sheet.endswith("'"),'BAD_SHEET_NAME')
        seen=set()
        items=[]
        for entry in data:
            require(type(entry) is dict and set(entry)=={field,'value'},'INVALID_BATCH_ITEM')
            pos,value=entry[field],entry['value']
            if app=='excel':
                import read_cached as wb
                require(type(pos) is str and A1.fullmatch(pos),'BAD_CELL_ADDRESS')
                try:wb.coordinates(pos)
                except ValueError:raise ValueError('BAD_CELL_ADDRESS') from None
                if type(value) in (float,int):
                    normal_number(value)
                else:
                    text(value,255)
                    require(not value.startswith(('=','+','-','@',"'")),'FORMULA_BLOCKED')
            else:
                require(type(pos) is int and 1<=pos<=10000,'BAD_POSITION')
                text(value,512)
            require(pos not in seen,'DUPLICATE_POSITION')
            seen.add(pos)
            items.append(Item(pos,value))
        return cls(app,raw.get('sheet'),tuple(items),every)


@dataclass(frozen=True)
class Snapshot:
    values:tuple
    context:str
    witnesses:dict=field(default_factory=dict)
    formulas:dict=field(default_factory=dict)
    formula_problem:Problem|None=None
    paragraph_styles:tuple=()
    plain_blanks:frozenset=field(default_factory=frozenset)

    def prefix(self,plan):
        require(len(self.values)==len(plan.items),'INVALID_FIELD_COUNT')
        count=0
        for i,(item,value) in enumerate(zip(plan.items,self.values)):
            if value is None or value=='':continue
            if not item.matches(value):raise Problem('VALUE_CONFLICT',item.position)
            if i!=count:raise Problem('NONCONTIGUOUS_SAVE',plan.items[count].position)
            count+=1
        return count


def _sheet(plan,raw,*,audit=False):
    import read_cached as wb
    from grid_check import _extract
    with closing(Package(raw)) as p:
        wb.validate_package(p.zip)
        meta=p.xml('xl/workbook.xml')
        sheets=[s for s in meta.iter(wb.X+'sheet') if s.get('name')==plan.sheet]
        require(len(sheets)==1 and sheets[0].get('state','visible')=='visible','CHECK_SHEET')
        doc=p.xml(wb.sheet_paths(p.zip,{plan.sheet:None})[plan.sheet])
        require(doc.find(wb.X+'sheetProtection') is None,'PROTECTED_SHEET')
        targets={v.position for v in plan.items}
        positions=[wb.coordinates(addr) for addr in targets]
        # Check the chosen points, not the entire enclosing rectangle.
        from grid_check import _rect
        for col in doc.iter(wb.X+'col'):
            if col.get('hidden') in ('true','1') or col.get('width') in ('0','0.0'):
                require(not any(int(col.get('min'))<=x<=int(col.get('max')) for x,y in positions),
                        'HIDDEN_SELECTION')
        for merge in doc.iter(wb.X+'mergeCell'):
            x,y,xx,yy=_rect(merge.get('ref',''))
            require(not any(x<=i<=xx and y<=j<=yy for i,j in positions),'MERGED_SELECTION')
        selected_rows={y for _,y in positions}
        shared=None
        before={}
        found={}
        count=0
        seen=set()
        numbers={}
        formulas={}
        from batch_formula import expanded
        resolved=expanded(doc)
        for row in doc.iterfind(wb.X+'sheetData/'+wb.X+'row'):
            r=int(row.get('r','0'))
            if r in selected_rows:
                require(row.get('hidden') not in ('true','1') and row.get('ht') not in ('0','0.0'),
                        'HIDDEN_SELECTION')
            for cell in row.findall(wb.X+'c'):
                count+=1
                require(count<=100000,'SHEET_TOO_LARGE')
                addr=cell.get('r','')
                require(addr not in seen and A1.fullmatch(addr) and wb.coordinates(addr)[1]==r,'AMBIGUOUS_CELL')
                seen.add(addr)
                if cell.get('t')=='s' and shared is None:shared=list(p.xml('xl/sharedStrings.xml').findall(wb.X+'si'))
                f=cell.find(wb.X+'f')
                if f is not None:
                    if addr in targets:raise Problem('FORMULA_TARGET',addr)
                    expression=resolved.get(addr,f.text or '')
                    before[addr]=['formula',expression]
                    if audit:
                        formulas[addr]=(expression,cell.get('t','n'),cell.findtext(wb.X+'v'))
                        numbers[addr]=None
                    continue
                value,kind,_=_extract(cell,shared)
                if audit and kind!='empty':numbers[addr]=value
                if addr in targets:
                    require(kind in ('number','empty','text'),'LITERAL_CELL_REQUIRED')
                    found[addr]=value
                elif kind!='empty':
                    before[addr]=[kind,str(value.normalize()) if isinstance(value,Decimal) else
                                  (value if value is not None else cell.findtext(wb.X+'v'))]
        identity=digest(encode(sorted(before.items())))
        checks={}
        problem=None
        if audit:
            from batch_formula import audit as verify_formulas
            try:checks=verify_formulas(formulas,numbers,Problem)
            except Problem as e:problem=e
        return Snapshot(tuple(found.get(item.position) for item in plan.items),identity,
                        {k:digest(encode(v)) for k,v in before.items()},checks,problem)


def word_structure(package,body,paragraphs,wanted):
    """Use paragraph style names, because Word can renumber style IDs on save."""
    if 'word/styles.xml' not in package.paths:return (),frozenset()
    styles=package.xml('word/styles.xml')
    names={}
    default=None
    normal=False
    for style in styles.findall(W+'style'):
        if style.get(W+'type')!='paragraph':continue
        key=style.get(W+'styleId')
        label=style.find(W+'name')
        if not key or key in names or label is None or not label.get(W+'val'):return (),frozenset()
        names[key]=label.get(W+'val')
        if style.get(W+'default') in ('1','true','on'):
            if default is not None:return (),frozenset()
            default=key
            normal=names[key]=='Normal' and style.find(W+'next') is None
    if not default:return (),frozenset()
    blocked={W+k for k in ('commentRangeStart','commentRangeEnd','bookmarkStart','bookmarkEnd',
             'fldChar','fldSimple','instrText','permStart','permEnd','moveFrom','moveTo','sdt')}
    normal=normal and not any(node.tag in blocked for node in body.iter())
    ids=[]
    blank=set()
    for i,p in enumerate(paragraphs,1):
        selected=p.find(W+'pPr/'+W+'pStyle')
        key=selected.get(W+'val') if selected is not None else default
        if key not in names:return (),frozenset()
        ids.append(names[key])
        if normal and i in wanted and (len(p)==0 or
                len(p)==1 and p[0].tag==W+'pPr' and len(p[0])==0 and not p[0].attrib):
            blank.add(i)
    return tuple(ids),frozenset(blank)


def _word(plan,raw):
    with closing(Package(raw)) as p:
        body=p.xml('word/document.xml').find(W+'body')
        require(body is not None,'NO_BODY')
        wanted={v.position for v in plan.items}
        # Top-level plain paragraphs only. Reject containers that could make
        # Word's paragraph numbering diverge from the package's numbering.
        require(all(node.tag in (W+'p',W+'sectPr') for node in body),'SIMPLE_BODY_REQUIRED')
        paragraphs=body.findall(W+'p')
        if len(paragraphs)<max(wanted):
            raise Problem('MISSING_PARAGRAPH',min(pos for pos in wanted if pos>len(paragraphs)))
        require(len(paragraphs)<=10000,'TOO_MANY_PARAGRAPHS')
        styles,plain=word_structure(p,body,paragraphs,wanted)
        blocked={W+t for t in ('vanish','webHidden','del','ins','moveFrom','moveTo','fldSimple','instrText',
                               'txbxContent','sdt','altChunk','drawing','fldChar','object','br','cr','tab','sym','hyperlink','pPrChange')}
        values={}
        other=[]
        for index,p in enumerate(paragraphs,1):
            require(not any(e.tag in (W+'txbxContent',W+'del',W+'ins') for e in p.iter()),'SIMPLE_BODY_REQUIRED')
            value=''.join(n.text or '' for n in p.iter(W+'t'))
            if index in wanted:
                require(not any(n.tag in blocked for n in p.iter()),'COMPLEX_WORD_TARGET')
                values[index]=value
            else:other.append((index,value))
        return Snapshot(tuple(values[item.position] for item in plan.items),digest(encode([len(paragraphs),other])),
                        {k:digest(encode(v)) for k,v in other},paragraph_styles=styles,plain_blanks=plain)


def note_lines(raw):
    require(len(raw)<=MIB and b'\x00' not in raw,'SIMPLE_TEXT_REQUIRED')
    try:plain=raw.decode('utf-8-sig')
    except UnicodeError:raise ValueError('UTF8_REQUIRED') from None
    plain=plain.replace('\r\n','\n')
    require('\r' not in plain and len(plain)<=200000 and plain.count('\n')<10000,'SIMPLE_TEXT_REQUIRED')
    return plain.split('\n')


def snapshot(plan,raw,*,audit=False):
    if plan.app=='excel':return _sheet(plan,raw,audit=audit)
    if plan.app=='word':return _word(plan,raw)
    lines=note_lines(raw)
    wanted={v.position for v in plan.items}
    if max(wanted)>len(lines):
        raise Problem('MISSING_LINE',min(pos for pos in wanted if pos>len(lines)))
    other=[(i,v) for i,v in enumerate(lines,1) if i not in wanted]
    return Snapshot(tuple(lines[it.position-1] for it in plan.items),digest(encode([len(lines),other])),
                    {k:digest(encode(v)) for k,v in other})


def compare(plan,raw,context,*,minimum=0,maximum=None,formula_report=None):
    actual=snapshot(plan,raw,audit=formula_report is not None)
    if formula_report is not None:formula_report.update(actual.formulas)
    if isinstance(context,Snapshot):
        if context.paragraph_styles and context.paragraph_styles!=actual.paragraph_styles:
            for k,(before,after) in enumerate(zip(context.paragraph_styles,actual.paragraph_styles),1):
                if before!=after:raise Problem('PARAGRAPH_STYLE_CHANGED',k)
            require(False,'PARAGRAPH_STRUCTURE_CHANGED')
        if actual.context!=context.context:
            for k in sorted(context.witnesses.keys()|actual.witnesses.keys()):
                if actual.witnesses.get(k)!=context.witnesses.get(k):
                    raise Problem('OTHER_CONTENT_CHANGED',k)
        context=context.context
    require(actual.context==context,'OTHER_CONTENT_CHANGED')
    prefix=actual.prefix(plan)
    if maximum is None:maximum=len(plan.items)
    if prefix<minimum:raise Problem('UNEXPECTED_SAVE_BOUNDARY',plan.items[prefix].position)
    if prefix>maximum:raise Problem('UNEXPECTED_SAVE_BOUNDARY',plan.items[maximum].position)
    # Report a changed input or formula before its downstream recalculation.
    if actual.formula_problem:raise actual.formula_problem
    return prefix

"""Bounded arithmetic over selected worksheets only. Never invokes Excel formulas."""
from __future__ import annotations

from decimal import Decimal,ROUND_HALF_UP,localcontext
import math
import re

REF=r'\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6}'
SHEET=r"(?:'(?:[^'!\\/\[\]:?*\x00-\x1f]|''){1,62}'|[^\W\d][\w.]{0,30})!"
SCOPED=rf'(?:{SHEET})?{REF}'
AGGREGATES=('SUM','AVERAGE','COUNT','MIN','MAX')
SCALARS=('ABS(','ROUND(')


def grammar(address):
    # Commas are legal only within ROUND's bounded integer suffix or a quoted sheet name.
    aggregate=rf"(?:{'|'.join(AGGREGATES)})\({address}:{REF}\)"
    return re.compile(rf"{aggregate}|(?:ROUND|ABS)\(|, *[+-]?(?:[0-9]|1[0-2]) *\)|"
                      rf"{address}|(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)|[()+*/-]")


TOKEN=grammar(REF)
BOOK_TOKEN=grammar(SCOPED)


class Unsupported(ValueError):
    pass


def translate(expression,dx,dy,*,allow_sheets=False):
    """Resolve A1 offsets for the arithmetic language supported by this verifier."""
    from read_cached import coordinates,column,ReadError
    from local_files import require
    require(expression and len(expression)<=512,'UNSUPPORTED_SHARED_FORMULA')
    def move(m):
        left,col,top,row=m.groups()
        try:x,y=coordinates(col+row)
        except ReadError:raise ValueError('BAD_SHARED_REFERENCE') from None
        if not left:x+=dx
        if not top:y+=dy
        require(1<=x<=16384 and 1<=y<=1048576,'BAD_SHARED_REFERENCE')
        return left+column(x)+top+str(y)
    output=[]
    i=0
    count=0
    operand=True
    stack=[]
    while i<len(expression):
        if expression[i]==' ':
            output.append(' ')
            i+=1
            continue
        token=(BOOK_TOKEN if allow_sheets else TOKEN).match(expression,i)
        require(token and count<128,'UNSUPPORTED_SHARED_FORMULA')
        value=token[0]
        if value=='(' or value in SCALARS:
            require(operand,'UNSUPPORTED_SHARED_FORMULA')
            stack.append(value)
        elif value==')' or value.startswith(','):
            require(not operand and stack,'UNSUPPORTED_SHARED_FORMULA')
            require((stack.pop()=='ROUND(')==value.startswith(','),'UNSUPPORTED_SHARED_FORMULA')
        elif value in ('+','-','*','/'):
            require(not operand or value in ('+','-'),'UNSUPPORTED_SHARED_FORMULA')
            operand=True
        else:
            # Never reinterpret exponent text such as 2E3 as the cell E3.
            require(operand,'UNSUPPORTED_SHARED_FORMULA')
            operand=False
        prefix,sep,body=value.rpartition('!')
        output.append(prefix+sep+re.sub(r'(\$?)([A-Z]{1,3})(\$?)([1-9][0-9]{0,6})',move,body))
        i=token.end()
        count+=1
    require(count>0 and not operand and not stack,'UNSUPPORTED_SHARED_FORMULA')
    return ''.join(output)


def expanded(sheet,*,allow_sheets=False):
    """Return only validated shared groups, with an explicit expression for each member."""
    from read_cached import X,coordinates,ReadError
    from grid_check import _rect
    from local_files import require
    groups={}
    masters={}
    seen=set()
    items=0
    for cell in sheet.iter(X+'c'):
        formulas=cell.findall(X+'f')
        if not formulas:continue
        require(len(formulas)==1,'BAD_SHARED_GROUP')
        f=formulas[0]
        if f.get('t')!='shared':
            require('si' not in f.attrib,'BAD_SHARED_GROUP')
            continue
        require(set(f.attrib)<={'t','ref','si'} and not len(f),'BAD_SHARED_GROUP')
        key=f.get('si','')
        require(re.fullmatch(r'0|[1-9][0-9]{0,9}',key) and int(key)<2**32,'BAD_SHARED_GROUP')
        addr=cell.get('r','')
        require(re.fullmatch('[A-Z]{1,3}[1-9][0-9]{0,6}',addr) and addr not in seen,'BAD_SHARED_GROUP')
        seen.add(addr)
        items+=1
        require(items<=100000,'SHEET_TOO_LARGE')
        try:point=coordinates(addr)
        except ReadError:raise ValueError('BAD_SHARED_GROUP') from None
        groups.setdefault(key,[]).append((addr,point))
        if 'ref' in f.attrib:
            require(key not in masters and f.text,'BAD_SHARED_MASTER')
            masters[key]=(_rect(f.get('ref')),point,f.text)
        else:require(not f.text,'BAD_SHARED_GROUP')
    require(groups.keys()==masters.keys(),'BAD_SHARED_MASTER')
    result={}
    budget=4*1024*1024
    for key,members in groups.items():
        (left,top,right,bottom),(x0,y0),master=masters[key]
        require((right-left+1)*(bottom-top+1)==len(members),'INCOMPLETE_SHARED_GROUP')
        for addr,(x,y) in members:
            require(left<=x<=right and top<=y<=bottom,'BAD_SHARED_REFERENCE')
            expr=translate(master,x-x0,y-y0,allow_sheets=allow_sheets)
            budget-=len(expr)
            require(budget>=0,'SHEET_TOO_LARGE')
            result[addr]=expr
    return result


def reference(token):
    label,sep,addr=token.rpartition('!')
    if sep and label.startswith("'"):label=label[1:-1].replace("''","'")
    if sep and not label:raise Unsupported
    return label or None,addr.replace('$','')


class Formula:
    def __init__(self,expression,values,available,resolve=None,*,ranges=None):
        if not expression or len(expression)>512:raise Unsupported
        self.resolve=resolve
        self.values=values
        self.remaining=available
        self.ranges=ranges
        self.tokens=[]
        expr=expression.strip().upper()
        i=0
        while i<len(expr):
            if expr[i]==' ':
                i+=1
                continue
            m=(BOOK_TOKEN if resolve else TOKEN).match(expr,i)
            if not m or len(self.tokens)>=128:raise Unsupported
            t=m.group()
            self.tokens.append(t)
            i=m.end()
        self.index=0

    def accept(self,symbol):
        if self.index<len(self.tokens) and self.tokens[self.index]==symbol:
            self.index+=1
            return True
        return False

    def lookup(self,addr,*,summed=False,sheet=None):
        if self.remaining[0]<=0:raise Unsupported
        self.remaining[0]-=1
        if self.resolve:return self.resolve(sheet,addr,summed)
        if sheet is not None:raise Unsupported
        if addr not in self.values:return None if summed else 0.0
        value=self.values[addr]
        if isinstance(value,Decimal):return float(value)
        if summed and type(value) in (str,bool):return None
        raise Unsupported

    def numeric_range(self,body):
        import read_cached as wb
        start,end=body.split(':')
        sheet,start=reference(start)
        end=end.replace('$','')
        key=(sheet,start,end)
        if self.ranges is not None and key in self.ranges:
            cost,numbers=self.ranges[key]
            # Reuse only immutable, fully resolved observations in this sheet
            # and audit. Charge the same cost, including every skipped cell.
            if cost>self.remaining[0]:raise Unsupported
            self.remaining[0]-=cost
            return numbers
        a,b=wb.coordinates(start)
        x,y=wb.coordinates(end)
        area=(x-a+1)*(y-b+1)
        if x<a or y<b or area>512 or area>self.remaining[0]:raise Unsupported
        numbers=[]
        for i in range(a,x+1):
            for j in range(b,y+1):
                value=self.lookup(wb.column(i)+str(j),summed=True,sheet=sheet)
                if value is None:continue
                if not math.isfinite(value):raise Unsupported
                numbers.append(value)
        complete=tuple(numbers)
        if self.ranges is not None and len(self.ranges)<2048:
            self.ranges[key]=(area,complete)
        return complete

    def aggregate(self,op,body):
        numbers=self.numeric_range(body)
        if op=='COUNT':return float(len(numbers))
        if op=='MIN':return min(numbers,default=0.0)
        if op=='MAX':return max(numbers,default=0.0)
        if op=='SUM':return math.fsum(numbers)
        if op!='AVERAGE' or not numbers:raise Unsupported
        return math.fsum(numbers)/len(numbers)

    def atom(self):
        import read_cached as wb
        if self.accept('('):
            v=self.expression()
            if not self.accept(')'):raise Unsupported
            return v
        if self.accept('-'):return -self.atom()
        if self.accept('+'):return self.atom()
        if self.accept('ABS('):
            value=self.expression()
            if not self.accept(')'):raise Unsupported
            return abs(value)
        if self.accept('ROUND('):
            value=self.expression()
            if self.index>=len(self.tokens) or not self.tokens[self.index].startswith(','):raise Unsupported
            places=int(self.tokens[self.index][1:-1])
            self.index+=1
            return rounded(value,places)
        if self.index>=len(self.tokens):raise Unsupported
        token=self.tokens[self.index]
        self.index+=1
        if token.endswith(')') and not token.startswith(','):
            fn,_,body=token[:-1].partition('(')
            if fn not in AGGREGATES:raise Unsupported
            return self.aggregate(fn,body)
        sheet,token=reference(token)
        if token[0].isalpha():
            wb.coordinates(token)
            return self.lookup(token,sheet=sheet)
        return float(token)

    def product(self):
        x=self.atom()
        while True:
            if self.accept('*'):x*=self.atom()
            elif self.accept('/'):x/=self.atom()
            else:return x

    def expression(self):
        x=self.product()
        while True:
            if self.accept('+'):x+=self.product()
            elif self.accept('-'):x-=self.product()
            else:return x

    def compute(self):
        value=self.expression()
        if self.index!=len(self.tokens) or not math.isfinite(value):raise Unsupported
        return value


def rounded(value,places):
    if not math.isfinite(value) or abs(value)>=1e15 or not -12<=places<=12:raise Unsupported
    with localcontext() as ctx:
        ctx.prec=48
        unit=Decimal(1).scaleb(-places)
        result=Decimal(str(value)).quantize(unit,rounding=ROUND_HALF_UP)
        # Do not certify a half-step if 15 significant digits would change the decision.
        if Decimal(format(value,'.15g')).quantize(unit,rounding=ROUND_HALF_UP)!=result:raise Unsupported
        return float(result)


def audit(formulas,values,problem):
    return audit_book([(None,formulas,values)],problem)


def audit_book(sheets,problem):
    from grid_check import _saved_decimal
    remaining=[65536]
    summary=dict(checked=0,unsupported=0,no_cache=0)
    # The whitelist is created by Plan.parse. Do not open additional XML parts
    # because an input formula references a name outside the requested set.
    by_name={name.upper():i for i,(name,_,_) in enumerate(sheets) if name is not None}
    if len(by_name)!=sum(name is not None for name,_,_ in sheets):raise Unsupported
    active=set()
    computed={}
    ranges=[{} for _ in sheets]
    def lookup(i,sheet,addr,summed):
        j=i if sheet is None else by_name.get(sheet)
        if j is None:raise Unsupported
        _,formulas,values=sheets[j]
        if addr in formulas:return resolve(j,addr)
        if addr not in values:return None if summed else 0.0
        value=values[addr]
        if isinstance(value,Decimal):return float(value)
        if summed and type(value) in (str,bool):return None
        raise Unsupported

    def resolve(i,addr):
        key=(i,addr)
        if key in computed:return computed[key]
        if key in active or len(active)>=32:raise Unsupported
        _,formulas,values=sheets[i]
        expression,kind,stored=formulas[addr]
        if kind!='n' or stored in (None,''):raise Unsupported
        active.add(key)
        try:
            value=Formula(expression,values,remaining,
                          lambda name,ref,summed:lookup(i,name,ref,summed),ranges=ranges[i]).compute()
            computed[key]=value
            return value
        finally:active.remove(key)

    for i,(_,formulas,_) in enumerate(sheets):
        for addr,(_,kind,cached) in formulas.items():
            label=addr if len(sheets)==1 else f'{i+1}!{addr}'
            if kind=='e':raise problem('FORMULA_ERROR',label)
            if cached is None or cached=='':
                summary['no_cache']+=1
                continue
            if kind!='n' or remaining[0]<=0:
                summary['unsupported']+=1
                continue
            try:
                expected=resolve(i,addr)
            except (ValueError,ArithmeticError,RecursionError):
                summary['unsupported']+=1
                continue
            try:actual=float(_saved_decimal(cached))
            except (ValueError,ArithmeticError):
                raise problem('FORMULA_CACHE_MISMATCH',label) from None
            if not math.isfinite(actual) or (actual!=expected and format(expected,'.15g')!=format(actual,'.15g')):
                raise problem('FORMULA_CACHE_MISMATCH',label)
            summary['checked']+=1
    return summary

"""Bounded numeric cross-check of simple same-sheet formulas. Never evaluates Excel code."""
from __future__ import annotations

from decimal import Decimal
import math
import re

REF=r'\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6}'
TOKEN=re.compile(rf'SUM\({REF}:{REF}\)|{REF}|(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)|[()+*/-]')


class Unsupported(ValueError):
    pass


def translate(expression,dx,dy):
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
    depth=0
    while i<len(expression):
        if expression[i]==' ':
            output.append(' ')
            i+=1
            continue
        token=TOKEN.match(expression,i)
        require(token and count<128,'UNSUPPORTED_SHARED_FORMULA')
        value=token[0]
        if value=='(':
            require(operand,'UNSUPPORTED_SHARED_FORMULA')
            depth+=1
        elif value==')':
            require(not operand and depth>0,'UNSUPPORTED_SHARED_FORMULA')
            depth-=1
        elif value in ('+','-','*','/'):
            require(not operand or value in ('+','-'),'UNSUPPORTED_SHARED_FORMULA')
            operand=True
        else:
            # Never reinterpret exponent text such as 2E3 as the cell E3.
            require(operand,'UNSUPPORTED_SHARED_FORMULA')
            operand=False
        output.append(re.sub(r'(\$?)([A-Z]{1,3})(\$?)([1-9][0-9]{0,6})',move,token[0]))
        i=token.end()
        count+=1
    require(count>0 and not operand and depth==0,'UNSUPPORTED_SHARED_FORMULA')
    return ''.join(output)


def expanded(sheet):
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
            expr=translate(master,x-x0,y-y0)
            budget-=len(expr)
            require(budget>=0,'SHEET_TOO_LARGE')
            result[addr]=expr
    return result


class Formula:
    def __init__(self,expression,values,available):
        if not expression or len(expression)>512:raise Unsupported
        self.values=values
        self.remaining=available
        self.tokens=[]
        expr=expression.strip().upper()
        i=0
        while i<len(expr):
            if expr[i]==' ':
                i+=1
                continue
            m=TOKEN.match(expr,i)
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

    def lookup(self,addr,*,summed=False):
        if self.remaining[0]<=0:raise Unsupported
        self.remaining[0]-=1
        if addr not in self.values:return 0.0
        value=self.values[addr]
        if isinstance(value,Decimal):return float(value)
        if summed and type(value) is str:return 0.0
        raise Unsupported

    def atom(self):
        import read_cached as wb
        if self.accept('('):
            v=self.expression()
            if not self.accept(')'):raise Unsupported
            return v
        if self.accept('-'):return -self.atom()
        if self.accept('+'):return self.atom()
        if self.index>=len(self.tokens):raise Unsupported
        token=self.tokens[self.index].replace('$','')
        self.index+=1
        if token.startswith('SUM('):
            start,end=token[4:-1].split(':')
            a,b=wb.coordinates(start)
            x,y=wb.coordinates(end)
            if x<a or y<b or (x-a+1)*(y-b+1)>512:raise Unsupported
            return math.fsum(self.lookup(wb.column(i)+str(j),summed=True)
                             for i in range(a,x+1) for j in range(b,y+1))
        if token[0].isalpha():
            wb.coordinates(token)
            return self.lookup(token)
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


def audit(formulas,values,problem):
    remaining=[65536]
    summary=dict(checked=0,unsupported=0,no_cache=0)
    for addr,(expr,kind,cached) in formulas.items():
        if kind=='e':raise problem('FORMULA_ERROR',addr)
        if cached is None or cached=='':
            summary['no_cache']+=1
            continue
        if kind!='n' or remaining[0]<=0:
            summary['unsupported']+=1
            continue
        try:
            expected=Formula(expr,values,remaining).compute()
            actual=float(cached)
        except (ValueError,ArithmeticError):
            summary['unsupported']+=1
            continue
        if not math.isfinite(actual) or (actual!=expected and format(expected,'.15g')!=format(actual,'.15g')):
            raise problem('FORMULA_CACHE_MISMATCH',addr)
        summary['checked']+=1
    return summary

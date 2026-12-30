"""Bounded numeric cross-check of simple same-sheet formulas. Never evaluates Excel code."""
from __future__ import annotations

from decimal import Decimal
import math
import re

REF=r'\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6}'
TOKEN=re.compile(rf'SUM\({REF}:{REF}\)|{REF}|(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)|[()+*/-]')


class Unsupported(ValueError):
    pass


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

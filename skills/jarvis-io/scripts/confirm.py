"""Compare a saved line across an approved workbook, document and UTF-8 note. No UI."""
import argparse
from contextlib import closing
from pathlib import Path
import re
import sys
import time

if __package__ in ('',None):sys.path.insert(0,str(Path(__file__).resolve().parent))
from local_files import MIB,decode,encode,read_local,require,safe_error
from package_io import Package
from grid_check import _extract,_visible
import read_cached as wb

W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def validate(plan):
    require(type(plan) is dict and set(plan)=={'sheet','cell','paragraph','line','expected'},'BAD_CONFIRM_PLAN')
    for key in ('line','paragraph'):
        require(type(plan[key]) is int and 1<=plan[key]<=100000,'BAD_POSITION')
    for key,limit in (('sheet',31),('expected',1024)):
        s=plan[key]
        require(type(s) is str and 1<=len(s)<=limit and s.strip() and
                not re.search(r'[\x00-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069\ud800-\udfff]',s),'BAD_LITERAL')
    a=plan['cell']
    require(type(a) is str and re.fullmatch('[A-Z]{1,3}[1-9][0-9]{0,6}',a),'BAD_ADDRESS')
    try:return wb.coordinates(a)
    except ValueError:raise ValueError('BAD_ADDRESS') from None


def excel(data,plan,pos):
    name=plan['sheet']
    with closing(Package(data)) as p:
        wb.validate_package(p.zip)
        book=p.xml('xl/workbook.xml')
        sheets=[s for s in book.iter(wb.X+'sheet') if s.get('name')==name]
        require(len(sheets)==1 and sheets[0].get('state','visible')=='visible','CHECK_SHEET')
        sheet=p.xml(wb.sheet_paths(p.zip,{name:None})[name])
        _visible(sheet,(*pos,*pos))
        targets=[(r,c) for r in sheet.iterfind(wb.X+'sheetData/'+wb.X+'row')
                 for c in r.findall(wb.X+'c') if c.get('r')==plan['cell']]
        if not targets:return None
        require(len(targets)==1 and targets[0][0].get('r')==str(pos[1]),'AMBIGUOUS_CELL')
        cell=targets[0][1]
        require(cell.find(wb.X+'f') is None,'LITERAL_CELL_REQUIRED')
        shared=list(p.xml('xl/sharedStrings.xml').findall(wb.X+'si')) if cell.get('t')=='s' else None
        val,kind,_=_extract(cell,shared)
        require(kind in ('text','empty'),'LITERAL_CELL_REQUIRED')
        return val


def word(data,n):
    with closing(Package(data)) as p:
        body=p.xml('word/document.xml').find(W+'body')
        require(body is not None,'NO_BODY')
        items=body.findall(W+'p')
        if n>len(items):return None
        para=items[n-1]
        skip={'vanish','webHidden','del','ins','moveFrom','moveTo','fldSimple','instrText',
              'txbxContent','sdt','altChunk','drawing','fldChar','object','br','cr','tab','sym'}
        blocked={W+s for s in skip}
        require(not any(e.tag in blocked for e in para.iter()),'CHECK_WORD_PARAGRAPH')
        return ''.join(e.text or '' for e in para.iter(W+'t'))


def note(data,n):
    start=0
    for i in range(1,n+1):
        if start>=len(data):return None
        end=data.find(b'\n',start)
        if i==n:
            part=data[start:end].removesuffix(b'\r') if end>=0 else data[start:]
            require(len(part)<=131072 and b'\r' not in part,'CHECK_NOTE_LINE')
            return part.decode('utf-8-sig' if i==1 else 'utf8')
        if end<0:return None
        start=end+1


def confirm(plan,book,doc,memo,*,reader=None):
    pos=validate(plan)
    specs=[('xlsx',book,lambda d:excel(d,plan,pos)),('docx',doc,lambda d:word(d,plan['paragraph'])),
           ('txt',memo,lambda d:note(d,plan['line']))]
    result={}
    for ext,path,check in specs:
        try:
            value=check((reader or read_local)(path,{'.'+ext},8*MIB if ext=='txt' else 32*MIB))
            result[ext]='missing' if not value else 'match' if value==plan['expected'] else 'different'
        except Exception as e:result[ext]=safe_error(e)
    return dict(read_only=True,verified=all(v=='match' for v in result.values()),files=result)


def main():
    parser=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    for k in ('plan','xlsx','docx','txt'):parser.add_argument(k)
    args=parser.parse_args()
    start=time.perf_counter()
    try:
        raw=sys.stdin.buffer.read(16385) if args.plan=='-' else read_local(args.plan,{'.json'},16384)
        require(len(raw)<=16384,'PLAN_TOO_LARGE')
        out=confirm(decode(raw),args.xlsx,args.docx,args.txt)
        out['ms']=round((time.perf_counter()-start)*1000,3)
        sys.stdout.buffer.write(encode(out)+b'\n')
        return 0 if out['verified'] else 2
    except Exception as exc:
        sys.stderr.buffer.write(encode(dict(error=safe_error(exc)))+b'\n')
        return 1


if __name__=='__main__':sys.exit(main())

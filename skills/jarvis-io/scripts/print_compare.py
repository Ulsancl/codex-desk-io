"""Read selected local PDF pages, or check the text of a validated Word study export."""
from __future__ import annotations
import argparse
from contextlib import closing,ExitStack
import math
from pathlib import Path
import re
import sys
import time
import unicodedata

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from local_files import MIB,checked_path,encode,read_local,require,safe_error

MAX_PAGES=16
MAX_CHARS=200_000
MAX_PAGE_PIXELS=16*1024*1024
MAX_TOTAL_PIXELS=48*1024*1024
MIN_DPI=72
MAX_DPI=216


def compact(text):
    return ''.join(unicodedata.normalize('NFC',text).split())


def numbers(text):
    # A flattened string alone would equate two adjacent cells "12 / 34" and "1 / 234".
    return re.findall('[0-9]+',text)


def open_pdf(stack,raw):
    require(type(raw) is bytes and len(raw)<=32*MIB and raw.startswith(b'%PDF-'),'INVALID_PDF')
    try:
        import pypdfium2 as pdf
        import pypdfium2.raw as api
    except ImportError:raise ValueError('PDFIUM_UNAVAILABLE') from None
    try:document=stack.enter_context(closing(pdf.PdfDocument(raw)))
    except Exception:raise ValueError('PDF_OPEN_FAILED') from None
    require(api.FPDF_GetSecurityHandlerRevision(document)==-1,'PROTECTED_PDF')
    require(not document.get_formtype(),'INTERACTIVE_PDF')
    require(1<=len(document)<=10000,'PAGE_OUT_OF_RANGE')
    return document


def selection(options):
    require(type(options) is dict and options.keys()<={'pages','all_pages','dpi'}
            and ('pages' in options)!=('all_pages' in options),'SELECT_PDF_PAGES')
    dpi=options.get('dpi',144)
    require(type(dpi) is int and MIN_DPI<=dpi<=MAX_DPI,'BAD_DPI')
    if 'pages' in options:
        pages=options['pages']
        require(type(pages) is list and 0<len(pages)<=MAX_PAGES
                and all(type(n) is int and 1<=n<=10000 for n in pages)
                and len(set(pages))==len(pages),'SELECT_PDF_PAGES')
    else:require(options['all_pages'] is True,'SELECT_PDF_PAGES')
    return dpi


def geometry(page,dpi):
    w,h=page.get_size()
    turn=page.get_rotation()
    require(all(math.isfinite(v) and 0<v<=16384 for v in (w,h))
            and turn in (0,90,180,270),'PAGE_TOO_LARGE')
    scale=dpi/72
    nx,ny=(math.ceil(n*scale) for n in (w,h))
    require(nx*ny<=MAX_PAGE_PIXELS and max(nx,ny)<=16384,'PAGE_TOO_LARGE')
    return (w,h,turn),(nx,ny)


def layer(text):
    require(0<=text.count_chars()<=MAX_CHARS,'TEXT_LAYER_TOO_LARGE')
    body=text.get_text_bounded()
    require(len(body)<=MAX_CHARS,'TEXT_LAYER_TOO_LARGE')
    return body


def read_pixels(page,dpi,dim):
    with closing(page.render(scale=dpi/72,may_draw_forms=False,draw_annots=False,rev_byteorder=True)) as bitmap:
        require((bitmap.width,bitmap.height)==dim,'PAGE_SIZE_CHANGED')
        if (getattr(bitmap,'mode',None)=='RGB' and bitmap.stride==dim[0]*3
                and len(bitmap.buffer)==dim[0]*dim[1]*3):
            return bytes(bitmap.buffer)
        with bitmap.to_pil() as raw,raw.convert('RGB') as image:return image.tobytes()


def compare_pixels(source,observed,size,check=lambda:None):
    require(len(source)==len(observed)==size[0]*size[1]*3,'PAGE_SIZE_CHANGED')
    if source==observed:return dict(changed_pixels=0,box=None)
    from PIL import Image
    width,height=size
    # Do not allocate full page difference images. Skipped strips match byte for byte.
    step=max(1,262144//width)
    left,upper,right,lower=width,height,0,0
    total=0
    for y in range(0,height,step):
        check()
        bottom=min(y+step,height)
        start,end=y*width*3,bottom*width*3
        a,b=source[start:end],observed[start:end]
        if a==b:continue
        dim=(width,bottom-y)
        with Image.frombytes('RGB',dim,a) as x,Image.frombytes('RGB',dim,b) as z:
            change=changes(x,z)
        require(change['box'] is not None,'INCONSISTENT_PIXELS')
        x0,y0,w,h=change['box']
        total+=change['changed_pixels']
        left,upper=min(left,x0),min(upper,y+y0)
        right,lower=max(right,x0+w),max(lower,y+y0+h)
    require(total>0,'INCONSISTENT_PIXELS')
    return dict(changed_pixels=total,box=[left,upper,right-left,lower-upper])


def changes(a,b):
    from PIL import ImageChops
    require(a.mode==b.mode=='RGB' and a.size==b.size,'PAGE_SIZE_CHANGED')
    with ImageChops.difference(a,b) as delta:
        box=delta.getbbox()
        if box is None:return dict(changed_pixels=0,box=None)
        x,y,right,bottom=box
        with delta.crop(box) as area,ExitStack() as stack:
            r,g,b=(stack.enter_context(ch) for ch in area.split())
            with ImageChops.lighter(r,g) as rg,ImageChops.lighter(rg,b) as mask:
                changed=mask.width*mask.height-mask.histogram()[0]
        return dict(changed_pixels=changed,box=[x,y,right-x,bottom-y])


def compare(reference,actual,options,check=lambda:None):
    dpi=selection(options)
    check()
    with ExitStack() as stack:
        old=open_pdf(stack,reference)
        new=open_pdf(stack,actual)
        if 'pages' in options:
            pages=options['pages']
            require(max(pages)<=min(len(old),len(new)),'PAGE_OUT_OF_RANGE')
        else:
            require(len(old)==len(new),'PAGE_COUNT_CHANGED')
            require(len(old)<=MAX_PAGES,'SELECT_PDF_PAGES')
            pages=list(range(1,len(old)+1))
        # Validate the whole request before allocating any page bitmap.
        work=[]
        total=0
        for n in pages:
            check()
            with closing(old[n-1]) as a,closing(new[n-1]) as b:
                shape,dim=geometry(a,dpi)
                other,size=geometry(b,dpi)
                require(shape==other and dim==size,'PAGE_SIZE_CHANGED')
                total+=dim[0]*dim[1]
                require(total<=MAX_TOTAL_PIXELS,'REDUCE_PRINT_SCOPE')
                work.append((n,dim))
        summaries=[]
        for n,dim in work:
            check()
            with closing(old[n-1]) as a,closing(new[n-1]) as b:
                with closing(a.get_textpage()) as left,closing(b.get_textpage()) as right:
                    x,y=layer(left),layer(right)
                check()
                source=read_pixels(a,dpi,dim)
                check()
                observed=read_pixels(b,dpi,dim)
                check()
                diff=compare_pixels(source,observed,dim,check)
                del source,observed
                changed=x!=y or bool(diff['changed_pixels'])
                summaries.append(dict(page=n,size=list(dim),changed=changed,text_layer_equal=x==y,
                                 both_text_layers_empty=not x.strip() and not y.strip(),**diff))
        check()
        return dict(pages=summaries,page_counts=[len(old),len(new)],dpi=dpi,
                    whole_document=len(pages)==len(old)==len(new),
                    changed_pages=[r['page'] for r in summaries if r['changed']],
                    changed_pixels=sum(r['changed_pixels'] for r in summaries),checked_pixels=total,
                    bytes_equal=reference==actual,annotations_rendered=False)


def expected_word(raw):
    """Only for the one-section, page-numbered study format validated by review_files."""
    from package_io import Package
    from batch_records import W
    relation='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
    with closing(Package(raw)) as package:
        body=package.xml('word/document.xml').find(W+'body')
        require(body is not None and len(list(body.iter(W+'sectPr')))==1,'CHECK_PRINT_LAYOUT')
        section=body.find(W+'sectPr')
        require(section is not None and not section.findall(W+'headerReference'),'CHECK_PRINT_LAYOUT')
        size=section.find(W+'pgSz')
        require(size is not None,'CHECK_PRINT_LAYOUT')
        points=tuple(int(size.get(W+k,'0'))/20 for k in ('w','h'))
        refs=section.findall(W+'footerReference')
        require(len(refs)==1 and refs[0].get(W+'type')=='default','CHECK_PAGE_NUMBER')
        links=[v for v in package.xml('word/_rels/document.xml.rels')
               if v.get('Id')==refs[0].get(relation) and v.get('Type','').endswith('/footer')]
        require(len(links)==1 and links[0].get('TargetMode','Internal')=='Internal'
                and re.fullmatch(r'footer[0-9]+\.xml',links[0].get('Target','')),'CHECK_PAGE_NUMBER')
        footer=package.xml('word/'+links[0].get('Target'))
        field=''.join(e.text or '' for e in footer.iter(W+'instrText'))
        fixed=''.join(e.text or '' for e in footer.iter(W+'t'))
        require(field.strip()=='PAGE' and fixed.strip() in ('','1'),'CHECK_PAGE_NUMBER')
        paragraphs=[''.join(e.text or '' for e in p.iter(W+'t')) for p in body.iter(W+'p')]
    text='\n'.join(paragraphs)
    require(compact(text) and len(text)<=MAX_CHARS,'REDUCE_PRINT_SCOPE')
    return points,text


def verify_study(word,report,reference,check):
    """Text order, numeric runs, paper dimensions and page numbers. No automatic PDF creation."""
    check()
    points,expected=expected_word(word)
    printed=[]
    with ExitStack() as stack:
        pdf=open_pdf(stack,report)
        require(len(pdf)<=MAX_PAGES,'REDUCE_PRINT_SCOPE')
        remaining=MAX_CHARS
        for n in range(1,len(pdf)+1):
            check()
            with closing(pdf[n-1]) as page:
                (w,h,rotation),_=geometry(page,72)
                require(rotation==0 and abs(w-points[0])<=.5 and abs(h-points[1])<=.5,'PAGE_SIZE_CHANGED')
                with closing(page.get_textpage()) as text:
                    all_text=layer(text)
                    remaining-=len(all_text)
                    require(remaining>=0,'TEXT_LAYER_TOO_LARGE')
                    require(all_text.strip(),'PDF_TEXT_UNAVAILABLE')
                    body=text.get_text_bounded(0,.067*h,w,h)
                    number=compact(text.get_text_bounded(0,0,w,.067*h))
                    main=compact(body)
                    require(main and number==str(n) and compact(all_text) in (number+main,main+number),
                            'CHECK_PAGE_NUMBER')
                    printed.append(body)
    actual='\n'.join(printed)
    require(numbers(actual)==numbers(expected),'PDF_NUMBERS_CHANGED')
    require(compact(actual)==compact(expected),'PDF_TEXT_CHANGED')
    result=dict(pages=len(printed),text_characters=len(compact(expected)),numeric_runs=len(numbers(expected)),
                body_matches=True,page_numbers_checked=True,spacing_checked=False,visual_checked=False)
    if reference is not None:
        pair=compare(reference,report,dict(all_pages=True),check)
        require(not pair['changed_pages'],'PRINT_REFERENCE_CHANGED')
        result.update(visual_checked=True,dpi=pair['dpi'],checked_pixels=pair['checked_pixels'],
                      changed_pixels=0,annotations_rendered=False)
    check()
    return result


def run(files,cancelled=None):
    start=time.perf_counter()
    def check():require(not cancelled or not cancelled.is_set(),'REQUEST_CANCELLED')
    try:
        check()
        require(type(files) is dict and {'reference','actual'}<=files.keys(),'CHECK_PRINT_FIELDS')
        options={k:v for k,v in files.items() if k not in ('reference','actual')}
        selection(options)
        paths=[checked_path(files[k]) for k in ('reference','actual')]
        require(paths[0]!=paths[1] and not paths[0].samefile(paths[1]),'REPEATED_FILE')
        values=[read_local(f,{'.pdf'},32*MIB) for f in paths]
        data=compare(*values,options,check)
        for path,raw in zip(paths,values):
            check()
            require(read_local(path,{'.pdf'},32*MIB)==raw,'REVIEW_INPUT_CHANGED')
        same=not data['changed_pages']
        result=dict(status='verified' if same else 'different',verified=same,**data)
    except Exception as exc:result=dict(status='stopped',verified=False,reason=safe_error(exc))
    return result|dict(read_only=True,opens_app=False,opens_browser=False,ms=round((time.perf_counter()-start)*1000,3))


def from_mcp(data,cancelled=None):
    require(type(data) is dict and {'reference','actual'}<=data.keys()<=
            {'reference','actual','pages','all_pages','dpi'},'CHECK_PRINT_FIELDS')
    require(all(type(data[k]) is str and Path(data[k]).is_absolute() for k in ('reference','actual')),
            'ABSOLUTE_BINDINGS_REQUIRED')
    selection({k:v for k,v in data.items() if k not in ('reference','actual')})
    return run(data,cancelled)


def main():
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument('reference')
    p.add_argument('actual')
    opts=p.add_mutually_exclusive_group(required=True)
    opts.add_argument('--page',dest='pages',action='append',type=int)
    opts.add_argument('--all-pages',action='store_true',default=None)
    p.add_argument('--dpi',type=int,default=144)
    data=run({k:v for k,v in vars(p.parse_args()).items() if v is not None})
    sys.stdout.buffer.write(encode(data)+b'\n')
    return {'verified':0,'different':1}.get(data['status'],2)


if __name__=='__main__':sys.exit(main())

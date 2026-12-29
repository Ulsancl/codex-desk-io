"""Bounded text and image evidence for explicitly selected local PDF pages."""
from __future__ import annotations

import argparse
from contextlib import closing
import math
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from local_files import MIB,checked_path,decode,encode,read_local,require,safe_error
from picture import write_previews
import visual

MAX_PAGES=16
MAX_CHARS=200000
MAX_OUTPUT=MIB
MAX_IMAGES=12
MIN_DPI=72
MAX_DPI=216


def _visual(part):
    return {k:part[k] for k in ('regions','masks') if k in part}


def validate(plan):
    """Check every requested operation before opening the source."""
    if type(plan) is dict and set(plan)=={'info'} and plan['info'] is True:return 0
    require(type(plan) is dict and set(plan)<={'dpi','pages'},'BAD_PDF_PLAN')
    dpi=plan.get('dpi',120)
    pages=plan.get('pages')
    require(type(dpi) is int and MIN_DPI<=dpi<=MAX_DPI,'BAD_DPI')
    require(type(pages) is list and 1<=len(pages)<=MAX_PAGES,'SELECT_PAGES')
    seen=set()
    previews=0
    for row in pages:
        require(type(row) is dict and set(row)<={'page','text','limit','find','regions','masks','ocr_if_empty','lang'},
                'BAD_PAGE_PLAN')
        i=row.get('page')
        require(type(i) is int and 1<=i<=10000 and i not in seen,'UNIQUE_PAGE_REQUIRED')
        seen.add(i)
        show=row.get('text',False)
        fallback=row.get('ocr_if_empty',False)
        require(type(show) is bool and type(fallback) is bool,'BAD_TEXT_OPTION')
        require(show or 'find' in row or 'regions' in row,'EMPTY_PAGE_REQUEST')
        if 'limit' in row:
            require(show and type(row['limit']) is int and 1<=row['limit']<=8000,'BAD_TEXT_LIMIT')
        if 'find' in row:
            terms=row['find']
            require(type(terms) is list and 1<=len(terms)<=16 and
                    all(type(term) is str and term.strip() and len(term)<=200 and
                        not re.search(r'[\x00-\x1f\ud800-\udfff]',term) for term in terms),
                    'BAD_SEARCH_TERMS')
        if 'masks' in row:
            require('regions' in row and not show and 'find' not in row and not fallback,'MASKED_TEXT_LAYER_FORBIDDEN')
        if fallback:
            require((show or 'find' in row) and 'regions' not in row,'FALLBACK_NEEDS_TEXT')
        if 'lang' in row:
            require(fallback and type(row['lang']) is str and re.fullmatch(r'[a-zA-Z0-9-]{2,35}',row['lang']),
                    'BAD_OCR_OPTIONS')
        if 'regions' in row:
            previews+=visual.validate(_visual(row))
    require(previews<=MAX_IMAGES,'TOO_MANY_PREVIEWS')
    return previews


def _pixel_box(box,converter,width,height):
    l,b,r,t=box
    points=[converter.to_bitmap(x,y) for x in (l,r) for y in (b,t)]
    xs=[min(width,max(0,p[0])) for p in points]
    ys=[min(height,max(0,p[1])) for p in points]
    if min(xs)==max(xs) or min(ys)==max(ys):return None
    return [min(xs),min(ys),max(xs)-min(xs),max(ys)-min(ys)]


def _matches(text,term,bitmap,page):
    # PDFium character indexes differ from offsets in the decoded string.
    hits=[]
    with closing(text.search(term,match_case=True,consecutive=True)) as search:
        while len(hits)<2:
            found=search.get_next()
            if not found:break
            begin,count=found
            require(count>0 and (not hits or begin>hits[-1]['char_index']),'INVALID_TEXT_INDEX')
            n=text.count_rects(begin,count)
            require(0<=n<=128,'TOO_MANY_TEXT_RECTS')
            boxes=[text.get_rect(i) for i in range(n)]
            require(all(math.isfinite(v) and abs(v)<=10**7 for rect in boxes for v in rect),'BAD_TEXT_RECT')
            hit={'char_index':begin,'char_count':count,'pdf_rects':[[round(v,3) for v in rect] for rect in boxes]}
            if bitmap is not None:
                conv=bitmap.get_posconv(page)
                hit['pixel_boxes']=[box for rect in boxes
                    if (box:=_pixel_box(rect,conv,bitmap.width,bitmap.height)) is not None]
            hits.append(hit)
    return {'status':('missing','unique','multiple')[len(hits)],'hits':hits}


def _render_spec(row,empty):
    if 'regions' in row:return _visual(row)
    if row.get('ocr_if_empty') and empty:
        area={'id':'scan','ocr':True,'lang':row.get('lang','ko')}
        if not row.get('text'):area['find']=row['find']
        return {'regions':[area]}
    return None


def _inspect_page(page,row,scale,share):
    w,h=page.get_size()
    require(all(math.isfinite(v) and 0<v<=14400 for v in (w,h)),'INVALID_PAGE_SIZE')
    out={'page':row['page'],'size_units':[round(w,3),round(h,3)],'rotation':page.get_rotation()}
    text=None
    bitmap=None
    try:
        if row.get('text') or 'find' in row:
            text=page.get_textpage()
            count=text.count_chars()
            require(0<=count<=MAX_CHARS,'TEXT_LAYER_TOO_LARGE')
            # Locating terms does not require returning or allocating the
            # entire string. A fallback still checks whitespace-only pages.
            want_body=row.get('text') or row.get('ocr_if_empty')
            body=text.get_text_bounded().replace('\r\n','\n').replace('\r','\n').strip() if want_body else None
            if body or (body is None and count):
                out['text_source']='pdf_layer'
                if row.get('text'):
                    limit=row.get('limit',2000)
                    out.update(text=body[:limit],truncated=len(body)>limit)
            else:
                out['text_source']='no_text_layer'
        plan=_render_spec(row,out.get('text_source')=='no_text_layer')
        images=[]
        if plan is not None:
            dim=(math.ceil(w*scale),math.ceil(h*scale))
            require(dim[0]*dim[1]<=visual.MAX_PIXELS and max(dim)<=16384,'PAGE_TOO_LARGE')
            visual.validate(plan,dim)
            bitmap=page.render(scale=scale,may_draw_forms=False,draw_annots=False)
            require((bitmap.width,bitmap.height)==dim,'PAGE_SIZE_CHANGED')
            with bitmap.to_pil() as raw:
                frame=raw.convert('RGB')
            result=visual.analyze(frame,plan,encoded_limit=share)
            images=result.pop('previews',[])
            if 'regions' in row:
                out['visual']=result
            else:
                ocr=result['regions'][0]['ocr']
                if ocr['status']!='ok':
                    out.update(text_source='ocr_unavailable',reason=ocr['reason'])
                else:
                    out['text_source']='ocr'
                    if row.get('text'):
                        lines=ocr['lines']
                        full='\n'.join(line['text'] for line in lines)
                        limit=row.get('limit',2000)
                        out.update(text=full[:limit],truncated=ocr['truncated'] or len(full)>limit)
                    if 'find' in row:
                        if row.get('text'):
                            # A truncated OCR result cannot prove absence or uniqueness.
                            if ocr['truncated']:
                                out['matches']=[{'status':'incomplete'} for _ in row['find']]
                            else:
                                out['matches']=visual._find(lines,row['find'])
                        else:out['matches']=ocr['matches']
                        out['match_mode']='ocr_line'
                    out['raster_size']=list(dim)
        if 'find' in row and out.get('text_source')=='pdf_layer':
            out['matches']=[_matches(text,term,bitmap,page) for term in row['find']]
            out['match_mode']='pdf_case_sensitive'
        if 'find' in row and 'matches' not in out:
            out['matches']=[{'status':'unavailable'} for _ in row['find']]
        return out,images
    finally:
        if bitmap is not None:bitmap.close()
        if text is not None:text.close()


def inspect_pdf(data,plan):
    validate(plan)
    try:
        import pypdfium2 as pdf
        import pypdfium2.raw as raw
    except ImportError:
        raise ValueError('PDFIUM_UNAVAILABLE') from None
    require(isinstance(data,bytes) and len(data)<=32*MIB and data.startswith(b'%PDF-'),'INVALID_PDF')
    pages=plan.get('pages',[])
    dpi=plan.get('dpi',120)
    share=visual.MAX_ENCODED//max(1,sum(1 for page in pages
        if any(a.get('preview') for a in page.get('regions',[]))))
    images=[]
    try:
        with closing(pdf.PdfDocument(data)) as book:
            # Never initialize forms, run JavaScript, follow links or open attachments.
            require(raw.FPDF_GetSecurityHandlerRevision(book)==-1,'PROTECTED_PDF')
            require(1<=len(book)<=10000 and all(p['page']<=len(book) for p in pages),'PAGE_OUT_OF_RANGE')
            out={'page_count':len(book),'dpi':dpi,'read_only':True,'pages':[],
                 'has_forms':bool(book.get_formtype()),'annotations_rendered':False}
            if plan.get('info'):
                return {k:out[k] for k in ('page_count','read_only','has_forms')}
            budget=MAX_OUTPUT
            for spec in pages:
                with closing(book[spec['page']-1]) as page:
                    result,views=_inspect_page(page,spec,dpi/72,share)
                if views:
                    for area in result['visual']['regions']:
                        if 'preview' in area:
                            area['preview']=dict(area['preview'],index=area['preview']['index']+len(images))
                    images.extend(views)
                budget-=len(encode(result))
                require(budget>=0,'PDF_OUTPUT_TOO_LARGE')
                out['pages'].append(result)
    except pdf.PdfiumError:
        raise ValueError('UNREADABLE_OR_PROTECTED_PDF') from None
    if images:out['previews']=images
    return out


def main(argv=None):
    p=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    p.add_argument('file')
    p.add_argument('plan')
    group=p.add_mutually_exclusive_group()
    group.add_argument('--out-dir')
    group.add_argument('--inline',action='store_true')
    args=p.parse_args(argv)
    try:
        raw=sys.stdin.buffer.read(65537) if args.plan=='-' else read_local(args.plan,{'.json'},65536)
        require(len(raw)<=65536,'REQUEST_TOO_LARGE')
        plan=decode(raw)
        count=validate(plan)
        require(bool(count)==bool(args.inline or args.out_dir),'CHECK_PREVIEW_DESTINATION')
        if args.out_dir:checked_path(args.out_dir,destination=True,directory=True)
        data=read_local(args.file,{'.pdf'})
        result=inspect_pdf(data,plan)
        if args.out_dir:write_previews(result,args.out_dir)
        sys.stdout.buffer.write(encode(result)+b'\n')
        return 0
    except Exception as exc:
        sys.stderr.buffer.write(encode({'error':safe_error(exc)})+b'\n')
        return 1


if __name__=='__main__':
    sys.exit(main())

"""Local OCR of a provided RGB crop only. No downloads, cloud calls or credentials."""
from functools import lru_cache
import unicodedata


def create_engine(lang):
    try:
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.globalization import Language
    except ImportError as e:
        raise ValueError('OCR_UNAVAILABLE') from e
    ocr=(OcrEngine.try_create_from_language(Language(lang)) if lang
         else OcrEngine.try_create_from_user_profile_languages())
    if ocr is None:
        raise ValueError('OCR_LANGUAGE_UNAVAILABLE')
    return ocr


@lru_cache(maxsize=2)
def engine(lang):
    return create_engine(lang)


def region(size, crop):
    if crop is None:
        return (0,0,*size)
    if not (isinstance(crop,list) and len(crop)==4 and all(type(v) is int for v in crop)):
        raise ValueError('BAD_REGION')
    x,y,w,h=crop
    if not (0<=x<x+w<=size[0] and 0<=y<y+h<=size[1]):
        raise ValueError('BAD_REGION')
    return x,y,x+w,y+h


def normal(text):
    return ' '.join(unicodedata.normalize('NFC',text).split())


async def _recognize(ocr,img,x0,y0,scale,*,words_only=False):
    from winrt.windows.graphics.imaging import SoftwareBitmap,BitmapPixelFormat,BitmapAlphaMode
    from winrt.windows.storage.streams import DataWriter
    writer=DataWriter()
    try:
        writer.write_bytes(img.tobytes('raw','BGRX'))
        buf=writer.detach_buffer()
    finally:
        writer.close()
    bmp=SoftwareBitmap.create_copy_from_buffer(buf,BitmapPixelFormat.BGRA8,img.width,img.height,BitmapAlphaMode.IGNORE)
    try:
        data=await ocr.recognize_async(bmp)
        result=[]
        for line in data.lines:
            if words_only:
                words=[]
                for word in line.words:
                    box=word.bounding_rect
                    words.append({'text':word.text,'box':[round(box.x),round(box.y),
                                                          round(box.width),round(box.height)]})
                if words:result.append({'words':words})
                continue
            words=[word.bounding_rect for word in line.words]
            if not words:
                continue
            l=min(w.x for w in words)
            t=min(w.y for w in words)
            r=max(w.x+w.width for w in words)
            b=max(w.y+w.height for w in words)
            result.append({'text':line.text,'box':[x0+round(l/scale),y0+round(t/scale),
                                                 round((r-l)/scale),round((b-t)/scale)]})
        return result
    finally:
        bmp.close()


def word_boxes(image,lang):
    """Unscaled word boundaries for assigning OCR output to isolated table cells."""
    import asyncio
    if image.width*image.height>16777216 or max(image.size)>10000:
        raise ValueError('REGION_TOO_LARGE')
    return asyncio.run(_recognize(engine(lang),image,0,0,1,words_only=True))


@lru_cache(maxsize=1)
def second_engine(lang):
    # One extra local instance for an independent read of the second image.
    return create_engine(lang)


def paired_words(first,second,lang,*,isolated=False):
    """Two calls on one event loop. Limit concurrent bitmap allocation."""
    import asyncio
    for image in (first,second):
        if image.width*image.height>16777216 or max(image.size)>10000:
            raise ValueError('REGION_TOO_LARGE')
    if sum(p.width*p.height for p in (first,second))>8_000_000:
        if isolated:raise ValueError('REGION_TOO_LARGE')
        return word_boxes(first,lang),word_boxes(second,lang)
    async def both():
        if isolated:a,b=create_engine(lang),create_engine(lang)
        else:a,b=engine(lang),second_engine(lang)
        return await asyncio.gather(_recognize(a,first,0,0,1,words_only=True),
                                    _recognize(b,second,0,0,1,words_only=True))
    return tuple(asyncio.run(both()))


def read(image,crop=None,lang=None,scale=1):
    import asyncio
    box=region(image.size,crop)
    if type(scale) is not int or not 1<=scale<=3:
        raise ValueError('BAD_SCALE')
    ocr=engine(lang)
    img=image if crop is None else image.crop(box)
    if img.width*img.height*scale**2>16777216 or max(img.size)*scale>10000:
        raise ValueError('REGION_TOO_LARGE')
    if scale!=1:
        img=img.resize((img.width*scale,img.height*scale))
    return asyncio.run(_recognize(ocr,img,box[0],box[1],scale))


def unique(lines,expected):
    query=normal(expected)
    if not query:
        raise ValueError('EMPTY_QUERY')
    found=[v['box'] for v in lines if normal(v['text'])==query]
    if len(found)!=1:
        raise ValueError('AMBIGUOUS_TEXT' if found else 'TEXT_NOT_FOUND')
    return found[0]

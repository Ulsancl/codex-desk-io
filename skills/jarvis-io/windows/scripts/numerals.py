"""Optical verification for ONE isolated calculator digit, not general OCR."""
from functools import lru_cache
from PIL import Image,ImageChops,ImageDraw,ImageFont,ImageOps
from local_ocr import region


def glyph(image):
    dark,bright=image.getextrema()
    if bright-dark<70:
        return None
    bg=image.getpixel((0,0))
    mask=image.point([255 if abs(v-bg)>(bright-dark)*.5 else 0 for v in range(256)])
    rect=mask.getbbox()
    if not rect or rect[0]<1 or rect[1]<1 or rect[2]>=image.width or rect[3]>=image.height:
        return None
    tile=mask.crop(rect)
    if tile.height<12 or not .16<=tile.width/tile.height<=.95:
        return None
    if 0 in tile.getprojection()[0] or 0 in tile.getprojection()[1]:
        return None
    return ImageOps.pad(tile,(36,48),method=Image.Resampling.BILINEAR)


@lru_cache(maxsize=1)
def templates():
    rows=[]
    for face in ('segoeui.ttf','seguisb.ttf','malgun.ttf','arial.ttf','DejaVuSans.ttf'):
        try:
            font=ImageFont.truetype(face,88)
        except OSError:
            continue
        for c in "0123456789":
            img=Image.new('L',(160,160),0)
            ImageDraw.Draw(img).text((20,10),c,font=font,fill=255)
            sample=glyph(img)
            if sample is not None:
                rows.append((c,sample))
    return rows


def digit(image,crop):
    if not crop:
        raise ValueError("DIGIT_REGION_REQUIRED")
    sample=glyph(image.crop(region(image.size,crop)).convert('L'))
    if sample is None:
        return None
    matches={}
    for label,template in templates():
        error=ImageChops.difference(sample,template)
        score=sum(i*n for i,n in enumerate(error.histogram()))/(255*36*48)
        matches[label]=min(score,matches.get(label,1.0))
    if len(matches)!=10:
        return None
    (first,a),(_,b)=sorted(matches.items(),key=lambda x:x[1])[:2]
    if a>.095 or b-a<.032:
        return None
    return first

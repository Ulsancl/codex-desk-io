"""Optional local control samples for Paint. Never relax the canvas comparison."""
import base64
import zlib

from PIL import Image,ImageChops
import drag
from window_frame import require
from frame_digest import rgb_digest

MAX_RAW=12*1024*1024


def samples(plan,boxes,images):
    """Build opt-in control references from the original reviewed frames in order."""
    require(type(boxes) is list and len(boxes)<=4,'BAD_PANELS')
    lists=[dict(box=box,tiles=[],index=[]) for box in boxes]
    caches=[{} for _ in boxes]
    bases=[None]*len(lists)
    budget=MAX_RAW
    for frame_index,image in enumerate(images):
        require(frame_index<=len(plan['steps']),'BAD_FRAME_COUNT')
        require(image.mode=='RGB' and list(image.size)==plan['size'],'BAD_PAINT_SIZE')
        for n,(g,index) in enumerate(zip(lists,caches)):
            rect=_panel(plan,g['box'])
            part=image.crop(rect)
            key=rgb_digest(part)
            if key not in index:
                require(len(index)<32,'PANEL_BUDGET')
                budget-=part.width*part.height*3
                require(budget>=0,'PANEL_BUDGET')
                index[key]=len(g['tiles'])
                if bases[n] is None:bases[n]=part
                else:part=ImageChops.subtract_modulo(part,bases[n])
                g['tiles'].append(base64.b64encode(zlib.compress(part.tobytes(),3)).decode('ascii'))
            g['index'].append(index[key])
    return lists


def _tile(raw,width,height):
    n=3*width*height
    require(type(raw) is str and 0<len(raw)<=2*n+128,'BAD_PANEL_SAMPLE')
    decoder=zlib.decompressobj()
    try:
        value=decoder.decompress(base64.b64decode(raw,validate=True),n+1)
    except (ValueError,zlib.error):
        raise ValueError('BAD_PANEL_SAMPLE') from None
    require(len(value)==n and decoder.eof and not decoder.unused_data,'BAD_PANEL_SAMPLE')
    return Image.frombytes('RGB',(width,height),value)


def _panel(plan,raw):
    l,t,r,b=drag.rectangle(plan['workspace'])
    x,y,_,v=drag.rectangle(plan['canvas'])
    a,c,d,e=drag.rectangle(raw)
    require(l<=a<d<=r and t<=c<e<=b and
            ((d<=x and c>=y and d-a<=256) or (e<=y and e-c<=320)) and
            (d-a)*(e-c)<=180000,'BAD_CONTROL_PANEL')
    return a,c,d,e


def unpack(plan):
    groups=plan.get('panels',[])
    require(type(groups) is list and len(groups)<=4,'BAD_PANELS')
    result=[]
    budget=MAX_RAW
    for g in groups:
        require(type(g) is dict and set(g)=={'box','tiles','index'},'BAD_PANELS')
        box=_panel(plan,g['box'])
        a,c,d,e=box
        for (pl,pt,pr,pb),_ in result:
            require(d<=pl or a>=pr or e<=pt or c>=pb,'PANEL_OVERLAP')
        tiles,indices=g['tiles'],g['index']
        require(type(tiles) is list and 1<=len(tiles)<=32 and type(indices) is list and
                len(indices)==len(plan['steps'])+1 and
                all(type(i) is int and 0<=i<len(tiles) for i in indices),'BAD_PANEL_INDEX')
        budget-=len(tiles)*(d-a)*(e-c)*3
        require(budget>=0,'PANEL_BUDGET')
        lookup=[_tile(raw,d-a,e-c) for raw in tiles]
        for i in range(1,len(lookup)):
            lookup[i]=ImageChops.add_modulo(lookup[i],lookup[0])
        result.append((box,[lookup[i] for i in indices]))
    return result


def matches(image,work,expected,panels,index):
    # Only compare archived control samples. No tolerance carries into the
    # canvas or the subsequent byte-exact live preflight.
    candidate=image
    for box,tiles in panels:
        ref=tiles[index]
        diff=ImageChops.difference(image.crop(box),ref)
        bounds=diff.getextrema()
        distance=max(hi for _,hi in bounds)
        if distance>1:
            # Acrylic slider backplates pick up a faint desktop tint. Only
            # dark neutral backing pixels left of the canvas may vary by 3.
            if distance>3 or box[3]-box[1]<=320:return False
            r,g,b=ref.split()
            high=ImageChops.lighter(ImageChops.lighter(r,g),b)
            low=ImageChops.darker(ImageChops.darker(r,g),b)
            not_back=ImageChops.lighter(high.point(lambda v:255 if v>92 else 0),
                ImageChops.subtract(high,low).point(lambda v:255 if v>4 else 0))
            if any((ch.getextrema()[1]>1 and ImageChops.darker(ch,not_back).getextrema()[1]>1)
                   for ch in diff.split()):return False
        if distance:
            if candidate is image:candidate=image.copy()
            candidate.paste(ref,box)
    return rgb_digest(candidate,work).hex()==expected

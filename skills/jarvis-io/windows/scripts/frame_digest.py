"""Hash exact RGB rows in bounded strips, optionally omitting a verified insertion caret."""
from hashlib import sha256

from window_frame import require

BAND_BYTES=60*1024


def rgb_digest(image,box=None,mask=None,check=None):
    require(image.mode=='RGB','BAD_FRAME')
    l,t,r,b=(0,0,*image.size) if box is None else box
    require(0<=l<r<=image.width and 0<=t<b<=image.height,'BAD_FRAME')
    if mask is not None:
        x,y,u,v=mask
        require(l<=x<u<=r and t<=y<v<=b,'BAD_CARET')
    # Preserve the byte order of image.crop(box).tobytes(). At most one strip
    # and its packed copy live at once. Only an in-scope copy can be masked.
    rows=max(1,BAND_BYTES//((r-l)*3))
    if mask is None and rows>=b-t and (l,t,r,b)==(0,0,*image.size):
        if check:check()
        return sha256(image.tobytes()).digest()
    out=sha256()
    for index,start in enumerate(range(t,b,rows)):
        if check and index%8==0:check()
        end=min(b,start+rows)
        part=image.crop((l,start,r,end))
        if mask is not None and y<end and v>start:
            part.paste((0,0,0),(x-l,max(0,y-start),u-l,min(v,end)-start))
        out.update(part.tobytes())
    return out.digest()

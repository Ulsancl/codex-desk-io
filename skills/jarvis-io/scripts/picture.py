"""Inspect one user-selected still image locally. No desktop access or uploads."""
from __future__ import annotations

import argparse
import base64
from io import BytesIO
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
PACKAGE=HERE.parent if HERE.parent.name!='desk-io' else HERE.parents[1]/'jarvis-io'
sys.path.insert(1,str(PACKAGE/'windows/scripts'))
from local_files import checked_path,decode,encode,read_local,require,safe_error
from visual import analyze,validate,MAX_PIXELS

FORMATS={'.png':'PNG','.jpeg':'JPEG','.jpg':'JPEG','.webp':'WEBP','.bmp':'BMP','.tiff':'TIFF','.tif':'TIFF'}


def image_from_bytes(data,ext):
    from PIL import Image,ImageOps,UnidentifiedImageError
    try:
        with Image.open(BytesIO(data),formats=[FORMATS[ext]]) as src:
            require(src.width*src.height<=MAX_PIXELS,'IMAGE_TOO_LARGE')
            require(getattr(src,'n_frames',1)==1,'STILL_IMAGE_REQUIRED')
            # Orient before interpreting any caller-provided coordinates.
            oriented=ImageOps.exif_transpose(src)
            if 'A' in oriented.getbands() or 'transparency' in oriented.info:
                rgba=oriented.convert('RGBA')
                out=Image.new('RGB',rgba.size,'white')
                out.paste(rgba,mask=rgba.getchannel('A'))
            else:
                out=oriented.convert('RGB')
            out.info.clear()
            return out
    except (Image.DecompressionBombError,UnidentifiedImageError,OSError,SyntaxError,KeyError):
        raise ValueError('UNSUPPORTED_IMAGE') from None


def write_previews(result,dest):
    directory=checked_path(dest,destination=True,directory=True)
    images=result.pop('previews')
    # Use generated, non-user-controlled file names. Never enter an existing folder.
    directory.mkdir(mode=0o700)
    names=[]
    for n,item in enumerate(images,1):
        filename=f'view-{n:02}.png'
        with (directory/filename).open('xb') as stream:
            stream.write(base64.b64decode(item['png'],validate=True))
        names.append(filename)
    result['images']=names


def main(argv=None):
    p=argparse.ArgumentParser(allow_abbrev=False,description=__doc__)
    p.add_argument('file')
    p.add_argument('plan',help='JSON file or - for standard input')
    output=p.add_mutually_exclusive_group()
    output.add_argument('--out-dir',help='Create a new folder containing only the requested previews.')
    output.add_argument('--inline',action='store_true',help='For a local image-aware client only.')
    args=p.parse_args(argv)
    try:
        raw=sys.stdin.buffer.read(32769) if args.plan=='-' else read_local(args.plan,{'.json'},32768)
        require(len(raw)<=32768,'REQUEST_TOO_LARGE')
        plan=decode(raw)
        count=validate(plan)
        require(bool(count)==bool(args.inline or args.out_dir),'CHECK_PREVIEW_DESTINATION')
        if args.out_dir:checked_path(args.out_dir,destination=True,directory=True)
        img=image_from_bytes(read_local(args.file,FORMATS),Path(args.file).suffix.lower())
        result=analyze(img,plan)
        if args.out_dir:write_previews(result,args.out_dir)
        sys.stdout.buffer.write(encode(result)+b'\n')
        return 0
    except Exception as exc:
        sys.stderr.buffer.write(encode({'error':safe_error(exc)})+b'\n')
        return 1


if __name__=='__main__':
    sys.exit(main())

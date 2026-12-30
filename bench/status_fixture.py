"""Generate the synthetic marker test fixture on Windows. No UI, uploads or external fonts."""
from pathlib import Path
import os
import sys
from PIL import Image,ImageDraw,ImageFont

sys.path.insert(0,str(Path(__file__).resolve().parent))
from marker_board import symbol

TABLE=('011002','000100','210220','021000','200000','102110')
CENTERS=(303,411,519,627,735,843)
LEGEND=(518,644,783)
ROWS=(194,244,294,344,394,444)
LABELS=('목록 점검','표 대조','그림 확인','문구 검토','서식 확인','최종 검토')


def board():
    root=Path(os.environ['WINDIR'])
    if not root.is_absolute() or root.drive.startswith('\\\\'):raise ValueError('local fonts only')
    def face(px,bold):
        return ImageFont.truetype(str(root/'Fonts'/('malgunbd.ttf' if bold else 'malgun.ttf')),px)
    def label(x,y,text,size=16,bold=False,tone='#193047',anchor='lm'):
        d.text((x,y),text,fill=tone,font=face(size,bold),anchor=anchor)
    im=Image.new('RGB',(928,540),'#f1f5fa')
    d=ImageDraw.Draw(im)
    d.rounded_rectangle((17,17,910,520),radius=12,fill='white',outline='#dbe4ec')
    label(49,58,'문서 검토 현황',29,True)
    label(50,93,'가상 문서 6건의 단계별 검토 예시',16,tone='#47617a')
    for i,x in enumerate(LEGEND):
        im.paste(symbol(20,i),(x,57))
        label(x+28,67,('확인','수정 필요','대기')[i],15,True)
    d.rounded_rectangle((40,125,887,166),radius=4,fill='#e7f0f7')
    label(57,145,'검토 단계',16,True)
    for j,x in enumerate(CENTERS):label(x,145,'문서 '+str(j+1),16,True,anchor='mm')
    for y,text,states in zip(ROWS,LABELS,TABLE):
        label(57,y,text,16)
        for x,status in zip(CENTERS,states):
            im.paste(symbol(20,int(status)),(x-10,y-10))
        d.line((42,y+25,886,y+25),fill='#dbe4ec')
    label(50,492,'JARVIS IO     /     화면 판독 연습용',13,True,tone='#52708d')
    return im


if __name__=='__main__':
    if len(sys.argv)!=1:raise SystemExit('Use stdout only')
    board().save(sys.stdout.buffer,'PNG')

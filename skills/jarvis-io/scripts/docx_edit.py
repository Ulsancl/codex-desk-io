"""Word main-body locations for exact, style-preserving text copies."""
from __future__ import annotations

from xml.etree import ElementTree as ET

from local_files import require
from package_io import tag,number

W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
XML_SPACE='{http://www.w3.org/XML/1998/namespace}space'


class Docx:
    kind='docx'
    parts=('word/document.xml',)

    def __init__(self,archive):
        self.archive=archive
        mime=archive.xml('[Content_Types].xml')
        body_types=[node.get('ContentType') for node in mime
                    if node.get('PartName')=='/word/document.xml']
        require(body_types==['application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml']
                and not any('macro' in node.get('ContentType','').lower() for node in mime),
                'EXPECTED_PLAIN_DOCX')
        if 'word/settings.xml' in archive.paths:
            settings=archive.xml('word/settings.xml')
            require(not any(tag(node) in ('writeProtection','documentProtection','mailMerge','attachedTemplate')
                            for node in settings.iter()),'PROTECTED_OR_DYNAMIC_DOCUMENT')
            require(not any(node.get(W+'val','true') not in ('0','false','off')
                            for node in settings.iter(W+'trackRevisions')),'TRACKED_DOCUMENT')

    def load(self,index):
        require(index==1,'PART_NOT_FOUND')
        root=self.archive.xml(self.parts[0])
        require(root.tag==W+'document','EXPECTED_PLAIN_DOCX')
        body=root.find(W+'body')
        require(body is not None and not any(tag(node) in ('altChunk','subDoc','object','control')
                                           for node in body.iter()),'UNSUPPORTED_WORD_OBJECT')
        return dict(paragraphs=body.findall(W+'p'),tables=body.findall(W+'tbl'))


def cell_paragraphs(table,row,column):
    """Columns refer to the logical grid. Never slide into a merged continuation."""
    width=len(table.findall(W+'tblGrid/'+W+'gridCol'))
    rows=table.findall(W+'tr')
    require(1<=column<=width<=1024 and 1<=row<=len(rows)<=100000,'ADDRESS_NOT_FOUND')
    tr=rows[row-1]
    props=tr.find(W+'trPr')
    if props is not None:
        require(not any(tag(p) in ('gridBefore','gridAfter','ins','del') for p in props),
                'UNSUPPORTED_WORD_ROW')
    require(all(tag(node) in ('trPr','tc','tblPrEx') for node in tr),'UNSUPPORTED_WORD_ROW')
    selected=None
    pos=1
    for cell in tr.findall(W+'tc'):
        settings=cell.find(W+'tcPr')
        span=1
        if settings is not None:
            require(settings.find(W+'hMerge') is None,'LEGACY_MERGE')
            grid=settings.find(W+'gridSpan')
            if grid is not None:span=number(grid.get(W+'val'),1,1024)
        if pos<=column<pos+span:
            require(pos==column,'CELL_ANCHOR_REQUIRED')
            v=settings.find(W+'vMerge') if settings is not None else None
            require(v is None or v.get(W+'val')=='restart','CELL_ANCHOR_REQUIRED')
            require(all(e.tag in (W+'tcPr',W+'p') for e in cell),'COMPLEX_WORD_CELL')
            selected=cell
        pos+=span
    require(pos==width+1 and selected is not None,'INCOMPLETE_TABLE')
    return selected.findall(W+'p')


def text(para):
    return ''.join(node.text or '' for node in para.findall(W+'r/'+W+'t'))


def runs(para):
    for child in para:
        if child.tag==W+'pPr':continue
        require(child.tag==W+'r' and all(n.tag in (W+'rPr',W+'t') for n in child),'FIELD_OR_CONTROL')
        props=child.find(W+'rPr')
        if props is not None:
            require(not any(tag(n) in ('vanish','webHidden','specVanish','rPrChange') for n in props.iter()),
                    'HIDDEN_OR_TRACKED_TEXT')
        style=ET.tostring(props,encoding='utf8') if props is not None else b''
        for node in child.findall(W+'t'):
            require(not len(node),'COMPLEX_TEXT_NODE')
            yield node,style

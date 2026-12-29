"""Copy one trusted DOCX, HWPX or PPTX and change explicitly addressed text only."""
from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import closing
from copy import copy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import sys
import unicodedata
from xml.etree import ElementTree as ET
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent
if __package__ in ('',None):sys.path.insert(0,str(HERE))
from hwpx_reader import Hwpx,PAR as H,direct_text
from local_files import MIB,checked_path,decode,encode,read_local,require,safe_error
from package_io import Package,tag
from pptx_reader import A,P,Pptx,_paragraph
from xml_edits import update
import docx_edit

READERS={'.hwpx':Hwpx,'.pptx':Pptx,'.docx':docx_edit.Docx}
REQUIRED={'part','paragraph','before','after'}
CELL={'table','row','column'}


def _plain(s):
    return type(s) is str and len(s)<=2048 and all(unicodedata.category(ch) not in
        ('Cc','Cs','Cf','Zl','Zp') and ch not in '\ufffe\uffff' for ch in s)


def validate(plan):
    require(type(plan) is dict and set(plan)<={'edits','source_sha256'},'BAD_EDIT_PLAN')
    if 'source_sha256' in plan:
        require(type(plan['source_sha256']) is str and re.fullmatch('[a-f0-9]{64}',plan['source_sha256']),
                'BAD_SOURCE_HASH')
    edits=plan.get('edits')
    require(type(edits) is list and 1<=len(edits)<=200,'BAD_EDIT_COUNT')
    grouped=defaultdict(list)
    for item in edits:
        require(type(item) is dict and set(item) in (REQUIRED,REQUIRED|CELL),'BAD_EDIT')
        require(all(type(item[k]) is int and 1<=item[k]<=100000 for k in item.keys()-{'before','after'}),
                'BAD_ADDRESS')
        old,new=item['before'],item['after']
        require(_plain(old) and old.strip(),'BEFORE_REQUIRED')
        if type(new) is list:
            require(1<=len(new)<=64 and all(_plain(v) for v in new),'BAD_RUN_TEXT')
            new=''.join(new)
        require(_plain(new) and new and new!=old,'BAD_REPLACEMENT')
        grouped[item['part']].append(item)
    require(len(grouped)<=64,'TOO_MANY_PARTS')
    return grouped


def _safe_package(archive,kind):
    family='wordprocessingml' if kind=='.docx' else 'presentationml'
    printer_type='application/vnd.openxmlformats-officedocument.'+family+'.printerSettings'
    types=list(archive.xml('[Content_Types].xml')) if kind in ('.pptx','.docx') else []
    defaults=[e.get('ContentType') for e in types if e.get('Extension','').lower()=='bin']
    for name in archive.paths:
        low=name.lower()
        require(not any(q in low for q in ('_xmlsignatures','signature','encryption','vbaproject',
                    'activex/','scripts/','/activex','drm/','/oleobject')) and
                not low.endswith(('.p7s','.js','.vbs','.hwp','.xlsm','.pptm','.docm')),
                'PROTECTED_OR_ACTIVE_CONTENT')
        if low.endswith('.bin'):
            # Ordinary PowerPoint templates can include a passive printer-settings part.
            override=[e.get('ContentType') for e in types if e.get('PartName')=='/'+name]
            folder='word' if kind=='.docx' else 'ppt'
            require(re.fullmatch(folder+r'/printerSettings/printerSettings[0-9]+\.bin',name)
                    and (override or defaults)==[printer_type],'PROTECTED_OR_ACTIVE_CONTENT')
        if low.endswith('.rels'):
            for rel in archive.xml(name):
                target=rel.get('Target','')
                if rel.get('TargetMode','Internal')!='Internal':
                    require(rel.get('Type','').endswith('/hyperlink') and
                            re.match(r'^https://[^/?#@\\\s]+/',target),'EXTERNAL_OBJECT')
    if kind=='.pptx':
        root=archive.xml('ppt/presentation.xml')
        require(not any(tag(e) in ('modifyVerifier','writeProtection','documentProtection')
                        for e in root.iter()),'PROTECTED_DOCUMENT')
    elif kind=='.hwpx':
        for filename in ('Contents/header.xml','META-INF/manifest.xml','settings.xml'):
            if filename not in archive.paths:continue
            root=archive.xml(filename)
            require(not any(tag(e).lower() in ('modifyverifier','writeprotection','documentprotection',
                'password','passwordencryption','distribution','encrypteddata','digital-signature',
                'signature','forbiddenedit','drm') for e in root.iter()),'PROTECTED_DOCUMENT')


def _objects(root,kind):
    if kind=='.docx':
        body=root.find(docx_edit.W+'body')
        return body.findall(docx_edit.W+'p'),body.findall(docx_edit.W+'tbl')
    paragraphs=[]
    tables=[]
    if kind=='.hwpx':
        for para in root.findall(H+'p'):
            paragraphs.append(para)
            tables.extend(para.findall(H+'run/'+H+'tbl'))
    else:
        tree=root.find(P+'cSld/'+P+'spTree')
        require(tree is not None,'MISSING_SHAPES')
        def visit(group):
            for item in group:
                meta=item.find('*/'+P+'cNvPr')
                if meta is not None and meta.get('hidden','0') in ('1','true'):continue
                if item.tag==P+'grpSp':visit(item)
                if item.tag==P+'sp':paragraphs.extend(item.findall(P+'txBody/'+A+'p'))
                if item.tag==P+'graphicFrame':
                    table=item.find(A+'graphic/'+A+'graphicData/'+A+'tbl')
                    if table is not None:tables.append(table)
        visit(tree)
    return paragraphs,tables


def _choose(items,index):
    require(0<index<=len(items),'ADDRESS_NOT_FOUND')
    return items[index-1]


def _cell_paragraphs(kind,node,grid,r,c):
    if kind=='.docx':return docx_edit.cell_paragraphs(node,r,c)
    require((r,c) in grid.data,'CELL_ANCHOR_REQUIRED')
    if kind=='.hwpx':
        cells=[]
        for child in node.findall(H+'tr/'+H+'tc'):
            pos=child.find(H+'cellAddr')
            if int(pos.get('rowAddr'))==r-1 and int(pos.get('colAddr'))==c-1:cells.append(child)
        require(len(cells)==1,'AMBIGUOUS_CELL')
        result=cells[0].findall(H+'subList/'+H+'p')
        string=direct_text
    else:
        tr=_choose(node.findall(A+'tr'),r)
        cell=_choose(tr.findall(A+'tc'),c)
        require(not any(cell.get(k,'0') in ('true','1') for k in ('vMerge','hMerge')),
                'CELL_ANCHOR_REQUIRED')
        result=cell.findall(A+'txBody/'+A+'p')
        string=_paragraph
    require('\n'.join(map(string,result))==grid.data[r,c],'CELL_TEXT_MISMATCH')
    return result


def _runs(para,kind):
    if kind=='.docx':
        yield from docx_edit.runs(para)
        return
    if kind=='.hwpx':
        for child in para:
            require(child.tag in (H+'run',H+'linesegarray'),'UNSUPPORTED_PARAGRAPH')
        for run in para.findall(H+'run'):
            for child in run:
                if child.tag==H+'t':
                    require(not len(child),'COMPLEX_TEXT_NODE')
                    yield child,tuple(sorted(run.attrib.items()))
                elif child.tag==H+'ctrl':
                    require(all(tag(x)=='colPr' for x in child),'FIELD_OR_CONTROL')
                else:require(child.tag==H+'secPr','FIELD_OR_CONTROL')
    else:
        for run in para:
            if run.tag in (A+'pPr',A+'endParaRPr'):continue
            require(run.tag==A+'r' and all(n.tag in (A+'rPr',A+'t') for n in run),'FIELD_OR_CONTROL')
            require(not any(tag(e) in ('hlinkClick','hlinkMouseOver') for e in run.iter()),'LINKED_TEXT')
            props=run.find(A+'rPr')
            content=run.findall(A+'t')
            require(len(content)==1 and not len(content[0]),'COMPLEX_TEXT_NODE')
            yield content[0],ET.tostring(props,encoding='utf8') if props is not None else b''


def _replace(para,kind,edits):
    nodes=[]
    chars=0
    for el,style in _runs(para,kind):
        text=el.text or ''
        if text:nodes.append((el,chars,chars+len(text),style))
        chars+=len(text)
    original=''.join(node.text for node,_,_,_ in nodes)
    read={'.hwpx':direct_text,'.pptx':_paragraph,'.docx':docx_edit.text}[kind]
    require(original==read(para),'UNSUPPORTED_PARAGRAPH')
    positions=[]
    for item in edits:
        old=item['before']
        start=original.find(old)
        require(start>=0,'TEXT_NOT_FOUND')
        require(original.find(old,start+1)<0,'AMBIGUOUS_TEXT')
        positions.append((start,start+len(old),item['after']))
    result=original
    changes={}
    previous=len(original)
    for start,end,after in sorted(positions,key=lambda p:p[0],reverse=True):
        require(end<=previous,'OVERLAPPING_EDITS')
        previous=start
        selected=[entry for entry in nodes if entry[1]<end and entry[2]>start]
        require(selected,'TEXT_NOT_FOUND')
        if type(after) is str:
            require(len({p[-1] for p in selected})==1,'EXPLICIT_RUNS_REQUIRED')
            pieces=[after]+['']*(len(selected)-1)
        else:
            require(len(after)==len(selected),'RUN_COUNT_MISMATCH')
            pieces=after
        for (el,a,b,_),replacement in zip(selected,pieces):
            text=changes.get(el,el.text)
            changes[el]=text[:max(0,start-a)]+replacement+text[min(b,end)-a:]
        result=result[:start]+''.join(pieces)+result[end:]
    require(len(result)<=100000 and ''.join(changes.get(node,node.text) for node,_,_,_ in nodes)==result,
            'POSTCONDITION_FAILED')
    return changes,result


def _caches(archive,kind):
    removed=set()
    replacements={}
    if kind=='.hwpx':
        choices={'Preview/PrvImage.png','Preview/PrvImage.jpg','Preview/PrvText.txt'}
        removed=choices.intersection(archive.paths)
        if removed and 'META-INF/container.xml' in archive.paths:
            name='META-INF/container.xml'
            root=archive.xml(name)
            nodes=[e for e in root.iter() if tag(e)=='rootfile' and e.get('full-path') in removed]
            if nodes:replacements[name]=update(archive.get(name),root,{},nodes)
    elif '_rels/.rels' in archive.paths:
        name='_rels/.rels'
        root=archive.xml(name)
        nodes=[e for e in root if e.get('Type','').endswith('/thumbnail')]
        for node in nodes:
            path=node.get('Target','').removeprefix('/')
            require(re.fullmatch(r'docProps/thumbnail\.(?:jpeg|png|jpg)',path,re.I)
                    and path in archive.paths,'UNKNOWN_PREVIEW')
            removed.add(path)
        if nodes:
            replacements[name]=update(archive.get(name),root,{},nodes)
            name='[Content_Types].xml'
            root=archive.xml(name)
            refs=[e for e in root if e.get('PartName','').removeprefix('/') in removed]
            if refs:replacements[name]=update(archive.get(name),root,{},refs)
    return replacements,removed


def _dependent_preview(name,data,removed):
    # Refuse unknown references to a cache. A preview must not be a regular
    # picture in the edited body or a dependency of an unrelated package part.
    if not removed or not name.lower().endswith(('.xml','.rels','.hpf','.rdf')):return
    for preview in removed:
        if name.endswith('.rels'):
            require(preview.split('/')[-1].encode('utf8') not in data,'SHARED_PREVIEW')
        elif name in ('META-INF/manifest.xml','META-INF/container.xml','Contents/content.hpf',
                      'META-INF/container.rdf','[Content_Types].xml'):
            require(preview.encode('utf8') not in data,'SHARED_PREVIEW')


def prepare_part(archive,reader,kind,index):
    require(index<=len(reader.parts),'PART_NOT_FOUND')
    path=reader.parts[index-1]
    data=reader.load(index)
    root=archive.xml(path)
    paragraphs,tables=_objects(root,kind)
    require(len(paragraphs)==len(data['paragraphs']) and len(tables)==len(data['tables']),
            'ADDRESS_MISMATCH')
    return path,archive.get(path),root,paragraphs,tables,data['tables']


def patch_part(prepared,kind,edits):
    path,raw,root,paragraphs,tables,grids=prepared
    targets=defaultdict(list)
    for edit in edits:
        where=paragraphs
        if 'table' in edit:
            i=edit['table']
            where=_cell_paragraphs(kind,_choose(tables,i),_choose(grids,i),edit['row'],edit['column'])
        targets[_choose(where,edit['paragraph'])].append(edit)
    changes={}
    drop=[]
    expectations={}
    name={'.hwpx':H,'.pptx':A,'.docx':docx_edit.W}[kind]+'p'
    order={para:n for n,para in enumerate(root.iter(name))}
    for para,work in targets.items():
        content,expected=_replace(para,kind,work)
        changes.update(content)
        expectations[order[para]]=expected
        if kind=='.hwpx':drop.extend(para.findall(H+'linesegarray'))
    output=update(raw,root,changes,drop,word_spaces=kind=='.docx')
    xml=ET.fromstring(output,parser=ET.XMLParser(encoding='utf-8'))
    sections=list(xml.iter(name))
    read={'.hwpx':direct_text,'.pptx':_paragraph,'.docx':docx_edit.text}[kind]
    require(len(order)==len(sections) and all(read(sections[k])==v for k,v in expectations.items()),
            'POSTCONDITION_FAILED')
    return path,output,len(drop)


def transform(source,kind,plan):
    require(kind in READERS,'UNSUPPORTED_OFFICE_TYPE')
    grouped=validate(plan)
    source_id=sha256(source).hexdigest()
    require(plan.get('source_sha256',source_id)==source_id,'SOURCE_CHANGED')
    with closing(Package(source)) as package:
        reader=READERS[kind](package)
        _safe_package(package,kind)
        replacements,removed=_caches(package,kind)
        layouts=0
        for index,edits in grouped.items():
            name,data,count=patch_part(prepare_part(package,reader,kind,index),kind,edits)
            replacements[name]=data
            layouts+=count
        hashes={}
        buffer=BytesIO()
        with ZipFile(buffer,'w') as out:
            for item in package.zip.filelist:
                name=item.filename
                if name in removed:continue
                data=replacements.get(name)
                if data is None:data=package.zip.read(item)
                _dependent_preview(name,data,removed)
                if not item.is_dir():hashes[name]=sha256(data).digest()
                out.writestr(copy(item),data)
        result=buffer.getvalue()
    _verify(result,kind,grouped,hashes)
    stats=dict(format=kind[1:],source_sha256=source_id,edits=len(plan['edits']),parts=len(grouped),
               removed_preview_parts=len(removed),cleared_layout_caches=layouts,
               unchanged_parts=len(hashes)-len(replacements),layout_checked=False)
    return result,stats,hashes


def _verify(data,kind,grouped,hashes):
    with closing(Package(data)) as archive:
        require(archive.paths==set(hashes),'RESULT_PARTS_CHANGED')
        for name,expected in hashes.items():
            require(sha256(archive.zip.read(name)).digest()==expected,'RESULT_BYTES_CHANGED')
        reader=READERS[kind](archive)
        for number in grouped:reader.load(number)


def run(operation,filename,plan,output=None):
    require(operation in ('check','create','verify') and (operation=='check')==(output is None),'BAD_OPERATION')
    kind=Path(filename).suffix.lower()
    require(kind in READERS,'UNSUPPORTED_OFFICE_TYPE')
    if output is not None:
        require(Path(output).suffix.lower()==kind,'KEEP_DOCUMENT_TYPE')
        destination=checked_path(output,destination=operation=='create')
    source=read_local(filename,{kind})
    result,stats,hashes=transform(source,kind,plan)
    if output is not None:
        if operation=='create':
            require(read_local(filename,{kind})==source,'SOURCE_CHANGED')
            destination=checked_path(output,destination=True)
            with destination.open('xb') as stream:stream.write(result)
        saved=read_local(destination,{kind})
        _verify(saved,kind,validate(plan),hashes)
        stats.update(saved_copy_verified=True,result_sha256=sha256(saved).hexdigest())
    stats.update(operation=operation)
    return stats


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument('operation',choices=('check','create','verify'))
    p.add_argument('source')
    p.add_argument('plan')
    p.add_argument('output',nargs='?')
    args=p.parse_args(argv)
    try:
        raw=sys.stdin.buffer.read(262145) if args.plan=='-' else read_local(args.plan,{'.json'},262144)
        require(len(raw)<=262144,'PLAN_TOO_LARGE')
        value=run(args.operation,args.source,decode(raw),args.output)
        sys.stdout.buffer.write(encode(value)+b'\n')
        return 0
    except Exception as exc:
        sys.stderr.buffer.write(encode({'error':safe_error(exc)})+b'\n')
        return 1


if __name__=='__main__':sys.exit(main())

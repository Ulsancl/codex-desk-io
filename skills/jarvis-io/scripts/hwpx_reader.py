"""HWPX body order, paragraphs, table spans and explicitly requested picture parts."""
from local_files import require
from package_io import Grid,check_name,number,tag
import re

PAR='{http://www.hancom.co.kr/hwpml/2011/paragraph}'
SEC='{http://www.hancom.co.kr/hwpml/2011/section}'
CORE='{http://www.hancom.co.kr/hwpml/2011/core}'


def direct_text(p):
    parts=[]
    for run in p.findall(PAR+'run'):
        for node in run.findall(PAR+'t'):
            parts.append(node.text or '')
            for item in node:
                parts.append({'tab':'\t','lineBreak':'\n','nbSpace':' ','fwSpace':'　'}.get(tag(item),''))
                parts.append(item.tail or '')
    return ''.join(parts)


def grid(table):
    rows=number(table.get('rowCnt'))
    cols=number(table.get('colCnt'))
    out=Grid(rows,cols)
    for tr in table.findall(PAR+'tr'):
        for cell in tr.findall(PAR+'tc'):
            start=cell.find(PAR+'cellAddr')
            span=cell.find(PAR+'cellSpan')
            require(start is not None and span is not None,'MISSING_CELL_ANCHOR')
            r,c=(1+number(start.get(key),0) for key in ('rowAddr','colAddr'))
            rs,cs=(number(span.get(key)) for key in ('rowSpan','colSpan'))
            require(cell.find('.//'+PAR+'tbl') is None,'NESTED_TABLE_UNSUPPORTED')
            text='\n'.join(direct_text(p) for p in cell.findall(PAR+'subList/'+PAR+'p'))
            out.add(r,c,rs,cs,text)
    return out.finish()


class Hwpx:
    kind='hwpx'
    unit='section'
    def __init__(self,archive):
        self.archive=archive
        require(archive.get('mimetype',256).strip()==b'application/hwp+zip','NOT_HWPX')
        if 'META-INF/manifest.xml' in archive.paths:
            protections=archive.xml('META-INF/manifest.xml')
            require(not any('encrypt' in tag(el).lower() or tag(el) in ('algorithm','key-derivation')
                            for el in protections.iter()),'PROTECTED_DOCUMENT')
        package=archive.xml('Contents/content.hpf')
        require(tag(package)=='package','NOT_HWPX')
        manifest=package.find('{*}manifest')
        spine=package.find('{*}spine')
        require(manifest is not None and spine is not None,'MISSING_SPINE')
        self.items={}
        for item in manifest.findall('{*}item'):
            key=item.get('id')
            require(key and key not in self.items,'AMBIGUOUS_ITEM')
            self.items[key]=item.get('href')
        self.parts=[]
        for item in spine.findall('{*}itemref'):
            ref=item.get('idref')
            path=self.items.get(ref)
            require(path,'MISSING_SPINE_TARGET')
            if path in ('Contents/header.xml','header.xml'):continue
            if re.fullmatch(r'section[0-9]+\.xml',path):path='Contents/'+path
            require(re.fullmatch(r'Contents/section[0-9]+\.xml',path)
                    and path in archive.paths and path not in self.parts,'INVALID_SECTION')
            self.parts.append(path)
        require(1<=len(self.parts)<=1000,'SECTION_LIMIT')

    def load(self,index):
        root=self.archive.xml(self.parts[index-1])
        require(root.tag==SEC+'sec','UNEXPECTED_SECTION_FORMAT')
        paragraphs=[]
        tables=[]
        images=[]
        warnings=set()
        slots=0
        for p in root.findall(PAR+'p'):
            paragraphs.append(direct_text(p))
            for run in p.findall(PAR+'run'):
                for child in run:
                    if child.tag==PAR+'tbl':
                        slots+=number(child.get('rowCnt'))*number(child.get('colCnt'))
                        require(slots<=100000 and len(tables)<256,'TABLE_LIMIT')
                        tables.append(grid(child))
                    elif child.tag==PAR+'pic':
                        ref=child.find(CORE+'img')
                        images.append(self.items.get(ref.get('binaryItemIDRef')) if ref is not None else None)
                    elif tag(child) in ('container','ole','drawText','shape','video','equation','switch','rect','textart'):
                        warnings.add('OTHER_OBJECTS_OMITTED')
        if sum(1 for _ in root.iter(PAR+'pic'))!=len(images):warnings.add('NESTED_IMAGES_OMITTED')
        if not paragraphs and len(root):warnings.add('NO_DIRECT_PARAGRAPHS')
        return {'paragraphs':paragraphs,'tables':tables,'images':images,'warnings':sorted(warnings)}

    def image(self,ref):
        require(type(ref) is str,'IMAGE_NOT_EMBEDDED')
        check_name(ref)
        require(re.fullmatch(r'BinData/[^/]+',ref),'NOT_AN_EMBEDDED_IMAGE')
        return self.archive.image(ref)

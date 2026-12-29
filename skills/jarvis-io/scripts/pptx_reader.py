"""Read the declared body order, embedded pictures and category chart caches of local PPTX files."""
from pathlib import PurePosixPath
import posixpath
import re
from local_files import require
from package_io import check_name,Grid,number,tag

P='{http://schemas.openxmlformats.org/presentationml/2006/main}'
A='{http://schemas.openxmlformats.org/drawingml/2006/main}'
C='{http://schemas.openxmlformats.org/drawingml/2006/chart}'
REL='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
R='{'+REL+'}'
OPC='{http://schemas.openxmlformats.org/package/2006/relationships}'


def _relations(pkg,part):
    current=PurePosixPath(part)
    path=(current.parent/'_rels'/(current.name+'.rels')).as_posix()
    if path not in pkg.paths:return {}
    items={}
    for item in pkg.xml(path).findall(OPC+'Relationship'):
        key=item.get('Id')
        require(key and key not in items,'AMBIGUOUS_RELATIONSHIP')
        kind=item.get('Type')
        target=item.get('Target','')
        # A link is never a data source. Store no external URI.
        if item.get('TargetMode','Internal')!='Internal' or kind not in (
                REL+'/slide',REL+'/image',REL+'/chart'):
            items[key]=None
            continue
        if target.startswith('/ppt/'):
            name=target[1:]
        else:
            # One parent step from an existing slide into ppt/media or ppt/charts.
            require(not target.startswith(('/','\\')) and
                    ('..' not in target.split('/') or re.fullmatch(r'\.\./(media|charts)/[^/]+',target)),
                    'UNSAFE_RELATIONSHIP')
            name=posixpath.join(str(current.parent),target)
        name=posixpath.normpath(name)
        check_name(name)
        items[key]=(kind,name)
    return items


def _resolve(items,rid,kind):
    data=items.get(rid)
    require(data and data[0]==REL+'/'+kind,'NOT_AN_EMBEDDED_PART')
    pattern={'slide':r'ppt/slides/slide[0-9]+\.xml','chart':r'ppt/charts/chart[0-9]+\.xml',
             'image':r'ppt/media/[^/]+'}[kind]
    require(re.fullmatch(pattern,data[1]),'UNEXPECTED_PART_LOCATION')
    return data[1]


def _paragraph(p):
    content=[]
    for child in p:
        if child.tag in (A+'r',A+'fld'):
            content.append(child.findtext(A+'t') or '')
        elif child.tag==A+'br':content.append('\n')
    return ''.join(content)


def _table(tbl):
    rows=tbl.findall(A+'tr')
    columns=tbl.findall(A+'tblGrid/'+A+'gridCol')
    grid=Grid(len(rows),len(columns))
    for y,tr in enumerate(rows,1):
        tcs=tr.findall(A+'tc')
        require(len(tcs)==grid.columns,'INCOMPLETE_TABLE')
        for x,tc in enumerate(tcs,1):
            if any(tc.get(k) in ('1','true') for k in ('hMerge','vMerge')):
                require((y,x) in grid.covered,'ORPHAN_MERGE')
                continue
            content='\n'.join(_paragraph(p) for p in tc.findall(A+'txBody/'+A+'p'))
            grid.add(y,x,number(tc.get('rowSpan','1')),number(tc.get('gridSpan','1')),content)
    return grid.finish()


def _cache(container):
    require(container is not None,'MISSING_CHART_CACHE')
    cache=None
    for subpath in ('strLit','numLit','strRef/strCache','numRef/numCache'):
        entry=container.find('/'.join(C+s for s in subpath.split('/')))
        if entry is not None:
            require(cache is None,'AMBIGUOUS_CHART_CACHE')
            cache=entry
    require(cache is not None,'MISSING_CHART_CACHE')
    total=cache.find(C+'ptCount')
    require(total is not None,'MISSING_CHART_COUNT')
    n=number(total.get('val'),0)
    values=[None]*n
    seen=set()
    for pt in cache.findall(C+'pt'):
        i=number(pt.get('idx'),0)
        require(i<n and i not in seen,'INVALID_CHART_POINT')
        seen.add(i)
        v=pt.findtext(C+'v')
        if v is not None:require(len(v)<=32767,'CELL_TOO_LONG')
        values[i]=v
    return values


class Pptx:
    kind='pptx'
    unit='slide'
    def __init__(self,archive):
        self.archive=archive
        content=archive.xml('[Content_Types].xml')
        require(not any('macro' in el.get('ContentType','').lower() for el in content),'ACTIVE_CONTENT_UNSUPPORTED')
        root=archive.xml('ppt/presentation.xml')
        require(root.tag==P+'presentation','NOT_PPTX')
        rels=_relations(archive,'ppt/presentation.xml')
        self.parts=[]
        for element in root.findall(P+'sldIdLst/'+P+'sldId'):
            name=_resolve(rels,element.get(R+'id'),'slide')
            require(name in archive.paths and name not in self.parts,'INVALID_SLIDE')
            self.parts.append(name)
        require(1<=len(self.parts)<=2000,'SLIDE_LIMIT')
        self.cache={}

    def load(self,index):
        path=self.parts[index-1]
        root=self.archive.xml(path)
        require(root.tag==P+'sld','NOT_SLIDE')
        require(root.get('show','1') in ('true','1'),'HIDDEN_SLIDE')
        tree=root.find(P+'cSld/'+P+'spTree')
        require(tree is not None,'MISSING_SHAPES')
        rels=_relations(self.archive,path)
        tables=[]
        paragraphs=[]
        images=[]
        charts=[]
        warnings=set()
        slots=0
        def visit(group):
            nonlocal slots
            for obj in group:
                hidden=obj.find('*/'+P+'cNvPr')
                if hidden is not None and hidden.get('hidden','0') in ('1','true'):
                    warnings.add('HIDDEN_SHAPES_OMITTED')
                    continue
                if obj.tag==P+'grpSp':
                    visit(obj)
                elif obj.tag==P+'sp':
                    text=obj.findall(P+'txBody/'+A+'p')
                    paragraphs.extend(_paragraph(p) for p in text)
                elif obj.tag==P+'pic':
                    image=obj.find(P+'blipFill/'+A+'blip')
                    rid=image.get(R+'embed') if image is not None else None
                    images.append((rels,rid))
                    if not rid:warnings.add('LINKED_IMAGE_UNAVAILABLE')
                elif obj.tag==P+'graphicFrame':
                    graph=obj.find(A+'graphic/'+A+'graphicData')
                    if graph is None:
                        warnings.add('OTHER_OBJECTS_OMITTED')
                        continue
                    table=graph.find(A+'tbl')
                    chart=graph.find(C+'chart')
                    if table is not None:
                        slots+=len(table.findall(A+'tr'))*len(table.findall(A+'tblGrid/'+A+'gridCol'))
                        require(slots<=100000 and len(tables)<256,'TABLE_LIMIT')
                        tables.append(_table(table))
                    elif chart is not None:
                        charts.append((rels,chart.get(R+'id')))
                    else:warnings.add('OTHER_OBJECTS_OMITTED')
                elif obj.tag not in (P+'nvGrpSpPr',P+'grpSpPr',P+'cxnSp',P+'extLst'):
                    warnings.add('OTHER_OBJECTS_OMITTED')
        visit(tree)
        self.cache.clear()
        return {'paragraphs':paragraphs,'tables':tables,'images':images,
                'charts':charts,'warnings':sorted(warnings)}

    def image(self,ref):
        return self.archive.image(_resolve(*ref,'image'))

    def series(self,ref,selection):
        path=_resolve(*ref,'chart')
        if path not in self.cache:
            root=self.archive.xml(path)
            graph=root.find(C+'chart/'+C+'plotArea')
            require(root.tag==C+'chartSpace' and graph is not None,'INVALID_CHART')
            entries=[]
            for plot in graph:
                for series in plot.findall(C+'ser'):
                    entries.append((tag(plot),series))
            self.cache[path]=entries
        entries=self.cache[path]
        pos=selection['series']-1
        require(pos<len(entries),'SERIES_NOT_FOUND')
        kind,series=entries[pos]
        require(kind in ('lineChart','barChart','pieChart','areaChart','doughnutChart','radarChart'),
                'UNSUPPORTED_CHART')
        name=series.find(C+'tx')
        if name is not None:
            label=name.findtext(C+'v')
            if label is None:
                names=_cache(name)
                label=names[0] if names else None
        else:label=None
        cats=_cache(series.find(C+'cat'))
        values=_cache(series.find(C+'val'))
        first,last=selection['points']
        require(len(cats)==len(values) and last<=len(values),'BAD_SERIES_LENGTH')
        return {**selection,'kind':kind,'name':label,'source':'chart_cache',
                'categories':cats[first-1:last],'values':values[first-1:last]}

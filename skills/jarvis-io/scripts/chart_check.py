"""Compare a selected Excel chart's bindings, caches and optional visible image."""
from __future__ import annotations

import argparse
from contextlib import closing
from decimal import Decimal,InvalidOperation
from pathlib import Path,PurePosixPath
import posixpath
import re
import sys

HERE=Path(__file__).resolve().parent
if __package__ in ('',None):sys.path.insert(0,str(HERE))
from grid_check import _rect,_visible,_extract
from local_files import MIB,decode,encode,read_local,require,safe_error
from package_io import Package,check_name,tag
from picture import image_from_bytes,FORMATS
from pptx_reader import A,C,R,REL,OPC,_cache
import read_cached as wb
import visual

X=wb.X
D='{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}'
CELL=r'\$?[A-Za-z]{1,3}\$?[1-9][0-9]{0,6}'
REF=re.compile(r"(?:'((?:[^']|'')+)'|([^'!\[\]\\/:*?\s]+))!("+CELL+r'(?::'+CELL+r')?)')
KINDS={'lineChart','barChart','areaChart','pieChart','doughnutChart','radarChart'}


def _sheet(value):
    require(type(value) is str and value.strip() and len(value)<=31 and
            not re.search(r'[\x00-\x1f:\\/*?\[\]]',value),'CHECK_SHEET')
    return value


def _request(item):
    require(type(item) is dict and set(item)=={'sheet','range'} and type(item['range']) is str
            and re.fullmatch(CELL+'(?::'+CELL+')?',item['range']),'BAD_SERIES_RANGE')
    rect=_rect(item['range'].replace('$',''))
    l,t,r,b=rect
    require((l==r or t==b) and max(r-l+1,b-t+1)<=4096,'ONE_DIMENSION_REQUIRED')
    return _sheet(item['sheet']),rect


def _binding(value):
    require(type(value) is str and len(value)<=128,'UNSUPPORTED_CHART_SOURCE')
    match=REF.fullmatch(value)
    require(match,'UNSUPPORTED_CHART_SOURCE')
    return _request({'sheet':(match[1] or match[2]).replace("''","'"),'range':match[3]})


def validate(plan,has_image):
    require(type(plan) is dict and 'sheet' in plan,'BAD_CHART_REQUEST')
    _sheet(plan['sheet'])
    if set(plan)=={'sheet','outline'} and plan['outline'] is True:
        require(not has_image,'UNUSED_IMAGE')
        return
    require(plan.keys()=={'sheet','charts'} and type(plan['charts']) is list and
            1<=len(plan['charts'])<=16,'SELECT_CHARTS')
    seen=set()
    views=[]
    total=0
    for item in plan['charts']:
        require(type(item) is dict and {'index','series','categories','values'}<=item.keys()<=
                {'index','series','categories','values','image'},'BAD_CHART_SELECTION')
        pair=item['index'],item['series']
        require(all(type(v) is int and 1<=v<=256 for v in pair) and pair not in seen,'UNIQUE_SERIES_REQUIRED')
        seen.add(pair)
        lengths=[]
        for field in ('categories','values'):
            _,(l,t,r,b)=_request(item[field])
            lengths.append(max(r-l+1,b-t+1))
        require(lengths[0]==lengths[1],'SERIES_LENGTH_MISMATCH')
        total+=sum(lengths)
        require(total<=16384,'CHART_BUDGET_EXCEEDED')
        if 'image' not in item:continue
        area=item['image']
        require(type(area) is dict and {'crop','plot'}<=area.keys()<={'crop','plot','masks'},'BAD_CHART_IMAGE')
        view=dict(id='chart',crop=area['crop'],plot=area['plot'])
        visual.validate(dict(regions=[view],masks=area.get('masks',[])))
        require(len(area['plot']['samples'])==lengths[0] and
                all('reference' not in probe for probe in area['plot']['samples']),'CHECK_CHART_POINT_ORDER')
        views.append(view)
    require(bool(views)==has_image,'CHECK_IMAGE_ARGUMENT')


def _related(pkg,current,rid,kind):
    base=PurePosixPath(current)
    path=(base.parent/'_rels'/(base.name+'.rels')).as_posix()
    require(path in pkg.paths and rid,'MISSING_CHART_RELATION')
    links=[r for r in pkg.xml(path).findall(OPC+'Relationship') if r.get('Id')==rid]
    require(len(links)==1,'AMBIGUOUS_CHART_RELATION')
    item=links[0]
    require(item.get('TargetMode','Internal')=='Internal' and item.get('Type')==REL+'/'+kind,
            'UNSUPPORTED_CHART_RELATION')
    value=item.get('Target','')
    require(value and '\\' not in value and '%' not in value and ':' not in value,'BAD_CHART_PATH')
    if value.startswith('/xl/'):name=value[1:]
    else:
        require(not value.startswith('/') and '..' not in value.removeprefix('../').split('/'),'BAD_CHART_PATH')
        name=posixpath.normpath(posixpath.join(str(base.parent),value))
    check_name(name)
    allowed=(r'xl/drawings/drawing[0-9]+\.xml' if kind=='drawing' else
             r'xl/(?:drawings/)?charts/chart[0-9]+\.xml')
    require(name in pkg.paths and re.fullmatch(allowed,name),'BAD_CHART_PATH')
    return name


class BookCharts:
    def __init__(self,pkg):
        self.pkg=pkg
        wb.validate_package(pkg.zip)
        info=pkg.xml('xl/workbook.xml')
        self.visible={s.get('name') for s in info.iter(X+'sheet') if s.get('state','visible')=='visible'}
        self.sheets={}
        self.cells={}
        self.data={}
        self.shared=None

    def sheet(self,name):
        require(name in self.visible,'HIDDEN_OR_UNKNOWN_SHEET')
        if name not in self.sheets:
            path=wb.sheet_paths(self.pkg.zip,{name:None})[name]
            self.sheets[name]=(path,self.pkg.xml(path))
        return self.sheets[name]

    def chart_parts(self,name):
        source,sheet=self.sheet(name)
        names=[]
        for link in sheet.findall(X+'drawing'):
            current=_related(self.pkg,source,link.get(R+'id'),'drawing')
            objects=self.pkg.xml(current)
            for anchor in objects:
                frame=anchor.find(D+'graphicFrame')
                if frame is None:continue
                chart=frame.find(A+'graphic/'+A+'graphicData/'+C+'chart')
                if chart is None:continue
                info=frame.find(D+'nvGraphicFramePr/'+D+'cNvPr')
                require(info is None or info.get('hidden','0') not in ('1','true'),'HIDDEN_CHART')
                target=_related(self.pkg,current,chart.get(R+'id'),'chart')
                require(target not in names and len(names)<128,'AMBIGUOUS_CHART')
                names.append(target)
        return names

    def values(self,key,excluded=frozenset()):
        cache_key=key,excluded
        if cache_key in self.data:return self.data[cache_key]
        name,rect=key
        l,t,r,b=rect
        _,sheet=self.sheet(name)
        _visible(sheet,rect)
        if name not in self.cells:
            index={}
            for cell in sheet.iterfind(X+'sheetData/'+X+'row/'+X+'c'):
                pos=cell.get('r')
                require(pos and pos not in index,'AMBIGUOUS_CELL')
                index[pos]=cell
            self.cells[name]=index
        values=[]
        modes=[]
        cached=0
        for y in range(t,b+1):
            for x in range(l,r+1):
                if len(values) in excluded:
                    values.append(None);modes.append('masked')
                    continue
                address=wb.column(x)+str(y)
                c=self.cells[name].get(address)
                if c is None:val,kind,form=None,'empty',False
                else:
                    if c.get('t')=='s' and self.shared is None:
                        self.shared=list(self.pkg.xml('xl/sharedStrings.xml').findall(X+'si'))
                    val,kind,form=_extract(c,self.shared)
                    require(kind in ('text','number','empty'),'CHECK_CHART_CELL')
                if isinstance(val,Decimal):val=format(val,'f')
                require(val is None or len(val)<=512,'VALUE_TOO_LARGE')
                values.append(val)
                modes.append(kind)
                cached+=int(form)
        self.data[cache_key]=(values,modes,cached)
        return self.data[cache_key]


def _series(pkg,name):
    xml=pkg.xml(name)
    area=xml.find(C+'chart/'+C+'plotArea')
    require(xml.tag==C+'chartSpace' and area is not None,'INVALID_CHART')
    items=[(plot,s) for plot in area for s in plot.findall(C+'ser')]
    require(len(items)<=256,'SERIES_LIMIT')
    return items,area


def _record(series,kind):
    container=series.find(C+kind)
    require(container is not None,'NO_CHART_DATA')
    refs=[child for child in container if child.tag in (C+'strRef',C+'numRef')]
    require(len(refs)==1 and len(container)==1 and len(refs[0].findall(C+'f'))==1,
            'UNSUPPORTED_CHART_SOURCE')
    key=_binding(refs[0].findtext(C+'f'))
    caches=[c for c in refs[0] if c.tag in (C+'numCache',C+'strCache')]
    require(len(caches)<=1,'AMBIGUOUS_CHART_CACHE')
    cache=_cache(container) if caches else None
    return key,cache


def _cached(cache,values,kinds):
    if not cache:return dict(status='unavailable',points=0)
    if len(cache)!=len(values):return dict(status='length_mismatch',points=len(cache))
    mismatches=[]
    for i,(before,stored,kind) in enumerate(zip(cache,values,kinds),1):
        if kind=='masked':continue
        if kind=='number' and before is not None:
            try:
                same=bool(re.fullmatch(r'[+\-]?[0-9.]{1,60}(?:[eE][+\-]?[0-9]{1,3})?',before)
                          and Decimal(before)==Decimal(stored))
            except InvalidOperation:same=False
        else:same=before==stored
        if not same:mismatches.append(i)
    return dict(status='different' if mismatches else 'partial' if 'masked' in kinds else 'match',
                points=len(cache),different=mismatches)


def _excluded(entry):
    if not entry or not entry.get('masks'):return frozenset()
    x,y,width,height=entry['crop']
    hidden=set()
    for i,sample in enumerate(entry['plot']['samples']):
        a,b=sample['band']
        if entry['plot'].get('orientation','vertical')=='vertical':
            left,top,right,bottom=x+a,y,x+b,y+height
        else:left,top,right,bottom=x,y+a,x+width,y+b
        if any(m<right and m+w>left and n<bottom and n+h>top for m,n,w,h in entry['masks']):
            hidden.add(i)
    return frozenset(hidden)


def _measure(image,entry,plot,series,area,values,details):
    spec=entry['plot']
    kind=tag(plot)
    require((kind,spec['kind']) in (('barChart','bars'),('lineChart','line')),'PLOT_KIND_MISMATCH')
    require(not list(area.iter(C+'logBase')) and not
            any(e.get('val') in ('stacked','percentStacked') for e in plot.findall(C+'grouping')),
            'NONLINEAR_OR_STACKED_CHART')
    if kind=='barChart':
        direction=plot.find(C+'barDir')
        require(direction is not None and direction.get('val') in ('bar','col'),'BAD_BAR_DIRECTION')
        expected='horizontal' if direction.get('val')=='bar' else 'vertical'
        require(spec.get('orientation','vertical')==expected,'PLOT_DIRECTION_MISMATCH')
    else:require(spec.get('orientation','vertical')=='vertical','PLOT_DIRECTION_MISMATCH')
    style=series.find(C+'spPr')
    if style is not None:
        node=style.find((A+'ln/' if kind=='lineChart' else '')+A+'solidFill/'+A+'srgbClr')
        if node is not None and not len(node):
            color='#'+node.get('val','').upper()
            require(all(v['color'].upper()==color for v in spec['samples']),'PLOT_COLOR_MISMATCH')
    req=dict(id='plot',crop=entry['crop'],plot=spec)
    out=visual.analyze(image,dict(regions=[req],masks=entry.get('masks',[])))
    marks=out['regions'][0]['plot']['samples']
    counts={'inside_interval':0,'outside_interval':0,'unresolved':0}
    points=[]
    for index,(mark,expected) in enumerate(zip(marks,values),1):
        state='unresolved'
        if expected is not None and mark['state']=='estimate':
            low,high=map(Decimal,mark['interval'])
            state='inside_interval' if low<=Decimal(expected)<=high else 'outside_interval'
        counts[state]+=1
        if details:points.append(dict(index=index,comparison=state,**mark))
    return dict(estimates_only=True,counts=counts,**({'points':points} if details else {}))


def inspect(data,plan,image=None,details=False):
    validate(plan,image is not None)
    with closing(Package(data)) as pkg:
        book=BookCharts(pkg)
        targets=book.chart_parts(plan['sheet'])
        if plan.get('outline'):
            return dict(read_only=True,charts=[dict(index=i,series=[tag(p) for p,_ in _series(pkg,name)[0]])
                        for i,name in enumerate(targets,1)])
        results=[]
        parsed={}
        for item in plan['charts']:
            index=item['index']
            require(index<=len(targets),'CHART_NOT_FOUND')
            if index not in parsed:parsed[index]=_series(pkg,targets[index-1])
            entries,area=parsed[index]
            require(item['series']<=len(entries),'SERIES_NOT_FOUND')
            plot,series=entries[item['series']-1]
            require(tag(plot) in KINDS,'UNSUPPORTED_CHART')
            # Validate both references before resolving any cell in this series.
            cat,category_cache=_record(series,'cat')
            val,value_cache=_record(series,'val')
            require(cat==_request(item['categories']) and val==_request(item['values']),
                    'CHART_BINDING_CHANGED')
            excluded=_excluded(item.get('image'))
            names,name_types,nc=book.values(cat,excluded)
            values,kinds,vc=book.values(val,excluded)
            require(set(kinds)<={'number','empty','masked'},'NONNUMERIC_SERIES')
            row=dict(index=index,series=item['series'],kind=tag(plot),count=len(values),
                     missing=[i for i,v in enumerate(kinds,1) if v=='empty'],
                     masked=sorted(i+1 for i in excluded),
                     cached_formulas=nc+vc,bindings_match=True,
                     category_cache=_cached(category_cache,names,name_types),
                     value_cache=_cached(value_cache,values,kinds))
            if details:row.update(categories=names,values=values)
            if 'image' in item:row.update(image=_measure(image,item['image'],plot,series,area,values,details))
            results.append(row)
    return dict(read_only=True,recalculated=False,series=results)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument('book')
    p.add_argument('plan')
    p.add_argument('--image')
    p.add_argument('--details',action='store_true')
    args=p.parse_args(argv)
    try:
        raw=sys.stdin.buffer.read(131073) if args.plan=='-' else read_local(args.plan,{'.json'},131072)
        require(len(raw)<=131072,'REQUEST_TOO_LARGE')
        plan=decode(raw)
        validate(plan,args.image is not None)
        image=image_from_bytes(read_local(args.image,FORMATS),Path(args.image).suffix.lower()) if args.image else None
        result=inspect(read_local(args.book,{'.xlsx'}),plan,image,args.details)
        out=encode(result)
        require(len(out)<=2*MIB,'OUTPUT_TOO_LARGE')
        sys.stdout.buffer.write(out+b'\n')
        return 0
    except Exception as exc:
        code='CHECK_WORKBOOK' if isinstance(exc,wb.ReadError) else safe_error(exc)
        sys.stderr.buffer.write(encode(dict(error=code))+b'\n')
        return 1


if __name__=='__main__':sys.exit(main())

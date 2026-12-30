"""Build an editable Korean brief with native tables and verified source links."""
from __future__ import annotations

from base64 import b64decode
from io import BytesIO

from report_model import excerpt,word_table


def _element(name,**attributes):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    element=OxmlElement('w:'+name)
    for k,v in attributes.items():element.set(qn('w:'+k),str(v))
    return element


def _link(paragraph,text,url):
    from docx.opc.constants import RELATIONSHIP_TYPE as rt
    from docx.oxml.ns import qn
    holder=_element('hyperlink')
    holder.set(qn('r:id'),paragraph.part.relate_to(url,rt.HYPERLINK,is_external=True))
    run=_element('r')
    props=_element('rPr')
    props.append(_element('color',val='16577A'))
    props.append(_element('u',val='single'))
    run.append(props)
    content=_element('t')
    content.text=text
    run.append(content)
    holder.append(run)
    paragraph._p.append(holder)


def _style(doc):
    from docx.shared import Inches,Pt,RGBColor
    from docx.oxml.ns import qn
    section=doc.sections[0]
    section.page_width=Inches(8.5)
    section.page_height=Inches(11)
    section.left_margin=section.right_margin=section.top_margin=section.bottom_margin=Inches(1)
    for name,points in [('Normal',12),('Title',18),('Heading 1',15),('Caption',10)]:
        style=doc.styles[name]
        style.font.name='Times New Roman'
        style.font.size=Pt(points)
        style.font.bold=name in ('Title','Heading 1')
        style.font.italic=False
        style.font.color.rgb=RGBColor.from_string('000000' if name!='Caption' else '385066')
        fonts=style.element.get_or_add_rPr().rFonts
        for attr in ('asciiTheme','hAnsiTheme','eastAsiaTheme','cstheme'):
            fonts.attrib.pop(qn('w:'+attr),None)
        fonts.set(qn('w:eastAsia'),'맑은 고딕')
        para=style.paragraph_format
        para.line_spacing=1.1
        para.space_before=Pt(12 if name=='Heading 1' else 0)
        para.space_after=Pt(6)
        para.keep_with_next=name in ('Title','Heading 1')
        for border in style.element.xpath('./w:pPr/w:pBdr'):
            border.getparent().remove(border)
    footer=section.footer.paragraphs[0]
    footer.alignment=1
    footer._p.append(_element('fldSimple',instr='PAGE'))


def _table(doc,rows,*,text=False):
    from docx.enum.table import WD_TABLE_ALIGNMENT,WD_CELL_VERTICAL_ALIGNMENT
    from docx.shared import Inches,Pt,RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    count=len(rows[0])
    widths={3:[1.8,3.25,1.45],4:[1.9,1.55,1.55,1.5],5:[1.65,1.15,1.15,1.15,1.4]}[count]
    table=doc.add_table(rows=0,cols=count)
    table.autofit=False
    table.alignment=WD_TABLE_ALIGNMENT.CENTER
    props=table._tbl.tblPr
    edges=_element('tblBorders')
    for side in ('top','left','bottom','right','insideH','insideV'):
        edges.append(_element(side,val='single',sz='4',color='D9D9D9'))
    props.append(edges)
    margins=_element('tblCellMar')
    for edge,twips in [('top',75),('bottom',75),('left',95),('right',95)]:
        margins.append(_element(edge,w=twips,type='dxa'))
    props.append(margins)
    for col,w in zip(table.columns,widths):col.width=Inches(w)
    for i,values in enumerate(rows):
        row=table.add_row()
        tr=row._tr.get_or_add_trPr()
        tr.append(_element('cantSplit'))
        if i==0:tr.append(_element('tblHeader',val='true'))
        for j,(cell,value) in enumerate(zip(row.cells,values)):
            cell.width=Inches(widths[j])
            cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
            color='193F5C' if i==0 else ('F1F5F8' if i%2==0 else 'FFFFFF')
            cell._tc.get_or_add_tcPr().append(_element('shd',fill=color))
            p=cell.paragraphs[0]
            p.paragraph_format.space_after=Pt(0)
            p.paragraph_format.keep_with_next=i==0
            p.paragraph_format.line_spacing=1.05
            p.alignment=(WD_ALIGN_PARAGRAPH.LEFT if j==0 or count==3 and j==1 or text and j<count-1 else
                         WD_ALIGN_PARAGRAPH.CENTER if j==count-1 else WD_ALIGN_PARAGRAPH.RIGHT)
            run=p.add_run(value)
            run.font.size=Pt(10.5)
            if i==0:
                run.bold=True
                run.font.color.rgb=RGBColor.from_string('FFFFFF')
            elif j==count-1 and value not in ('일치','일치\n구간 겹침','일치\n한 점 공유'):
                run.bold=True
                run.font.color.rgb=RGBColor.from_string('943B15')


def overview(model):
    n=model['summary']['keys']
    matches=model['summary']['counts']['agree']
    review=n-matches
    line=f"{model['period']} 기준으로 {n:,}개 항목을 비교했습니다. "
    if model.get('basis'):line+=f"비교 대상은 {model['basis']}입니다. "
    if model.get('as_of'):line+=f"판본 기준일은 {model['as_of']}입니다. "
    exceptions=[s for s in model['sources'] if s.get('reasons')]
    noun='문구' if model.get('value_kind')=='text' else '수치'
    if model.get('interval_label'):
        attention=model['summary']['review_either']
        return line+f'수치가 일치한 항목은 {matches:,}개입니다. '+(
            f'수치와 구간 중 하나라도 확인이 필요한 항목은 총 {attention:,}개입니다.'
            if attention else '모든 자료의 구간을 비교했습니다.')
    if exceptions and all(s['reasons']==['basis'] for s in exceptions):
        return line+f'{len(exceptions)}개 자료는 대상 범위가 달라 {noun}의 일치 여부를 판단하지 않았습니다.'
    if model.get('matrix'):
        counts=model['summary']['counts']
        different,partial=counts['different'],counts['partial']
        if review and different+partial==review and len(model['sources'])==2:
            if partial:
                prefix=f'{matches:,}개는 일치했고 ' if matches else ''
                if different:prefix+=f'{different:,}개는 값이 달랐으며 '
                return line+prefix+f'{partial:,}개는 한쪽 자료에 값이 없었습니다.'
            if matches:return line+f'{matches:,}개는 일치했고 {different:,}개는 값이 달랐습니다.'
            return line+'모든 항목의 값이 달랐습니다.'
    if not review:return line+f'모든 항목의 {noun}가 일치합니다.'
    if not matches:return line+'모든 항목에 추가 확인이 필요합니다.'
    return line+f'{matches:,}개 항목의 {noun}가 일치하며 {review:,}개 항목은 추가 확인이 필요합니다.'


def interval_note(model):
    c=model['summary']['interval_counts']
    review=model['summary']['interval_review']
    counts=[f"구간 겹침 {c['overlap']:,}건",f"한 점 공유 {c['touching']:,}건",
            f"구간 분리 {c['separate']:,}건",f'판정 보류 {review:,}건']
    return model['interval_label']+' 대조 결과는 '+', '.join(counts)+'입니다. 수치 자체의 일치 여부는 따로 판정했습니다.'


def build_word(model):
    from docx import Document
    from docx.shared import Inches,Pt
    doc=Document()
    _style(doc)
    doc.core_properties.title=model['title']
    doc.core_properties.author='Jarvis IO'
    doc.core_properties.last_modified_by='Jarvis IO'
    doc.core_properties.comments=''
    doc.add_heading(model['title'],level=0)
    doc.add_paragraph(overview(model))
    for src in model['sources']:
        p=doc.add_paragraph()
        p.paragraph_format.space_after=Pt(3)
        p.add_run(f'자료 {src["number"]}  ').bold=True
        if src['url']:_link(p,src['title'],src['url'])
        else:p.add_run(src['title']).bold=True
        brief_source=model.get('matrix') and src['period']==model['period'] and src['unit']==model['unit']
        suffix=', '.join(v for v in (src['locator'],None if brief_source else src['period'],None if brief_source else src['unit'],
                          src.get('conversion'),src.get('comparisonNote'),src['accessed']+' 확인') if v)
        p.add_run('  '+suffix).font.size=Pt(10)
    if model.get('interval_label'):doc.add_paragraph(interval_note(model))
    sample=excerpt(model)
    focused=model.get('matrix') and len(sample)<len(model['items']) and len(sample)==model['summary']['review']
    heading=f"{model['measure']} 비교 ({model['unit']})"
    if focused:heading=f"{model['measure']}에서 확인할 항목 {len(sample)}개"
    doc.add_heading(heading,level=1)
    if not focused and len(sample)<len(model['items']):
        subset='확인이 필요한 항목' if model['summary'].get('review_either',model['summary']['review']) else '전체 항목'
        doc.add_paragraph(f'{subset} 중 앞에서 {len(sample)}개를 표시했습니다. 전체 기록은 엑셀에서 볼 수 있습니다.')
    text=model.get('value_kind')=='text'
    _table(doc,word_table(model),text=text)
    if any(x['note'] for x in model['items']) or model['summary']['review']:
        note=('문구는 앞뒤 공백을 제외하고 대소문자와 내부 공백을 구분했습니다. 엑셀의 원문 시트에서 출처별 행과 표기를 확인할 수 있습니다.' if text else
              '원래 표의 행 번호와 수치 표기는 엑셀의 원문 시트에서 확인할 수 있습니다.')
        if model.get('matrix'):
            note='전체 대조표와 원문 위치는 엑셀에 담았습니다.'
            if any(s.get('local',{}).get('format')=='image' for s in model['sources']):
                note+=' 그림 속 기호는 범례를 기준으로 읽었습니다.'
        if model.get('interval_label'):
            note='엑셀의 대조 시트에는 작성 당시의 공통 구간 또는 간격을, 원문 시트에는 자료별 원래 표기를 담았습니다.'
        p=doc.add_paragraph(note,style='Caption')
        p.paragraph_format.space_before=Pt(6)
    compact=focused and len(sample)<=4 and len(model['figures'])==1
    if model['figures'] and not compact:doc.add_heading('그림 자료',level=1)
    for img in model['figures']:
        p=doc.add_paragraph()
        p.alignment=1
        p.paragraph_format.keep_with_next=True
        width=min(6.35,(3.42 if compact else 4.35)*img['width']/img['height'],img['width']/100)
        shape=p.add_run().add_picture(BytesIO(b64decode(img['png'],validate=True)),width=Inches(width))
        shape._inline.docPr.set('descr',img['caption'])
        doc.add_paragraph(f'{img["caption"]} (자료 {img["index"]+1})',style='Caption')
    buffer=BytesIO()
    doc.save(buffer)
    return buffer.getvalue()

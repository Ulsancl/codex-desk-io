"""Local, generated OpenDocument samples. No applications, URLs or user documents."""
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZIP_DEFLATED,ZipFile


ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'skills/jarvis-io/scripts'),str(ROOT/'tests')]
import evidence
import odf_reader as odf
import office_read
import search_scope
import table_source
import tables
import test_office_read as raw


def archive(ext,content,styles='',protected=False,extras=None):
    types=odf.TYPES[ext]
    media=odf.MIME+types
    ns=' '.join(f'xmlns:{prefix}="{value[1:-1]}"' for prefix,value in
                zip('otbdsqm',(odf.O,odf.T,odf.B,odf.D,odf.S,odf.P,odf.M)))
    security='<m:encryption-data/>' if protected else ''
    xml=(f'<o:document-content {ns} xmlns:x="http://www.w3.org/1999/xlink" o:version="1.3">'
         f'<o:automatic-styles>{styles}</o:automatic-styles>'
         f'<o:body><o:{types}>{content}</o:{types}></o:body></o:document-content>')
    meta=(f'<m:manifest {ns}><m:file-entry m:full-path="/" m:media-type="{media}"/>'
          f'<m:file-entry m:full-path="content.xml">{security}</m:file-entry></m:manifest>')
    out=BytesIO()
    with ZipFile(out,'w') as z:
        z.writestr('mimetype',media)
        z.writestr('META-INF/manifest.xml',meta,ZIP_DEFLATED)
        z.writestr('content.xml',xml,ZIP_DEFLATED)
        for name,data in (extras or {}).items():z.writestr(name,data)
    return out.getvalue()


def c(text='',attrs=''):return f'<b:table-cell {attrs}><t:p>{text}</t:p></b:table-cell>'


def row(cells,attrs=''):return f'<b:table-row {attrs}>{cells}</b:table-row>'


def matrix(rows,columns=3,attrs='',colattrs=''):
    return (f'<b:table b:name="표" {attrs}><b:table-columns>'
            f'<b:table-column b:number-columns-repeated="{columns}" {colattrs}/>'
            f'</b:table-columns>{rows}</b:table>')


def view(ext,data,**opt):
    return office_read.inspect(data,ext,dict(parts=[dict(number=1,**opt)]))['parts'][0]


HEAD=row(c('구역')+c('신청')+c('비율'))
BODY=row(c('가')+c('12','o:value-type="float" o:value="12"')+
         c('17%','o:value-type="percentage" o:value="0.17" b:formula="of:=0.17"'))


class Sheets(unittest.TestCase):
    def test_selected_cell_types_explicit_percent_and_formula_storage_only(self):
        file=archive('.ods',matrix(HEAD+BODY))
        result=table_source.inspect(file,'.ods',dict(sheet='표',range='A1:C2',percent_columns=[2]))
        self.assertEqual(result['local']['formula_count'],1)
        self.assertEqual(result['table']['data'][0]['values'],['가','12','17%'])
        self.assertNotIn('of:=',str(result))
        with self.assertRaisesRegex(ValueError,'CHECK_PERCENT_COLUMN'):
            table_source.inspect(file,'.ods',dict(sheet='표',range='A1:C2'))
        with self.assertRaisesRegex(ValueError,'ODS_TEXT_REQUIRED'):
            table_source.inspect(file,'.ods',dict(sheet='표',range='A1:B2'),text_columns=(1,))

    def test_million_row_repetition_is_intersected_before_expansion(self):
        data=matrix(row(c('자료')+c('같음','b:number-columns-repeated="16383"'),
                        'b:number-rows-repeated="1048576"'),columns=16384)
        doc=archive('.ods',data)
        out=table_source.inspect(doc,'.ods',dict(sheet='표',range='XFC1048575:XFD1048576'))
        self.assertEqual(out['local']['first_row'],1048575)
        self.assertEqual(out['table']['data'][0]['values'],['같음','같음'])
        doc=archive('.ods',data.replace('1048576','1048577'))
        with self.assertRaisesRegex(ValueError,'INVALID_ODF_REPEAT'):
            table_source.inspect(doc,'.ods',dict(sheet='표',range='A1:B2'))

    def test_keeps_currency_code_and_decimal_precision_without_guessing(self):
        raw=archive('.ods',matrix(HEAD+row(c('가')+c('1,234','o:value-type="currency" '
                 'o:value="1234.25" o:currency="KRW"')+c(''))))
        opts=dict(sheet='표',range='A1:B2')
        result=table_source.inspect(raw,'.ods',opts|dict(currency='KRW'))
        self.assertEqual(result['table']['data'][0]['values'],['가','1234.25'])
        self.assertIn('KRW',result['locator'])
        for bad in ({},dict(currency='USD'),dict(currency='krw'),dict(currency='KRW',percent_columns=[1])):
            with self.assertRaisesRegex(ValueError,'CHECK_CURRENCY'):
                table_source.inspect(raw,'.ods',opts|bad)

    def test_reject_hidden_sheet_columns_row_group_and_hidden_parent_style(self):
        cases=[matrix(HEAD+BODY,attrs='b:display="false"'),
               matrix(HEAD+BODY,colattrs='b:visibility="collapse"'),
               matrix(HEAD+'<b:table-row-group b:display="false">'+BODY+'</b:table-row-group>'),
               matrix(HEAD+BODY.replace('<b:table-row ','<b:table-row b:visibility="filter" ')),
               matrix(HEAD+BODY,attrs='b:style-name="derived"')]
        styles=('<s:style s:name="base" s:family="table"><s:table-properties b:display="false"/></s:style>'
                '<s:style s:name="derived" s:family="table" s:parent-style-name="base"/>')
        for case in cases:
            with self.assertRaisesRegex(ValueError,'HIDDEN'):
                table_source.inspect(archive('.ods',case,styles),'.ods',dict(sheet='표',range='A1:B2'))
        doc=archive('.ods',matrix(HEAD+BODY+row(c('other')*3,'b:visibility="filter"')))
        self.assertNotIn('other',str(table_source.inspect(doc,'.ods',dict(sheet='표',range='A1:B2'))))

    def test_merged_anchors_and_missing_covered_slots(self):
        first=row(c('항목')+c('수치','b:number-columns-spanned="2"')+'<b:covered-table-cell/>')
        body=matrix(first+HEAD+BODY)
        plan=dict(sheet='표',range='A1:C3',header_rows=2,percent_columns=[2])
        grid=table_source.inspect(archive('.ods',body),'.ods',plan)['table']
        self.assertEqual(grid['spans'],[[0,1,1,2]])
        self.assertEqual(grid['columns'][2],['수치','비율'])
        for change in ('A1:B3','C1:C3'):
            with self.assertRaisesRegex(ValueError,'PARTIAL_MERGE'):
                table_source.inspect(archive('.ods',body),'.ods',dict(sheet='표',range=change,header_rows=2))
        bad=body.replace('<b:covered-table-cell/>','<b:covered-table-cell><t:p>other</t:p></b:covered-table-cell>')
        with self.assertRaisesRegex(ValueError,'HIDDEN_MERGED_VALUE'):
            table_source.inspect(archive('.ods',bad),'.ods',plan)

    def test_protection_type_errors_and_ranges_without_saved_results(self):
        plan=dict(sheet='표',range='A1:B2')
        doc=matrix(HEAD+BODY)
        for data,reason in [
            (archive('.ods',doc,protected=True),'PROTECTED_DOCUMENT'),
            (archive('.odt',doc),'ODF_FILE_TYPE'),
            (archive('.ods',doc,extras={'Scripts/x':b'x'}),'ACTIVE_CONTENT_UNSUPPORTED'),
            (archive('.ods',doc.replace('o:value-type="float" o:value="12"','b:formula="of:=12"')),
             'CHECK_FORMULA_CACHE'),
            (archive('.ods',doc+doc),'HIDDEN_OR_UNKNOWN_SHEET'),
            (archive('.ods',doc.replace('o:value="12"','o:value="1e10000"')),'BAD_ENCODED_NUMBER')]:
            with self.assertRaisesRegex(ValueError,reason):table_source.inspect(data,'.ods',plan)


class Documents(unittest.TestCase):
    def test_odt_paragraph_boundaries_images_and_hidden_metadata(self):
        content=('<t:h>검사</t:h><t:p>말<t:s t:c="2"/>뜻<t:tab/>A<t:line-break/>B'
                 '<o:annotation><t:p>other</t:p></o:annotation></t:p>'
                 '<d:frame><d:image x:href="Pictures/a.png"/></d:frame>'
                 '<d:frame><d:image x:href="https://example.org/external"/></d:frame>'
                 '<t:section t:display="none"><t:p>other</t:p></t:section>')
        data=archive('.odt',content,extras={'Pictures/a.png':raw.png().getvalue()})
        result=view('.odt',data,outline=True,text=[1,2],find=['other','말 뜻'],
                    images=[dict(index=1,original=True,regions=[dict(id='a',points=[[3,3]])])])
        self.assertEqual(result['outline']['images'],1)
        self.assertEqual(result['text'][1]['text'],'말  뜻\tA\nB')
        self.assertEqual(result['images'][0]['regions'][0]['points'][0]['hex'],'#2355BE')
        self.assertEqual([m['status'] for m in result['matches']],['missing','unique'])
        self.assertNotIn('example.org',str(result))
        self.assertNotIn('other',str(result))

    def test_odp_table_in_frame_notes_excluded_and_hidden_slide_refused(self):
        title='<d:text-box><t:p>교실 수량</t:p></d:text-box>'
        content=('<d:page><d:frame>'+title+matrix(HEAD+row(c('교육')+c('12')+c('8')))+'</d:frame>'
                 '<q:notes><d:frame><d:text-box><t:p>private</t:p></d:text-box></d:frame></q:notes>'
                 '</d:page><d:page q:visibility="hidden"><d:frame>'+title+'</d:frame></d:page>')
        doc=archive('.odp',content)
        out=view('.odp',doc,outline=True,find=['교실 수량','private','교육'])
        self.assertEqual([r['status'] for r in out['matches']],['unique','missing','unique'])
        with self.assertRaisesRegex(ValueError,'HIDDEN_SELECTION'):
            office_read.inspect(doc,'.odp',dict(parts=[dict(number=2,outline=True)]))

    def test_three_origins_and_file_formats_round_trip(self):
        common=matrix(HEAD+row(c('교육')+c('12')+c('8')))
        values={'ods':archive('.ods',common),'odt':archive('.odt',common),
                'odp':archive('.odp','<d:page><d:frame>'+common+'</d:frame></d:page>')}
        selectors={'ods':dict(sheet='표',range='A1:B2'),'odt':dict(table=1,rows=[1,2],columns=[1,2]),
                   'odp':dict(part=1,table=1,rows=[1,2],columns=[1,2])}
        with TemporaryDirectory() as name:
            paths=[]
            p=dict(title='비교',period='예시',unit='명',measure='인원',dimensions=['구역'],sources=[])
            search=dict(terms=[dict(id='target',text='교육')],sources=[])
            for key,data in values.items():
                path=Path(name)/('표.'+key)
                path.write_bytes(data)
                paths.append((key,path))
                p['sources'].append(dict(id=key,origin='first',title=key,period='예시',unit='명',
                        accessed='2026-01-01',select=selectors[key],keys=[dict(index=0,path=['구역'])],
                        value=dict(index=1,path=['신청'])))
                search['sources'].append(dict(id=key,select=selectors[key]))
            out=evidence.reconcile(tables.collect(p,paths))
            self.assertEqual(out['rows'][0]['status'],'single_origin')
            self.assertEqual(out['rows'][0]['sourcesWithValues'],3)
            self.assertEqual(len(search_scope.extract(search,paths)['sources']),3)

    def test_rejects_unsupported_fields_and_large_section_grids(self):
        for content in ('<t:p>말<t:s t:c="4000000"/></t:p>',
                        '<t:p><t:hidden-text>secret</t:hidden-text></t:p>',
                        '<t:p><t:conditional-text/></t:p>',
                        matrix(row(c('가')*3,'b:number-rows-repeated="1000000"')),
                        matrix(HEAD+row(c('이름')+c('수','b:formula="of:=2"')+c('')))):
            with self.assertRaises(ValueError):view('.odt',archive('.odt',content),outline=True)


if __name__=='__main__':unittest.main()

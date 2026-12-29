"""Trusted synthetic document copies. No real desktop, in-place edit or link access."""
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

HERE=Path(__file__).resolve().parent
SCRIPTS=HERE.parent/'skills/jarvis-io/scripts'
sys.path[:0]=[str(SCRIPTS),str(HERE)]
import test_office_read as samples
import office_edit as ed
import office_read as reader
from xml_edits import update


def job(before,after,**location):
    return dict(part=1,paragraph=1,before=before,after=after)|location


def change(source,edits,ext='.hwpx'):
    out,info,_=ed.transform(samples.pack(source),ext,dict(edits=edits))
    return samples.read_parts(out),info


class HwpCopy(unittest.TestCase):
    def test_edited_anchor_and_copy_only_preserving_untouched_bytes(self):
        original=samples.hwpx()
        text=original['Contents/section0.xml'].replace('second','둘째 연습 &amp; 확인')
        original['Contents/section0.xml']=text
        original['Preview/PrvImage.png']=samples.png().getvalue()
        original['META-INF/container.xml']=('<rootfiles><rootfile full-path="Contents/content.hpf"/>'
            '<rootfile full-path="Preview/PrvText.txt" /></rootfiles>')
        edits=[job('교육','행사',table=1,row=1,column=1),job('10','30',table=1,row=2,column=3),
               job('둘째 연습','자료 <새 사본>',part=2),job('확인','점검',part=2)]
        modified,meta=change(original,edits)
        self.assertEqual(meta['parts'],2)
        self.assertEqual(meta['edits'],4)
        self.assertEqual(meta['removed_preview_parts'],2)
        self.assertFalse(meta['layout_checked'])
        self.assertNotIn('Preview/PrvText.txt',modified)
        self.assertNotIn(b'Preview',modified['META-INF/container.xml'])
        self.assertEqual(modified['BinData/a.png'],original['BinData/a.png'])
        self.assertEqual(modified['Contents/section0.xml'].decode(),
                         text.replace('둘째 연습','자료 &lt;새 사본&gt;').replace('확인','점검'))
        self.assertEqual(modified['Contents/section1.xml'].decode(),
                         original['Contents/section1.xml'].replace('교육','행사').replace('>10<','>30<',1))

    def test_run_boundaries_xml_entities_and_layout_cache(self):
        original=samples.hwpx()
        p=('<hp:p><hp:run charPrIDRef="1"><hp:t>첫째 &amp; </hp:t></hp:run>'
           '<hp:run charPrIDRef="2"><hp:t>둘째 문단</hp:t></hp:run>'
           '<hp:linesegarray><hp:lineseg /></hp:linesegarray></hp:p>')
        original['Contents/section1.xml']=samples.section(p)
        with self.assertRaisesRegex(ValueError,'EXPLICIT_RUNS_REQUIRED'):
            change(original,[job('첫째 & 둘째','합침')])
        edits=[job('첫째 & 둘째',['앞 & ','뒤'])]
        output,meta=change(original,edits)
        self.assertEqual(meta['cleared_layout_caches'],1)
        expected=p.split('<hp:linesegarray>')[0].replace('첫째','앞').replace('둘째','뒤')+'</hp:p>'
        self.assertEqual(output['Contents/section1.xml'].decode(),samples.section(expected))

    def test_two_mutations_same_node_and_multiple_runs(self):
        source=samples.hwpx()
        source['Contents/section1.xml']=samples.section(
            '<hp:p><hp:run><hp:t>AB X</hp:t><hp:t>Y T</hp:t></hp:run></hp:p>')
        result,_=change(source,[job('AB','A 테마'),job('XY','둘째'),job('T','Third')])
        value=reader.inspect(samples.pack(result),'.hwpx',dict(parts=[dict(number=1,text=[1,1])]))
        self.assertEqual(value['parts'][0]['text'][0]['text'],'A 테마 둘째 Third')
        for edits,code in [([job('AB X','A'),job('XY','B')],'OVERLAPPING_EDITS'),
                           ([job('XY',['ABC'])],'RUN_COUNT_MISMATCH')]:
            with self.assertRaisesRegex(ValueError,code):change(source,edits)

    def test_reject_partial_merged_control_duplicate_and_protection(self):
        for item,code in [(job('표','셀',table=1,row=2,column=1),'CELL_ANCHOR_REQUIRED'),
                          (job('한글','제목'),'COMPLEX_TEXT_NODE'),
                          (job('second','other',part=4),'PART_NOT_FOUND'),
                          (job('not present','other',part=2),'TEXT_NOT_FOUND')]:
            with self.assertRaisesRegex(ValueError,code):change(samples.hwpx(),[item])
        src=samples.hwpx()
        src['Contents/section0.xml']=samples.section(samples.paragraph('aaa'))
        with self.assertRaisesRegex(ValueError,'AMBIGUOUS_TEXT'):change(src,[job('aa','b',part=2)])
        for name in ('Scripts/DefaultJScript','_xmlsignatures/sig.xml','BinData/ole.bin'):
            with self.assertRaisesRegex(ValueError,'PROTECTED_OR_ACTIVE'):
                change(src|{name:b'placeholder'},[job('aaa','b',part=2)])
        with self.assertRaisesRegex(ValueError,'PROTECTED_DOCUMENT'):
            change(src|{'Contents/header.xml':'<root><password/></root>'},[job('aaa','b',part=2)])

    def test_conditions_and_plan_limits(self):
        for entry in [job('','abc'),job('a','a'),job('b','x\n'),job('c','a',part=False),
                      job('d',[],table=1),job('e','too long'*300),job('f',['one',42])]:
            with self.assertRaises(ValueError):ed.validate(dict(edits=[entry]))
        with self.assertRaisesRegex(ValueError,'SOURCE_CHANGED'):
            ed.transform(samples.pack(samples.hwpx()),'.hwpx',
                         dict(edits=[job('second','third',part=2)],source_sha256='0'*64))
        parts=samples.hwpx()
        parts['META-INF/manifest.xml']='<manifest><entry path="Preview/PrvText.txt"/></manifest>'
        with self.assertRaisesRegex(ValueError,'SHARED_PREVIEW'):
            change(parts,[job('second','third',part=2)])

    def test_no_overwrite_and_result_bytes_verified(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)
            source=folder/'source.hwpx'
            output=folder/'copy.hwpx'
            data=samples.pack(samples.hwpx())
            source.write_bytes(data)
            plan=dict(edits=[job('second','문단',part=2)])
            info=ed.run('check',source,plan)
            self.assertEqual(list(folder.iterdir()),[source])
            plan['source_sha256']=info['source_sha256']
            self.assertTrue(ed.run('create',source,plan,output)['saved_copy_verified'])
            self.assertEqual(data,source.read_bytes())
            self.assertTrue(ed.run('verify',source,plan,output)['saved_copy_verified'])
            for path in (source,output):
                with self.assertRaisesRegex(ValueError,'DESTINATION_EXISTS'):ed.run('create',source,plan,path)
            with self.assertRaisesRegex(ValueError,'KEEP_DOCUMENT_TYPE'):
                ed.run('create',source,plan,folder/'other.pptx')
            contents=samples.read_parts(output.read_bytes())
            contents['BinData/a.png']=b'changed'
            output.write_bytes(samples.pack(contents))
            with self.assertRaisesRegex(ValueError,'RESULT_BYTES_CHANGED'):ed.run('verify',source,plan,output)

    def test_cli_file_names_and_source_do_not_leak_on_conflict(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'private-name.hwpx'
            path.write_bytes(samples.pack(samples.hwpx()))
            proc=subprocess.run([sys.executable,'-I','-B',ed.__file__,'check',path,'-'],
                                capture_output=True,input=json.dumps({'edits':[job('secret','changed',part=2)]}).encode())
            self.assertEqual(proc.stdout,b'')
            self.assertEqual(json.loads(proc.stderr),{'error':'TEXT_NOT_FOUND'})


class RawXml(unittest.TestCase):
    def test_no_namespace_alias_or_document_whitespace_change(self):
        before='<?xml version="1.0" encoding="UTF-8"?>\r\n<ex:t xmlns:ex="urn:demo" q="a>b">A &amp; B</ex:t>'.encode()
        root=ET.fromstring(before)
        after=update(before,root,{root:'C < D'})
        self.assertEqual(after,before.replace(b'A &amp; B',b'C &lt; D'))
        for source in (b'<x><![CDATA[test]]></x>',b'<x>one<!-- info -->two</x>',b'<x/>'):
            root=ET.fromstring(source)
            with self.assertRaises(ValueError):update(source,root,{root:'new'})

    def test_no_dtd_overlapping_or_missing_nodes(self):
        data=b'<root><first>text</first><child /></root>'
        root=ET.fromstring(data)
        with self.assertRaises(ValueError):update(data,root,{root[0]:'after'},[root])
        with self.assertRaises(ValueError):update(data,root,{ET.Element('first'):'after'})
        with self.assertRaises(ValueError):update(b'<!DOCTYPE root>'+data,root,{root[0]:'after'})


@unittest.skipUnless(find_spec('pptx'),'Python PPTX fixture package unavailable')
class PowerPointCopy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        samples.PresentationArchive.setUpClass()
        cls.data=samples.PresentationArchive.data

    def test_copy_preserves_chart_data_notes_and_picture(self):
        from pptx import Presentation
        changes=[job('Summary 417','진행 현황 024'),job('단위','일정',table=1,row=1,column=1)]
        old=samples.read_parts(self.data)
        new,meta=change(old,changes,'.pptx')
        self.assertEqual(meta['edits'],2)
        for path in old:
            if path.startswith(('ppt/notes','ppt/charts','ppt/media','ppt/embeddings','ppt/printerSettings')):
                self.assertEqual(old[path],new[path])
        doc=Presentation(BytesIO(samples.pack(new)))
        self.assertEqual(doc.slides[0].shapes[0].text,'진행 현황 024')
        self.assertEqual(doc.slides[0].shapes[1].table.cell(0,0).text,'일정')
        with self.assertRaisesRegex(ValueError,'CELL_ANCHOR_REQUIRED'):
            change(old,[job('단위','시기',table=1,row=2,column=2)],'.pptx')

    def test_protected_presentations_not_modified(self):
        items=samples.read_parts(self.data)
        root=ET.fromstring(items['ppt/presentation.xml'])
        ET.SubElement(root,ed.P+'modifyVerifier')
        items['ppt/presentation.xml']=ET.tostring(root)
        with self.assertRaisesRegex(ValueError,'PROTECTED_DOCUMENT'):
            change(items,[job('Summary','Edited')],'.pptx')


if __name__=='__main__':unittest.main()

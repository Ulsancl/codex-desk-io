"""Synthetic HWP streams with independent expected cell coordinates and visible text."""
from pathlib import Path
import json
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'skills/jarvis-io/scripts'),str(ROOT/'tests')]
import compound_storage as cfb
import evidence
import hwp_binary as binary
import hwp_example as ex
import office_edit
import office_read
import search_scope
import table_source
import tables


def inspect(data,part=1,**scope):
    return office_read.inspect(data,'.hwp',dict(parts=[dict(number=part,**scope)]))['parts'][0]


class Storage(unittest.TestCase):
    def test_two_sector_sizes_short_and_regular_streams(self):
        for v4 in (False,True):
            body=ex.paragraph('한글 자료 '*900,long=True)
            raw=ex.container([ex.sample(),body,ex.paragraph('')],v4=v4,flags=0)
            archive=cfb.Compound(raw)
            self.assertEqual(archive.get(('BodyText','Section0'),8192),ex.sample())
            self.assertEqual(archive.get(('bodytext','section1'),16000),body)
            self.assertEqual(archive.get(('BodyText','SECTION2'),4096),ex.paragraph(''))
            with self.assertRaisesRegex(ValueError,'STREAM_TOO_LARGE'):archive.get(('FileHeader',),100)
            archive.close()
            with self.assertRaises(ValueError):archive.get(('FileHeader',),256)
            result=inspect(raw,part=2,text=[1,1])
            self.assertEqual(result['text'][0]['text'],'한글 자료 '*900)

    def test_corrupt_allocation_or_sibling_graph_rejected(self):
        original=ex.container()
        for index,value in [(0,0),(48,1000),(60,0),(64,99999),(68,2),(72,123),(76,1),
                            (512+4,1),(512,cfb.END),(1024+128+68,1),(1024+128+76,83),
                            (1024+2*128+116,4),(1024+3*128+116,0),(2048,0)]:
            with self.subTest(offset=index):
                sample=bytearray(original)
                struct.pack_into('<I',sample,index,value)
                with self.assertRaises(ValueError):cfb.Compound(bytes(sample))
        for invalid in [b'',original[:-1],original[:512],original[:1024]]:
            with self.assertRaises(ValueError):cfb.Compound(invalid)

    def test_declared_size_and_duplicate_names(self):
        data=bytearray(ex.container())
        data[1024+3*128:1024+3*128+66]=data[1024+2*128:1024+2*128+66]
        with self.assertRaisesRegex(ValueError,'DUPLICATE_STREAM'):cfb.Compound(bytes(data))
        data=bytearray(ex.container())
        struct.pack_into('<Q',data,1024+2*128+120,2**32)
        with self.assertRaisesRegex(ValueError,'ALLOCATION_LIMIT'):cfb.Compound(bytes(data))


class Hwp(unittest.TestCase):
    def test_only_selected_sections_and_no_preview_or_control_payload(self):
        text='앞'.encode('utf-16le')+ex.control(9,b'private')+'뒤'.encode('utf-16le')+b'\n\0A\0'
        data=ex.container([ex.paragraph(text),ex.paragraph('other part')])
        with patch('hwp_binary._expand',side_effect=AssertionError('unexpected expansion')):
            header=office_read.inspect(data,'.hwp',dict(info=True))
        self.assertEqual(header['count'],2)
        self.assertTrue(header['read_only'])
        self.assertIn('한컴',header['notice'])
        self.assertNotIn('.hwp',office_edit.READERS)
        requests=[]
        original=cfb.Compound.get
        def check(storage,path,limit):
            requests.append(path)
            return original(storage,path,limit)
        with patch.object(cfb.Compound,'get',check):
            result=inspect(data,text=[1,1],find=['앞','private','PREVIEW','other part'])
        self.assertEqual(result['text'][0]['text'],'앞\t뒤\nA')
        self.assertEqual([r['status'] for r in result['matches']],['unique','missing','missing','missing'])
        self.assertEqual(requests,[('FileHeader',),('bodytext','section0')])
        with self.assertRaisesRegex(ValueError,'PART_NOT_FOUND'):inspect(data,3,outline=True)

    def test_plain_and_deflated_records_with_or_without_trailer(self):
        text='한글 문서 🟢'
        s=ex.paragraph(text,long=True)
        for raw,flag in [(s,0),(ex.deflated(s),1),(ex.deflated(s,False),1)]:
            data=ex.container([raw],raw=True,flags=flag)
            self.assertEqual(inspect(data,text=[1,1])['text'][0]['text'],text)
        packed=ex.deflated(s)
        for raw in (packed[:-10],packed+b'x',packed[:-1]+b'\1',packed[1:]):
            with self.assertRaises(ValueError):binary._expand(raw,8192)
        with self.assertRaisesRegex(ValueError,'EXPANSION_LIMIT'):binary._expand(packed,len(s)-1)

    def test_encrypted_distribution_restricted_or_unrecognized_headers_skip_body(self):
        with patch('hwp_binary._expand',side_effect=AssertionError('no body read')):
            for bit in (1,2,4,8,10,13):
                with self.assertRaisesRegex(ValueError,'PROTECTED_HWP'):
                    inspect(ex.container(flags=1|(1<<bit)),outline=True)
            with self.assertRaisesRegex(ValueError,'PROTECTED_HWP'):inspect(ex.container(rights=2),outline=True)
            with self.assertRaisesRegex(ValueError,'UNSUPPORTED_HWP_VERSION'):
                inspect(ex.container(version=0x03000000),outline=True)
            for bit in (14,24):
                with self.assertRaisesRegex(ValueError,'UNSUPPORTED_HWP_FLAGS'):
                    inspect(ex.container(flags=1|(1<<bit)),outline=True)

    def test_omitted_non_body_and_top_level_table_coordinates(self):
        hidden=ex.record(71,1,b'daeh')+ex.record(66,2,struct.pack('<I',2)+bytes(20))+ex.record(67,3,b'X\0\r\0')
        raw=ex.container([ex.paragraph('본문')+hidden+ex.sample()])
        out=inspect(raw,outline=True,find=['X','항목 B','두 행 공통','항목'],tables=[
            dict(index=1,rows=[2,3],columns=[1,3])])
        self.assertEqual(out['outline']['tables'],[dict(rows=3,columns=3,merges=1)])
        self.assertEqual([v['status'] for v in out['matches']],['missing','unique','unique','multiple'])
        self.assertEqual(out['matches'][1]['hits'][0],dict(table=1,row=3,column=1,offset=0))
        self.assertEqual(out['tables'][0]['values'],[['항목 A','0','두 행\n공통'],['항목 B','12',None]])
        selection=dict(part=1,table=1,rows=[1,3],columns=[1,2])
        fields=table_source.inspect(raw,'.hwp',selection)
        self.assertEqual(fields['table']['data'][0]['values'],['항목 A','0'])
        with self.assertRaisesRegex(ValueError,'PARTIAL_MERGE'):
            table_source.inspect(raw,'.hwp',selection|dict(rows=[1,2],columns=[1,3]))

    def test_field_cells_visible_as_unverified_and_excluded_from_auto_reports(self):
        value=ex.control(3,b'field')+b'5\0'+ex.control(4)
        body=ex.paragraph('')+ex.grid([(1,1,1,1,'수치'),(2,1,1,1,value)],2,1)
        data=ex.container([body])
        opt=dict(index=1,rows=[1,2],columns=[1,1])
        out=inspect(data,tables=[opt])
        self.assertEqual(out['tables'][0]['unverified_cells'],[[2,1]])
        self.assertNotIn('field',out['tables'][0]['values'][1][0])
        self.assertIn('field_result_unverified',out['warnings'])
        with self.assertRaisesRegex(ValueError,'CHECK_HWP_FIELD'):
            table_source.inspect(data,'.hwp',dict(part=1,table=1,rows=[1,2],columns=[1,1]))

    def test_reject_invalid_records_before_exposing_partial_results(self):
        for bad in (b'cut',ex.record(67,0,b'x'),ex.paragraph('one')[:-1],ex.paragraph('a')+ex.record(66,7,b''),
                    ex.paragraph(b'\x03\0'),ex.paragraph(b'\0\xd8'),
                    ex.paragraph('')+ex.grid([(1,1,1,1,'A')],2,1),
                    ex.paragraph('')+ex.grid([(1,1,1,1,'A'),(1,1,1,1,'B')],1,1),
                    ex.paragraph('')+ex.grid([(1,1,1,1,'A')],1,1)+ex.record(77,3,bytes(24))):
            with self.assertRaises(ValueError):inspect(ex.container([bad]),outline=True)
        with self.assertRaisesRegex(ValueError,'HWP_TEXT_AND_TABLES_ONLY'):
            inspect(ex.container(),charts=[dict(index=1,series=1,points=[1,1])])

    def test_integrate_with_text_search_cli_and_csv_without_app(self):
        with TemporaryDirectory() as temp:
            folder=Path(temp)
            sample=folder/'test.hwp'
            sample.write_bytes(ex.container())
            opt=dict(parts=[dict(number=1,outline=True,find=['항목 B'])])
            status=subprocess.run([sys.executable,'-I','-B',str(ROOT/'skills/jarvis-io/scripts/office_read.py'),
                str(sample),'-'],capture_output=True,input=json.dumps(opt).encode(),timeout=12,check=True)
            self.assertEqual(json.loads(status.stdout)['parts'][0]['matches'][0]['status'],'unique')
            sources=search_scope.extract(dict(sources=[dict(id='book',parts=[1])],
                terms=[dict(id='zero',text='0')]),[('book',sample)])
            self.assertNotIn('PREVIEW',str(sources))
            self.assertIn('항목 B',str(sources))
            csv=folder/'other.csv'
            csv.write_text('구분,수량\n항목 B,12\n항목 A,0\n',encoding='utf8')
            pair=dict(title='비교',measure='수량',dimensions=['구분'],period='시험',unit='개',sources=[])
            for name in ('book','csv'):
                spec=dict(rows=[1,3],columns=[1,2])
                if name=='book':spec.update(part=1,table=1)
                pair['sources'].append(dict(id=name,origin=name,title=name,period='시험',accessed='2020-01-01',
                    unit='개',keys=[dict(index=0,path=['구분'])],value=dict(index=1,path=['수량']),select=spec))
            output=evidence.reconcile(tables.collect(pair,[('book',sample),('csv',csv)]))
            self.assertEqual(output['summary']['counts']['agree'],2)
            self.assertEqual(output['rows'][0]['agreedValue'],'0')
            self.assertEqual(sample.read_bytes(),ex.container())


if __name__=='__main__':unittest.main()

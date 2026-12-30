"""Word range and checkpoint tests. Uses only local data, no live application."""
from io import BytesIO
import os
from pathlib import Path
import random
import sys
import tempfile
import unittest
from unittest.mock import patch

from docx import Document
from docx.oxml import OxmlElement

ROOT=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'windows/scripts')]
from batch_records import Item,Plan,compare,snapshot
from batch_office import Doc
from office_window import OfficeWindow
from word_runs import expected,runs,spans
from state_write import Record,shared_reader
from uia_point import V


def raw(doc):
    buf=BytesIO()
    doc.save(buf)
    return buf.getvalue()


class WordGroups(unittest.TestCase):
    def setUp(self):
        self.items=[Item(i,'측정🌍 '+str(i)) for i in range(1,8)]
        self.plan=Plan.parse(dict(schema=1,app='word',items=[
            dict(paragraph=i.position,value=i.value) for i in self.items]))

    def test_paragraph_boundaries_gaps_and_unicode(self):
        lines=self.items
        self.assertEqual(expected(lines,True),'\r'*7)
        self.assertEqual(expected(lines,False),''.join(item.value+'\r' for item in lines))
        groups=list(spans(lines[4:]+lines[:4]))
        self.assertEqual([len(g) for g in groups],[3,4])
        with self.assertRaisesRegex(ValueError,'DISCONTIGUOUS_TARGETS'):expected(lines[::2],False)
        with self.assertRaises(ValueError):expected([],True)
        with self.assertRaises(ValueError):expected([Item(False,'bad')],False)

    def test_unknown_positions_and_non_plain_paragraphs_are_left_separate(self):
        doc=Document()
        for _ in range(7):doc.add_paragraph()
        doc.paragraphs[0].style='Heading 1'
        doc.paragraphs[1].paragraph_format.keep_together=True
        doc.paragraphs[2].add_run().bold=True
        snap=snapshot(self.plan,raw(doc))
        self.assertEqual(snap.plain_blanks,{4,5,6,7})
        units=list(runs(self.items,snap.plain_blanks))
        self.assertEqual([len(run.items) if run else 1 for _,run in units],[1,1,1,4])
        self.assertTrue(all(not run for _,run in runs(self.items,set())))

    def test_cross_paragraph_markup_disables_replacement(self):
        for tag in ('w:bookmarkStart','w:commentRangeEnd','w:permStart'):
            doc=Document()
            for _ in range(7):doc.add_paragraph()
            doc.paragraphs[0]._p.append(OxmlElement(tag))
            self.assertFalse(snapshot(self.plan,raw(doc)).plain_blanks)

    def test_exact_text_alone_is_not_enough(self):
        doc=Document()
        for _ in range(7):doc.add_paragraph()
        doc.paragraphs[0].style='Heading 1'
        before=snapshot(self.plan,raw(doc))
        for i,v in enumerate(self.items):doc.paragraphs[i].text=v.value
        self.assertEqual(compare(self.plan,raw(doc),before,minimum=7),7)
        doc.paragraphs[0].style='Normal'
        with self.assertRaisesRegex(ValueError,'PARAGRAPH_STYLE_CHANGED'):
            compare(self.plan,raw(doc),before)

    def test_property_numbers_are_scoped_to_the_exact_object_and_lifetime(self):
        client=Doc(None)
        one=V(11)
        two=V(11)
        with patch.object(OfficeWindow,'_resolve_property',side_effect=range(10)) as resolve:
            with client.resolved_names(one):
                self.assertEqual(client._resolve_property(one,'Count'),0)
                self.assertEqual(client._resolve_property(one,'Count'),0)
                self.assertEqual(client._resolve_property(two,'Count'),1)
                self.assertEqual(client._resolve_property(one,'Hwnd'),2)
                one.value=22
                with self.assertRaisesRegex(ValueError,'WORD_SCOPE_CHANGED'):client._resolve_property(one,'Count')
            self.assertEqual(client._resolve_property(one,'Count'),3)
            self.assertEqual(resolve.call_count,4)

    def test_spans_and_blocks_do_not_touch_unrequested_text(self):
        rnd=random.Random(2401)
        for i in range(100):
            numbers=[i for i in range(1,351) if rnd.random()>.1]
            allowed={n for n in numbers if rnd.random()>.15}
            items=[Item(i,'X') for i in numbers]
            segments=list(spans(items))
            self.assertEqual([v for part in segments for v in part],items)
            self.assertTrue(all(1<=len(g)<=128 and g[-1].position-g[0].position==len(g)-1 for g in segments))
            consumed=[]
            for first,run in runs(items,allowed):
                if not run:consumed.append(first)
                else:
                    self.assertEqual(run.items[0],first)
                    self.assertTrue(4<=len(run.items)<=32)
                    self.assertTrue(all(i.position in allowed for i in run.items))
                    self.assertEqual(expected(run.items,False),'X\r'*len(run.items))
                    consumed.extend(run.items)
            self.assertEqual(consumed,items)


class RunRecord(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file=Path(tmp.name)/'batch-state.json'
        self.record=Record(self.file,False)
        self.record.put(b'initial',lambda:None)

    def test_replacement_preserves_external_change(self):
        self.file.write_bytes(b'user')
        with self.assertRaisesRegex(ValueError,'PROGRESS_CHANGED'):self.record.put(b'new',lambda:None)
        self.assertEqual(self.file.read_bytes(),b'user')
        self.assertEqual(list(self.file.parent.glob('*.writing')),[])

    def test_new_file_only_known_names(self):
        with self.assertRaisesRegex(ValueError,'INVALID_RECORD'):Record(self.file.with_name('output.json'),False)
        with self.assertRaisesRegex(ValueError,'DESTINATION_EXISTS'):Record(self.file,False)

    def test_changed_during_wait(self):
        def external_change(_):self.file.write_bytes(b'edited')
        with patch('state_write.time.sleep',side_effect=external_change),patch('state_write.contention',return_value=True),\
             patch('state_write.os.replace',side_effect=PermissionError) as write:
            with self.assertRaisesRegex(ValueError,'PROGRESS_CHANGED'):self.record.put(b'new',lambda:None)
        self.assertEqual(write.call_count,1)
        self.assertEqual(self.file.read_bytes(),b'edited')

    def test_denial_without_lock_does_not_retry(self):
        with patch('state_write.os.replace',side_effect=PermissionError) as write:
            with self.assertRaises(PermissionError):self.record.put(b'next',lambda:None)
        self.assertEqual(write.call_count,1)
        self.assertEqual(self.record.waits,0)
        self.assertEqual(self.file.read_bytes(),b'initial')

    @unittest.skipUnless(os.name=='nt','Windows sharing semantics')
    def test_real_reader_closes_during_wait(self):
        with self.file.open('rb') as handle:
            self.assertTrue(shared_reader(self.file))
            with patch('state_write.time.sleep',side_effect=lambda _:handle.close()):
                self.record.put(b'next',lambda:None)
        self.assertEqual(self.record.waits,1)
        self.assertEqual(self.file.read_bytes(),b'next')

    @unittest.skipUnless(os.name=='nt','Windows sharing semantics')
    def test_persistent_reader_stops_safely(self):
        with self.file.open('rb'),patch('state_write.time.sleep') as wait:
            with self.assertRaisesRegex(ValueError,'PROGRESS_BUSY'):self.record.put(b'new',lambda:None)
        self.assertEqual(wait.call_count,6)
        self.assertEqual(self.file.read_bytes(),b'initial')
        self.assertEqual(list(self.file.parent.glob('*.writing')),[])

if __name__=='__main__':unittest.main()

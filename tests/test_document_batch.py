"""Batch protocol invariants. No process creation, window control or network access."""
from pathlib import Path
from decimal import Decimal
from io import BytesIO
import json
import os
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from docx import Document

BASE=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows/scripts'),str(Path(__file__).resolve().parent)]
from test_grid_check import mock_archive,NS
from zipfile import ZipFile
from local_files import encode,decode
from batch_records import Item,Plan,Snapshot,compare,digest,note_lines,snapshot
from batch_store import Input,Store,STATE
import batch
from jarvis_mcp import Session
from batch_window import Window,checked_notepad_copy,marker_change


def note_plan():
    return dict(schema=1,app='notepad',items=[
        dict(line=1,value='검토 문서'),dict(line=3,value='결정 기록'),dict(line=4,value='담당자 확인')])
def complete_sheet(**options):
    # The grid fixture deliberately contains a dangling index outside its original
    # scope. Batch verification checks all cells on the sheet, including G4.
    buf=BytesIO(mock_archive(**options))
    with ZipFile(buf,'a') as book:
        book.writestr('xl/sharedStrings.xml',f'<sst xmlns="{NS}">'+'<si><t>x</t></si>'*1000+'</sst>')
    return buf.getvalue()
def book(*entries):
    return dict(schema=1,app='excel',sheet='표',items=[dict(cell=c,value=n) for c,n in entries])
def paragraphs(*entries):
    return dict(schema=1,app='word',items=[dict(paragraph=i,value=s) for i,s in entries])
def word_bytes(paras):
    d=Document()
    for p in paras:d.add_paragraph(p)
    stream=BytesIO();d.save(stream)
    return stream.getvalue()


class NotepadMarkers(unittest.TestCase):
    clean='Jio1234-1.txt - 메모장'

    def test_only_the_asterisk_is_allowed(self):
        clean=self.clean
        self.assertTrue(marker_change('Jio1234-1.txt',digest(clean.encode()),'*'+clean))
        self.assertTrue(marker_change('Jio1234-1.txt',digest(('*'+clean).encode()),clean))
        for changed in (clean,'**'+clean,'*Other.txt - 메모장','*Jio1234-1.txt - Notepad',
                        '*Jio1234-1.txt.old - 메모장','*'+clean+' extra'):
            self.assertFalse(marker_change('Jio1234-1.txt',digest(clean.encode()),changed))

    def test_second_read_keeps_process_creation_time_and_focus_pinned(self):
        stub=SimpleNamespace(check=lambda:None,owner=SimpleNamespace(exit_code=lambda:None),
            pin=dict(hwnd=5,pid=12,started=90,focus=7),win=SimpleNamespace(caption=lambda hwnd:'*'+self.clean),
            path=Path('Jio1234-1.txt'),plan=SimpleNamespace(app='notepad'),marker_rechecks=0)
        bound=SimpleNamespace(target=SimpleNamespace(pid=12),process_start=90,focus=7)
        failure=ValueError('Window title mismatch')
        with patch('batch_window.native.named_target',return_value=(5,digest(self.clean.encode()))):
            with patch('batch_window.native.exact_binding',side_effect=[failure,bound]) as read:
                self.assertIs(Window.binding(stub),bound)
                self.assertEqual(read.call_count,2)
            for field,v in [('focus',8),('process_start',91),('target',SimpleNamespace(pid=24))]:
                altered=SimpleNamespace(**(vars(bound)|{field:v}))
                with patch('batch_window.native.exact_binding',side_effect=[failure,altered]):
                    with self.assertRaisesRegex(ValueError,'TARGET_CHANGED'):Window.binding(stub)
            for why in ('ESC_STOPPED','FOREGROUND_CHANGED','PROTECTED_FIELD'):
                with patch('batch_window.native.exact_binding',side_effect=ValueError(why)) as read:
                    with self.assertRaisesRegex(ValueError,why):Window.binding(stub)
                    self.assertEqual(read.call_count,1)


class PlanSafety(unittest.TestCase):
    def test_deny_commands_arbitrary_fields_and_non_literal_content(self):
        for extra in (dict(schema=True),dict(steps=['open']),dict(command='start'),
                      dict(checkpoint_every=0),dict(checkpoint_every=True),dict(checkpoint_every=33),
                      dict(items=[]),dict(app='other')):
            with self.assertRaises(ValueError):Plan.parse(note_plan()|extra)
        for value in ('',' \t','a\nb',' spaced','x\u2069y','e\u2028f','😃'*257,3.0,None):
            with self.assertRaises(ValueError):Plan.parse(paragraphs((1,value)))
        for value in ('=A1','+cmd','-unsafe','@call',"'text",True,1.00000000000001e30,1e-14,float('nan')):
            with self.assertRaises(ValueError):Plan.parse(book(('A1',value)))

    def test_positional_scope(self):
        for cell in ('A0','b1','XFE9','XFD1048577','Sheet!A1','B2:D5','C0002'):
            with self.assertRaises(ValueError):Plan.parse(book((cell,'v')))
        for n in (True,0,-1,10001):
            with self.assertRaises(ValueError):Plan.parse(paragraphs((n,'text')))
        with self.assertRaisesRegex(ValueError,'DUPLICATE_POSITION'):
            Plan.parse(book(('B5','a'),('B5','b')))
        p=Plan.parse(book(('XFD1048576',-32),('A1','00001')))
        self.assertEqual(len(p.items),2)

    def test_no_arbitrary_tolerance(self):
        item=Item('B2',0.9654)
        self.assertTrue(item.matches(Decimal('0.96540000000000004')))
        self.assertFalse(item.matches(Decimal('0.96540000000000015')))
        self.assertFalse(item.matches('0.9654'))
        self.assertFalse(Item('C1','12').matches(12))
        self.assertFalse(Item('C1',1).matches(True))

    def test_first_word_paragraph_not_special(self):
        plan=Plan.parse(paragraphs((3,'두 번째'),(2,'첫 번째')))
        base=snapshot(plan,word_bytes(['제목','','']))
        self.assertEqual(base.prefix(plan),0)
        self.assertEqual(compare(plan,word_bytes(['제목','','두 번째']),base.context),1)
        self.assertEqual(compare(plan,word_bytes(['제목','첫 번째','두 번째']),base.context),2)
        for data in (['제목','첫 번째',''],['제목','첫 번째','두 번째두 번째'],
                     ['제목','첫 번째','두 번째','삽입'],['제목','첫 번째']):
            with self.assertRaises(ValueError):compare(plan,word_bytes(data),base.context)

    def test_hidden_merged_formula_and_existing_cell(self):
        for content in (mock_archive(row='hidden="1"'),mock_archive(hidden='state="hidden"'),
                        mock_archive(columns='<cols><col min="3" max="3" hidden="1"/></cols>'),
                        mock_archive(more='<mergeCells><mergeCell ref="C3:D3"/></mergeCells>')):
            with self.assertRaises(ValueError):snapshot(Plan.parse(book(('C3','합창'))),content)
        with self.assertRaisesRegex(ValueError,'FORMULA_TARGET'):snapshot(Plan.parse(book(('E3',3))),mock_archive())
        with self.assertRaisesRegex(ValueError,'MISSING_PACKAGE_PART'):
            snapshot(Plan.parse(book(('C3','합창'),('D3',0),('F3',.017))),mock_archive())
        actual=snapshot(Plan.parse(book(('C3','합창'),('D3',0),('F3',.017))),complete_sheet())
        self.assertEqual(actual.values,('합창',Decimal(0),Decimal('.017')))
        with self.assertRaisesRegex(ValueError,'OTHER_CONTENT_CHANGED'):
            compare(Plan.parse(book(('C3','합창'),('D3',0),('F3',.017))),complete_sheet(masked='changed'),actual.context)

    def test_utf8_exact_lines(self):
        self.assertEqual(note_lines('한글\r\n😀\n'.encode('utf-8-sig')),['한글','😀',''])
        for value in (b'\xc0\xaf',b'\x00\x00',b'a\rb'):
            with self.assertRaises(ValueError):note_lines(value)
        p=Plan.parse(note_plan())
        with self.assertRaisesRegex(ValueError,'NONCONTIGUOUS_SAVE'):
            Snapshot(('',p.items[1].value,''),'').prefix(p)
        with self.assertRaisesRegex(ValueError,'VALUE_CONFLICT'):
            Snapshot(('검토 문서검토 문서','',''),'').prefix(p)

    def test_restart_only_on_abnormal_exit(self):
        for c in (0,None,130,0xc000013a,0x40010004,False):
            self.assertFalse(batch.abnormal(c))
        self.assertTrue(batch.abnormal(1))
        self.assertTrue(batch.abnormal(0xc0000005))
        self.assertTrue({'ESC_STOPPED','ACCESS_DENIED','REQUEST_CANCELLED','TARGET_NOT_EMPTY'}<=batch.NO_RESTART)


class WorkingCopies(unittest.TestCase):
    @staticmethod
    def make(n):
        data=note_plan()['items']
        return '\r\n'.join([data[0]['value'] if n else '','계속 유지',
                            data[1]['value'] if n>=2 else '',data[2]['value'] if n>=3 else '']).encode()

    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir=Path(temp.name)
        self.source=self.dir/'original.txt'
        self.source.write_bytes(self.make(0))
        self.request=self.dir/'plan.json'
        self.request.write_bytes(encode(note_plan()))
        self.out=self.dir/'work'
        self.inp=Input(self.request,self.source)
        self.out.mkdir()
        self.s=Store(self.out,self.inp,resume=False)
        self.s.begin()

    def intent(self,n):
        self.s.write('writing',attempted=n,writes=self.s.state['lost']+n)
        self.s.acknowledged(n)
        self.s.write('saving')

    def advance(self,n):
        raw=self.make(n)
        self.intent(n)
        self.s.work.write_bytes(raw)
        self.s.advance(raw,n)

    def test_saved_prefix_only_and_new_generation(self):
        self.advance(1)
        first=self.s.work
        self.s.write('writing',attempted=2,writes=2)
        self.s.reconcile(crash=True)
        self.assertEqual(self.s.state['lost'],1)
        self.assertEqual(self.s.begin(),self.make(1))
        self.assertNotEqual(first,self.s.work)
        self.assertEqual(self.s.state['committed'],1)
        self.assertEqual(self.s.state['restarts'],1)
        self.advance(3)
        self.assertEqual(self.s.finish()['positions'],3)
        self.assertEqual(self.s.final.read_bytes(),self.make(3))
        self.assertEqual(self.source.read_bytes(),self.make(0))

    def test_acknowledgement_loss_and_completion_during_exit(self):
        self.advance(1)
        self.s.work.write_bytes(self.make(3))
        self.intent(3)
        self.s.reconcile(crash=True)
        self.assertEqual(self.s.state['committed'],3)
        self.assertEqual(self.s.state['restarts'],0)
        self.assertEqual(self.s.state['exits'],1)
        self.assertTrue(self.s.finish()['status']=='verified')

    def test_recorded_attempt_is_not_proof_of_a_live_match(self):
        self.advance(1)
        self.s.write('writing',attempted=2,writes=2)
        self.s.acknowledged(2)
        self.s.write('writing',attempted=3,writes=3)
        self.s.reconcile(crash=True)
        self.assertEqual(self.s.interruption_counts(),dict(confirmed_unsaved=1,unconfirmed=1,prior_unclassified=0))
        self.assertEqual(self.s.observed,1)
        self.assertEqual(self.s.state['lost'],2)
        self.assertEqual(self.s.state['committed'],1)
        self.assertEqual(Store(self.out,self.inp,resume=True).interruption_counts(),self.s.interruption_counts())

    def test_save_on_disk_does_not_count_as_lost(self):
        self.s.write('writing',attempted=3,writes=3)
        self.s.acknowledged(3)
        self.s.write('saving')
        self.s.work.write_bytes(self.make(3))
        self.s.reconcile(crash=True)
        self.assertEqual(sum(self.s.interruption_counts().values()),0)

    def test_empty_file_during_observed_save_keeps_prior_checkpoint(self):
        self.advance(1)
        self.intent(2)
        first=self.s.work
        first.write_bytes(b'')
        with self.assertRaises(ValueError):self.s.reconcile(crash=False)
        self.s.reconcile(crash=True)
        self.assertEqual(self.s.begin(),self.make(1))
        self.assertEqual(self.s.state['abandoned_saves'],1)
        self.assertEqual(first.read_bytes(),b'')

    def test_partial_conflict_or_extra_change_halts(self):
        self.intent(3)
        for raw in (self.make(2),self.make(1).replace('검토'.encode(),b'other'),b'X\nY\nZ\nW'):
            self.s.work.write_bytes(raw)
            with self.assertRaises(ValueError):self.s.reconcile(crash=True)
            self.assertEqual(self.s.work.read_bytes(),raw)
            self.assertFalse(self.s.final.exists())

    def test_any_modified_input_stops_before_commit(self):
        self.s.work.write_bytes(self.make(1))
        self.intent(1)
        self.source.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'BATCH_INPUT_CHANGED'):self.s.advance(self.make(1),1)
        self.assertEqual(self.s.state['committed'],0)

    def test_altered_and_missing_verified_outputs_are_not_replaced(self):
        self.advance(3)
        self.s.finish()
        stamp=self.s.final.stat().st_mtime_ns
        self.assertTrue(self.s.finish()['reused'])
        self.assertEqual(self.s.final.stat().st_mtime_ns,stamp)
        self.s.final.write_bytes(b'other')
        with self.assertRaisesRegex(ValueError,'FINAL_CHANGED'):self.s.finish()
        self.assertEqual(self.s.final.read_bytes(),b'other')
        self.s.final.unlink()
        with self.assertRaisesRegex(ValueError,'MISSING_VERIFIED_OUTPUT'):self.s.finish()
        self.assertFalse(self.s.final.exists())

    def test_save_rotation_and_checkpoint_integrity(self):
        self.advance(1);self.advance(2);self.advance(3)
        self.assertEqual(len(list(self.out.glob('saved-*.txt'))),2)
        self.s.checkpoint(3).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'CHECKPOINT_CHANGED'):Store(self.out,self.inp,resume=True)
        self.assertFalse(self.s.final.exists())

    def test_never_remove_external_edit_in_retention(self):
        self.advance(1)
        one=self.s.checkpoint(1)
        one.write_bytes(b'changed')
        self.advance(2);self.advance(3)
        self.assertEqual(one.read_bytes(),b'changed')

    def test_scope_lock_payload_and_stale_state(self):
        raw=(self.out/STATE).read_bytes()
        self.assertNotIn('검토'.encode(),raw)
        self.assertNotIn(self.dir.name.encode(),raw)
        data=decode(raw)
        for field,value in [('job','another'),('stage','complete'),('token','../xx'),('committed',100)]:
            (self.out/STATE).write_bytes(encode(data|{field:value}))
            with self.assertRaises(ValueError):Store(self.out,self.inp,resume=True)

    def test_preview_has_no_ui_and_requires_reviewed_digest(self):
        s=Session()
        req=dict(mode='plan',source=str(self.source),request=str(self.request))
        out=s.call('document_batch',req)
        self.assertIsNone(s.win)
        self.assertEqual(out['positions'],3)
        self.assertFalse(out['opens_app'])
        self.assertNotIn(self.dir.name,json.dumps(out))
        with self.assertRaisesRegex(ValueError,'BATCH_PLAN_REQUIRED'):
            s.call('document_batch',req|dict(mode='create',out=str(self.out)))
        with self.assertRaisesRegex(ValueError,'BATCH_INPUT_CHANGED'):
            s.call('document_batch',req|dict(mode='create',out=str(self.out),reviewed='a'*64))
        with self.assertRaises(ValueError):s.call('document_batch',req|dict(request='relative.json'))
        self.advance(3);self.s.finish()
        verified=s.call('document_batch',req|dict(mode='verify',result=str(self.s.final)))
        self.assertTrue(verified['read_only'])
        cancel=threading.Event();cancel.set()
        with self.assertRaisesRegex(ValueError,'REQUEST_CANCELLED'):batch.from_mcp(req,cancel)

    def test_absolute_verified_isolated_note_files_only(self):
        # No executable is ever launched by this test.
        sysdir=self.dir/'system'
        sysdir.mkdir()
        app=sysdir/'notepad.exe'
        app.write_bytes(b'fixture')
        lang=sysdir/'en-US'
        lang.mkdir()
        (lang/'notepad.exe.mui').write_bytes(b'fixture string')
        sub=self.dir/'JarvisIO'/'dedicated'
        sub.mkdir(parents=True)
        (sub/'en-US').mkdir()
        (sub/'notepad.exe').write_bytes(app.read_bytes())
        (sub/'en-US'/'notepad.exe.mui').write_bytes((lang/'notepad.exe.mui').read_bytes())
        with patch.dict(os.environ,LOCALAPPDATA=str(self.dir)):
            self.assertEqual(checked_notepad_copy(sub,app),sub/'notepad.exe')
            bad=sub/'surprise.dll'
            bad.write_bytes(b'x')
            with self.assertRaises(ValueError):checked_notepad_copy(sub,app)
            bad.unlink()
            (sub/'notepad.exe').write_bytes(b'different')
            with self.assertRaisesRegex(ValueError,'NOTEPAD_BINARY_CHANGED'):checked_notepad_copy(sub,app)


if __name__=='__main__':unittest.main()

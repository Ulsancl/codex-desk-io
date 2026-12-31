"""Editor handoff protocol and stale-record tests. No process or window access."""
from pathlib import Path
import os
from tempfile import TemporaryDirectory
import sys
import time
import unittest
from unittest.mock import patch
from types import SimpleNamespace

BASE=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows/scripts')]
import batch,editor_watch
from batch_records import digest
from batch_store import Input,Store
from batch_window import Window
from jarvis_mcp import Session
from local_files import encode
from run_state import Progress
from local_files import AMBIGUOUS_EA,local_ea


class EditorHandoff(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.plan=root/'plan.json'
        self.doc=root/'private.txt'
        self.doc.write_bytes(b'\r\n\r\n')
        self.plan.write_bytes(encode(dict(schema=1,app='notepad',checkpoint_every=2,
                items=[dict(line=1,value='하나'),dict(line=2,value='둘'),dict(line=3,value='셋')])))
        self.input=Input(self.plan,self.doc)
        folder=root/'working'
        folder.mkdir()
        self.out=root/'new'
        self.s=Store(folder,self.input,resume=False)
        self.s.begin()
        self.s.write('writing',attempted=2,writes=2)
        self.t=dict(generation=1,committed=0,attempted=2,stage='writing',
                    signature=self.input.signature,record=digest(self.s.record.previous),
                    pin=dict(hwnd=1,pid=2,started=3,focus=4),time=time.perf_counter_ns(),
                    started=time.perf_counter_ns()-10000000,activity=7)
        self.spec=dict(mode='plan',request=str(self.plan),source=str(self.doc),out=str(self.out),
                       close_copy=True,recover_editor_once=True)

    def test_plan_is_explicit_and_has_no_write_or_window(self):
        s=Session()
        reply=s.call('document_batch',self.spec)
        self.assertTrue(reply['recover_editor_once'])
        self.assertNotEqual(reply['reviewed'],self.input.signature)
        self.assertFalse(self.out.exists())
        self.assertIsNone(s.win)
        wrong=dict(self.spec,mode='create',reviewed=reply['reviewed'])
        for change in (dict(close_copy=False),dict(recover_app=2),dict(recover_editor_once=False),
                       dict(out=str(self.out.with_name('different')))):
            with self.assertRaisesRegex(ValueError,'BATCH_INPUT_CHANGED'):
                s.call('document_batch',wrong|change)
        self.assertFalse(self.out.exists())

    def test_no_manual_live_handle_or_resuming_watcher(self):
        for change in (dict(recover_editor_once=1),dict(pin={'hwnd':1}),dict(result='any'),
                       dict(mode='resume',reviewed='a'*64),dict(mode='verify')):
            with self.assertRaises(ValueError):batch.from_mcp(self.spec|change)

    def test_fresh_scope_and_record_match(self):
        self.assertEqual(editor_watch.verify_attempt(self.s,self.t),self.input.raw)
        self.assertNotIn(b'focus',self.s.record.previous)
        self.assertNotIn(b'pid',self.s.record.previous)
        self.assertNotIn(b'activity',self.s.record.previous)

    def test_late_save_intent_never_recovered(self):
        self.s.write('saving')
        with self.assertRaisesRegex(ValueError,'NO_SAFE_EDITOR_POINT'):
            editor_watch.verify_attempt(self.s,self.t)
        with self.assertRaisesRegex(ValueError,'NO_SAFE_EDITOR_POINT'):
            editor_watch.validate(self.t|dict(stage='saving'),self.input)

    def test_different_generation_checkpoint_and_file(self):
        for bad in (dict(generation=2),dict(stage='committed'),dict(signature='0'*64),
                    dict(record='1'*64),dict(attempted=3),dict(attempted=True)):
            with self.assertRaises(ValueError):editor_watch.verify_attempt(self.s,self.t|bad)
        self.s.work.write_bytes(b'edited')
        with self.assertRaisesRegex(ValueError,'WORKING_FILE_CHANGED'):
            editor_watch.verify_attempt(self.s,self.t)

    def test_age_and_handle_shape(self):
        for pin in (self.t['pin']|dict(hwnd=False),{'pid':2},self.t['pin']|dict(pid=0),self.t['pin']|dict(extra='x')):
            with self.assertRaisesRegex(ValueError,'BAD_LIVE_BINDING'):
                editor_watch.validate(self.t|dict(pin=pin),self.input)
        with patch.object(editor_watch.time,'perf_counter_ns',return_value=self.t['time']+5_000_000_001):
            with self.assertRaisesRegex(ValueError,'LIVE_BINDING_EXPIRED'):
                editor_watch.verify_attempt(self.s,self.t)

    def test_intervening_input_requires_review_only_on_handoff(self):
        context=SimpleNamespace(handoff=self.t,binding=lambda:True,win=SimpleNamespace(activity=lambda:(8,0,0)))
        with self.assertRaisesRegex(ValueError,'EDITOR_INTERACTION_CHANGED'):Window.check_handoff(context)
        context.win.activity=lambda:(7,0,0)
        Window.check_handoff(context)
        context.binding=lambda:(_ for _ in ()).throw(ValueError('FOREGROUND_CHANGED'))
        with self.assertRaisesRegex(ValueError,'FOREGROUND_CHANGED'):Window.check_handoff(context)

    def test_recovery_once_only(self):
        self.s.write('writing',editor_handoffs=1)
        with self.assertRaisesRegex(ValueError,'NO_SAFE_EDITOR_POINT'):
            editor_watch.verify_attempt(self.s,self.t|dict(record=digest(self.s.record.previous)))

    def test_unconfirmed_save_is_not_counted_as_retained(self):
        self.s.write('writing',handoff_attempts=1)
        self.assertNotIn('retained',self.s.state)
        with self.assertRaisesRegex(ValueError,'NO_SAFE_EDITOR_POINT'):
            editor_watch.verify_attempt(self.s,self.t|dict(record=digest(self.s.record.previous)))

    def test_interrupted_before_input_or_cancelled_is_not_a_restart(self):
        progress=Progress(3)
        with self.assertRaisesRegex(ValueError,'NO_SAFE_EDITOR_POINT'):
            editor_watch.rescue(None,self.input,progress,None)
        progress.cancel()
        with self.assertRaisesRegex(ValueError,'CANCELLED'):
            editor_watch.rescue(None,self.input,progress,self.t)

    @unittest.skipUnless(os.name=='nt','Windows file attributes')
    def test_ambiguous_attribute_requires_positive_local_file_evidence(self):
        info=self.doc.lstat()
        attrs=dict(st_mode=info.st_mode,st_ino=info.st_ino,st_dev=info.st_dev,st_nlink=1,
                   st_file_attributes=info.st_file_attributes|AMBIGUOUS_EA,
                   st_reparse_tag=0,st_size=info.st_size)
        if not local_ea(self.doc,SimpleNamespace(**attrs)):self.skipTest('No plain local file on a fixed drive')
        for change in [dict(st_nlink=2),dict(st_reparse_tag=1),dict(st_size=100),dict(st_ino=0)]:
            self.assertFalse(local_ea(self.doc,SimpleNamespace(**(attrs|change))))
        for bit in (0x200,0x400,0x1000,0x400000):
            self.assertFalse(local_ea(self.doc,SimpleNamespace(**(attrs|dict(st_file_attributes=attrs['st_file_attributes']|bit)))))

if __name__=='__main__':unittest.main()

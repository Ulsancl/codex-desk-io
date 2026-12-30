"""Synthetic Windows profiles only. Does not require or start LibreOffice."""
from hashlib import sha256
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
import controls
from jarvis_mcp import Session
import native
from test_controls import FakeClient
from test_targets import Candidate
from window_frame import LIBREOFFICE,validate_identity


class OfficeTargets(unittest.TestCase):
    def test_all_shared_process_names_and_dash_variants_have_distinct_products(self):
        self.assertEqual(len(LIBREOFFICE),4)
        for app in LIBREOFFICE:
            w=Candidate(app)
            s=Session(w)
            self.addCleanup(s.close)
            for suffix in w.profile.extensions:
                w.name='주간 자료'+suffix
                for sep in ('-','–','—'):
                    for mark in ('','*'):
                        w.label=f'{mark}{w.name} {sep} {w.profile.suffixes[0]}'
                        self.assertTrue(s.call('locate',w.plan())['foreground'])
                        self.assertTrue(native.document_title(app,w.name,w.label))
                        expected=sha256(w.label.encode()).hexdigest()
                        self.assertEqual(validate_identity(app,'soffice.bin',w.label,'SALFRAME',True,expected),expected)
                        for other in LIBREOFFICE-{app}:
                            with self.assertRaises(ValueError):
                                validate_identity(other,'soffice.bin',w.label,'SALFRAME',True,expected)
            self.assertEqual(w.calls,0)

    def test_modal_non_native_title_and_launcher_class_refused(self):
        w=Candidate('lo_writer')
        for exe,klass in [('soffice.exe','SALFRAME'),('soffice.bin','SALSUBFRAME'),
                          ('soffice.bin','#32770'),('writer.exe','SALFRAME')]:
            with self.assertRaises(ValueError):validate_identity(w.app,exe,w.label,klass,True,w.titlehash)
        for mark in ['X','\u200b','folder/','[Read-Only] ']:
            self.assertFalse(native.document_title(w.app,w.name,mark+w.label))
        for op in ('type','save','commit_cell','digit'):
            action={'type':dict(op=op,text='text'),'save':dict(op=op,document=w.name),
                    'commit_cell':dict(op=op,document=w.name),'digit':dict(op=op,digit='1')}[op]
            with self.assertRaisesRegex(ValueError,'ACTION_UNAVAILABLE_FOR_APP'):
                native.check_action(w.bound,action)

    def test_no_unnamed_read_or_unbounded_click(self):
        for app in LIBREOFFICE:
            w=Candidate(app)
            w.frame=Image.new('RGB',(250,100),'white')
            s=Session(w)
            self.addCleanup(s.close)
            view=w.plan()|dict(prepare=True,preview=True)
            with self.assertRaisesRegex(ValueError,'EXACT_WINDOW_REQUIRED'):s.call('observe',view)
            with self.assertRaisesRegex(ValueError,'EXACT_WINDOW_REQUIRED'):
                s.call('observe',dict(app=app,title_sha256=w.titlehash,hwnd=21,preview=True))
            out=s.call('observe',view|dict(hwnd=21))
            with self.assertRaisesRegex(ValueError,'GUARDED_CLICK_REQUIRED'):
                s.call('act',dict(ticket=out['ticket'],action=dict(op='click',point=[30,30]),preview=True))
            self.assertIsNone(s.pending)
            self.assertEqual(w.calls,0)

    def test_positive_full_binding_only_with_guard_and_fresh_button(self):
        w=Candidate('lo_writer')
        w.frame=Image.new('RGB',(250,100),'#e5f7e2')
        s=Session(w)
        self.addCleanup(s.close)
        w.root=lambda node,mode:21 if node in (24,21) else 0
        w.hit=lambda p:24
        client=FakeClient()
        operation=controls.inspect
        spec=dict(role='button',name_is='Save',point=[30,30],box=[22,21,17,19])
        view=w.plan()|dict(prepare=True,preview=True,hwnd=21,click_guard=spec)
        with patch.object(controls,'inspect',side_effect=lambda w,b,items:operation(w,b,items,provider=lambda:client)):
            a=s.call('observe',view)
            out=s.call('act',dict(ticket=a['ticket'],action=dict(op='click',point=[30,30]),
                                  preview=True,click_guard=spec))
            self.assertTrue(out['guarded_click'] and out['settled'])
            self.assertEqual(w.calls,1)
            key=s.call('observe',view)['ticket']
            client.role='edit'
            with self.assertRaisesRegex(ValueError,'CONTROL_GUARD_FAILED'):
                s.call('act',dict(ticket=key,action=dict(op='click',point=[30,30]),preview=True,click_guard=spec))
            self.assertEqual(w.calls,1)


if __name__=='__main__':unittest.main()

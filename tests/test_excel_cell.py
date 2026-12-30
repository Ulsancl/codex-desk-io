"""Check named Excel selections with a fake property-only provider. No Office app or input."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
from test_targets import Candidate
from test_jarvis_mcp import rpc,tool
import excel_cell
from jarvis_mcp import Session

CELL=dict(document='probe.xlsx',folder='C:/samples',sheet='시험',cell='B4',empty=True)


class Reader:
    def __init__(self):
        self.obj='window'
        self.flags=dict(Hwnd=21,Name='시험',Visible=-1,FullName='C:\\samples\\probe.xlsx',ReadOnly=False,
                        ProtectContents=False,Count=1,Row=4,Column=2,CountLarge=1,MergeCells=False,
                        Hidden=False,HasFormula=False)
        self.reads=[]
        self.after=None
        self.occupied=False
        self.entries=0
        self.closed=0
    def __enter__(self):
        self.entries+=1
        return self
    def __exit__(self,*_):self.closed+=1
    @contextmanager
    def child(self,parent,name):
        self.reads.append(name)
        yield name
    def scalar(self,obj,name):
        self.reads.append(name)
        return self.flags[name]
    def empty(self,cell):
        self.reads.append('Value2')
        if self.after:self.after()
        return not self.occupied


class CellGuard(unittest.TestCase):
    def setUp(self):
        self.win=Candidate('excel')
        self.win.root=lambda h,m:21 if h in (21,88) else 0
        self.win.bound=self.win.bound._replace(focus_class='excel7')
        self.reader=Reader()
        self.s=Session(self.win)
        self.addCleanup(self.s.close)
        self.s.request(rpc('initialize'))
        self.s.request(rpc('notifications/initialized',i=None))
        self.view=self.win.plan()|dict(hwnd=21,editor_only=True,preview=True,prepare=True,cell_guard=CELL)
        self.act=dict(cell_guard=CELL,action=dict(op='type',text='검증'),preview=True)
        verify=excel_cell.verify
        worker=patch.object(excel_cell,'verify',side_effect=lambda w,b,o:
                            verify(w,b,o,provider=lambda ctrl:self.reader))
        worker.start()
        self.addCleanup(worker.stop)

    def check(self,**opts):
        return self.s.call('observe',self.view|opts)

    def send(self,key,**opts):
        return self.s.call('act',self.act|dict(ticket=key)|opts)

    def test_fixed_file_and_cell_address_bounds(self):
        self.assertEqual(excel_cell.validate(CELL),('C:\\samples\\probe.xlsx','시험',4,2))
        self.assertEqual(excel_cell.validate(CELL|dict(cell='XFD1048576'))[2:],(1048576,16384))

    def test_commit_only_after_cell_enters_edit_mode(self):
        def editing():
            if self.win.calls:self.win.bound=self.win.bound._replace(focus_class='excel6')
        self.win.before=editing
        key=self.check()['ticket']
        # Simulate the focus transition on delivery, before the next capture.
        dispatch=self.win.dispatch
        def enter(*args):
            n=dispatch(*args)
            editing()
            return n
        self.win.dispatch=enter
        reply=self.send(key,prepare_finish=True)
        self.assertEqual(reply['next_action'],'commit_cell')
        self.assertEqual(self.win.calls,1)
        with self.assertRaisesRegex(ValueError,'FINISH_ONLY_TICKET'):
            self.s.call('act',dict(ticket=reply['ticket'],preview=True,
                        action=dict(op='save',document=self.win.name)))
        self.assertEqual(self.win.calls,1)

    def test_other_addresses_and_actions_remain_blocked(self):
        for addr in ('XFE1','A0','B01','B-1','$A$1','A1:A2','AA1048577','a1','A 1',1,None):
            with self.assertRaises(ValueError):excel_cell.validate(CELL|dict(cell=addr))
        for opt in (dict(empty=False),dict(extra=True),dict(folder='..'),dict(document='a.xlsm'),
                    dict(folder='//host/share'),dict(sheet='[q]'),dict(sheet='A:Z'),dict(sheet='a\nb')):
            with self.assertRaises(ValueError):excel_cell.validate(CELL|opt)
        self.assertTrue({'Open','Activate','Save','Select','Formula','Run','Close'}.isdisjoint(excel_cell.PROPERTIES))
        with self.assertRaisesRegex(ValueError,'FIXED_OFFICE_READ_ONLY'):
            excel_cell.FocusedWindow(0).scalar(0,'Value2')

    def test_eligible_read_only_and_single_use_delivery(self):
        review=self.check(prepare=False)
        self.assertTrue(review['guarded_cell'])
        self.assertNotIn('ticket',review)
        self.assertIsNone(self.s.pending)
        self.assertEqual(self.win.calls,0)
        key=self.check()['ticket']
        self.assertNotIn('samples',str(self.s.pending))
        self.assertNotIn('시험',str(self.s.pending))
        result=self.send(key,timing=True)
        self.assertTrue(result['guarded_cell'])
        self.assertEqual(result['delivery'],'sent')
        self.assertIn('cell_check',result['timing']['stages_ms'])
        self.assertNotIn('ticket',result)
        self.assertEqual(self.reader.reads.count('Value2'),3)
        self.assertEqual(self.reader.entries,self.reader.closed)
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):self.send(key)
        self.assertEqual(self.win.calls,1)

    def test_no_value_read_for_wrong_scope_protected_or_nonempty_formula(self):
        for k,v in [('Hwnd',99),('Name','다른 시트'),('Visible',0),('FullName','C:\\other\\probe.xlsx'),
                    ('ReadOnly',True),('ProtectContents',True),('Count',2),('Row',5),('Column',3),
                    ('CountLarge',2),('MergeCells',True),('Hidden',True),('HasFormula',True)]:
            with self.subTest(field=k),patch.dict(self.reader.flags,{k:v}):
                with self.assertRaises(ValueError):self.check()
                self.assertIsNone(self.s.pending)
        self.assertNotIn('Value2',self.reader.reads)
        self.assertEqual(self.win.calls,0)

    def test_unexpected_input_or_modified_guard_discards_the_ticket(self):
        key=self.check()['ticket']
        with self.assertRaisesRegex(ValueError,'GUARDED_CELL_REQUIRED'):
            self.s.call('act',dict(ticket=key,action=self.act['action'],preview=True))
        for change in (dict(cell_guard=CELL|dict(cell='A1')),dict(action=dict(op='click',point=[30,30])),
                       dict(action=dict(op='type',text='=A2')),dict(prepare_next=True),
                       dict(action=dict(op='save',document='probe.xlsx'))):
            with self.assertRaises(ValueError):self.send(self.check()['ticket'],**change)
            self.assertIsNone(self.s.pending)
        self.assertEqual(self.win.calls,0)

    def test_target_changed_during_property_reads(self):
        self.reader.after=lambda:setattr(self.win,'active_id',72)
        with self.assertRaisesRegex(ValueError,'EXCEL_SCOPE_CHANGED'):self.check()
        self.assertEqual(self.win.calls,0)

    def test_occupied_after_approval_is_not_overwritten_or_echoed(self):
        key=self.check()['ticket']
        self.reader.occupied=True
        result=self.s.request(tool('act',ticket=key,**self.act))['result']
        self.assertTrue(result['isError'])
        self.assertIn('EXCEL_CELL_OCCUPIED',str(result))
        for text in ('probe.xlsx','시험','samples','검증',key):self.assertNotIn(text,str(result))
        self.assertEqual(self.win.calls,0)
        self.assertIsNone(self.s.pending)

    def test_reject_invalid_view_before_opening_provider(self):
        for opts in [dict(document='different.xlsx'),dict(app='notepad'),dict(editor_only=False),
                     dict(preview=False),dict(ocr=True),dict(cell_guard={}),dict(click_guard={})]:
            with self.assertRaises(ValueError):self.check(**opts)
        self.win.bound=self.win.bound._replace(focus_class='excel6')
        with self.assertRaisesRegex(ValueError,'EXCEL_GRID_FOCUS_REQUIRED'):self.check()
        self.assertEqual(self.reader.entries,0)
        self.assertEqual(self.win.calls,0)


if __name__=='__main__':unittest.main()

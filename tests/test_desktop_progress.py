"""The controller can disappear between a send and its acknowledgement. No native input."""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_desktop_control import Surface,control,view,selector,rule,runner,Session,TOOLS
import desktop_progress as progress


class Lost(BaseException):pass


def spec():
    return dict(app='word',document='ApprovedFixture.docx',hwnd=672239,
                selectors=[selector('a',name='SENSITIVE CHECK'),selector('b'),selector('summary','button'),
                           selector('done','text')],goal={'a':'on','b':'on','done':'shown'},
                actions=[rule('a',{'a':'off'},{'a':'on'}),rule('b',{'b':'off'},{'b':'on'}),
                         rule('summary',{'a':'on','b':'on'},{'done':'shown'})])


class ControlProgress(unittest.TestCase):
    def setUp(self):
        root=tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home=Path(root.name)
        self.path=self.home/progress.FILE
        self.request=spec()
        self.win=NS(tick64=lambda:100)
        self.d=Surface()
        self.d.win=self.win
        self.d.identity=(672239,127884,148481166623077,'word','WindowType','TestTitleHash',())
        self.target,self.d.model=runner.parse(spec())
        self.d.source=None
        self.d.return_wait_ms=2000
        self.d.wait_for_return=lambda seconds:self.d.pause(.01)
        self.d.journal=progress.Journal(str(self.path),self.target,self.d)
        self.args=dict(receipt_key=self.d.journal.key.hex(),checkpoint=str(self.path))

    def go(self):
        return self.d.run(self.d.model)

    def check(self):
        with patch.object(runner,'bind',return_value=self.d):
            return progress.query(self.args|dict(inspect=self.request),self.win)

    def test_default_is_stateless_and_read_only_proposal_does_not_create_files(self):
        d=Surface()
        self.assertTrue(d.run()['verified'])
        self.assertFalse(self.path.exists())
        with patch.object(runner,'bind',return_value=self.d):
            offer,meta=runner.plan(self.win,spec()|dict(checkpoint=str(self.path)))
            self.assertEqual(len(meta['receipt_key']),64)
            self.assertNotEqual(meta['receipt_key'],meta['plan_id'])
            self.assertEqual(meta['receipt_key'],offer[1].journal.key.hex())
            self.assertFalse(list(self.home.iterdir()))
            with self.assertRaises(ValueError):
                runner.run(self.win,dict(plan_id=meta['receipt_key']),offer)
        self.assertFalse(self.path.exists())

    def test_receipt_already_done_cannot_be_used_as_a_plan(self):
        with patch.object(runner,'bind',return_value=self.d):
            self.d.screen=view('on','on')|dict(done=control('shown',role='text'))
            offer,meta=runner.plan(self.win,spec()|dict(checkpoint=str(self.path)))
        self.assertIsNone(offer)
        self.assertNotIn('receipt_key',meta)
        self.assertFalse(self.path.exists())

    def test_final_read_does_not_require_a_window_or_restore_any_authority(self):
        value=self.go()
        self.assertEqual(value['checkpoint']['writes'],11)
        self.assertTrue(value['checkpoint']['available'])
        before=self.path.stat()
        text=self.path.read_text()
        for word in ('ApprovedFixture','SENSITIVE','word','672239','WindowType','use_a',
                     'checkbox','steps','point','preview','TestTitleHash',self.args['receipt_key']):
            self.assertNotIn(word,text)
        s=Session()
        self.addCleanup(s.close)
        s.desktop_pending='invalidate'
        s.scanned='invalidate'
        with patch.object(runner.native,'Desktop',side_effect=AssertionError('no Windows')):
            result=s.call('desktop_progress',self.args)
        self.assertIsNone(s.desktop_pending)
        self.assertIsNone(s.scanned)
        self.assertIsNone(s.win)
        self.assertTrue(result['read_only'] and result['completed_at_record'])
        self.assertFalse(result['screen_checked'] or result['replay_permitted'])
        self.assertEqual(result['confirmed_steps'],[1,2,3])
        self.assertEqual(self.path.stat().st_mtime_ns,before.st_mtime_ns)
        self.assertEqual(self.path.read_text(),text)
        self.assertEqual(self.check()['decision'],'goal_observed')
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):
            s.call('desktop_run',{'plan_id':self.args['receipt_key']})
        self.assertTrue(next(row for row in TOOLS if row['name']=='desktop_progress')['annotations']['readOnlyHint'])

    def test_ambiguous_write_ahead_never_becomes_an_instruction_to_repeat(self):
        for sent in (False,True):
            with self.subTest(sent=sent),tempfile.TemporaryDirectory() as folder:
                self.d.screen=view()
                self.d.clicks=[]
                dst=str(Path(folder)/progress.FILE)
                self.d.journal=progress.Journal(dst,self.target,self.d)
                self.args=dict(checkpoint=dst,receipt_key=self.d.journal.key.hex())
                def crash(op):
                    if sent:Surface.dispatch(self.d,op)
                    raise Lost
                self.d.dispatch=crash
                with self.assertRaises(Lost):self.go()
                recorded=progress.query(self.args)
                self.assertEqual((recorded['pending_step'],recorded['pending_delivery']),(1,'unknown'))
                self.assertTrue(recorded['needs_recheck'])
                review=self.check()
                self.assertEqual(review['pending_effect_observed'],sent)
                self.assertEqual(review['decision'],'remaining' if sent else 'unresolved')
                self.assertEqual(review['remaining_candidates'],[2,3] if sent else None)
                self.assertNotIn('plan_id',review)
                self.assertEqual(self.d.clicks,['a'] if sent else [])

    def test_lost_after_dispatch_but_before_the_first_observation(self):
        with patch.object(runner,'confirm',side_effect=Lost),self.assertRaises(Lost):self.go()
        data=self.check()
        self.assertEqual(data['pending_delivery'],'sent')
        self.assertTrue(data['pending_effect_observed'])
        self.assertEqual(data['confirmed_steps'],[])
        self.assertEqual(data['remaining_candidates'],[2,3])
        self.assertEqual(self.d.clicks,['a'])

    def test_completed_receipt_is_historical_and_does_not_claim_current_success(self):
        self.assertTrue(self.go()['verified'])
        self.d.screen=view()
        receipt=self.check()
        self.assertTrue(receipt['completed_at_record'])
        self.assertFalse(receipt['goal_observed'])
        self.assertEqual(receipt['decision'],'goal_changed')
        self.assertIsNone(receipt['remaining_candidates'])
        self.assertTrue(receipt['needs_recheck'])

    def test_stopped_receipt_cannot_open_a_window_or_resume_input(self):
        self.d.dispatch=Mock(side_effect=ValueError('ESC_STOPPED'))
        r=self.go()
        self.assertEqual(r['reason'],'ESC_STOPPED')
        self.assertEqual(progress.query(self.args)['recorded_state'],'stopped')
        with patch.object(runner,'bind') as bind,self.assertRaisesRegex(ValueError,'STOPPED_RECORD_ONLY'):
            progress.query(self.args|dict(inspect=spec()),self.win)
        bind.assert_not_called()
        self.assertFalse(self.d.clicks)

    def test_existing_file_or_record_replaced_before_a_click_stops_safely(self):
        self.path.write_bytes(b"existing")
        with self.assertRaisesRegex(ValueError,'DESTINATION_EXISTS'):
            progress.Journal(str(self.path),self.target,self.d)
        self.assertEqual(self.go()['reason'],'DESKTOP_RECORD_UNAVAILABLE')
        self.assertEqual(self.path.read_bytes(),b"existing")
        self.assertFalse(self.d.clicks)

    def test_external_change_before_dispatch_never_allows_the_click(self):
        self.d.before=lambda:self.path.write_bytes(b'external')
        r=self.go()
        self.assertEqual(r['reason'],'DESKTOP_RECORD_UNAVAILABLE')
        self.assertFalse(self.d.clicks)
        self.assertFalse(r['checkpoint']['available'])
        self.assertEqual(self.path.read_bytes(),b'external')

    def test_write_failure_after_dispatch_prevents_further_input(self):
        original=self.d.journal.record.put
        def bounded(payload,guard):
            if self.d.clicks:raise OSError()
            original(payload,guard)
        self.d.journal.record.put=bounded
        result=self.go()
        self.assertFalse(result['verified'])
        self.assertTrue(result['needs_recheck'])
        self.assertEqual(self.d.clicks,['a'])
        self.assertEqual(progress.query(self.args)['pending_delivery'],'unknown')

    def test_corrupt_or_different_records_never_reach_screen_checks(self):
        self.go()
        text=self.path.read_bytes()
        for bad in [text+b'\n',text.replace(b'verified',b'active'),b'[]',b'{'*4096,b' ',text[:90],
                    b'{"data":1,"data":2}',text.replace(b'[1,2,3]',b'[1,1,3]')]:
            self.path.write_bytes(bad)
            with self.assertRaisesRegex(ValueError,'DESKTOP_RECORD_UNVERIFIED'):self.check()
        self.path.write_bytes(text)
        with self.assertRaisesRegex(ValueError,'DESKTOP_RECORD_UNVERIFIED'):
            progress.query(self.args|dict(receipt_key='1'*64))
        with self.assertRaisesRegex(ValueError,'CHECK_DESKTOP_PROGRESS'):
            progress.query(self.args|dict(receipt_key='1'*32))
        with self.assertRaisesRegex(ValueError,'CHECK_DESKTOP_PROGRESS'):
            progress.query(self.args|dict(retry=True))

    def test_record_requires_exact_path_and_explicit_goal(self):
        for raw in ('desktop-state.json',str(self.home/'a.json'),False,30,None):
            with self.assertRaisesRegex(ValueError,'DESKTOP_RECORD_PATH'):
                runner.parse(spec()|dict(checkpoint=raw))
        request=spec()
        request.pop('goal')
        with self.assertRaisesRegex(ValueError,'GOAL_REQUIRED'):
            runner.parse(request|dict(checkpoint=str(self.path)))

    def test_a_live_recheck_requires_the_original_scope_and_process(self):
        self.go()
        for request in (spec()|dict(max_steps=7),spec()|dict(document='Other.docx'),spec()|dict(settle_ms=1500),
                        spec()|dict(goal={'a':'on'})):
            with patch.object(runner,'bind') as bind,self.assertRaisesRegex(ValueError,'DESKTOP_SCOPE_CHANGED'):
                progress.query(self.args|dict(inspect=request),self.win)
            bind.assert_not_called()
        before=self.d.reads
        self.d.identity=(672239,127884,443,'word','WindowType','TestTitleHash',())
        with self.assertRaisesRegex(ValueError,'TARGET_CHANGED'):self.check()
        self.assertEqual(before,self.d.reads)

    def test_record_drift_during_read_is_caught(self):
        self.go()
        original=self.d.read
        def edit(*,full):
            self.path.write_bytes(b'replaced')
            return original(full=full)
        self.d.read=edit
        with self.assertRaisesRegex(ValueError,'DESKTOP_RECORD_UNVERIFIED'):self.check()

    def test_no_live_result_if_controls_changed_during_observation(self):
        self.go()
        self.d.read=Mock(side_effect=[view(),view('on')])
        with self.assertRaisesRegex(ValueError,'SCENE_CHANGED'):self.check()

    def test_reversed_progress_does_not_offer_an_already_verified_click(self):
        self.d.journal.save([{'action':'use_a','delivery':'sent','verified':True}])
        r=self.check()
        self.assertEqual(r['confirmed_steps'],[1])
        self.assertEqual(r['decision'],'no_route')
        self.assertIsNone(r['remaining_candidates'])
        self.assertFalse(self.d.clicks)

    def test_live_query_cannot_request_a_preview_or_widen_the_search(self):
        self.go()
        for key in ('preview','use_scan','timing','checkpoint'):
            with self.assertRaisesRegex(ValueError,'CHECK_DESKTOP_INSPECTION'):
                progress.query(self.args|dict(inspect=spec()|{key:True}),self.win)
        other=spec()
        other['selectors'][0]['within']=[0,0,100,100]
        with self.assertRaisesRegex(ValueError,'DESKTOP_SCOPE_CHANGED'):
            progress.query(self.args|dict(inspect=other),self.win)

    def test_race_before_input_clears_the_pending_event_and_replans(self):
        actual=self.d.dispatch
        def raced(name):
            self.d.dispatch=actual
            self.d.delivery='not_sent'
            self.d.screen=view('on')
            raise ValueError('FOREGROUND_CHANGED')
        self.d.dispatch=raced
        r=self.go()
        self.assertTrue(r['verified'])
        self.assertEqual(self.d.clicks,['b','summary'])
        self.assertEqual(progress.query(self.args)['confirmed_steps'],[2,3])


if __name__=='__main__':unittest.main()

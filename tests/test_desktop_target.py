"""No application launches. Test one reviewed local target and no transferable input authority."""
from contextlib import nullcontext
from pathlib import Path
import sys,tempfile,unittest
from unittest.mock import patch
from zipfile import ZipFile
BASE=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'windows/scripts'),str(BASE/'scripts')]
import desktop_target as t
from jarvis_mcp import Session,TOOLS


class Desktop:
    control=None
    def __init__(self):
        self.active_id=90
        self.marker=(21,43,100)
        self.tick=123
    def exclusive(self):return nullcontext()
    def tick64(self):return self.tick
    def observation_ready(self):return True
    def active(self):return self.active_id
    def activity(self):return self.marker


class Acquire(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(patch.stopall)
        self.path=Path(temp.name)/'Review.docx'
        self.word()
        self.opts=dict(app='word',file=str(self.path),intent='open')
        self.activate=self.opts|dict(intent='focus',hwnd=42)
        self.d=Desktop()
        self.pin=t.Target(42,433,389,'WINWORD.EXE','OpusApp','digest')
        self.find=patch.object(t,'lookup',return_value=None).start()
        self.installed=patch.object(t,'installed_editor',return_value=Path('fixture')).start()
        self.verify=patch.object(t,'verified',return_value='confirmed').start()
        self.show=patch.object(t,'focus',side_effect=self.move).start()
        self.launch=patch.object(t.Request,'launch',side_effect=self.open_once,autospec=True).start()
        self.new=patch.object(t.Request,'find_opened',return_value=self.pin).start()
        patch.object(t.native,'indicate').start()

    def word(self,*,suffix='',macro=False):
        with ZipFile(self.path,'w') as archive:
            archive.writestr('[Content_Types].xml','<Types/>')
            archive.writestr('word/document.xml','<main>'+suffix+'</main>')
            if macro:archive.writestr('word/vbaProject.bin',b'disallowed')

    def open_once(self,job,program):
        job.attempted=True
        self.find.return_value=self.pin

    def move(self,win,plan):
        self.assertEqual(plan,dict(app='word',document='Review.docx',hwnd=42))
        win.active_id=42

    def run_once(self,grant):
        return t.acquire(self.d,{'plan_id':grant[0]},grant)

    def test_launch_and_focus_do_not_issue_any_input_ticket(self):
        grant,meta=t.plan(self.d,self.opts)
        self.assertTrue(meta['read_only'] and meta['will_open'])
        self.launch.assert_not_called()
        self.show.assert_not_called()
        r=self.run_once(grant)
        self.assertTrue(r['verified'] and r['opened'] and r['file_verified'])
        self.assertFalse(r['input_ready'] or r['automatic_retry'])
        self.assertFalse({'ticket','plan_id','image','file','document'}&r.keys())
        self.assertEqual(self.launch.call_count,1)
        self.assertEqual(self.show.call_count,1)

    def test_existing_foreground_is_verified_without_an_action(self):
        self.find.return_value=self.pin
        self.d.active_id=42
        for req in (self.opts,self.activate):
            grant,report=t.plan(self.d,req)
            self.assertIsNone(grant)
            self.assertTrue(report['already_met'] and report['file_verified'])
        self.launch.assert_not_called()
        self.show.assert_not_called()

    def test_title_only_match_does_not_auto_activate_or_reopen(self):
        self.find.return_value=self.pin
        grant,r=t.plan(self.d,self.opts)
        self.assertIsNone(grant)
        self.assertEqual((r['status'],r['hwnd']),('existing_window',42))
        self.assertFalse(r['file_verified'] or r['verified'])
        self.verify.assert_not_called()
        self.launch.assert_not_called()
        self.show.assert_not_called()

    def test_focus_does_not_start_an_application(self):
        self.find.return_value=self.pin
        grant,meta=t.plan(self.d,self.activate)
        self.assertFalse(meta['will_open'])
        r=self.run_once(grant)
        self.assertTrue(r['verified'] and r['focus_requested'])
        self.assertFalse(r['launch_attempted'])
        self.launch.assert_not_called()

    def test_background_identifier_uses_only_the_exact_visible_match(self):
        from test_targets import Candidate
        from hashlib import sha256
        w=Candidate('word')
        w.active_id=311
        spec=w.plan()
        with patch.object(t,'created',return_value=123),patch.object(t.native,'named_target',
                 side_effect=AssertionError('foreground check before activation')):
            # Verify the exact title match independently of activation.
            captured,details=t.native.locate(w,dict(op='locate',**spec),with_identity=True)
            self.assertFalse(captured['foreground'] or captured['input_ready'] or captured['captured'])
            self.assertEqual(details[3],sha256(w.caption(21).encode('utf8')).hexdigest())
            self.assertNotIn('digest',captured)
            self.assertNotIn('pid',captured)
            self.assertEqual(t.native.locate(w,dict(op='locate',**spec)),captured)

    def test_provider_returning_an_error_after_activation_is_not_invoked_again(self):
        self.find.return_value=self.pin
        def moved(win,p):
            self.move(win,p)
            raise ValueError('FOREGROUND_CHANGED')
        self.show.side_effect=moved
        result=self.run_once(t.plan(self.d,self.activate)[0])
        self.assertTrue(result['verified'])
        self.show.assert_called_once()

    def test_access_denied_is_final_even_if_window_switched(self):
        self.find.return_value=self.pin
        def denied(win,p):
            self.move(win,p)
            raise ValueError('ACCESS_DENIED')
        self.show.side_effect=denied
        r=self.run_once(t.plan(self.d,self.activate)[0])
        self.assertEqual(r['reason'],'ACCESS_DENIED')
        self.assertFalse(r['verified'] or r['input_ready'])
        self.verify.assert_not_called()
        self.show.assert_called_once()

    def test_no_app_if_the_document_or_corresponding_window_changed(self):
        grant,_=t.plan(self.d,self.opts)
        self.word(suffix='changed')
        self.assertEqual(self.run_once(grant)['reason'],'INPUT_CHANGED')
        grant,_=t.plan(self.d,self.opts)
        self.find.return_value=self.pin
        self.assertEqual(self.run_once(grant)['reason'],'TARGET_CHANGED')
        self.launch.assert_not_called()
        self.show.assert_not_called()

    def test_user_intervention_and_expiry_before_execution(self):
        grant,_=t.plan(self.d,self.opts)
        self.d.tick+=46000
        self.assertEqual(self.run_once(grant)['reason'],'EXPIRED')
        grant,_=t.plan(self.d,self.opts)
        self.d.observation_ready=lambda:False
        self.assertEqual(self.run_once(grant)['reason'],'USER_ACTIVE')
        self.launch.assert_not_called()

    def test_mismatched_document_never_claims_verification(self):
        self.verify.side_effect=ValueError('OFFICE_DOCUMENT_CHANGED')
        r=self.run_once(t.plan(self.d,self.opts)[0])
        self.assertFalse(r['verified'])
        self.assertTrue(r['needs_recheck'])
        self.assertEqual(r['reason'],'OFFICE_DOCUMENT_CHANGED')
        self.launch.assert_called_once()

    def test_same_title_in_a_replacement_process_cannot_be_focused(self):
        self.find.return_value=self.pin
        grant,_=t.plan(self.d,self.activate)
        self.find.return_value=t.Target(42,433,400,'WINWORD.EXE','OpusApp','digest')
        self.assertEqual(self.run_once(grant)['reason'],'TARGET_CHANGED')
        self.show.assert_not_called()

    def test_no_launchers_or_unsafe_documents(self):
        for values in [dict(app='notepad'),dict(app='excel'),dict(intent='run'),dict(file='file.docx'),
                       dict(file='https://example.invalid/test.docx'),dict(file='a.txt'),dict(hwnd=1),
                       dict(open=True),dict(intent='focus'),dict(intent='focus',hwnd=True),dict(command='runner')]:
            with self.assertRaises(ValueError):t.plan(self.d,self.opts|values)
        self.word(macro=True)
        with self.assertRaisesRegex(ValueError,'ACTIVE_CONTENT_UNSUPPORTED'):t.plan(self.d,self.opts)
        self.launch.assert_not_called()

    def test_token_is_consumed_once_and_cannot_be_used_for_mouse_input(self):
        s=Session(self.d)
        self.addCleanup(s.close)
        r=s.call('desktop_target',self.opts)
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):s.call('desktop_run',dict(plan_id=r['plan_id']))
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):s.call('desktop_acquire',dict(plan_id=r['plan_id']))
        r=s.call('desktop_target',self.opts)
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):
            s.call('desktop_acquire',dict(plan_id=r['plan_id'],file='other'))
        self.launch.assert_not_called()
        r=s.call('desktop_target',self.opts)
        self.assertTrue(s.call('desktop_acquire',dict(plan_id=r['plan_id']))['verified'])
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):s.call('desktop_acquire',dict(plan_id=r['plan_id']))
        self.launch.assert_called_once()
        hints={row['name']:row['annotations']['readOnlyHint'] for row in TOOLS}
        self.assertTrue(hints['desktop_target'])
        self.assertFalse(hints['desktop_acquire'])

    def test_no_reuse_even_if_an_internal_caller_retains_the_grant(self):
        grant,_=t.plan(self.d,self.opts)
        self.assertTrue(self.run_once(grant)['verified'])
        self.find.return_value=None
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):self.run_once(grant)
        self.launch.assert_called_once()

    def test_missing_read_access_does_not_try_the_application(self):
        with patch.object(t,'checked_path',side_effect=PermissionError('private name')),\
             self.assertRaisesRegex(ValueError,'^DOCUMENT_ACCESS_DENIED$'):
            t.plan(self.d,self.opts)
        self.path.unlink()
        with self.assertRaisesRegex(ValueError,'^DOCUMENT_NOT_FOUND$'):
            t.plan(self.d,self.opts)
        self.launch.assert_not_called()

    def test_capture_token_and_target_id_are_never_interchangeable(self):
        session=Session(self.d)
        self.addCleanup(session.close)
        start=session.call('desktop_target',self.opts)
        session.call('health',{})
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):
            session.call('desktop_acquire',dict(plan_id=start['plan_id']))
        start=session.call('desktop_target',self.opts)
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):
            session.call('desktop_acquire',dict(plan_id='0'*32))
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):
            session.call('desktop_acquire',dict(plan_id=start['plan_id']))
        self.launch.assert_not_called()

    def test_automatic_foreground_return_is_only_verified(self):
        self.find.return_value=self.pin
        grant,_=t.plan(self.d,self.activate)
        self.d.active_id=42
        readiness=iter([False,True])
        self.d.observation_ready=lambda:next(readiness)
        result=self.run_once(grant)
        self.assertTrue(result['verified'] and result['returned_during_review'])
        self.assertFalse(result['input_ready'] or result['focus_requested'] or result['launch_attempted'])
        self.verify.assert_called_once()
        self.show.assert_not_called()
        self.launch.assert_not_called()

    def test_passive_recheck_never_resumes_after_escape_or_access_denial(self):
        self.find.return_value=self.pin
        for cause in ('ESC_STOPPED','REQUEST_CANCELLED','ACCESS_DENIED','DOCUMENT_ACCESS_DENIED',
                      'OFFICE_DOCUMENT_CHANGED','TARGET_CHANGED','EXPIRED'):
            grant,_=t.plan(self.d,self.activate)
            with patch.object(grant[1],'perform',side_effect=ValueError(cause)):
                self.assertEqual(self.run_once(grant)['reason'],cause)
        self.verify.assert_not_called()
        self.show.assert_not_called()

    def test_no_activation_when_input_occurs_and_the_target_stays_behind(self):
        self.find.return_value=self.pin
        grant,_=t.plan(self.d,self.activate)
        self.d.observation_ready=lambda:False
        with patch.object(t.time,'monotonic',side_effect=[0,.1,1.7]),patch.object(t.time,'sleep'):
            report=self.run_once(grant)
        self.assertEqual(report['reason'],'USER_ACTIVE')
        self.show.assert_not_called()
        self.launch.assert_not_called()

    def test_ambiguous_title_and_other_foreground_do_not_trigger_another_attempt(self):
        self.find.side_effect=ValueError('AMBIGUOUS_TARGET')
        with self.assertRaisesRegex(ValueError,'AMBIGUOUS_TARGET'):t.plan(self.d,self.opts)
        self.find.side_effect=None
        self.find.return_value=self.pin
        grant,_=t.plan(self.d,self.activate)
        def moved(win,plan):
            win.active_id=711
            raise ValueError('FOREGROUND_CHANGED')
        self.show.side_effect=moved
        with patch.object(t.time,'monotonic',side_effect=[0,.1,.2,3.5]),patch.object(t.time,'sleep'):
            record=self.run_once(grant)
        self.assertTrue(record['needs_recheck'])
        self.assertEqual(record['reason'],'FOREGROUND_CHANGED')
        self.show.assert_called_once()
        self.launch.assert_not_called()


if __name__=='__main__':unittest.main()

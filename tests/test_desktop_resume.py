"""One-use continuation of explicit selections. All screen and input adapters here are in memory."""
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil,sys,unittest
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_control_via import Tabs,request,visible
from test_desktop_control import selector,rule
from test_desktop_progress import spec
from test_desktop_control import runner
import desktop_progress as progress
import desktop_resume as recovery


class Resume(unittest.TestCase):
    def setUp(self):
        root=TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.folder=Path(root.name)
        self.path=self.folder/progress.FILE
        self.next=self.folder/progress.RESUME
        self.original=Tabs()
        self.scope=request()
        self.scope['return_wait_ms']=1800
        recovery.arm(self.original,str(self.path),self.original.target,None)
        self.source=dict(checkpoint=str(self.path),receipt_key=self.original.journal.key.hex())
        self.intent=self.scope|dict(resume_from=self.source)
        self.d=Tabs()
        self.d.screen=visible('insert')
        self.held=patch.object(recovery,'hold',side_effect=lambda *_:nullcontext()).start()
        self.addCleanup(patch.stopall)

    def write(self,phase='active',delivery='sent',confirmed=True):
        self.original.journal.reached=int(confirmed)
        self.original.journal.save([dict(action='use_insert',verified=confirmed,delivery=delivery)],phase)

    def plan(self,request=None):
        with patch.object(runner,'bind',return_value=self.d):
            return runner.plan(self.d.win,self.intent if request is None else request)

    def dispatch(self,token,grant):
        return runner.run(self.d.win,dict(plan_id=token),grant)

    def test_remaining_step_has_a_new_token_and_separate_receipt(self):
        self.write()
        evidence=self.path.read_bytes()
        grant,meta=self.plan()
        self.assertFalse(self.next.exists())
        self.assertEqual(meta['allowed_actions'],['use_home'])
        self.assertEqual(meta['action_order'],['use_insert','use_home'])
        self.assertEqual(meta['predicted'],['use_home'])
        self.assertEqual(meta['continuation']['excluded_steps'],[1])
        self.assertNotEqual(meta['receipt_key'],self.source['receipt_key'])
        result=self.dispatch(meta['plan_id'],grant)
        self.assertEqual(self.d.clicks,['home'])
        self.assertTrue(result['verified'])
        self.assertEqual(result['clicks'],1)
        self.assertEqual(result['observed_via'],[dict(id='visit_insert',inherited=True,after_clicks=None)])
        self.assertEqual(evidence,self.path.read_bytes())
        current=dict(checkpoint=str(self.next),receipt_key=meta['receipt_key'])
        value=progress.query(current)
        self.assertEqual(value['confirmed_steps'],[2])
        self.assertEqual(value['excluded_steps'],[1])
        self.assertTrue(value['continuation_record'] and value['completed_at_record'])
        self.assertFalse(value['recovery_opt_in'])
        with self.assertRaisesRegex(ValueError,'RECOVERY_USED'):self.plan()
        with self.assertRaisesRegex(ValueError,'RECORD_NOT_RESUMABLE'):
            self.plan(self.scope|dict(resume_from=current))

    def test_uncertain_action_is_only_consumed_if_the_effect_is_visible(self):
        self.write(delivery='unknown',confirmed=False)
        self.d.screen=visible('home')
        with self.assertRaisesRegex(ValueError,'PREVIOUS_EFFECT_UNCONFIRMED'):self.plan()
        self.d.screen=visible('insert')
        grant,meta=self.plan()
        self.assertEqual(meta['continuation']['prior_pending'],1)
        self.assertEqual(meta['allowed_actions'],['use_home'])
        out=self.dispatch(meta['plan_id'],grant)
        self.assertTrue(out['verified'])
        self.assertEqual(out['observed_via'],[dict(id='visit_insert',after_clicks=0)])
        self.assertEqual(self.d.clicks,['home'])
        current=progress.query(dict(checkpoint=str(self.next),receipt_key=meta['receipt_key']))
        self.assertEqual(current['confirmed_steps'],[2])
        self.assertEqual(current['prior_pending'],1)

    def test_first_observation_is_not_previous_progress(self):
        self.original.journal.save([])
        with self.assertRaisesRegex(ValueError,'NO_OBSERVED_PROGRESS'):self.plan()
        self.assertFalse(self.d.clicks or self.next.exists())

    def test_changed_or_unknown_earlier_effect_blocks_the_plan(self):
        self.write()
        for current in [visible('home'),visible('review'),{},dict(home=visible('insert')['home'])]:
            self.d.screen=current
            with self.assertRaisesRegex(ValueError,'PREVIOUS_EFFECT_UNCONFIRMED'):self.plan()
            self.assertFalse(self.d.clicks or self.next.exists())

    def test_stopped_cancelled_and_finished_do_not_enable_recovery(self):
        for state in ('stopped','verified'):
            self.write(phase=state)
            with self.assertRaisesRegex(ValueError,'RECORD_NOT_RESUMABLE'):self.plan()
        self.assertFalse(self.d.clicks or self.next.exists())

    def test_concurrent_controller_stops_before_a_screen_read_or_a_click(self):
        self.write()
        self.held.side_effect=ValueError('CONTROLLER_BUSY')
        with self.assertRaisesRegex(ValueError,'CONTROLLER_BUSY'):self.plan()
        self.assertEqual(self.d.reads,0)
        self.assertFalse(self.d.clicks or self.next.exists())

    def test_two_plans_cannot_both_execute(self):
        self.write()
        earlier,first=self.plan()
        other=Tabs()
        other.screen=visible('insert')
        self.d=other
        later,second=self.plan()
        self.assertTrue(self.dispatch(second['plan_id'],later)['verified'])
        with self.assertRaisesRegex(ValueError,'RECOVERY_USED'):
            runner.run(earlier[1].win,dict(plan_id=first['plan_id']),earlier)
        self.assertFalse(earlier[1].clicks)
        self.assertEqual(other.clicks,['home'])

    def test_changed_file_or_new_manual_owner_during_review_rejects_execution(self):
        self.write()
        grant,meta=self.plan()
        self.path.write_bytes(b'invalid')
        with self.assertRaisesRegex(ValueError,'DESKTOP_RECORD_UNVERIFIED'):
            self.dispatch(meta['plan_id'],grant)
        self.assertFalse(self.d.clicks or self.next.exists())

    def test_existing_resume_file_is_not_overwritten(self):
        self.write()
        grant,meta=self.plan()
        self.next.write_bytes(b'not ours')
        with self.assertRaisesRegex(ValueError,'RECOVERY_USED'):
            self.dispatch(meta['plan_id'],grant)
        self.assertFalse(self.d.clicks)
        self.assertEqual(self.next.read_bytes(),b'not ours')

    def test_changed_screen_after_review_stops_without_a_sidecar(self):
        self.write()
        grant,meta=self.plan()
        self.d.screen=visible('home')
        with self.assertRaisesRegex(ValueError,'SCENE_CHANGED'):self.dispatch(meta['plan_id'],grant)
        self.assertFalse(self.d.clicks or self.next.exists())

    def test_process_replacement_cannot_use_a_same_looking_document(self):
        self.write()
        self.d.identity=('new process',)
        with self.assertRaisesRegex(ValueError,'TARGET_CHANGED'):self.plan()
        self.assertFalse(self.d.clicks or self.next.exists())

    def test_copied_checkpoint_and_policy_changes_are_rejected(self):
        self.write()
        other=self.folder/'other'
        other.mkdir()
        relocated=other/progress.FILE
        shutil.copyfile(self.path,relocated)
        with self.assertRaisesRegex(ValueError,'DESKTOP_RECORD_CHANGED'):
            self.plan(self.scope|dict(resume_from=self.source|dict(checkpoint=str(relocated))))
        with self.assertRaisesRegex(ValueError,'DESKTOP_RECORD_CHANGED'):
            self.plan(self.intent|dict(return_wait_ms=500))
        for item in [dict(document='Other.docx'),dict(max_steps=4),dict(goal={'home':'selected'})]:
            with self.assertRaisesRegex(ValueError,'DESKTOP_SCOPE_CHANGED'):self.plan(self.intent|item)

    def test_earlier_plain_checkpoint_does_not_grant_continuation(self):
        d=self.original
        d.journal=progress.Journal(str(self.path),d.target,d)
        self.source['receipt_key']=d.journal.key.hex()
        self.write()
        with self.assertRaisesRegex(ValueError,'RECORD_NOT_RESUMABLE'):self.plan()

    def test_old_record_read_only_even_without_the_companion(self):
        self.write()
        s=progress.query(self.source)
        self.assertTrue(s['read_only'] and s['recovery_opt_in'])
        self.assertFalse(s['replay_permitted'] or self.next.exists())
        with self.assertRaisesRegex(ValueError,'CHECK_DESKTOP_INSPECTION'):
            progress.query(self.source|dict(inspect=self.intent),self.d.win)

    def test_no_general_buttons_or_stale_images(self):
        approved=dict(recover_once=True,checkpoint=str(self.path))
        runner.parse(self.scope|approved)
        for req in [spec()|approved,self.scope|dict(recover_once=True),
                    self.scope|approved|dict(use_scan=True),self.scope|approved|dict(recover_once=1),
                    self.intent|dict(recover_once=False),self.intent|dict(checkpoint=str(self.path)),
                    self.scope|dict(resume_from={}),self.scope|approved|dict(actions=None)]:
            with self.assertRaises(ValueError):runner.parse(req)
        req=self.scope|approved
        req['via'][0]['preview_controls']=['insert']
        with self.assertRaisesRegex(ValueError,'RECOVERY_NEEDS_EXPLICIT_SELECTIONS'):runner.parse(req)

    def test_inactive_lease_is_freed_but_taken_lease_is_never_released_by_us(self):
        patch.stopall()
        w=Mock()
        w.control=None
        w.mutex.return_value=16
        with patch.object(recovery.c,'set_last_error',create=True),patch.object(recovery.c,'get_last_error',create=True) as code:
            code.return_value=183
            with self.assertRaisesRegex(ValueError,'CONTROLLER_BUSY'),recovery.hold(w,'unit'):pass
            w.release.assert_not_called()
            w.close.assert_called_once_with(16)
            code.return_value=0
            with self.assertRaisesRegex(ValueError,'STOP'),recovery.hold(w,'unit'):raise ValueError('STOP')
            w.release.assert_called_once_with(16)
            self.assertEqual(w.close.call_count,2)


if __name__=='__main__':unittest.main()

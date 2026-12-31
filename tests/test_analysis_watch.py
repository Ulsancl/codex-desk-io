"""No desktop or external worker. Exercise the parent gates and the exact delivery protocol."""
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import sys
import unittest
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_workflow as flow
import analysis_watch as watch
import analysis_delivery as delivery
from batch_records import digest
from run_state import Progress
import research


class Envelope(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        self.message=dict(paths={k:str(self.folder/k) for k in watch.FIELDS},timeout=65,timing=True)
        self.args=watch.options(self.message)
        self.out=Path(self.args.out)
        self.out.mkdir()
        self.source=b'authorized test'
        self.input=self.out/delivery.INTENT
        self.input.write_bytes(self.source)
        self.event=Event()
        self.check=Mock()

    def point(self,phase='input'):
        return dict(phase=phase,pid=41,scope=digest(self.source))

    def test_private_request_cannot_select_browser_or_approve_an_action(self):
        r=watch.options(self.message)
        self.assertEqual(r.mode,'analyze')
        self.assertTrue(r.headless)
        self.assertIsNone(r.reviewed)
        for edit in [dict(mode='collect'),dict(command='x'),dict(retry=True),
                     dict(paths=dict(self.message['paths'],request='relative')),
                     dict(paths=dict(self.message['paths'],apps=['word'])),
                     dict(timing=1),dict(timeout=1),dict(timeout=True)]:
            with self.subTest(edit=edit),self.assertRaisesRegex(ValueError,'INVALID_WORKER_MESSAGE'):
                watch.options(self.message|edit)

    def test_order_and_same_controller_are_required(self):
        bad=[(self.point('partial'),9),(self.point(),9),(self.point('payload')|dict(pid=4),9),
             (self.point('payload'),3),(self.point('payload')|dict(pid=True),9),
             (self.point('payload')|dict(scope='0'*64),9),(self.point('payload')|dict(other=True),9)]
        for data,pid in bad:
            points=watch.Points(self.out,Progress(6),self.check)
            points.accept(self.point(),9)
            with self.assertRaises(ValueError):points.accept(data,pid)

    def test_parent_never_recovers_without_any_verified_record(self):
        with patch.object(watch,'launch',return_value=(1,None)),patch('research.run') as run:
            result=watch.supervisor(self.args,self.event,self.check)
        self.assertEqual(result['reason'],'NO_VERIFIED_ANALYSIS_POINT')
        self.assertFalse(result['prepare_recovery']['attempted'])
        run.assert_not_called()

    def supervise(self,outcome,action=None,count=1):
        def invoke(program,request,progress,events,accept):
            self.assertEqual(program,'analysis_watch.py')
            self.assertFalse(events)
            self.assertEqual(watch.options(request).mode,'analyze')
            for point in watch.POINTS[:count]:accept(self.point(point),9)
            if action:action()
            return outcome
        with patch.object(watch,'launch',side_effect=invoke) as launch:
            result=watch.supervisor(self.args,self.event,self.check)
            launch.assert_called_once()
            return result

    def test_cancelled_or_replaced_record_cannot_resume(self):
        with patch('research.run') as run:
            result=self.supervise((1,None),self.event.set)
            self.assertEqual(result['reason'],'REQUEST_CANCELLED')
            self.event.clear()
            result=self.supervise((1,None),lambda:self.input.write_bytes(b'changed'))
            self.assertEqual(result['reason'],'ANALYSIS_SCOPE_CHANGED')
        run.assert_not_called()

    def test_decision_and_interruption_are_not_a_crash(self):
        with patch('research.run') as run:
            for reason in ('ACCESS_DENIED','REQUEST_CANCELLED','TIMEOUT','ESC_STOPPED','FILE_ACCESS_DENIED',
                           'ANALYSIS_DRAFT_CHANGED','MISSING_VERIFIED_OUTPUT'):
                result=self.supervise((2,dict(status='stopped',reason=reason)))
                self.assertEqual(result['reason'],reason)
                self.assertFalse(result['prepare_recovery']['attempted'])
            for status in (0,2,130,0xc000013a,0x40010004):
                result=self.supervise((status,None))
                self.assertEqual(result['reason'],'WORKER_EXIT')
        run.assert_not_called()

    def test_no_retry_on_inconsistent_worker_answer(self):
        with patch('research.run') as run:
            for code,value in [(1,dict(status='verified')),(0,dict(status='stopped')),(0,dict(status='verified')),
                               (True,None),(1,dict(status='unknown')),(0,[])]:
                result=self.supervise((code,value))
                self.assertEqual(result['reason'],'WORKER_RESULT_UNCERTAIN')
        run.assert_not_called()

    def test_one_verified_reentry_at_each_of_six_points(self):
        receipt=b'checked receipt'
        (self.out/delivery.FINAL).write_bytes(receipt)
        def once(args,cancelled):
            self.assertEqual(args.mode,'resume-analysis')
            self.assertTrue(args.headless and not cancelled.is_set())
            self.assertEqual(watch.payload(args)['paths'],self.message['paths'])
            self.assertLessEqual(args.timeout,65)
            return dict(status='verified',receipt=digest(receipt),opens_browser=False,opens_app=False,collected=0)
        for i,phase in enumerate(watch.POINTS,1):
            with self.subTest(stage=phase),patch('research.run',side_effect=once) as run:
                result=self.supervise((1,None),count=i)
                run.assert_called_once()
                info=result['prepare_recovery']
                self.assertEqual(info['last_point'],phase)
                self.assertTrue(info['attempted'] and info['recovered'])

    def test_failed_reentry_is_terminal(self):
        with patch('research.run',return_value=dict(status='stopped',reason='ANALYSIS_SCOPE_CHANGED')) as run:
            result=self.supervise((1,None))
        run.assert_called_once()
        self.assertEqual(result['reason'],'ANALYSIS_SCOPE_CHANGED')
        info=result['prepare_recovery']
        self.assertTrue(info['attempted'])
        self.assertFalse(info['recovered'])

    def test_worker_success_requires_correct_file_and_no_new_collection(self):
        (self.out/delivery.FINAL).write_bytes(b'correct')
        ans=dict(status='verified',receipt=digest(b'correct'),opens_browser=False,opens_app=False,collected=0)
        for edit in [dict(receipt=digest(b'wrong')),dict(opens_browser=True),dict(collected=1),dict(opens_app=True)]:
            result=self.supervise((0,ans|edit),count=6)
            self.assertEqual(result['reason'],'ANALYSIS_CHANGED')

    def test_online_operation_never_spawns_an_analysis_child(self):
        with patch.object(watch,'launch') as call:
            for edit in [dict(mode='resume-analysis'),dict(mode='resume'),dict(mode='collect'),
                         dict(questions=None),dict(capture=None),dict(reviewed='e'*64)]:
                changed=SimpleNamespace(**(vars(self.args)|edit))
                with self.assertRaisesRegex(ValueError,'OFFLINE_ANALYSIS_REQUIRED'):
                    watch.supervisor(changed,self.event,self.check)
            call.assert_not_called()


class StudyContract(unittest.TestCase):
    def setUp(self):
        w=flow.Workflow()
        self.addCleanup(w.doCleanups)
        w.setUp()
        self.w=w

    def test_opt_in_is_boolean_and_for_offline_preparation_only(self):
        w=self.w
        w.live()
        with self.assertRaisesRegex(ValueError,'OFFLINE_ANALYSIS_REQUIRED'):w.call('plan',recover_prepare_once=True)
        for k in ('yes',1,[],None):
            with self.assertRaisesRegex(ValueError,'OFFLINE_ANALYSIS_REQUIRED'):w.call('plan',recover_prepare_once=k)
        self.assertFalse(w.writer.called or w.root.exists() or w.case.reader.called)

    def test_review_cannot_add_or_remove_supervision(self):
        w=self.w
        w.offline()
        default=w.call('plan')
        selected=w.call('plan',recover_prepare_once=True)
        self.assertNotIn('recover_prepare_once',default['options'])
        self.assertNotEqual(default['reviewed'],selected['reviewed'])
        for value,scope in [(True,default),(False,selected)]:
            result=w.call('prepare',recover_prepare_once=value,reviewed=scope['reviewed'])
            self.assertEqual(result['reason'],'WORKFLOW_SCOPE_CHANGED')
        self.assertFalse(w.root.exists() or w.writer.called or w.case.reader.called)

    def test_real_delivery_signals_in_order_and_no_supervision_on_recheck(self):
        w=self.w
        w.offline()
        monitor=[]
        def invoke(name,req,progress,events,handler):
            config=watch.options(req)
            def boundary(phase,scope,check):
                monitor.append(phase)
                handler(dict(phase=phase,pid=4,scope=scope),4)
                check()
            config.analysis_boundary=boundary
            return 0,research.run(config)
        opt=dict(recover_prepare_once=True)
        review=w.call('plan',**opt)
        with patch.object(watch,'launch',side_effect=invoke) as launch:
            ready=w.call('prepare',reviewed=review['reviewed'],**opt)
            self.assertEqual(ready['status'],'prepared',ready)
            self.assertEqual(monitor,list(watch.POINTS))
            self.assertFalse(ready['research']['prepare_recovery']['attempted'])
            self.assertEqual(w.call('inspect')['reviewed'],ready['reviewed'])
            self.assertEqual(w.call('resume-prepare',reviewed=review['reviewed'],**opt)['reviewed'],ready['reviewed'])
            self.assertFalse(w.writer.called or w.case.reader.called)
            with self.assertRaisesRegex(ValueError,'READ_ONLY_WORKFLOW'):w.call('inspect',**opt)
            calls=w.fill()
            result=w.call('create',reviewed=ready['reviewed'],**opt)
            self.assertEqual(result['status'],'verified',result)
            self.assertEqual(calls,w.base['apps'])
            self.assertEqual(w.call('verify')['receipt'],result['receipt'])
            launch.assert_called_once()


if __name__=='__main__':unittest.main()

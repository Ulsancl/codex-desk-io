"""Isolated contracts for a coordinated study. No live browser, desktop or input."""
from pathlib import Path
from contextlib import nullcontext
import sys
import threading
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
import test_document_set as sample
import test_research as fixtures
from jarvis_mcp import Session
from local_files import encode,decode
from run_state import Progress,exclusive
import packet,research,workflow,study_templates


class Workflow(unittest.TestCase):
    def setUp(self):
        case=fixtures.Research()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.case=case
        self.root=case.path.parent/'job'
        self.base=dict(request=str(case.path),out=str(self.root),apps=['excel','word','notepad'])
        self.options=dict(recover_app=1,close_copy=True)
        self.source=self.root/'research'/research.STUDY
        self.docs=self.root/'documents'
        self.session=Session()
        self.addCleanup(self.session.close)
        self.enterContext(patch('study_templates._sheet',side_effect=sample.xml_book))
        self.enterContext(patch('study_templates.during_capture',side_effect=lambda check:nullcontext(None)))
        self.enterContext(patch('run_state.Progress.__enter__',lambda p:p))
        self.writer=self.enterContext(patch('packet.batch.execute',side_effect=AssertionError('unexpected input')))

    def offline(self):
        case=self.case
        case.catalog()
        ask=decode(case.question.read_bytes())
        case.question.write_bytes(encode(ask|{'prepare_documents':True}))
        self.base.update(capture=str(case.out),questions=str(case.question))
        case.config_mock.side_effect=AssertionError('no online access')
        case.reader.reset_mock()

    def live(self):
        self.case.plan['prepare_documents']=True
        self.case.store()

    def call(self,mode,**extra):
        data=self.base|dict(mode=mode)
        if mode not in ('inspect','verify'):data.update(self.options)
        return self.session.call('study_workflow',data|extra)

    def prepare(self,**kw):
        self.offline()
        first=self.call('plan',**kw)
        ready=self.call('prepare',reviewed=first['reviewed'],**kw)
        self.assertEqual(ready['status'],'prepared',ready)
        return ready

    def fill(self,stop=None):
        # Only a file fixture replaces the writer in tests, including on non-Windows CI.
        original=packet.run
        def run(args,cancelled):
            if args.mode in ('create','resume'):
                plan=packet.Packet(args)
                return packet.run_packet(plan,Progress(plan.total,cancelled=cancelled))
            return original(args,cancelled)
        self.enterContext(patch('packet.run',side_effect=run))
        src=self.source
        p=sample.PacketCase()
        p.plans,p.model,_=study_templates.prepare(decode((src/'evidence.json').read_bytes()))
        p.blank=(src/'template.docx').read_bytes()
        p.dest=self.docs
        calls=[]
        def write(args,store,window):
            name=store.plan.app
            calls.append(name)
            if stop and name==stop:raise ValueError('ESC_STOPPED')
            p.populate({name:store},name,seal=False)
            return dict(status='verified')
        self.writer.side_effect=write
        return calls

    def test_plan_only_no_authority_or_output(self):
        self.live()
        r=self.call('plan')
        self.assertEqual((r['sites'],r['tables']),(self.case.config['sites'],2))
        self.assertFalse(r['opens_app'] or r['opens_browser'] or self.root.exists())
        self.assertFalse(self.case.config_mock.called)
        self.assertNotIn(self.case.plan['study']['title'],str(r))
        with self.assertRaisesRegex(ValueError,'CHECK_WORKFLOW_REVIEW'):self.call('prepare')
        self.assertFalse(self.root.exists())

    def test_scope_changed_before_prepare(self):
        self.live()
        r=self.call('plan')
        for opt in [dict(apps=['word','excel']),dict(close_copy=False),dict(recover_app=0)]:
            self.assertEqual(self.call('prepare',reviewed=r['reviewed'],**opt)['reason'],'WORKFLOW_SCOPE_CHANGED')
        self.case.plan['study']['title']='다른 비교'
        self.case.store()
        self.assertEqual(self.call('prepare',reviewed=r['reviewed'])['reason'],'WORKFLOW_SCOPE_CHANGED')
        self.assertFalse(self.root.exists() or self.case.reader.called)

    def test_missing_document_plan_and_incomplete_inputs(self):
        with self.assertRaisesRegex(ValueError,'PREPARE_DOCUMENTS_REQUIRED'):self.call('plan')
        self.live()
        for kw,code in [(dict(capture=str(self.root)),'PAIR_CAPTURE_AND_QUESTIONS'),
                        (dict(apps=['excel','excel']),'SELECT_APPS'),
                        (dict(grant=True),'CHECK_WORKFLOW_FIELDS'),(dict(headless=True),'CHECK_WORKFLOW_FIELDS'),
                        (dict(out='relative'),'ABSOLUTE_BINDINGS_REQUIRED'),
                        (dict(recover_app=True),'CHECK_WORKFLOW_OPTIONS'),
                        (dict(recover_editor_once=True),'CHECK_EDITOR_WATCH'),
                        (dict(close_copy=False,recover_worker_once=True),'WORKER_REQUIRES_CLOSED_COPIES')]:
            with self.subTest(kw=kw),self.assertRaisesRegex(ValueError,code):self.call('plan',**kw)
        self.assertFalse(self.root.exists())

    def test_denial_stops_before_collect_or_app(self):
        self.live()
        self.case.probe.return_value.update(granted=[True,False],ready=False)
        r=self.call('prepare',reviewed=self.call('plan')['reviewed'])
        self.assertEqual(r['reason'],'SITE_PERMISSION_REQUIRED')
        self.assertFalse(self.case.reader.called or self.docs.exists() or r['automatic_retry'])

    def test_online_disruption_resume_only_unfinished_source(self):
        self.live()
        self.case.stop_at=2
        key=self.call('plan')['reviewed']
        stop=self.call('prepare',reviewed=key)
        self.assertEqual((stop['completed_tables'],stop['reason']),(1,'CHROME_WORKER_DISCONNECTED'))
        self.assertEqual(stop['incomplete_group']['positions'],[2])
        self.assertEqual(stop['completed_groups'],1)
        self.assertFalse(self.docs.exists() or (self.root/workflow.READY).exists())
        ready=self.call('resume-prepare',reviewed=key)
        self.assertEqual(ready['status'],'prepared',ready)
        self.assertEqual((ready['research']['collected'],ready['research']['reused']),(1,1))
        self.assertEqual(len(self.case.calls),3)
        self.assertEqual(self.case.calls[1],self.case.calls[2])
        self.assertEqual(self.call('inspect')['reviewed'],ready['reviewed'])
        self.assertEqual(self.call('resume-prepare',reviewed=key)['reviewed'],ready['reviewed'])
        self.assertEqual(len(self.case.calls),3)
        self.writer.assert_not_called()

    def test_read_only_inspection_checks_ready_and_lock(self):
        ready=self.prepare()
        self.assertNotIn('reviewed',ready['document_plan'])
        self.assertNotIn(str(self.root),str(ready))
        self.assertTrue(ready['research']['prepared']['excel'])
        self.assertFalse(self.docs.exists() or self.case.reader.called)
        self.assertEqual(self.call('inspect')['document_plan'],ready['document_plan'])
        with exclusive(self.root,True):self.assertEqual(self.call('inspect')['reason'],'RUN_BUSY')
        (self.root/workflow.READY).write_bytes(b'{}')
        self.assertEqual(self.call('inspect')['reason'],'WORKFLOW_CHECKPOINT_CHANGED')
        self.assertFalse(self.docs.exists() or self.case.reader.called)

    def test_two_reviews_cannot_be_interchanged(self):
        ready=self.prepare()
        wrong=self.call('plan')['reviewed']
        self.assertNotEqual(wrong,ready['reviewed'])
        self.assertEqual(self.call('create',reviewed=wrong)['reason'],'DOCUMENT_REVIEW_CHANGED')
        for kw in [dict(recover_app=2),dict(apps=['word','excel','notepad'])]:
            result=self.call('create',reviewed=ready['reviewed'],**kw)
            self.assertEqual(result['reason'],'WORKFLOW_CHECKPOINT_CHANGED')
        self.assertEqual(self.call('verify')['reason'],'WORKFLOW_INCOMPLETE')
        self.assertFalse(self.docs.exists() or self.writer.called)

    def test_source_modified_before_create(self):
        ready=self.prepare()
        f=self.case.out/'tables-01/page-1.json'
        f.write_bytes(f.read_bytes()+b' ')
        r=self.call('create',reviewed=ready['reviewed'])
        self.assertEqual((r['status'],r['phase']),('stopped','verify_source'))
        self.assertFalse(self.writer.called or self.case.reader.called or self.docs.exists())

    def test_replay_complete_does_not_write(self):
        ready=self.prepare()
        calls=self.fill()
        r=self.call('create',reviewed=ready['reviewed'],timing=True)
        self.assertEqual(r['status'],'verified',r)
        self.assertEqual(r['positions'],ready['document_plan']['total'])
        self.assertEqual(calls,self.base['apps'])
        self.assertIn('final_source',r['phases_ms'])
        self.assertIn('verify_documents',r['phases_ms'])
        self.assertNotIn('review_gap_ms',r['timing'])
        def snapshot():return {p:(p.stat().st_mtime_ns,p.read_bytes()) for p in self.root.rglob('*') if p.is_file()}
        before=snapshot()
        for mode in ('verify','resume'):
            data=self.call(mode,**(dict(reviewed=ready['reviewed']) if mode=='resume' else {}))
            self.assertEqual(data['receipt'],r['receipt'])
            self.assertEqual(data['reused'],self.base['apps'])
            self.assertTrue(data['read_only'])
            self.assertEqual(snapshot(),before)
        self.assertEqual(calls,self.base['apps'])
        self.assertFalse(self.case.reader.called)
        self.assertEqual(self.call('create',reviewed=ready['reviewed'])['reason'],'DOCUMENTS_ALREADY_STARTED')
        checked=self.call('inspect')
        self.assertTrue(checked['progress']['complete'])
        self.assertEqual(checked['progress']['matched_on_disk'],r['positions'])
        marker=self.root/workflow.FINAL
        prior=marker.read_bytes()
        marker.write_bytes(b'{}')
        self.assertEqual(self.call('inspect')['reason'],'WORKFLOW_CHECKPOINT_CHANGED')
        marker.write_bytes(prior)
        (self.docs/'word/result.docx').write_bytes(b'changed')
        self.assertEqual(self.call('inspect')['reason'],'FINAL_CHANGED')
        self.assertEqual(self.call('verify')['status'],'stopped')

    def test_escape_is_terminal_for_this_call_then_explicit_resume_reuses_first(self):
        ready=self.prepare()
        first=self.fill('word')
        stop=self.call('create',reviewed=ready['reviewed'])
        self.assertEqual((stop['reason'],first),('ESC_STOPPED',['excel','word']))
        self.assertEqual(stop['completed'],['excel'])
        self.assertFalse(stop['automatic_retry'] or (self.root/workflow.FINAL).exists())
        progress=self.call('inspect')['progress']
        self.assertEqual(progress['pending_app'],'word')
        self.assertEqual(progress['recorded'],ready['document_plan']['positions']['excel'])
        later=self.fill()
        again=self.call('resume',reviewed=ready['reviewed'])
        self.assertEqual((again['status'],later),('verified',['word','notepad']))
        self.assertEqual(again['reused'],['excel'])

    def test_changed_source_during_save_prevents_final_marker(self):
        ready=self.prepare()
        self.fill()
        save=self.writer.side_effect
        def change(args,store,window):
            if store.plan.app=='word':(self.case.out/'tables-01/page-1.json').write_bytes(b'{}')
            return save(args,store,window)
        self.writer.side_effect=change
        r=self.call('create',reviewed=ready['reviewed'])
        self.assertEqual((r['status'],r['phase']),('stopped','final_source'))
        self.assertFalse((self.root/workflow.FINAL).exists())

    def test_cancelled_request_never_touches_apps(self):
        ready=self.prepare()
        self.session.cancelled=threading.Event()
        self.session.cancelled.set()
        with self.assertRaisesRegex(ValueError,'REQUEST_CANCELLED'):
            self.call('create',reviewed=ready['reviewed'])
        self.assertFalse(self.writer.called or self.docs.exists())

    def test_result_modified_during_last_source_read_cannot_be_published(self):
        ready=self.prepare()
        self.fill()
        original=workflow.Job.verify_source
        def changed(job,phase):
            answer=original(job,phase)
            if phase=='final_source':(self.docs/'excel/result.xlsx').write_bytes(b'edit')
            return answer
        with patch.object(workflow.Job,'verify_source',changed):
            result=self.call('create',reviewed=ready['reviewed'])
        self.assertEqual((result['status'],result['reason']),('stopped','FINAL_CHANGED'))
        self.assertFalse((self.root/workflow.FINAL).exists())

    def test_resume_does_not_arm_new_watcher_after_explicit_stop(self):
        self.options.update(recover_worker_once=True,recover_editor_once=True)
        ready=self.prepare()
        self.fill('word')
        key=ready['reviewed']
        self.assertEqual(self.call('create',reviewed=key)['reason'],'ESC_STOPPED')
        self.fill()
        real=workflow.Job.editors
        def changed(job,mode,**kwargs):
            result=real(job,mode,**kwargs)
            if mode=='plan' and kwargs.get('manual'):
                self.assertFalse(result['recover_worker_once'] or result['recover_editor_once'])
                result['reviewed']='1'*64
            return result
        with patch.object(workflow.Job,'editors',changed):
            self.assertEqual(self.call('resume',reviewed=key)['reason'],'WORKFLOW_EVIDENCE_CHANGED')
        self.assertEqual(self.call('resume',reviewed=key)['status'],'verified')

    def test_only_adjacent_successful_timed_calls_expose_gaps(self):
        ready=self.prepare(timing=True)
        self.assertGreaterEqual(ready['timing']['review_gap_ms'],0)
        self.assertFalse(self.case.reader.called)
        self.fill()
        r=self.call('create',reviewed=ready['reviewed'],timing=True)
        self.assertEqual(r['status'],'verified')
        self.assertGreaterEqual(r['timing']['review_gap_ms'],0)
        self.call('inspect',timing=True)
        self.session.call('health',{})
        late=self.call('resume',reviewed=ready['reviewed'],timing=True)
        self.assertNotIn('review_gap_ms',late['timing'])

    def test_restricted_options_and_read_only_flags(self):
        self.offline()
        with self.assertRaisesRegex(ValueError,'READ_ONLY_WORKFLOW'):self.call('inspect',close_copy=True)
        with self.assertRaisesRegex(ValueError,'CHECK_WORKFLOW_REVIEW'):self.call('verify',reviewed='0'*64)
        self.session.cancelled=threading.Event()
        self.session.cancelled.set()
        with self.assertRaisesRegex(ValueError,'REQUEST_CANCELLED'):self.call('plan')
        self.assertFalse(self.root.exists())

    def test_step_by_step_reopens_neither_previous_app_nor_future_apps(self):
        ready=self.prepare(timing=True)
        calls=self.fill()
        first=ready['next_step']
        self.assertEqual(first['step_app'],'excel')
        self.assertNotEqual(first['reviewed'],ready['reviewed'])
        a=self.call('step',**first,timing=True)
        self.assertEqual(a['status'],'checkpoint',a)
        self.assertIn('review_gap_ms',a['timing'])
        self.assertEqual(a['completed'],['excel'])
        self.assertEqual(calls,['excel'])
        self.assertEqual(a['next_step']['step_app'],'word')
        self.assertFalse(a['verified'] or (self.root/workflow.FINAL).exists())
        self.assertFalse((self.docs/packet.FINAL).exists())
        def stamps():return {p:(p.stat().st_mtime_ns,p.read_bytes()) for p in self.root.rglob('*') if p.is_file()}
        before=stamps()
        self.session.close()
        self.session=Session()
        again=self.call('step',**first)
        self.assertEqual(again['next_step'],a['next_step'])
        self.assertEqual(again['execution']['reused'],['excel'])
        self.assertEqual(self.call('inspect')['next_step'],a['next_step'])
        self.assertEqual(before,stamps())
        b=self.call('step',**a['next_step'])
        self.assertEqual(b['completed'],['excel','word'])
        self.assertEqual(b['next_step']['step_app'],'notepad')
        self.assertEqual(self.call('step',**first)['status'],'stopped')
        self.assertEqual(calls,['excel','word'])
        c=self.call('step',**b['next_step'])
        self.assertTrue(c['verified'])
        self.assertEqual(c['reused'],['excel','word'])
        self.assertIsNone(self.call('inspect')['next_step'])
        self.assertEqual(self.call('verify')['receipt'],c['receipt'])
        self.assertEqual(self.call('step',**b['next_step'])['receipt'],c['receipt'])
        self.assertEqual(calls,self.base['apps'])
        self.case.reader.assert_not_called()

    def test_step_token_cannot_escape_its_scope(self):
        ready=self.prepare()
        first=ready['next_step']
        for req in (dict(step_app='word',reviewed=first['reviewed']),
                    dict(step_app='excel',reviewed=ready['reviewed'])):
            self.assertEqual(self.call('step',**req)['reason'],'DOCUMENT_REVIEW_CHANGED')
        self.assertEqual(self.call('create',reviewed=first['reviewed'])['reason'],'DOCUMENT_REVIEW_CHANGED')
        with self.assertRaisesRegex(ValueError,'CHECK_STEP_APP'):
            self.call('create',**first)
        with self.assertRaisesRegex(ValueError,'CHECK_STEP_APP'):
            self.call('step',**first,close_copy=False)
        self.assertFalse(self.docs.exists() or self.writer.called)

    def test_changed_first_step_blocks_a_second_app(self):
        ready=self.prepare()
        calls=self.fill()
        first=self.call('step',**ready['next_step'])
        old=self.docs/'excel/result.xlsx'
        old.write_bytes(b'edit')
        r=self.call('step',**first['next_step'])
        self.assertEqual((r['status'],r['reason']),('stopped','FINAL_CHANGED'))
        self.assertEqual(old.read_bytes(),b'edit')
        self.assertEqual(calls,['excel'])
        self.assertFalse((self.root/workflow.FINAL).exists())

    def test_no_step_offer_without_permission_to_close_copy(self):
        self.options['close_copy']=False
        ready=self.prepare()
        self.assertIsNone(ready['next_step'])
        with self.assertRaisesRegex(ValueError,'CHECK_STEP_APP'):
            self.call('step',reviewed=ready['reviewed'],step_app='excel')
        self.assertFalse(self.docs.exists())

    def test_cancelled_step_cannot_advance(self):
        ready=self.prepare()
        calls=self.fill('word')
        a=self.call('step',**ready['next_step'])
        error=self.call('step',**a['next_step'])
        self.assertEqual(error['reason'],'ESC_STOPPED')
        self.assertFalse(error['automatic_retry'])
        self.assertNotIn('next_step',error)
        self.assertEqual(calls,['excel','word'])
        self.assertFalse((self.root/workflow.FINAL).exists())


if __name__=='__main__':unittest.main()

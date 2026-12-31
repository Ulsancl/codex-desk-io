"""Local contracts for grouped capture and a single private template worker."""
from contextlib import contextmanager
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock,patch
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
import test_research as fixtures
import test_document_set as files
from local_files import encode
import research,study_templates as docs


class Capture(unittest.TestCase):
    def setUp(self):
        self.case=r=fixtures.Research()
        self.addCleanup(r.doCleanups)
        r.setUp()
        r.plan.update(max_tables=3,by_page=True,prepare_documents=True)
        r.store()
        self.history=[]
        self.enterContext(patch('run_state.Progress.__enter__',lambda p:p))

        @contextmanager
        def launch(check):
            check()
            self.history.append('start')
            def build(spec):
                self.history.append('data')
                return files.xml_book(spec)
            pending=SimpleNamespace(build=build,timing=lambda:dict(submitted='data' in self.history))
            try:yield pending
            finally:self.history.append('stop')

        self.worker=self.enterContext(patch('study_templates.during_capture',side_effect=launch))
        def read(*args,**kwargs):
            self.history.append('read')
            return r.capture(*args,**kwargs)
        r.reader.side_effect=read

    def test_keep_same_page_tables_together_in_first_seen_order(self):
        selectors=[dict(url=url,index=i+1) for i,url in enumerate('abaccd')]
        groups=research.group(selectors,3,by_page=True)
        self.assertEqual([[v['index'] for v in g] for g in groups],[[1,3],[2],[4,5],[6]])
        self.assertEqual(research.group(selectors,3),[groups[0]+groups[1],groups[2]+groups[3]])
        with self.assertRaisesRegex(ValueError,'KEEP_URL_TOGETHER'):
            research.group(selectors,1,by_page=True)

    def test_plan_uses_no_browser_or_worker(self):
        r=self.case
        p=r.invoke('plan')
        self.assertEqual(p['capture_groups'],[dict(number=1,positions=[1],pages=1),
                                              dict(number=2,positions=[2],pages=1)])
        self.assertFalse(self.history or r.config_mock.called or r.out.exists())
        r.plan.update(by_page=False)
        r.store()
        with self.assertRaisesRegex(ValueError,'RESEARCH_SCOPE_CHANGED'):r.invoke('collect',reviewed=p['reviewed'])
        r.plan.update(by_page=1)
        r.store()
        with self.assertRaisesRegex(ValueError,'CHECK_RESEARCH_OPTIONS'):r.invoke('plan')

    def test_permission_check_finishes_before_preparation(self):
        r=self.case
        r.probe.return_value.update(ready=False,granted=[True,False])
        result=r.invoke('collect')
        self.assertEqual(result['reason'],'SITE_PERMISSION_REQUIRED')
        self.assertFalse(self.history)
        self.assertNotIn('incomplete_group',result)
        self.assertFalse(result['automatic_retry'])

    def test_no_output_or_contents_on_a_failure_then_only_resume_missing_page(self):
        r=self.case
        r.stop_at=2
        stopped=r.invoke('collect',timing=True)
        self.assertEqual(stopped['reason'],'CHROME_WORKER_DISCONNECTED')
        self.assertEqual(self.history,['start','read','read','stop'])
        self.assertFalse(stopped['sheet_overlap']['submitted'])
        self.assertEqual(stopped['completed_groups'],1)
        self.assertEqual(stopped['incomplete_group'],dict(number=2,positions=[2],pages=1))
        self.assertFalse((r.out/research.STUDY).exists())
        prior={p:p.stat().st_mtime_ns for p in (r.out/'tables-01').iterdir()}
        self.history.clear()
        result=r.invoke('resume',timing=True)
        self.assertEqual(self.history,['start','read','data','stop'])
        self.assertEqual((result['collected'],result['reused']),(1,1))
        self.assertEqual(r.calls[1],r.calls[2])
        self.assertEqual(prior,{p:p.stat().st_mtime_ns for p in (r.out/'tables-01').iterdir()})
        self.history.clear()
        for mode in ('resume','verify'):
            final=r.invoke(mode,timing=True)
            self.assertEqual(final['receipt'],result['receipt'])
            self.assertNotIn('sheet_overlap',final)
        self.assertFalse(self.history)

    def test_site_or_data_problem_does_not_trigger_another_request(self):
        r=self.case
        r.reader.side_effect=ValueError('TABLE_OVERVIEW')
        problem=r.invoke('collect',timing=True)
        self.assertEqual(problem['incomplete_group']['positions'],[1])
        self.assertIn('표시되지',problem['advice'])
        self.assertFalse(problem['automatic_retry'] or problem['sheet_overlap']['submitted'])
        self.assertEqual(self.history,['start','stop'])
        self.assertEqual(r.reader.call_count,1)

    def test_incomplete_agreement_never_goes_to_the_spreadsheet_worker(self):
        r=self.case
        r.plan['require_agreement']=True
        r.store()
        blocked=r.invoke('collect',timing=True)
        self.assertEqual(blocked['reason'],'REVIEW_REQUIRED')
        self.assertEqual(self.history,['start','read','read','stop'])
        self.assertNotIn('incomplete_group',blocked)
        self.assertFalse(blocked['sheet_overlap']['submitted'])
        self.assertFalse((r.out/research.STUDY).exists())

    def test_catalog_only_uses_no_template_worker(self):
        r=self.case
        r.plan.pop('prepare_documents')
        r.catalog()
        self.assertEqual(self.history,['read','read'])
        self.worker.assert_not_called()


class Worker(unittest.TestCase):
    def setUp(self):
        self.worker=Mock()
        self.worker.stdin.closed=False
        self.worker.poll.return_value=None
        self.worker.returncode=0
        self.worker.__enter__=Mock(return_value=self.worker)
        self.worker.__exit__=Mock(return_value=False)
        self.launch=self.enterContext(patch('study_templates.subprocess.Popen',return_value=self.worker))
        self.enterContext(patch('study_templates.node_program',return_value='/test/node'))

    def test_no_model_no_output_and_no_resident_process(self):
        with docs.during_capture(lambda:None) as w:
            self.assertFalse(list(w.folder.iterdir()))
            self.assertFalse(w.timing()['submitted'])
            options=self.launch.call_args.kwargs
            self.assertFalse(options['shell'])
            self.assertEqual(options['stdin'],subprocess.PIPE)
            self.assertEqual(self.launch.call_args.args[0][-1],'--during-capture')
        self.worker.stdin.close.assert_called_once()
        self.worker.communicate.assert_not_called()
        self.worker.wait.assert_called_once()
        self.worker.kill.assert_not_called()
        self.assertFalse(w.folder.exists())
        with self.assertRaisesRegex(ValueError,'SHEET_WORKER_USED'):w.build({})

    def test_cancellation_blocks_payload_and_reaps_worker(self):
        check=Mock(side_effect=[None,ValueError('REQUEST_CANCELLED')])
        with self.assertRaisesRegex(ValueError,'REQUEST_CANCELLED'):
            with docs.during_capture(check) as w:w.build(dict(title='private'))
        self.assertFalse(w.folder.exists())
        self.worker.communicate.assert_not_called()
        self.worker.wait.assert_called_once()

    def test_timing_contains_no_content_and_submission_is_single_use(self):
        model=dict(title='local-only')
        with docs.during_capture(lambda:None) as w:
            target=w.folder/docs.TEMPLATES[0]
            def run(input,timeout):
                self.assertEqual(input,encode(model))
                target.write_bytes(b'fixture')
                self.worker.stdin.closed=True
            self.worker.communicate.side_effect=run
            self.assertEqual(w.build(model),b'fixture')
            with self.assertRaisesRegex(ValueError,'SHEET_WORKER_USED'):w.build(model)
            values=w.timing()
            self.assertNotIn('local-only',str(values))
            self.assertTrue(values['submitted'] and values['completed'])
            self.assertGreaterEqual(values['after_data_ms'],0)
        self.worker.stdin.close.assert_not_called()
        self.assertFalse(target.exists())

    def test_worker_failure_does_not_start_another_process(self):
        self.worker.poll.return_value=2
        with self.assertRaisesRegex(ValueError,'STUDY_TEMPLATE_FAILED'):
            with docs.during_capture(lambda:None) as w:w.build({})
        self.worker.communicate.assert_not_called()
        self.launch.assert_called_once()

    def test_bounded_wait_only_for_the_launched_temporary_child(self):
        self.worker.wait.side_effect=[subprocess.TimeoutExpired('test',10),0]
        with docs.during_capture(lambda:None):pass
        self.worker.kill.assert_called_once()
        self.assertEqual(self.worker.wait.call_count,2)
        self.launch.assert_called_once()


if __name__=='__main__':unittest.main()

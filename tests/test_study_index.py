"""No browser or application. Reuse requires the original, completed and verified request."""
import copy
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_research as fixtures
import test_workflow as jobs
import research,research_catalog,study_index
from run_state import exclusive
from local_files import encode,decode


def snapshot(root):
    return {f.relative_to(root):(f.stat().st_mtime_ns,f.read_bytes()) for f in root.rglob('*') if f.is_file()}


class Retained(unittest.TestCase):
    def setUp(self):
        c=fixtures.Research()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.c=c
        c.question=c.out.parent/'questions.json'
        c.target=c.out.parent/'answer'
        self.enterContext(patch('run_state.Progress.__enter__',lambda p:p))

    def network_off(self):
        c=self.c
        for mock in (c.config_mock,c.reader,c.probe):
            mock.reset_mock()
            mock.side_effect=AssertionError('unexpected online access')
            self.addCleanup(mock.assert_not_called)

    def ask(self):
        c=self.c
        r=c.invoke('collect')
        self.network_off()
        index=c.invoke('index')
        self.assertEqual(index['status'],'verified',index)
        ask=dict(schema=1,title='다른 질문',metrics=c.plan['study']['metrics'][:1],**index['question_binding'])
        c.question.write_bytes(encode(ask))
        return r,index,ask

    def test_study_index_scope_without_exporting_content(self):
        original,index,ask=self.ask()
        c=self.c
        self.assertEqual(index['captured_dates']['earliest'],original['capture_started'][:10])
        self.assertEqual(index['captured_dates']['latest'],original['capture_ended'][:10])
        self.assertEqual((index['capture_kind'],index['reused'],index['collected']),('study',2,0))
        self.assertEqual(index['receipt'],original['receipt'])
        self.assertTrue(index['read_only'])
        self.assertFalse(index['opens_browser'] or index['opens_app'])
        self.assertNotEqual(original['evidence'],ask['evidence'])
        self.assertEqual([v['file'] for v in index['selections']],['tables-01/page-1.json','tables-02/page-1.json'])
        before=snapshot(c.out)
        other=research.from_mcp(c.req|dict(mode='index'))
        self.assertEqual(index['question_binding'],other['question_binding'])
        for content in ('https://','노을길','산책로','거리 (km)',str(c.out)):
            self.assertNotIn(content,str(other))
        self.assertEqual(before,snapshot(c.out))

    def test_study_follow_up_recomputes_dates_then_verifies_without_writes(self):
        src,index,q=self.ask()
        c=self.c
        c.question.write_bytes(encode(q|dict(captured_since=index['captured_dates']['earliest'])))
        before=snapshot(c.out)
        result=c.answer()
        self.assertEqual(result['status'],'verified',result)
        self.assertEqual(result['captured_dates'],index['captured_dates'])
        self.assertEqual((result['collected'],result['reused'],result['summary']['comparisons']),(0,2,3))
        record=decode((c.target/research.FINAL).read_bytes())
        self.assertEqual((record['schema'],record['source_study'],record['index'],record['capture']),
                         (2,src['evidence'],q['evidence'],src['receipt']))
        sealed=snapshot(c.target)
        self.assertEqual(c.answer('verify-analysis')['receipt'],result['receipt'])
        self.assertEqual(before,snapshot(c.out))
        self.assertEqual(sealed,snapshot(c.target))

    def test_old_catalog_binding_still_valid(self):
        c=self.c
        old=c.catalog()
        self.network_off()
        new=c.invoke('index')
        self.assertEqual(new['question_binding'],dict(capture_kind='catalog',evidence=old['evidence']))
        self.assertEqual(c.answer()['status'],'verified')
        self.assertEqual(decode((c.target/research.FINAL).read_bytes())['schema'],1)
        self.assertTrue(c.answer('verify-analysis')['read_only'])

    def test_missing_wrong_kind_or_unrelated_digest_does_not_publish(self):
        src,index,q=self.ask()
        c=self.c
        for wrong in ('catalog',None,True,'study '):
            with self.subTest(wrong=wrong),self.assertRaisesRegex(ValueError,'CHECK_CAPTURE_KIND'):
                c.question.write_bytes(encode(q|{'capture_kind':wrong}))
                c.answer()
        c.question.write_bytes(encode({k:v for k,v in q.items() if k!='capture_kind'}))
        with self.assertRaisesRegex(ValueError,'CHECK_CAPTURE_KIND'):c.answer()
        for bad in ('0'*64,src['receipt'],src['evidence']):
            c.question.write_bytes(encode(q|{'evidence':bad}))
            self.assertEqual(c.answer()['reason'],'WRONG_STUDY_CAPTURE')
        self.assertFalse(c.target.exists())

    def test_cutoff_inclusive_but_invalid_and_stale_dates_fail_before_output(self):
        _,index,q=self.ask()
        c=self.c
        for date,reason in [('9999-12-31','CAPTURE_TOO_OLD'),('2026-02-29','BAD_VERSION_DATE'),
                            ('20261231','BAD_VERSION_DATE'),(True,'BAD_VERSION_DATE')]:
            c.question.write_bytes(encode(q|dict(captured_since=date)))
            self.assertEqual(c.answer()['reason'],reason)
            self.assertFalse(c.target.exists())

    def test_only_used_sources_count_and_denominators_are_sources(self):
        c=self.c
        source=copy.deepcopy(c.plan['study']['sources'])
        source['a']['accessed']='2020-02-02'
        source['b']['accessed']='2020-02-01'
        meta=dict(sources=source)
        spec=c.plan['study']['metrics'][0]['series'][0]
        metric=dict(id='test',title='비율',unit='%',subjects=['항목'],series=[
            spec|dict(label='첫째',relative_to=dict(page='b',key='x',field='y',unit='km',subject='합계')),
            spec|dict(label='둘째',relative_to=dict(page='a',key='x',field='y',unit='km',subject='전체'))])
        q=dict(schema=1,title='진행',evidence=study_index.binding(meta,None,True),
               metrics=[metric],captured_since='2020-02-02')
        with self.assertRaisesRegex(ValueError,'CAPTURE_TOO_OLD'):research_catalog.selected(q,meta)
        metric['series'][0]['relative_to']['page']='a'
        self.assertEqual(list(research_catalog.selected(q,meta)['sources']),['a'])

    def test_partial_capture_cannot_connect_or_fill_a_gap(self):
        c=self.c
        c.stop_at=2
        self.assertEqual(c.invoke('collect')['completed_tables'],1)
        self.network_off()
        before=snapshot(c.out)
        with patch.object(research.Session,'connect',side_effect=AssertionError()) as contact:
            result=c.invoke('index')
            contact.assert_not_called()
        self.assertEqual(result['reason'],'INCOMPLETE_RESEARCH')
        self.assertNotIn('question_binding',result)
        self.assertEqual(before,snapshot(c.out))

    def test_corruption_of_original_receipt_or_files_stops_index_and_analysis(self):
        self.ask()
        c=self.c
        for name in ('tables-01/page-1.json','tables-02/capture.json','study-research/evidence.json',
                     'study-research/report.html','study-research/verified.json','complete.json'):
            with self.subTest(path=name):
                path=c.out/name
                raw=path.read_bytes()
                path.write_bytes(raw+b' ')
                try:
                    failed=c.invoke('index')
                    self.assertEqual(failed['status'],'stopped')
                    self.assertNotIn('question_binding',failed)
                    self.assertEqual(c.answer()['status'],'stopped')
                    self.assertFalse(c.target.exists())
                finally:path.write_bytes(raw)

    def test_receipts_changed_at_last_read_are_rejected(self):
        self.ask()
        c=self.c
        actual=study_index.binding
        for part in ('complete.json','study-research/verified.json'):
            f=c.out/part
            saved=f.read_bytes()
            def changed(*args):
                f.write_bytes(saved+b' ')
                return actual(*args)
            with patch('study_index.binding',side_effect=changed):
                self.assertEqual(c.invoke('index')['reason'],'CAPTURE_CHANGED')
            f.write_bytes(saved)

    def test_lock_cancellation_and_fields(self):
        self.ask()
        c=self.c
        with exclusive(c.out,True):
            self.assertEqual(c.invoke('index')['reason'],'RUN_BUSY')
        for invalid in (dict(reviewed='a'*64),dict(questions=str(c.question)),dict(capture=str(c.out))):
            with self.assertRaises(ValueError):research.from_mcp(c.req|dict(mode='index')|invalid)
        ev=threading.Event()
        ev.set()
        with self.assertRaisesRegex(ValueError,'REQUEST_CANCELLED'):
            research.from_mcp(c.req|dict(mode='index'),ev)
        with self.assertRaisesRegex(ValueError,'CHECK_RESEARCH'):
            research.Request(research.parse(['index',str(c.path),'--out',str(c.out)]))

    def test_analysis_tampering_does_not_trigger_regeneration(self):
        self.ask()
        c=self.c
        self.assertTrue(c.answer()['verified'])
        f=c.target/research.FINAL
        f.write_bytes(f.read_bytes()+b' ')
        before=snapshot(c.target)
        self.assertEqual(c.answer('verify-analysis')['reason'],'ANALYSIS_CHANGED')
        self.assertEqual(before,snapshot(c.target))


class StoredWorkflow(unittest.TestCase):
    def setUp(self):
        w=jobs.Workflow()
        self.addCleanup(w.doCleanups)
        w.setUp()
        self.w=w
        c=w.case
        w.live()
        self.assertEqual(c.invoke('collect')['status'],'verified')
        c.reader.reset_mock()
        c.config_mock.side_effect=AssertionError('no online access')
        self.addCleanup(c.reader.assert_not_called)
        info=c.invoke('index')
        self.dates=info['captured_dates']
        c.question=c.path.with_name('new.json')
        c.question.write_bytes(encode(dict(schema=1,title='선택한 자료',metrics=c.plan['study']['metrics'][:1],
                                           prepare_documents=True,**info['question_binding'])))
        w.base.update(capture=str(c.out),questions=str(c.question),apps=['excel','word'])

    def test_dates_propagate_across_step_resume_and_verify(self):
        w=self.w
        scope=w.call('plan')
        ready=w.call('prepare',reviewed=scope['reviewed'])
        calls=w.fill()
        a=w.call('step',**ready['next_step'])
        progress=w.call('inspect')
        b=w.call('step',**progress['next_step'])
        self.assertEqual((a['status'],b['status']),('checkpoint','verified'))
        for d in (scope,ready,a,progress,b,w.call('verify')):
            self.assertEqual((d['capture_kind'],d['captured_dates'],d['collected']),('study',self.dates,0))
            self.assertFalse(d['opens_browser'])
        self.assertEqual(calls,['excel','word'])

    def test_changed_template_does_not_start_any_editor(self):
        w=self.w
        prepared=w.call('prepare',reviewed=w.call('plan')['reviewed'])
        f=w.case.out/research.STUDY/'template.docx'
        f.write_bytes(f.read_bytes()+b' ')
        stop=w.call('create',reviewed=prepared['reviewed'])
        self.assertEqual((stop['status'],stop['phase']),('stopped','verify_source'))
        self.assertFalse(w.writer.called or w.docs.exists() or stop['opens_app'])

    def test_date_change_cannot_reuse_review(self):
        w=self.w
        key=w.call('plan')['reviewed']
        q=w.case.question
        q.write_bytes(encode(decode(q.read_bytes())|dict(captured_since=self.dates['latest'])))
        result=w.call('prepare',reviewed=key)
        self.assertEqual(result['reason'],'WORKFLOW_SCOPE_CHANGED')
        self.assertFalse(w.writer.called or w.root.exists())


if __name__=='__main__':unittest.main()

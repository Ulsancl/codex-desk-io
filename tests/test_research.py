"""File and permission contract tests. No Chrome or Windows app is opened."""
from contextlib import ExitStack
from datetime import datetime,timedelta,timezone
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows/scripts'),str(ROOT/'tests')]
from test_study import fixture
from jarvis_mcp import Session
from local_files import encode,decode
from batch_records import digest
import research


class Research(unittest.TestCase):
    def setUp(self):
        cleanup=ExitStack()
        self.addCleanup(cleanup.close)
        temp=Path(cleanup.enter_context(tempfile.TemporaryDirectory()))
        self.out=temp/'out'
        self.path=temp/'plan.json'
        self.plan=decode((ROOT/'examples/research-request.json').read_bytes())
        self.plan['max_tables']=1
        self.path.write_bytes(encode(self.plan))
        self.pages={v['url']:v for v in (fixture('west'),fixture('east'))}
        self.calls=[]
        self.config={'sites':['https://example.org','https://example.com']}
        self.config_mock=cleanup.enter_context(patch('research.chrome_link.load_config',return_value=self.config))
        cleanup.enter_context(patch('research.chrome_link.home',return_value=temp))
        self.probe=cleanup.enter_context(patch('research.chrome_link.status',return_value=dict(
            connected=True,ready=True,granted=[True,True],version='20.1.0')))
        self.reader=cleanup.enter_context(patch('research.chrome_link.collect',side_effect=self.capture))
        self.stop_at=0
        self.req=dict(request=str(self.path),out=str(self.out))

    def capture(self,cfg,selections,stage,*,cancelled):
        self.calls.append(selections)
        if self.stop_at==len(self.calls):raise ValueError('CHROME_WORKER_DISCONNECTED')
        stage.mkdir()
        pages=[]
        for i,s in enumerate(selections,1):
            doc=self.pages[s['url']]
            raw=encode(doc)
            (stage/f'page-{i}.json').write_bytes(raw)
            pages.append(dict(sha256=digest(raw),rows=len(doc['table']['rows']),columns=len(doc['table']['headers'])))
        return dict(connected=True,verified=True,pages=pages,ms=45)

    def invoke(self,mode,**opts):
        if mode in ('collect','resume') and 'reviewed' not in opts:
            opts['reviewed']=self.invoke('plan')['reviewed']
        args=research.parse([mode,str(self.path),'--out',str(self.out),'--headless'])
        for k,v in opts.items():setattr(args,k,v)
        return research.run(args)

    def store(self):
        self.path.write_bytes(encode(self.plan))

    def test_offline_preview_has_no_file_or_browser_side_effect(self):
        s=Session()
        data=s.call('research_set',self.req|dict(mode='plan'))
        self.assertFalse(data['opens_browser'])
        self.assertFalse(self.out.exists())
        self.assertIsNone(s.win)
        self.assertEqual(data['sites'],self.config['sites'])
        self.assertEqual(data['groups'],2)
        self.config_mock.assert_not_called()
        self.reader.assert_not_called()
        self.probe.assert_not_called()

    def test_change_after_review_stops_before_any_request(self):
        reviewed=self.invoke('plan')['reviewed']
        self.plan['study']['title']='새 질문'
        self.store()
        with self.assertRaisesRegex(ValueError,'RESEARCH_SCOPE_CHANGED'):
            self.invoke('collect',reviewed=reviewed)
        self.assertFalse(self.calls)
        self.assertFalse(self.out.exists())

    def test_mcp_review_and_absolute_scope_required(self):
        for malformed in (dict(mode='plan',out='relative'),dict(mode='plan',request='relative'),
                          dict(mode='collect'),dict(mode='plan',reviewed='a'*64),dict(mode='resume',reviewed='wrong'),
                          dict(mode='plan',hook=True),dict(mode='browse')):
            with self.assertRaises(ValueError):research.from_mcp(self.req|malformed)
        self.assertFalse(self.out.exists())

    def test_exact_permission_preflight_before_any_site(self):
        self.probe.return_value=dict(connected=True,granted=[True,False],ready=False,version='20.1.0')
        out=self.invoke('collect')
        self.assertEqual(out['reason'],'SITE_PERMISSION_REQUIRED')
        self.assertFalse(self.calls)
        self.assertFalse(out['automatic_retry'])
        self.assertEqual(out['permission_check']['granted'],[True,False])
        self.assertEqual(self.probe.call_args.args[1],self.config['sites'])
        self.assertTrue(self.probe.call_args.kwargs['live'])

    def test_unavailable_permission_probe_cannot_fallback_to_capture(self):
        self.probe.side_effect=ValueError('CHROME_WORKER_DISCONNECTED')
        out=self.invoke('collect')
        self.assertEqual(out['reason'],'CHROME_WORKER_DISCONNECTED')
        self.assertFalse(self.calls)

    def test_missing_permission_entry_is_not_approval(self):
        self.probe.return_value=dict(connected=True,granted=[True],ready=True,version='20.1.0')
        self.assertEqual(self.invoke('collect')['reason'],'UNCONFIRMED_PERMISSIONS')
        self.assertFalse(self.calls)

    def test_pairing_changed_during_collection(self):
        self.config_mock.side_effect=[self.config,self.config,dict(sites=[])]
        self.assertEqual(self.invoke('collect')['reason'],'CHROME_CONFIGURATION_CHANGED')
        self.assertFalse((self.out/'tables-01').exists())
        self.assertEqual(len(self.calls),1)

    def test_failed_offline_recheck_does_not_claim_any_new_capture(self):
        self.invoke('collect')
        changed=self.out/'tables-02/page-1.json'
        changed.write_bytes(changed.read_bytes()+b' ')
        r=self.invoke('verify')
        self.assertEqual((r['reason'],r['collected'],r['reused']),('CAPTURE_CHANGED',0,1))
        self.assertEqual(len(self.calls),2)

    def test_unpaired_last_site_stops_first_site_too(self):
        self.config['sites'].pop()
        self.assertEqual(self.invoke('collect')['reason'],'SITE_NOT_PAIRED')
        self.probe.assert_not_called()
        self.reader.assert_not_called()

    def test_all_group_receipts_reopen_and_standalone_verify_is_offline(self):
        out=self.invoke('collect')
        self.assertEqual(out['status'],'verified')
        self.assertEqual((out['tables'],out['sites'],out['urls']),(2,2,2))
        self.assertEqual(out['summary']['counts']['exact'],4)
        self.assertEqual(out['collected'],2)
        self.assertEqual(len(self.calls),2)
        files={p:p.stat().st_mtime_ns for p in self.out.rglob('*') if p.is_file()}
        self.config_mock.side_effect=AssertionError('no connection allowed')
        for mode in ['verify','resume']:
            result=self.invoke(mode)
            self.assertEqual(result['receipt'],out['receipt'])
            self.assertEqual((result['collected'],result['reused']),(0,2))
        self.assertEqual(files,{p:p.stat().st_mtime_ns for p in files})
        self.assertEqual(len(self.calls),2)
        self.assertEqual(self.probe.call_count,1)
        self.assertNotIn(str(self.path),str(out))
        for p in (self.out/'tables-01/capture.json',self.out/'scope.json',self.out/'complete.json'):
            self.assertNotIn('산책로',p.read_text('utf8'))

    def test_partial_completion_reads_only_missing_group(self):
        self.stop_at=2
        result=self.invoke('collect')
        self.assertEqual(result['reason'],'CHROME_WORKER_DISCONNECTED')
        self.assertEqual(result['completed_tables'],1)
        f=self.out/'tables-01/page-1.json'
        kept=(f.read_bytes(),f.stat().st_mtime_ns)
        self.assertFalse((self.out/'tables-02').exists())
        self.assertEqual(self.invoke('verify')['reason'],'INCOMPLETE_RESEARCH')
        self.assertEqual(len(self.calls),2)
        other=self.invoke('resume')
        self.assertEqual(other['status'],'verified')
        self.assertEqual((other['collected'],other['reused']),(1,1))
        self.assertEqual(self.calls[-1],self.calls[1])
        self.assertEqual(kept,(f.read_bytes(),f.stat().st_mtime_ns))

    def test_reject_expired_partial_group_before_reconnecting(self):
        self.stop_at=2
        self.assertEqual(self.invoke('collect')['completed_tables'],1)
        later=(datetime.now(timezone.utc)+timedelta(hours=2)).isoformat(timespec='milliseconds')
        with patch('research.stamp',return_value=later):
            result=self.invoke('resume')
        self.assertEqual(result['reason'],'CAPTURE_WINDOW_EXPIRED')
        self.assertEqual(self.probe.call_count,1)
        self.assertEqual(len(self.calls),2)

    def test_tampered_page_prevents_reuse(self):
        self.stop_at=2
        self.invoke('collect')
        f=self.out/'tables-01/page-1.json'
        packet=decode(f.read_bytes())
        packet['table']['rows'][0][1]='100'
        f.write_bytes(encode(packet))
        self.assertEqual(self.invoke('resume')['reason'],'CAPTURE_CHANGED')
        self.assertEqual(len(self.calls),2)

    def test_gap_blocks_retrieval(self):
        self.stop_at=2
        self.invoke('collect')
        (self.out/'tables-01').rename(self.out/'tables-02')
        self.assertEqual(self.invoke('resume')['reason'],'CAPTURE_GAP')
        self.assertEqual(len(self.calls),2)

    def test_in_flight_folder_prevents_automatic_replay(self):
        self.stop_at=2
        self.invoke('collect')
        partial=self.out/'.capture-unconfirmed'
        partial.mkdir()
        self.assertEqual(self.invoke('resume')['reason'],'PENDING_CAPTURE_REVIEW')
        self.assertTrue(partial.exists())
        self.assertEqual(len(self.calls),2)

    def test_published_report_missing_or_changed_fails_closed(self):
        self.invoke('collect')
        report=self.out/'study-research/report.html'
        report.write_bytes(b'edited')
        self.assertEqual(self.invoke('verify')['reason'],'STUDY_CHANGED')
        self.assertEqual(self.invoke('resume')['reason'],'STUDY_CHANGED')
        self.assertEqual(report.read_bytes(),b'edited')
        self.assertEqual(len(self.calls),2)

    def test_strict_review_gate_exposes_counts_only(self):
        self.plan['require_agreement']=True
        self.store()
        r=self.invoke('collect')
        self.assertEqual(r['reason'],'REVIEW_REQUIRED')
        self.assertEqual(r['summary']['review'],2)
        self.assertFalse((self.out/research.STUDY).exists())
        self.assertNotIn(self.plan['study']['title'],str(r))

    def test_reject_options_or_fake_access_dates(self):
        for extra in (dict(max_tables=4),dict(max_tables=True),dict(window_minutes=0),
                      dict(prepare_documents=1),dict(tables={'a':1}),dict(tables={'a':True,'b':1})):
            self.path.write_bytes(encode(self.plan|extra))
            with self.assertRaises(ValueError):self.invoke('plan')
        self.plan['study']['sources']['a']['accessed']='2026-01-01'
        self.store()
        with self.assertRaisesRegex(ValueError,'USE_CAPTURE_DATE'):self.invoke('plan')

    def test_do_not_split_two_indices_on_same_page(self):
        self.plan['study']['sources']['b']['url']=self.plan['study']['sources']['a']['url']
        self.store()
        with self.assertRaisesRegex(ValueError,'DUPLICATE_SELECTION'):self.invoke('plan')
        self.plan['tables']['b']=2
        self.store()
        with self.assertRaisesRegex(ValueError,'KEEP_URL_TOGETHER'):self.invoke('plan')
        self.plan['max_tables']=2
        self.store()
        self.assertEqual(self.invoke('plan')['groups'],1)

    def test_wrong_pinned_table_never_commits(self):
        self.plan['study']['sources']['a']['sha256']='9'*64
        self.store()
        self.assertEqual(self.invoke('collect')['reason'],'TABLE_CHANGED')
        self.assertFalse((self.out/'tables-01').exists())
        self.assertEqual(len(self.calls),1)

    def test_cancel_before_any_operation(self):
        flag=threading.Event()
        flag.set()
        with self.assertRaisesRegex(ValueError,'REQUEST_CANCELLED'):
            research.from_mcp(self.req|dict(mode='collect',reviewed='a'*64),flag)
        self.assertFalse(self.out.exists())

    def catalog(self):
        body=self.plan.pop('study')
        self.plan['catalog']=dict(title='산책로 원문',sources=body['sources'])
        self.store()
        report=self.invoke('collect')
        self.assertTrue(report['catalog'])
        self.question=self.out.parent/'questions.json'
        self.target=self.out.parent/'answer'
        self.question.write_bytes(encode(dict(schema=1,evidence=report['evidence'],
                                              title='산책로 비교',metrics=body['metrics'])))
        return report

    def answer(self,mode='analyze'):
        return research.from_mcp(self.req|dict(mode=mode,out=str(self.target),capture=str(self.out),
                                               questions=str(self.question)))

    def test_multiple_offline_analyses_and_read_only_verification(self):
        out=self.catalog()
        self.assertEqual(out['report'],'catalog')
        self.assertFalse((self.out/research.STUDY).exists())
        self.config_mock.side_effect=AssertionError('unexpected request')
        first=self.answer()
        self.assertEqual(first['summary']['comparisons'],6)
        self.assertEqual(first['collected'],0)
        self.assertEqual(first['sources_used'],['a','b'])
        kept={f:f.stat().st_mtime_ns for f in self.target.rglob('*') if f.is_file()}
        second=self.answer('verify-analysis')
        self.assertEqual(second['receipt'],first['receipt'])
        self.assertTrue(second['read_only'])
        self.assertEqual(kept,{f:f.stat().st_mtime_ns for f in kept})
        query=decode(self.question.read_bytes())
        query['metrics'].pop()
        self.question.write_bytes(encode(query))
        self.target=self.target.with_name('another')
        self.assertEqual(self.answer()['summary']['comparisons'],3)
        self.assertEqual(len(self.calls),2)

    def test_catalog_uses_literal_cells(self):
        for p in self.pages.values():p['table']['rows'][0][1]='<script>doSomething()</script>'
        self.catalog()
        report=(self.out/'catalog/tables.html').read_text('utf8')
        self.assertNotIn('<script>',report)
        self.assertIn('&lt;script&gt;',report)
        self.assertIn('Content-Security-Policy',report)

    def test_questions_cannot_substitute_a_source_or_reuse_another_capture(self):
        self.catalog()
        data=decode(self.question.read_bytes())
        for patch_data,code in ((dict(evidence='0'*64),'WRONG_CATALOG'),(dict(sources={}), 'BAD_SCHEMA')):
            self.question.write_bytes(encode(data|patch_data))
            self.assertEqual(self.answer()['reason'],code)
            self.assertFalse(self.target.exists())
        data['metrics'][0]['series'][0]['page']='other'
        self.question.write_bytes(encode(data))
        self.assertEqual(self.answer()['reason'],'UNKNOWN_PAGE')
        self.assertFalse(self.target.exists())

    def test_modified_inventory_cannot_be_used_as_input(self):
        self.catalog()
        inventory=self.out/'catalog/inventory.json'
        inventory.write_bytes(b'{}')
        self.assertEqual(self.answer()['reason'],'CATALOG_CHANGED')
        self.assertFalse(self.target.exists())
        self.assertEqual(inventory.read_bytes(),b'{}')

    def test_no_overlap_between_input_and_result(self):
        self.catalog()
        self.target=self.out/'nested'
        with self.assertRaisesRegex(ValueError,'SEPARATE_RESEARCH_FOLDER'):self.answer()
        self.assertFalse(self.target.exists())

    def test_offline_analysis_never_opens_browsers_with_extra_fields(self):
        self.catalog()
        with self.assertRaisesRegex(ValueError,'CHECK_ANALYSIS_FIELDS'):
            research.from_mcp(self.req|dict(mode='analyze',capture=str(self.out),questions=str(self.question),
                                           reviewed='a'*64))
        with self.assertRaisesRegex(ValueError,'CHECK_RESEARCH_FIELDS'):
            research.from_mcp(self.req|dict(mode='collect',capture=str(self.out)))
        self.assertEqual(len(self.calls),2)

    def test_catalog_cannot_open_editors(self):
        study=self.plan.pop('study')
        self.plan.update(catalog=dict(title='목록',sources=study['sources']),prepare_documents=True)
        self.store()
        with self.assertRaisesRegex(ValueError,'CATALOG_ONLY'):self.invoke('plan')
        self.assertFalse(self.out.exists())

    def test_stage_labels_do_not_imply_recapture_or_regeneration(self):
        bind=self.catalog()
        self.config_mock.side_effect=AssertionError('offline')
        session=Session()
        result=session.call('research_set',self.req|dict(mode='verify',timing=True))
        self.assertEqual(result['receipt'],bind['receipt'])
        self.assertIn('review_catalog',result['profile']['stages_ms'])
        self.assertFalse(set(result['profile']['stages_ms'])&{'connect','capture','catalog','compose','publish'})
        request=self.req|dict(mode='analyze',questions=str(self.question),capture=str(self.out),
                              out=str(self.target),timing=True)
        fresh=session.call('research_set',request)
        self.assertIn('compose',fresh['profile']['stages_ms'])
        verified=session.call('research_set',request|dict(mode='verify-analysis'))
        self.assertIn('review_report',verified['profile']['stages_ms'])
        self.assertFalse(set(verified['profile']['stages_ms'])&{'compose','publish','capture'})
        self.assertEqual(verified['receipt'],fresh['receipt'])
        self.assertIsNone(verified['profile']['approval_wait_ms'])

if __name__=='__main__':unittest.main()

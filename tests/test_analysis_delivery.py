"""Interrupted follow-up preparation only. All sources are fixtures, no browser or editor."""
from pathlib import Path
import shutil
import sys
import threading
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_research as samples
import test_workflow as flow
import test_document_set as templates
from local_files import decode,encode
from run_state import exclusive
import research,analysis_delivery as delivery,analysis_payload as spool


def snapshot(p):
    return {f.relative_to(p):(f.read_bytes(),f.stat().st_mtime_ns) for f in p.rglob('*') if f.is_file()}


def after(name):
    original=delivery.publish
    def write(file,data):
        original(file,data)
        if file.name==name:raise ValueError('STOPPED_FOR_TEST')
    return patch.object(delivery,'publish',side_effect=write)


class FollowUp(unittest.TestCase):
    def setUp(self):
        c=samples.Research()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.enterContext(patch('run_state.Progress.__enter__',lambda p:p))
        self.enterContext(patch('study_templates._sheet',side_effect=templates.xml_book))
        c.catalog()
        self.c=c
        c.question.write_bytes(encode(decode(c.question.read_bytes())|dict(prepare_documents=True)))
        self.no_contact=self.enterContext(patch.object(research.Session,'connect',side_effect=AssertionError('network')))
        self.addCleanup(self.no_contact.assert_not_called)
        self.no_edit=self.enterContext(patch('packet.batch.execute',side_effect=AssertionError('editor')))
        self.addCleanup(self.no_edit.assert_not_called)
        self.root=c.target
        self.draft=c.target/delivery.DRAFT
        self.report=c.target/delivery.TARGET
        self.payload=c.target/spool.NAME

    def interrupt(self,name='word.json',mode='analyze'):
        with after(name):
            stop=self.c.answer(mode)
        self.assertEqual(stop['reason'],'STOPPED_FOR_TEST',stop)
        return stop

    def resume(self):
        with patch('study_templates.build',side_effect=AssertionError('template regenerated')) as build:
            r=self.c.answer('resume-analysis')
            build.assert_not_called()
            return r

    def denied(self,code=None):
        before=snapshot(self.root)
        r=self.resume()
        self.assertEqual(r['status'],'stopped',r)
        self.assertFalse(r['automatic_retry'] or r['opens_app'] or r['opens_browser'])
        if code:self.assertEqual(r['reason'],code)
        self.assertEqual(before,snapshot(self.root))
        return r

    def test_partial_and_repeated_stops_do_not_change_any_prior_file(self):
        original=snapshot(self.c.out)
        self.interrupt()
        before=snapshot(self.draft)
        self.assertEqual(len(before),4)
        self.interrupt('template.docx','resume-analysis')
        more=snapshot(self.draft)
        self.assertGreater(len(more),len(before))
        self.assertTrue(before.items()<=more.items())
        r=self.resume()
        self.assertEqual((r['recovery_point'],r['existing_files']),('partial',len(more)))
        self.assertTrue(r['verified'] and r['reused_templates'])
        self.assertEqual(r['collected'],0)
        self.assertFalse(self.draft.exists() or self.payload.exists())
        self.assertTrue(more.items()<=snapshot(self.report).items())
        complete=snapshot(self.root)
        for m in ('verify-analysis','resume-analysis'):
            replay=self.c.answer(m)
            self.assertEqual(replay['receipt'],r['receipt'])
            self.assertTrue(replay['read_only'])
            self.assertEqual(complete,snapshot(self.root))
        self.assertEqual(original,snapshot(self.c.out))

    def test_no_new_folder_for_resume(self):
        with self.assertRaises((ValueError,OSError)):self.resume()
        self.assertFalse(self.root.exists())

    def test_ready_payload_restores_only_reviewed_templates(self):
        self.interrupt(spool.NAME)
        self.assertFalse(self.draft.exists())
        self.assertNotIn(b'https://', (self.root/delivery.INTENT).read_bytes())
        r=self.resume()
        self.assertEqual((r['recovery_point'],r['existing_files']),('payload',0))
        self.assertTrue(r['reused_templates'])
        self.assertFalse(r['reused_report'])
        self.assertEqual(r['report_files'],9)
        self.assertFalse(self.payload.exists())

    def test_intent_only_allows_a_fresh_build_in_empty_approved_folder(self):
        self.interrupt(delivery.INTENT)
        self.assertFalse(self.payload.exists() or self.report.exists())
        r=self.c.answer('resume-analysis')
        self.assertEqual((r['status'],r['recovery_point']),('verified','input'))
        self.assertFalse(r['reused_templates'])

    def test_stopped_after_all_draft_bytes(self):
        self.interrupt('verified.json')
        before=snapshot(self.draft)
        r=self.resume()
        self.assertEqual(r['recovery_point'],'draft')
        self.assertEqual(before,snapshot(self.report))
        self.assertFalse(self.payload.exists())

    def test_stopped_after_spool_cleanup_before_publication(self):
        rename=delivery.os.rename
        def block(src,dest,*args,**options):
            if src==self.draft and dest==self.report:raise ValueError('INTERRUPTED')
            return rename(src,dest,*args,**options)
        with patch.object(delivery.os,'rename',side_effect=block):
            r=self.c.answer()
        self.assertEqual(r['reason'],'INTERRUPTED')
        self.assertFalse(self.payload.exists())
        before=snapshot(self.draft)
        self.assertEqual(self.resume()['recovery_point'],'draft')
        self.assertEqual(before,snapshot(self.report))

    def test_stopped_after_promotion_before_receipt(self):
        publish=delivery.publish
        def boundary(file,data):
            if file.name==delivery.FINAL:raise ValueError('INTERRUPTED')
            publish(file,data)
        with patch.object(delivery,'publish',side_effect=boundary):
            self.assertEqual(self.c.answer()['reason'],'INTERRUPTED')
        before=snapshot(self.report)
        self.assertFalse(self.payload.exists() or self.draft.exists())
        self.assertEqual(self.resume()['recovery_point'],'report')
        self.assertEqual(before,snapshot(self.report))

    def test_existing_final_receipt_is_read_only_and_not_replaced(self):
        self.interrupt(delivery.FINAL)
        before=snapshot(self.root)
        r=self.resume()
        self.assertEqual((r['recovery_point'],r['read_only']),('complete',True))
        self.assertEqual(before,snapshot(self.root))
        receipt=self.root/delivery.FINAL
        receipt.write_bytes(receipt.read_bytes()+b' ')
        self.denied('ANALYSIS_CHANGED')

    def test_changed_question_or_location_cannot_resume(self):
        self.interrupt()
        original=self.c.question.read_bytes()
        self.c.question.write_bytes(original+b' ')
        self.denied('ANALYSIS_SCOPE_CHANGED')
        self.c.question.write_bytes(original)
        other=self.c.question.with_name('duplicate.json')
        other.write_bytes(original)
        self.c.question=other
        self.denied('ANALYSIS_SCOPE_CHANGED')

    def test_copied_working_directory_cannot_be_claimed(self):
        self.interrupt()
        copy=self.root.with_name('another')
        shutil.copytree(self.root,copy)
        self.root=self.c.target=copy
        self.denied('ANALYSIS_SCOPE_CHANGED')

    def test_missing_or_changed_input_held_before_publishing(self):
        self.interrupt()
        for file,why in [(self.root/delivery.INTENT,'ANALYSIS_SCOPE_CHANGED'),
                         (self.root/delivery.READY,'ANALYSIS_MANIFEST_CHANGED'),
                         (self.payload,'ANALYSIS_PAYLOAD_CHANGED'),
                         (self.draft/'word.json','ANALYSIS_DRAFT_CHANGED')]:
            with self.subTest(name=file.name):
                original=file.read_bytes()
                file.write_bytes(original+b' ')
                self.denied(why)
                file.write_bytes(original)
        self.assertTrue(self.payload.exists())

    def test_no_missing_middle_or_new_draft_member_is_accepted(self):
        self.interrupt()
        other=self.draft/'unrelated.txt'
        other.write_bytes(b'private test')
        self.denied('ANALYSIS_DRAFT_CHANGED')
        other.unlink()
        (self.draft/'report.html').unlink()
        self.denied('ANALYSIS_DRAFT_CHANGED')

    def test_unrelated_root_and_concurrent_calls_are_preserved(self):
        self.interrupt()
        before=snapshot(self.root)
        with exclusive(self.root,True):self.assertEqual(self.resume()['reason'],'RUN_BUSY')
        self.assertEqual(before,snapshot(self.root))
        (self.root/'personal.txt').write_bytes(b'private test')
        self.denied('REVIEW_INCOMPLETE_ANALYSIS')

    def test_stale_source_is_not_reused(self):
        self.interrupt()
        p=self.c.out/'tables-01/page-1.json'
        p.write_bytes(p.read_bytes()+b' ')
        self.denied('CAPTURE_CHANGED')

    def test_incomplete_read_only_verify_never_resumes(self):
        self.interrupt()
        before=snapshot(self.root)
        v=self.c.answer('verify-analysis')
        self.assertTrue(v['read_only'])
        self.assertEqual(v['reason'],'INCOMPLETE_ANALYSIS')
        self.assertEqual(before,snapshot(self.root))

    def test_aborted_request_cannot_become_implicit_consent(self):
        self.interrupt()
        event=threading.Event()
        event.set()
        before=snapshot(self.root)
        with self.assertRaisesRegex(ValueError,'REQUEST_CANCELLED'):
            research.from_mcp(self.c.req|dict(mode='resume-analysis',out=str(self.root),capture=str(self.c.out),
                                               questions=str(self.c.question)),event)
        self.assertEqual(before,snapshot(self.root))

    def test_old_complete_receipts_verify_without_upgrading_the_files(self):
        self.assertTrue(self.c.answer()['verified'])
        # Reconstruct the earlier receipt shape in this test's own folder.
        p=self.root/delivery.FINAL
        value=decode(p.read_bytes())
        del value['delivery']
        p.write_bytes(encode(value)+b'\n')
        for name in (delivery.INTENT,delivery.READY):(self.root/name).unlink()
        before=snapshot(self.root)
        self.assertTrue(self.c.answer('verify-analysis')['verified'])
        self.assertTrue(self.resume()['read_only'])
        self.assertEqual(before,snapshot(self.root))

    def test_no_document_mode_can_resume_without_any_binaries(self):
        q=self.c.question
        q.write_bytes(encode(decode(q.read_bytes())|dict(prepare_documents=False)))
        self.interrupt('evidence.json')
        r=self.resume()
        self.assertEqual((r['existing_files'],r['report_files'],r['recovery_point']),(1,3,'partial'))
        self.assertFalse(r['reused_templates'] or r['reused_report'])
        self.assertEqual({p.name for p in self.report.iterdir()},{'evidence.json','report.html','verified.json'})

    def test_payload_header_sizes_and_scope_are_checked(self):
        original=b'job'
        assets={k:k.encode() for k in spool.KEYS}|{'verified.json':b'proof'}
        data=spool.encode_payload(original,assets)
        self.assertEqual(spool.unpack(data,original,True)[1],{k:assets[k] for k in spool.KEYS})
        for raw,scope,docs in ((data[:-1],original,True),(data+b' ',original,True),(data,original,False),
                                (data,b'other',True),(b'',original,True)):
            with self.assertRaisesRegex(ValueError,'ANALYSIS_PAYLOAD_CHANGED'):spool.unpack(raw,scope,docs)


class WorkflowRecovery(unittest.TestCase):
    def test_resume_prepare_restores_only_offline_material_and_requires_document_review(self):
        w=flow.Workflow()
        self.addCleanup(w.doCleanups)
        w.setUp()
        w.offline()
        review=w.call('plan')['reviewed']
        with after('word.json'):
            r=w.call('prepare',reviewed=review)
        self.assertEqual(r['reason'],'STOPPED_FOR_TEST')
        self.assertFalse(w.writer.called or w.docs.exists())
        with patch('study_templates.build',side_effect=AssertionError('repeated build')):
            ready=w.call('resume-prepare',reviewed=review)
        self.assertEqual(ready['status'],'prepared',ready)
        self.assertEqual((ready['research']['collected'],ready['research']['existing_files']),(0,4))
        self.assertNotEqual(ready['reviewed'],review)
        self.assertFalse(w.writer.called or w.docs.exists() or w.case.reader.called)
        self.assertEqual(w.call('create',reviewed=review)['reason'],'DOCUMENT_REVIEW_CHANGED')
        self.assertFalse(w.writer.called or w.docs.exists())


if __name__=='__main__':unittest.main()

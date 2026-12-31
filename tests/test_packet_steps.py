"""One reviewed application per request. No desktop or child process access."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from copy import deepcopy

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
import test_document_set as fixtures
import packet,packet_steps,packet_watch
from local_files import encode,decode
from run_state import Progress


class Steps(unittest.TestCase):
    def setUp(self):
        case=self.case=fixtures.PacketCase()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.root=case.dest
        self.issued=[]
        def write(args,store,window):
            self.assertTrue(args.confirm_close and args.close_copy)
            self.issued.append(store.plan.app)
            self.case.populate({store.plan.app:store},store.plan.app,seal=False)
            return dict(status='verified')
        self.enterContext(patch('packet.batch.execute',side_effect=write))

    def task(self,name,mode='resume',watch=False):
        opts=['--close-copy','--step-app',name]
        if watch:opts+=['--recover-worker-once','--recover-editor-once']
        return self.case.build(mode,extra=opts)

    def play(self,name,mode='resume'):
        job=self.task(name,mode)
        return packet.run_packet(job,Progress(job.total))

    def test_step_is_bound_to_order_and_close_permission(self):
        base=self.case.build(extra=['--close-copy'])
        first=self.task('excel','plan')
        second=self.task('word','plan')
        self.assertEqual(first.key,second.key)
        self.assertEqual(first.reviewed,packet_steps.review(base.reviewed,'excel'))
        self.assertEqual(len({base.reviewed,first.reviewed,second.reviewed}),3)
        for key in (base.reviewed,second.reviewed):
            with self.assertRaisesRegex(ValueError,'PACKET_SCOPE_CHANGED'):
                self.case.build('create',extra=['--close-copy','--step-app','excel'],key=key)
        with self.assertRaisesRegex(ValueError,'CHECK_STEP_APP'):
            self.case.build(extra=['--step-app','word'])
        with self.assertRaisesRegex(ValueError,'STEP_OUT_OF_ORDER'):
            self.task('word','create')
        self.assertFalse(self.root.exists())

    def test_repeated_reply_never_edits_the_next_file(self):
        first=self.play('excel','create')
        self.assertEqual(first['status'],'checkpoint')
        self.assertFalse(first['complete'] or first['verified'])
        before={p:(p.stat().st_mtime_ns,p.read_bytes()) for p in self.root.rglob('*') if p.is_file()}
        repeat=self.play('excel')
        self.assertEqual(first['checkpoint'],repeat['checkpoint'])
        self.assertEqual(repeat['reused'],['excel'])
        self.assertEqual(before,{p:(p.stat().st_mtime_ns,p.read_bytes()) for p in self.root.rglob('*') if p.is_file()})
        self.assertEqual(self.play('notepad')['reason'],'STEP_OUT_OF_ORDER')
        self.assertEqual(self.issued,['excel'])
        self.assertEqual(self.play('word')['next_app'],'notepad')
        self.assertEqual(self.play('excel')['reason'],'STEP_ALREADY_PASSED')
        final=self.play('notepad')
        self.assertEqual(final['status'],'verified')
        self.assertTrue(final['verified'] and final['complete'])
        self.assertEqual(self.play('notepad')['receipt'],final['receipt'])
        self.assertEqual(self.issued,['excel','word','notepad'])

    def test_missing_close_acknowledgement_cannot_advance(self):
        self.case.stage('excel')
        p=self.root/'excel/batch-state.json'
        v=decode(p.read_bytes())
        del v['closed_generation']
        p.write_bytes(encode(v))
        self.assertEqual(self.play('word')['reason'],'STEP_OUT_OF_ORDER')
        self.assertEqual(self.play('excel')['reason'],'CLOSE_UNCONFIRMED')
        self.assertFalse(self.issued)

    def test_unexpected_later_data_stops_before_the_named_step(self):
        self.case.stage('excel')
        f=self.root/'notepad/extra.txt'
        f.write_bytes(b'not planned')
        self.assertEqual(self.play('word')['reason'],'STEP_NOT_PRISTINE')
        self.assertFalse(self.issued)
        self.assertEqual(f.read_bytes(),b'not planned')

    def test_mcp_rejects_additional_control_fields(self):
        for req in (dict(step_app=None),dict(step_app=True),dict(step_app='not-selected',close_copy=True),
                    dict(step_app='excel',apps=['word','notepad'],close_copy=True),
                    dict(step_app='excel',mode='verify'),dict(step_app='word',close_copy=False),
                    dict(step_app='word',close_copy=True,start_at=2)):
            with self.subTest(req=req),self.assertRaises(ValueError):packet.from_mcp(self.case.req|req)
        self.assertFalse(self.root.exists())

    def test_previous_receipt_must_match_every_time(self):
        self.case.stage('excel')
        (self.root/'excel-saved.json').write_bytes(b'{}')
        self.assertEqual(self.play('word')['reason'],'PACKET_RECEIPT_CHANGED')
        self.assertFalse(self.issued)

    def test_corrupt_or_fabricated_checkpoint_fails_independent_review(self):
        first=self.play('excel','create')
        job=self.task('excel','create')
        packet_steps.verify_checkpoint(job,first)
        for key,value in [('checkpoint','0'*64),('total',1),('verified',True),('complete',True),
                          ('step_app','word'),('positions',True),('next_app','notepad'),('documents',[]),
                          ('completed',['word'])]:
            with self.assertRaises(ValueError):packet_steps.verify_checkpoint(job,first|{key:value})
        forged=deepcopy(first)
        forged['documents'][0]['sha256']='0'*64
        forged['checkpoint']=packet_watch.token(job,forged['documents'])['proof']
        with self.assertRaises(ValueError):packet_steps.verify_checkpoint(job,forged)
        (self.root/'excel/result.xlsx').write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError,'FINAL_CHANGED'):packet_steps.verify_checkpoint(job,first)

    def test_worker_resumes_only_at_the_expected_sealed_prefix(self):
        self.case.stage('excel')
        job=self.task('word',watch=True)
        prior=self.case.ticket()
        def accept(first):
            def io(program,payload,progress,events,handler):
                self.assertEqual(payload['config']['step_app'],'word')
                self.assertEqual(payload['config']['mode'],'resume')
                handler(dict(previous_step=first,pid=8),8)
                return 0,dict(status='verified')
            with patch('packet_watch.launch',side_effect=io):
                return packet_watch.invoke(job,Progress(job.total))
        self.assertEqual(accept(prior)[2],prior)
        for invalid in [dict(prior,proof='0'*64),dict(prior,completed=False),dict(prior,completed=2)]:
            with self.assertRaises(ValueError):accept(invalid)
        self.assertFalse(self.issued)

    def test_unapproved_worker_cannot_announce_earlier_app(self):
        self.case.stage('excel')
        job=self.task('word',watch=True)
        def io(program,payload,progress,events,handler):
            handler(dict(point={},pid=1,app='excel'),1)
        with patch('packet_watch.launch',side_effect=io):
            with self.assertRaisesRegex(ValueError,'INVALID_WORKER_MESSAGE'):
                packet_watch.invoke(job,Progress(job.total))
        self.assertFalse(self.issued)


if __name__=='__main__':unittest.main()

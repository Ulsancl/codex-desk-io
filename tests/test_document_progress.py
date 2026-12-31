"""Progress inspection is offline and never repairs state, even for recoverable files."""
from contextlib import ExitStack
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tests'))
import test_document_set as sample
from batch_store import Input,Store
from jarvis_mcp import Session,TOOLS
from local_files import encode
from run_state import exclusive
import document_progress as progress
import packet


def snapshot(root):
    return {p.relative_to(root):(p.stat().st_mtime_ns,p.read_bytes()) for p in root.rglob('*') if p.is_file()}


def guard(case):
    for method in ('batch.execute','batch_store.Store.finish','batch_store.Store.write','batch_store.Store.advance',
                   'batch_store.publish','packet.publish','packet.run_packet','batch_window.Window.attach'):
        case.enter_context(patch(method,side_effect=AssertionError('unexpected '+method)))


class OneFile(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.out=root/'run'
        self.p=root/'selected.json'
        self.s=root/'source.txt'
        self.p.write_bytes(encode(dict(schema=1,app='notepad',checkpoint_every=2,items=[
            dict(line=1,value='private-a'),dict(line=2,value='private-b'),dict(line=3,value='private-c')])))
        self.s.write_bytes(b'\r\n\r\n')
        self.raw=b'private-a\r\nprivate-b\r\n'
        self.i=Input(self.p,self.s)
        with exclusive(self.out,False):self.store=Store(self.out,self.i,resume=False)
        self.req=dict(request=str(self.p),source=str(self.s),out=str(self.out))

    def inspect(self):
        before=snapshot(self.out)
        s=Session()
        with ExitStack() as scope:
            guard(scope)
            r=s.call('document_progress',self.req|dict(timing=True))
        self.assertIsNone(s.win)
        self.assertTrue(r['read_only'])
        self.assertFalse(r['opens_browser'] or r['opens_app'] or r['automatic_retry'] or r['live_checked'])
        self.assertIn('server_ms',r['timing'])
        self.assertEqual(snapshot(self.out),before)
        for text in ('private-',self.out.parent.name,'source.txt',self.store.state['token']):
            self.assertNotIn(text,str(r))
        return r

    def writing(self):
        self.store.begin()
        self.store.write('writing',attempted=2,writes=2)

    def saving(self):
        self.writing()
        self.store.acknowledged(2)
        self.store.write('saving')

    def finish(self):
        self.saving()
        self.store.work.write_bytes(self.raw)
        self.store.advance(self.raw,2)
        self.store.write('writing',attempted=3,writes=3)
        self.store.acknowledged(3)
        self.store.write('saving')
        last=self.raw+b'private-c'
        self.store.work.write_bytes(last)
        self.store.advance(last,3)

    def test_waiting_and_opening(self):
        self.assertEqual(self.inspect()['state'],'waiting')
        self.store.begin()
        self.assertEqual(self.inspect()['state'],'inspect_editor')
        self.store.work.unlink()
        self.assertEqual(self.inspect()['state'],'opening_unconfirmed')

    def test_write_intent_is_not_an_ack_or_save(self):
        self.writing()
        r=self.inspect()
        self.assertEqual(r['state'],'inspect_editor')
        self.assertEqual((r['matched_on_disk'],r['remaining']),(0,3))
        detail=r['documents'][0]
        self.assertEqual((detail['attempted_through'],detail['observed_through'],detail['first_unverified']),(2,0,1))

    def test_save_intent_alone_or_verified_saved_bytes(self):
        self.saving()
        r=self.inspect()
        self.assertEqual((r['state'],r['matched_on_disk']),('save_unconfirmed',0))
        self.store.work.write_bytes(self.raw)
        r=self.inspect()
        self.assertEqual((r['state'],r['recorded'],r['matched_on_disk']),('saved_unrecorded',0,2))
        self.assertEqual((r['remaining'],r['unrecorded']),(1,2))
        self.assertFalse(self.store.checkpoint(2).exists())
        self.store.checkpoint(2).write_bytes(self.raw)
        self.assertEqual(self.inspect()['unrecorded'],2)
        self.store.checkpoint(2).write_bytes(b'unexpected')
        self.assertEqual(self.inspect()['reason'],'CHECKPOINT_CHANGED')

    def test_external_disk_change_never_becomes_a_checkpoint(self):
        self.writing()
        self.store.work.write_bytes(self.raw)
        r=self.inspect()
        self.assertEqual((r['status'],r['reason'],r['verified_checkpoint']),
                         ('stopped','UNEXPECTED_DISK_CHANGE',0))
        self.assertIsNone(r['remaining'])
        self.assertIsNone(r['matched_on_disk'])

    def test_partial_or_broken_save_refuses_resume_advice(self):
        self.saving()
        for raw,code in [(b'private-a\r\n\r\n','PARTIAL_SAVE_REVIEW'),
                         (b'private-a\r\nanything\r\n','VALUE_CONFLICT'),
                         (b'\r\nprivate-b\r\n','NONCONTIGUOUS_SAVE')]:
            self.store.work.write_bytes(raw)
            self.assertEqual(self.inspect()['reason'],code)
        self.store.work.unlink()
        self.assertEqual(self.inspect()['reason'],'MISSING_WORKING_FILE')

    def test_complete_count_is_not_publication(self):
        self.finish()
        r=self.inspect()
        self.assertFalse(r['complete'])
        self.assertEqual((r['state'],r['remaining']),('check_publication',0))
        self.assertFalse(self.store.final.exists())
        self.store.finish()
        self.assertTrue(self.inspect()['complete'])
        self.store.final.write_bytes(b'bad')
        self.assertEqual(self.inspect()['reason'],'FINAL_CHANGED')
        self.store.final.unlink()
        self.assertEqual(self.inspect()['reason'],'MISSING_VERIFIED_OUTPUT')

    def test_work_changed_during_inspection(self):
        self.saving()
        self.store.work.write_bytes(self.raw)
        original=progress.Reads.check
        def race(reader):
            self.store.work.write_bytes(b'changed')
            original(reader)
        with patch.object(progress.Reads,'check',race):
            r=progress.from_mcp(self.req)
        self.assertEqual((r['status'],r['reason']),('stopped','PROGRESS_CHANGED'))

    def test_locked_cancelled_or_different_input(self):
        before=snapshot(self.out)
        with exclusive(self.out,True):
            self.assertEqual(progress.from_mcp(self.req)['reason'],'RUN_BUSY')
        self.assertEqual(before,snapshot(self.out))
        event=threading.Event()
        event.set()
        self.assertEqual(progress.from_mcp(self.req,event)['reason'],'REQUEST_CANCELLED')
        self.p.write_bytes(self.p.read_bytes()+b' ')
        self.assertEqual(self.inspect()['reason'],'BATCH_SCOPE_CHANGED')

    def test_missing_output_is_not_created(self):
        empty=self.out.parent/'new'
        r=progress.from_mcp(self.req|dict(out=str(empty)))
        self.assertEqual(r['reason'],'FILE_NOT_FOUND')
        self.assertFalse(empty.exists())

    def test_public_contract_is_read_only_and_absolute(self):
        spec=next(t for t in TOOLS if t['name']=='document_progress')
        self.assertTrue(spec['annotations']['readOnlyHint'])
        self.assertFalse(spec['annotations']['destructiveHint'] or spec['annotations']['openWorldHint'])
        for extra in [dict(out='relative'),dict(close_copy=True),dict(apps=['word']),dict(mode='resume'),
                      dict(approved=True),dict(launcher='anything'),dict(restore=True)]:
            with self.assertRaises(ValueError):progress.from_mcp(self.req|extra)
        self.assertEqual(progress.parse([str(self.s),'--request',str(self.p),'--out',str(self.out)]),self.req)


class DocumentSet(unittest.TestCase):
    def setUp(self):
        self.example=sample.PacketCase()
        self.addCleanup(self.example.doCleanups)
        self.example.setUp()
        self.src=self.example.src
        self.out=self.example.dest
        self.req=dict(source=str(self.src),out=str(self.out),apps=self.example.req['apps'])

    def inspect(self):
        before=snapshot(self.out)
        with ExitStack() as scope:
            guard(scope)
            answer=Session().call('document_progress',self.req)
        self.assertEqual(before,snapshot(self.out))
        return answer

    def test_packet_is_partly_done_without_launch(self):
        self.example.stage('excel')
        r=self.inspect()
        self.assertEqual(r['pending_app'],'word')
        self.assertEqual([v['state'] for v in r['documents']],['complete','waiting','waiting'])
        self.assertEqual(r['matched_on_disk'],len(self.example.plans['excel']['items']))
        self.assertFalse(r['complete'])

    def test_does_not_fill_missing_app_or_packet_receipts(self):
        self.example.stage('excel',seal=False)
        self.assertEqual(self.inspect()['state'],'check_app_receipt')
        self.assertFalse((self.out/'excel-saved.json').exists())

    def test_complete_requires_set_receipt(self):
        self.example.stage(*self.req['apps'])
        r=self.inspect()
        self.assertEqual(r['state'],'check_set_receipt')
        self.assertFalse(r['complete'] or (self.out/packet.FINAL).exists())
        p=self.example.build('resume')
        answer=packet.run_packet(p,packet.Progress(p.total))
        r=self.inspect()
        self.assertTrue(r['complete'])
        self.assertEqual(r['set_receipt'],answer['receipt'])
        (self.out/packet.FINAL).write_bytes(b'{}')
        self.assertEqual(self.inspect()['reason'],'PACKET_RESULT_CHANGED')

    def test_reordered_and_changed_prior_documents(self):
        self.example.stage('excel')
        self.req['apps']=list(reversed(self.req['apps']))
        self.assertEqual(self.inspect()['reason'],'PACKET_SCOPE_CHANGED')
        self.req['apps'].reverse()
        (self.out/'excel/result.xlsx').write_bytes(b'corrupt')
        self.assertEqual(self.inspect()['reason'],'FINAL_CHANGED')

    def test_cannot_skip_an_app(self):
        self.example.stage('word')
        self.assertEqual(self.inspect()['reason'],'PACKET_ORDER_CHANGED')

    def test_no_unexpected_files_in_an_unstarted_folder(self):
        self.example.stage('excel')
        (self.out/'notepad/unknown.txt').write_bytes(b'unexpected')
        self.assertEqual(self.inspect()['reason'],'INVALID_CHECKPOINT')


if __name__=='__main__':unittest.main()

"""No Windows apps or live processes. Check all durable states and crash boundaries on private fixtures."""
from pathlib import Path
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_document_progress as original
import test_document_set as packet_fixture
from batch_store import Store,STATE
from batch_records import digest
from batch_state import validate,MAX_GENERATION
from local_files import encode,decode
import document_progress


class Integrity(unittest.TestCase):
    def setUp(self):
        case=original.OneFile()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.c=case
        self.store=case.store
        self.state=case.out/STATE

    def altered(self,base,changes):
        for change in changes:
            with self.subTest(change=change):
                self.state.write_bytes(encode(base|change))
                before=original.snapshot(self.c.out)
                with self.assertRaisesRegex(ValueError,'INVALID_CHECKPOINT'):self.load()
                r=document_progress.from_mcp(self.c.req)
                self.assertEqual((r['status'],r['reason']),('stopped','INVALID_CHECKPOINT'))
                self.assertTrue(r['advice'])
                self.assertNotIn('documents',r)
                self.assertFalse(r['opens_app'] or r['opens_browser'])
                self.assertEqual(original.snapshot(self.c.out),before)

    def load(self):return Store(self.c.out,self.c.i,resume=True)

    def mark(self):
        self.c.finish()
        self.store.write('committed',closed_generation=1)
        self.store.finish()
        r=document_progress.from_mcp(self.c.req)
        self.assertEqual(r['state'],'complete')
        self.assertIsNone(r['documents'][0]['record_counts']['transfers'])
        return decode(self.state.read_bytes())

    def test_valid_document_does_not_imply_valid_attempt_history(self):
        s=self.mark()
        self.altered(s,[dict(writes=0),dict(writes=4),dict(saves=1),dict(saves=4),dict(saves=0),
                        dict(transfers=4),dict(transfers=1),dict(transfers=False),dict(result='unused'),
                        dict(lost=1),dict(lost=1,writes=4),dict(restarts=1),dict(exits=2),
                        dict(abandoned_saves=1),dict(generation=2),dict(observed=True),
                        dict(abandoned_copy='missing'),dict(editor_handoffs=1,handoff_attempts=0),
                        dict(retained=1),dict(recovered_save=1,editor_handoffs=1)])

    def test_zero_generation_and_opening_require_zero_unverified_positions(self):
        ready=decode(self.state.read_bytes())
        self.altered(ready,[dict(stage='opening'),dict(generation=1),dict(exits=1),
                            dict(editor_handoffs=1),dict(opening_rechecks=1),dict(abandoned_copy='missing')])
        self.state.write_bytes(encode(ready))
        self.load().begin()
        s=decode(self.state.read_bytes())
        self.altered(s,[dict(stage='ready'),dict(stage='committed'),dict(stage='saving'),
                        dict(stage='active',attempted=1,writes=1),dict(stage='writing'),
                        dict(attempted=1,writes=1),dict(closed_generation=1),dict(exits=1)])

    def test_unconfirmed_save_and_out_of_window_attempt_are_blocked(self):
        self.c.saving()
        s=decode(self.state.read_bytes())
        self.altered(s,[dict(observed=0),dict(observed=1),dict(confirmed_unsaved=1),
                        dict(attempted=3,writes=3,observed=3),dict(writes=1),dict(stage='active'),
                        dict(stage='committed'),dict(stage='restarting')])

    def test_legacy_record_without_new_optional_fields(self):
        s=self.mark()
        old={k:v for k,v in s.items() if k not in ('observed','transfers','closed_generation')}
        self.state.write_bytes(encode(old))
        before=original.snapshot(self.c.out)
        self.assertEqual(self.load().last(),self.store.final.read_bytes())
        self.assertEqual(document_progress.from_mcp(self.c.req)['state'],'complete')
        self.assertEqual(original.snapshot(self.c.out),before)

    def test_close_at_actual_final_exit_does_not_require_restart(self):
        self.c.saving()
        self.store.work.write_bytes(self.c.raw)
        self.store.advance(self.c.raw,2)
        self.store.write('writing',attempted=3,writes=3)
        self.store.acknowledged(3)
        self.store.write('saving')
        self.store.work.write_bytes(self.c.raw+b'private-c')
        self.store.reconcile(crash=True)
        self.store.write('restarting',closed_generation=1)
        result=self.load().finish()
        self.assertEqual((result['positions'],result['exits'],result['restarts']),(3,1,0))

    def test_no_counter_reset_or_second_copy_on_invalid_write(self):
        self.c.writing()
        before=original.snapshot(self.c.out)
        for changes in (dict(writes=0),dict(writes=5),dict(attempted=0),dict(saves=1),dict(another=0)):
            with self.assertRaisesRegex(ValueError,'INVALID_CHECKPOINT'):self.store.write('writing',**changes)
        with self.assertRaisesRegex(ValueError,'UNEXPECTED_SAVE_BOUNDARY'):
            self.store.advance(self.c.raw,2)
        self.assertEqual(original.snapshot(self.c.out),before)

    def test_generation_limit_stops_before_editing_the_last_valid_record(self):
        self.store.begin()
        record=decode(self.state.read_bytes())|dict(generation=MAX_GENERATION)
        self.state.write_bytes(encode(record))
        store=self.load()
        before=original.snapshot(self.c.out)
        with self.assertRaisesRegex(ValueError,'GENERATION_LIMIT'):store.begin()
        self.assertEqual(before,original.snapshot(self.c.out))

    def interrupt(self,missing=False):
        self.c.saving()
        if missing:self.store.work.unlink()
        else:self.store.work.write_bytes(b'')
        with patch.object(self.store.record,'put',wraps=self.store.record.put) as publish:
            self.store.reconcile(crash=True)
            self.assertEqual(publish.call_count,1)
        self.assertEqual((self.store.state['abandoned_saves'],self.store.state['restarts'],
                          self.store.state['exits'],self.store.state['lost']),(1,1,1,2))
        return self.store.work

    def check_interrupted(self,missing):
        work=self.interrupt(missing)
        before=original.snapshot(self.c.out)
        for _ in range(2):
            r=document_progress.from_mcp(self.c.req)
            self.assertEqual((r['state'],r['recorded'],r['remaining']),('interrupted_save_held',0,3))
            row=r['documents'][0]
            self.assertEqual(row['interrupted_copy'],'missing' if missing else 'incomplete')
            self.assertNotIn('abandoned_copy',row)
            counts=row['record_counts']
            self.assertEqual((counts['write_intents'],counts['through'],counts['earlier_uncommitted']),(2,0,2))
            self.assertNotIn(digest(b''),str(r))
            self.assertIn('advice',r)
            self.assertFalse(r['automatic_retry'] or r['complete'])
            self.load().reconcile(crash=False)
            self.assertEqual(original.snapshot(self.c.out),before)
        reloaded=self.load()
        self.assertEqual(reloaded.begin(),self.c.i.raw)
        self.assertNotIn('abandoned_copy',reloaded.state)
        self.assertEqual(reloaded.work.read_bytes(),self.c.i.raw)
        self.assertNotEqual(work,reloaded.work)
        if missing:self.assertFalse(work.exists())
        else:self.assertEqual(work.read_bytes(),b'')
        self.assertEqual((reloaded.state['generation'],reloaded.state['exits'],reloaded.state['lost']),(2,1,2))
        self.assertEqual(self.load().interruption_counts()['confirmed_unsaved'],2)

    def test_repeated_controller_loss_after_observed_empty_save(self):
        self.check_interrupted(False)

    def test_repeated_controller_loss_after_observed_missing_save(self):
        self.check_interrupted(True)

    def test_fault_without_observed_app_exit_does_not_qualify(self):
        self.c.saving()
        self.store.work.write_bytes(b'')
        before=original.snapshot(self.c.out)
        with self.assertRaises(ValueError):self.load().reconcile(crash=False)
        self.assertEqual(original.snapshot(self.c.out),before)
        self.assertNotIn('abandoned_copy',self.load().state)

    def test_unreadable_work_is_not_a_missing_save(self):
        self.c.saving()
        work=self.store.work
        original_stat=Path.lstat
        def deny(path):
            if path==work:raise PermissionError()
            return original_stat(path)
        before=original.snapshot(self.c.out)
        with patch.object(Path,'lstat',deny):
            with self.assertRaises(PermissionError):self.store.reconcile(crash=True)
            self.assertEqual(document_progress.from_mcp(self.c.req)['reason'],'FILE_ACCESS_DENIED')
        self.assertEqual(before,original.snapshot(self.c.out))

    def test_held_save_changed_between_inspection_and_reopening(self):
        work=self.interrupt()
        candidate=self.load()
        candidate.reconcile(crash=False)
        work.write_bytes(self.c.raw)
        before=original.snapshot(self.c.out)
        for attempt in (candidate.begin,lambda:self.load().reconcile(crash=False)):
            with self.assertRaisesRegex(ValueError,'UNEXPECTED_DISK_CHANGE'):attempt()
        inspected=document_progress.from_mcp(self.c.req)
        self.assertEqual(inspected['reason'],'UNEXPECTED_DISK_CHANGE')
        self.assertIsNone(inspected['matched_on_disk'])
        self.assertEqual(original.snapshot(self.c.out),before)

    def test_interrupted_state_cannot_be_reapplied_as_a_second_exit(self):
        self.interrupt()
        before=original.snapshot(self.c.out)
        with self.assertRaisesRegex(ValueError,'UNEXPECTED_DISK_CHANGE'):self.load().reconcile(crash=True)
        self.assertEqual(before,original.snapshot(self.c.out))

    def test_previous_checkpoint_survives_a_second_failed_interval(self):
        self.c.saving()
        s=self.store
        s.work.write_bytes(self.c.raw)
        s.advance(self.c.raw,2)
        s.write('writing',attempted=3,writes=3)
        s.acknowledged(3)
        s.write('saving')
        s.work.write_bytes(b'')
        s.reconcile(crash=True)
        c=self.load()
        self.assertEqual(c.begin(),self.c.raw)
        self.assertEqual(c.state['committed'],2)
        c.write('writing',attempted=3,writes=4,transfers=4)
        c.acknowledged(3)
        c.write('saving')
        c.work.write_bytes(self.c.raw+b'private-c')
        c.advance(c.work.read_bytes(),3)
        done=c.finish()
        self.assertEqual((done['positions'],done['attempts'],done['uncommitted']),(3,4,1))
        self.assertEqual(document_progress.from_mcp(self.c.req)['state'],'complete')

    def test_legacy_handoff_not_all_counters_were_recorded(self):
        s=self.mark()
        historical=s|dict(editor_handoffs=1,retained=1)
        validate(historical,s['job'],3,2)
        with self.assertRaisesRegex(ValueError,'INVALID_CHECKPOINT'):
            validate(historical|dict(retained=3),s['job'],3,2)

    def test_repeated_verification_uses_one_audit_but_rereads_every_file(self):
        self.mark()
        import batch_store
        with patch('batch_store.compare',wraps=batch_store.compare) as audit:
            loaded=self.load()
            first=loaded.finish()
            first['formulas']['not_a_real_count']=5000
            again=loaded.finish()
            self.assertEqual(again['formulas'],{})
            self.assertEqual(audit.call_count,1)
            self.assertIsNotNone(audit.call_args.kwargs['formula_report'])
            self.assertEqual(self.load().finish()['formulas'],{})
            self.assertEqual(audit.call_count,2)
            for f,reason in [(loaded.final,'FINAL_CHANGED'),(loaded.checkpoint(3),'CHECKPOINT_CHANGED'),
                            (self.c.s,'BATCH_INPUT_CHANGED'),(self.c.p,'BATCH_INPUT_CHANGED'),
                            (self.state,'PROGRESS_CHANGED')]:
                original=f.read_bytes()
                stamp=f.stat()
                # The record and every byte source still matter after the cached audit.
                f.write_bytes(bytes([original[0]^1])+original[1:])
                os.utime(f,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
                with self.subTest(file=f.suffix),self.assertRaisesRegex(ValueError,reason):loaded.finish()
                f.write_bytes(original)
                self.assertTrue(loaded.finish()['reused'])
            self.assertEqual(audit.call_count,2)

    def test_changed_digest_never_uses_success_from_a_different_checkpoint(self):
        self.mark()
        st=self.load()
        raw=st.last()
        bad=raw.replace(b'private-a',b'wrong-val')
        self.assertNotEqual(raw,bad)
        with self.assertRaisesRegex(ValueError,'CHECKPOINT_CHANGED'):st.audit_final(bad)
        st.state['sha']=digest(bad)
        for _ in range(2):
            with self.assertRaisesRegex(ValueError,'VALUE_CONFLICT'):st.audit_final(bad)

    def test_changed_model_reruns_packet_guard_even_if_saved_bytes_match(self):
        case=packet_fixture.PacketCase()
        self.addCleanup(case.doCleanups)
        case.setUp()
        import packet
        spec=case.build().inputs['excel']
        root=case.dest.parent/'model'
        root.mkdir()
        s=packet.StudyStore(root,spec,case.model,resume=False)
        with patch('packet_guard.validate',wraps=packet.packet_guard.validate) as check:
            s.last()
            s.last()
            self.assertEqual(check.call_count,1)
            s.model=dict(case.model,title='altered description')
            with self.assertRaises(ValueError):s.last()
            with self.assertRaises(ValueError):s.last()
            self.assertEqual(check.call_count,3)

    def test_recovery_markers_cannot_claim_unchanged_work(self):
        self.interrupt()
        row=decode(self.state.read_bytes())
        self.altered(row,[dict(abandoned_copy=row['sha']),dict(abandoned_copy=''),dict(abandoned_copy=None),
                          dict(abandoned_saves=0),dict(abandoned_copy='../a'),dict(abandoned_saves=2)])


class TruncatedContainers(unittest.TestCase):
    def test_partial_office_copy_never_overwrites_source_or_becomes_a_save(self):
        for app in ('excel','word'):
            case=packet_fixture.PacketCase()
            self.addCleanup(case.doCleanups)
            case.setUp()
            spec=case.build().inputs[app]
            root=case.dest.parent/('trial-'+app)
            root.mkdir()
            s=Store(root,spec,resume=False)
            s.begin()
            s.write('writing',attempted=1,writes=1,transfers=1)
            s.acknowledged(1)
            s.write('saving')
            work=s.work
            raw=b'PK\x03\x04unwritten'
            work.write_bytes(raw)
            with self.assertRaises(ValueError):s.reconcile(crash=False)
            s.reconcile(crash=True)
            self.assertEqual(s.state['abandoned_copy'],digest(raw))
            held=Store(root,spec,resume=True)
            held.reconcile(crash=False)
            self.assertEqual(held.begin(),spec.raw)
            self.assertEqual(work.read_bytes(),raw)
            self.assertFalse(s.final.exists())
            self.assertEqual(spec.source.read_bytes(),spec.raw)


if __name__=='__main__':unittest.main()

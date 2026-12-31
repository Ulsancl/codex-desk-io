"""No Office calls or user input. Exercise the lifetime of the main-story proof."""
from contextlib import contextmanager
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

BASE=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows/scripts')]
import word_revisions as revisions
import batch


class Office:
    def __init__(self):
        self.track=False
        self.events=[]
        self.values={}
        self.story=1

    def scalar(self,obj,name):
        if name=='TrackRevisions':return self.track
        if name=='StoryType':return self.story
        if name=='Count':return self.values.get(obj,0)
        raise AssertionError('No other property permitted')

    @contextmanager
    def child(self,obj,name):
        assert name=='Revisions'
        self.events.append(obj)
        yield obj


class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.client=Office()
        self.cancelled=False
        self.ticks=5
        self.now=10**10
        self.enterContext(patch.object(revisions.time,'perf_counter_ns',side_effect=lambda:self.now))
        win=SimpleNamespace(last_input_tick=lambda:self.ticks)
        context=SimpleNamespace(plan=SimpleNamespace(app='word'),win=win)
        self.editor=SimpleNamespace(ctx=context,client=self.client,excel=False,check=self.check)
        self.doc=object()
        self.cell=object()

    def check(self):
        if self.cancelled:raise ValueError('ESC_STOPPED')

    def scope(self,size=8):
        return revisions.write_group(self.editor,self.doc,size)

    def review(self,guard):
        revisions.target(self.client,self.cell,guard,self.doc)

    def test_reenter_does_not_reuse_a_previous_zero(self):
        with self.scope() as proof:
            for _ in range(8):self.review(proof)
            self.assertEqual(self.client.events,[self.doc])
        self.assertEqual(self.client.events,[self.doc]*2)
        with self.assertRaisesRegex(ValueError,'WORD_SCOPE_CHANGED'):self.review(proof)
        self.assertIsNone(proof.doc)
        self.assertIsNone(proof.epoch)
        self.client.values[self.doc]=1
        with self.scope() as second:
            self.assertIsNone(second)
            self.review(second)
        self.assertEqual(self.client.events,[self.doc]*3+[self.cell])

    def test_ranges_with_revisions_still_stop(self):
        self.client.values={self.doc:1,self.cell:1}
        with self.scope() as guard:
            self.assertIsNone(guard)
            with self.assertRaisesRegex(ValueError,'COMPLEX_WORD_TARGET'):self.review(guard)
        self.assertEqual(self.client.events,[self.doc,self.cell])

    def test_pre_save_and_short_runs_read_each_range(self):
        with self.scope(3) as guard:
            self.assertIsNone(guard)
            for _ in range(3):self.review(guard)
        self.review(None)
        self.assertEqual(self.client.events,[self.cell]*4)

    def test_limit_and_scope(self):
        self.editor.excel=True
        with self.assertRaisesRegex(ValueError,'WORD_SCOPE_CHANGED'),self.scope():pass
        self.editor.excel=False
        with self.assertRaisesRegex(ValueError,'WORD_SCOPE_CHANGED'),self.scope(33):pass
        with self.scope() as proof:
            for client,doc in ((self.client,object()),(Office(),self.doc)):
                with self.assertRaisesRegex(ValueError,'WORD_SCOPE_CHANGED'):proof.confirm(client,doc)

    def test_non_body_ranges_never_share_the_proof(self):
        with self.scope() as guard:
            for bad in (None,True,0,6,7,9):
                self.client.story=bad
                with self.assertRaisesRegex(ValueError,'MAIN_TEXT_REQUIRED'):self.review(guard)

    def test_independent_full_inspection_after_timeout_or_input(self):
        with self.scope() as guard:
            self.review(guard)
            self.now+=revisions.MAX_NS-1
            self.review(guard)
            self.assertEqual(self.client.events,[self.doc])
            self.now+=1
            self.review(guard)
            self.ticks+=1
            self.review(guard)
            self.ticks=0
            self.review(guard)
            self.now-=1
            self.review(guard)
            self.assertEqual(self.client.events,[self.doc]*5)
        self.assertEqual(self.client.events,[self.doc]*6)

    def test_revision_after_user_activity_blocks_before_write(self):
        with self.assertRaisesRegex(ValueError,'WORD_REVISIONS_CHANGED'),self.scope() as proof:
            self.review(proof)
            self.client.values[self.doc]=1
            self.ticks+=1
            proof.confirm(self.client,self.doc)
            self.fail('unexpected insertion')
        self.assertFalse(proof.active)
        self.assertIn('WORD_REVISIONS_CHANGED',batch.NO_RESTART)

    def test_revision_without_input_blocks_at_boundary(self):
        with self.assertRaisesRegex(ValueError,'WORD_REVISIONS_CHANGED'),self.scope() as proof:
            self.review(proof)
            self.client.values[self.doc]=1
        self.assertFalse(proof.active)

    def test_tracking_switch_or_escape_terminates_group(self):
        with self.assertRaisesRegex(ValueError,'WORD_NOT_EDITABLE'),self.scope() as proof:
            self.review(proof)
            self.client.track=True
        self.assertFalse(proof.active)
        self.client.track=False
        with self.assertRaisesRegex(ValueError,'ESC_STOPPED'),self.scope() as proof:
            self.cancelled=True
            self.ticks+=1
            self.review(proof)
        self.assertFalse(proof.active)

    def test_missing_or_invalid_count_is_not_a_clean_document(self):
        for bad in (None,False,-1,0.0,'0'):
            self.client.values[self.doc]=bad
            with self.assertRaisesRegex(ValueError,'REVISION_COUNT_UNAVAILABLE'),self.scope():pass
        self.assertIn('REVISION_COUNT_UNAVAILABLE',batch.NO_RESTART)

    def test_other_exception_is_not_masked_by_exit_checks(self):
        with self.assertRaisesRegex(ValueError,'APP_EXITED'),self.scope() as proof:
            self.review(proof)
            self.cancelled=True
            raise ValueError('APP_EXITED')
        self.assertFalse(proof.active)
        self.assertEqual(self.client.events,[self.doc])


if __name__=='__main__':unittest.main()

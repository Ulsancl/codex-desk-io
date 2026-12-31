"""Only fixed phase labels and elapsed durations are reportable."""
from pathlib import Path
import sys
import unittest
import json
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/scripts')]
from phase_clock import Phases,safe_summary


class Durations(unittest.TestCase):
    def test_no_clock_when_disabled(self):
        t=Phases(False,now=lambda:1/0)
        t.mark('write')
        t.restore({},4)
        self.assertEqual(t.result(),{})

    def test_repeated_phases_do_not_overlap(self):
        times=iter([0,1_000_000,3_000_000,4_000_000,7_000_000])
        t=Phases(True,now=times.__next__)
        t.mark('open_editor')
        t.mark('save')
        t.mark('open_editor')
        out=t.result()['profile']
        self.assertEqual(out['stages_ms'],dict(prepare=1.,open_editor=5.,save=1.))
        self.assertEqual(out['longest'],'open_editor')
        self.assertIsNone(out['approval_wait_ms'])
        self.assertAlmostEqual(out['measured_ms'],sum(out['stages_ms'].values()))

    def test_handoff_can_preserve_elapsed_but_no_wall_clock(self):
        ticks=iter([6_000_000,7_000_000,11_000_000])
        t=Phases(True,now=ticks.__next__)
        t.restore(dict(write=1_000_000,open_editor=3_000_000),1_000_000)
        out=t.summary()
        self.assertEqual(out['measured_ms'],10)
        self.assertEqual(out['stages_ms']['handoff_gap'],2)
        self.assertEqual(out['stages_ms']['recover_editor'],4)
        self.assertFalse(out['partial'])

    def test_only_known_durations_cross_process_boundaries(self):
        self.assertIsNone(safe_summary(dict(stages_ms={'private':1})))
        for x in (-1,1_000_001,True,float('nan'),{},'text'):
            self.assertIsNone(safe_summary(dict(stages_ms=dict(save=x))))
        raw={'stages_ms':dict(inspect=0.52,save=2.8),'longest':'private','document':'private',
             'approval_wait_ms':234,'partial':False}
        clean=safe_summary(raw)
        self.assertNotIn('private',json.dumps(clean))
        self.assertIsNone(clean['approval_wait_ms'])
        self.assertEqual(clean['longest'],'save')

    def test_missing_or_untrusted_timer_cannot_supply_new_labels(self):
        ticks=iter([4,5,6])
        t=Phases(True,now=ticks.__next__)
        t.restore({'private':1},0)
        out=t.summary()
        self.assertTrue(out['partial'])
        self.assertNotIn('private',json.dumps(out))
        self.assertIsNone(out['approval_wait_ms'])

    def test_exit_to_ready_is_a_non_additive_elapsed_interval(self):
        ticks=iter([0,1_000_000,2_000_000,3_000_000,10_000_000,12_000_000,15_000_000])
        t=Phases(True,now=ticks.__next__)
        t.event('app_ready')
        t.mark('reconcile')
        t.event('app_exit')
        t.mark('open_editor')
        t.mark('inspect')
        t.event('app_ready')
        summary=t.summary()
        self.assertEqual(summary['exit_to_ready_ms'],[10])
        self.assertEqual(summary['stages_ms']['reconcile'],2)
        self.assertEqual(sum(summary['stages_ms'].values()),15)
        self.assertEqual(summary['measured_ms'],15)


if __name__=='__main__':unittest.main()

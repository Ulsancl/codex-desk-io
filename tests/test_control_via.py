"""Ordered desktop observations, including a round trip that ends where it started."""
from __future__ import annotations
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_desktop_control import Surface,selector,rule,control,runner,TOOLS
from control_model import Model,values
import desktop_progress as journal


def tab(selected):
    return {key:'selected' if selected==key else 'clear' for key in ('home','insert','review')}


def visible(selected):
    return {k:control(state,x=20+i*60,role='tab_item') for i,(k,state) in enumerate(tab(selected).items())}


def request(*,extra=False):
    route=['home','insert']+(['review'] if extra else [])+['home']
    return dict(app='word',hwnd=42,document='Sample.docx',selectors=[selector(k,'tab_item') for k in tab('home')],
                goal=tab('home'),via=[dict(id='visit_'+v,goal=tab(v)) for v in route[1:-1]],
                actions=[rule(v,tab(u),tab(v)) for u,v in zip(route,route[1:])],max_steps=len(route)-1)


class Tabs(Surface):
    def __init__(self,extra=False):
        super().__init__()
        self.screen=visible('home')
        self.win=NS(tick64=lambda:100)
        self.identity=(42,1122,33,'word','OpusApp','digest',())
        self.source=None
        self.return_wait_ms=1800
        self.target,self.model=runner.parse(request(extra=extra))
        self.seen=[]
        self.surprise=None

    def wait_for_return(self,seconds):self.pause(.025)

    def prepare(self,op,screen):
        self.delivery='not_sent'
        return super().prepare(op,screen)

    def dispatch(self,k):
        self.delivery='sent'
        self.clicks.append(k)
        self.screen=visible(k)
        if self.surprise:self.surprise(k)
        return True

    def execute(self):
        return runner.execute(self.model,self,now=lambda:self.time,pause=self.pause,
                              proposed=[step.name for step in self.model.actions])


class Waypoints(unittest.TestCase):
    def saved(self):
        d=Tabs()
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        f=Path(tmp.name)/journal.FILE
        d.journal=journal.Journal(str(f),d.target,d)
        return d,dict(checkpoint=str(f),receipt_key=d.journal.key.hex())

    def test_finally_home_does_not_mean_insert_was_visited(self):
        d=Tabs()
        self.assertTrue(d.model.complete(values(d.screen),1))
        self.assertFalse(d.model.complete(values(d.screen),0))
        self.assertEqual([a.press for a in d.model.route(d.screen)],['insert','home'])
        self.assertEqual(d.model.route(d.screen,reached=1),[])
        self.assertEqual(d.model.route(d.screen,{'insert'}),None)
        self.assertEqual(d.clicks,[])

    def test_prediction_requires_explicit_actions_and_correct_step_limit(self):
        d=Tabs(extra=True)
        d.model.limit=2
        self.assertIsNone(d.model.route(d.screen))
        result=d.execute()
        self.assertEqual(result['reason'],'NO_VERIFIED_ROUTE')
        self.assertFalse(result['observed_via'] or d.clicks)

    def test_via_does_not_create_inferred_clicks_or_allow_ambiguous_facts(self):
        base=request()
        for change in (dict(via=[]),dict(via=None),dict(actions=None),dict(via='insert'),dict(via=[{}]),
                       dict(via=[dict(id='dup',goal=tab('home'))]),dict(via=base['via']*2),
                       dict(via=base['via']*6),dict(via=[dict(id='a',goal={'unknown':'on'})]),
                       dict(via=[dict(id='a',goal={'home':'on'})]),
                       dict(via=[dict(id='a',goal=tab('insert'),click=True)])):
            with self.assertRaises(ValueError):runner.parse(base|change)
        for missing in ('goal','actions'):
            with self.assertRaises(ValueError):runner.parse({k:v for k,v in base.items() if k!=missing})

    def test_completed_prefix_is_updated_only_in_order(self):
        d=Tabs(extra=True)
        m=d.model
        self.assertEqual(m.advance(tab('review'),0),0)
        self.assertEqual(m.advance(tab('review'),1),2)
        self.assertEqual(m.advance(tab('home'),0),0)
        self.assertEqual(m.advance(tab('home'),2),2)
        for invalid in (-1,3,False,1.1):
            with self.assertRaisesRegex(ValueError,'CHECK_INTERMEDIATE_PROGRESS'):m.route(d.screen,reached=invalid)

    def test_three_real_transitions_require_two_ordered_intermediates(self):
        d=Tabs(extra=True)
        r=d.execute()
        self.assertTrue(r['verified'])
        self.assertEqual(d.clicks,['insert','review','home'])
        self.assertEqual(r['observed_via'],[dict(id='visit_insert',after_clicks=1),dict(id='visit_review',after_clicks=2)])
        self.assertEqual(r['required_via'],2)
        self.assertEqual(r['state'],tab('home'))

    def test_already_visible_intermediate_is_observed_before_input(self):
        d=Tabs()
        d.screen=visible('insert')
        r=d.execute()
        self.assertTrue(r['verified'])
        self.assertEqual(d.clicks,['home'])
        self.assertEqual(r['observed_via'],[dict(id='visit_insert',after_clicks=0)])

    def test_unstable_initial_intermediate_does_not_count(self):
        d=Tabs()
        d.read=Mock(side_effect=[visible('insert'),visible('home')])
        r=d.execute()
        self.assertEqual(r['reason'],'INTERMEDIATE_GOAL_CHANGED')
        self.assertFalse(d.clicks or r['observed_via'])

    def test_one_flash_of_insert_cannot_be_counted_as_a_visit(self):
        d=Tabs()
        seen=[]
        def read(*,full):
            if d.clicks:
                seen.append(1)
                if len(seen)>1:return visible('home')
            return d.screen.copy()
        d.read=read
        r=d.execute()
        self.assertEqual(r['reason'],'EFFECT_UNCONFIRMED')
        self.assertFalse(r['observed_via'])
        self.assertEqual(d.clicks,['insert'])
        self.assertTrue(r['needs_recheck'])

    def test_never_replay_after_focus_gap(self):
        d=Tabs()
        original=d.read
        raised=[]
        def gap(*,full):
            if d.clicks and not raised:
                raised.append(True)
                raise ValueError('FOREGROUND_CHANGED')
            return original(full=full)
        d.read=gap
        r=d.execute()
        self.assertEqual(d.clicks,['insert','home'])
        self.assertEqual(len(r['interruptions']),1)
        self.assertTrue(r['verified'] and r['interruptions'][0]['restored'])

    def test_no_reused_target_after_unexpected_detour(self):
        d=Tabs(extra=True)
        def detour(k):
            if k=='review':d.screen=visible('insert')
        d.surprise=detour
        r=d.execute()
        self.assertEqual(r['reason'],'EFFECT_UNCONFIRMED')
        self.assertEqual(d.clicks,['insert','review'])
        self.assertEqual(len(r['observed_via']),1)

    def test_receipt_before_first_click_is_not_equivalent_to_a_round_trip(self):
        d,args=self.saved()
        d.journal.save([])
        record=journal.inspect_record(args)[1]
        current=journal.reconcile(d,record)
        self.assertFalse(current['goal_observed'])
        self.assertEqual(current['remaining_candidates'],[1,2])
        self.assertEqual(current['observed_via_now'],0)
        self.assertFalse(d.clicks)

    def test_ambiguous_first_click_cannot_be_inferred_from_the_home_tab(self):
        d,args=self.saved()
        d.journal.save([dict(action='use_insert',verified=False,delivery='unknown')])
        record=journal.inspect_record(args)[1]
        current=journal.reconcile(d,record)
        self.assertEqual(current['decision'],'unresolved')
        self.assertFalse(current['goal_observed'])
        d.screen=visible('insert')
        current=journal.reconcile(d,record)
        self.assertEqual(current['remaining_candidates'],[2])
        self.assertEqual(current['observed_via_now'],1)
        self.assertFalse(d.clicks)

    def test_reconnected_reader_needs_the_exact_original_path_of_goals(self):
        d,args=self.saved()
        r=d.execute()
        self.assertTrue(r['verified'])
        history=journal.query(args)
        self.assertEqual(history['observed_via_at_record'],1)
        self.assertEqual(history['confirmed_steps'],[1,2])
        self.assertNotIn('visit_insert',Path(args['checkpoint']).read_text())
        with patch.object(runner,'bind',return_value=d):
            result=journal.query(args|dict(inspect=request()),d.win)
        self.assertTrue(result['goal_observed'] and result['screen_checked'])
        no_via=request()
        no_via.pop('via')
        with self.assertRaisesRegex(ValueError,'DESKTOP_SCOPE_CHANGED'):
            journal.query(args|dict(inspect=no_via),d.win)

    def test_invalid_stage_record_is_rejected(self):
        d,args=self.saved()
        self.assertTrue(d.execute()['verified'])
        record=journal.inspect_record(args)[1]
        for update in (dict(reached=0),dict(reached=2),dict(reached=True),dict(required_via=-1),
                       dict(required_via=6),dict(schema=1),dict(schema=True)):
            with self.assertRaisesRegex(ValueError,'BAD_DESKTOP_RECORD'):journal.validate(record|update)

    def test_new_plan_discloses_traversal_and_every_allowed_alternative(self):
        d=Tabs()
        with patch.object(runner,'bind',return_value=d):
            grant,plan=runner.plan(d.win,request())
        self.assertEqual(plan['via_ids'],['visit_insert'])
        self.assertFalse(plan['already_met'])
        self.assertEqual(plan['predicted'],['use_insert','use_home'])
        self.assertEqual(plan['allowed_actions'],plan['predicted'])
        self.assertTrue(grant)
        self.assertFalse(d.clicks)
        details={row['name']:row['inputSchema']['properties'] for row in TOOLS}
        self.assertIn('via',details['desktop_plan'])
        self.assertNotIn('via',details['desktop_run'])


if __name__=='__main__':unittest.main()

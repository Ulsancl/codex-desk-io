"""Goal search, policy boundaries and interrupted command delivery. No real window or input."""
from pathlib import Path
from types import SimpleNamespace as NS
from contextlib import nullcontext
from unittest.mock import Mock,patch
import sys,unittest
BASE=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows/scripts')]
import desktop_control as runner
from control_model import Model,delta,values
import semantic_controls
from jarvis_mcp import Session,TOOLS


def selector(k,role='checkbox',name=None):
    return dict(id=k,role=role,name_is=name or k.upper())


def control(value,x=10,enabled=True,role='checkbox'):
    return dict(role=role,box=[x,5,28,12],point=[x+14,11],state=value,enabled=enabled)


def rule(press,when,expect):
    return dict(id='use_'+press,press=press,when=when,expect=expect)


def example(limit=6):
    return Model([selector('a'),selector('b'),selector('summary','button'),selector('done','text')],
                 {'a':'on','b':'on','done':'shown'},
                 [rule('a',{'a':'off'},{'a':'on'}),rule('b',{'b':'off'},{'b':'on'}),
                  rule('summary',{'a':'on','b':'on'},{'done':'shown'})],limit=limit)


def view(a='off',b='off'):
    return dict(a=control(a),b=control(b,50),summary=control('enabled',90,role='button'))


class Surface:
    def __init__(self):
        self.screen=view()
        self.time=0
        self.clicks=[]
        self.refreshes=[]
        self.delivery='not_sent'
        self.side_effect=None
        self.before=None
        self.reads=0
        self.preflights=0

    def read(self,*,full=False):
        self.reads+=1
        return dict(self.screen)

    def settle(self):
        return self.read()

    def prepare(self,operation,screen):
        self.preflights+=1
        if self.before:
            callback,self.before=self.before,None
            callback()
            return None,self.read()
        self.refreshes.append(screen[operation.press]['box'])
        return operation.press,screen

    def dispatch(self,who):
        self.delivery='sent'
        self.clicks.append(who)
        if self.side_effect:return self.side_effect(who)
        if who=='summary':self.screen['done']=control('shown',136,role='text')
        else:self.screen[who]=control('on')
        return True

    def pause(self,amount):self.time+=amount

    def run(self,model=None):
        return runner.execute(model or example(),self,proposed=['use_a','use_b','use_summary'],
                              now=lambda:self.time,pause=self.pause)


class Search(unittest.TestCase):
    def test_shortest_route_is_conditional_and_state_driven(self):
        m=example()
        self.assertEqual([e.press for e in m.route(view())],['a','b','summary'])
        self.assertEqual([e.press for e in m.route(view('on'))],['b','summary'])
        self.assertIsNone(example(2).route(view()))
        self.assertIsNone(m.route(view(),{'a'}))

    def test_shortcut_selected_instead_of_longer_path(self):
        m=example()
        rules=[rule('a',{'a':'off'},{'a':'on'}),rule('b',{'b':'off'},{'b':'on'}),
               rule('summary',{'summary':'enabled'},{'done':'shown','a':'on','b':'on'})]
        m=Model(list(m.targets.values()),m.goals,rules)
        self.assertEqual([s.press for s in m.route(view())],['summary'])

    def test_goal_plans_checkboxes_and_tab_selections_but_not_arbitrary_buttons(self):
        for kind,initial,end in [('checkbox','on','off'),('radio','clear','selected'),('tab_item','clear','selected')]:
            m=Model([selector('x',kind)],{'x':end})
            self.assertEqual(m.route({'x':control(initial,role=kind)})[0].press,'x')
            self.assertEqual(m.route({'x':control(end,role=kind)}),[])
            self.assertIsNone(m.route({'x':control('unknown',role=kind)}))
        self.assertIsNone(Model([selector('x','button')],{'x':'disabled'}).route({'x':control('enabled',role='button')}))

    def test_missing_is_not_off_and_disabled_controls_do_not_start(self):
        m=Model([selector('x')],{'x':'on'})
        for observed in ({},{'x':control('off',enabled=False)},{'x':control('unknown')}):
            self.assertIsNone(m.route(observed))
        self.assertEqual(values({'x':control('unknown')}),{})

    def test_unknown_rules_labels_fields_limits_and_roles_fail_closed(self):
        for args in [([],),([selector('a')]*2,),([selector('a'),selector('b',name='A')],),
                     ([selector('a','edit')],),([selector('a',name='\tname')],),
                     ([selector('a')|dict(point=[2,3])],),([selector('a',name='x\u202e')],),
                     ([selector('a')],{'b':'on'}),([selector('a')],{'a':'enabled'}),
                     ([selector('a')],{'a':'on'},[rule('a',{'a':'off'},{'a':'off'})]),
                     ([selector('a')],{'a':'on'},None,0),([selector('a')],{'a':'off'},None,True),
                     ([selector('a')],None,None,1,90000),([selector(str(i)+'x') for i in range(13)],)]:
            with self.subTest(inputs=args),self.assertRaises(ValueError):Model(*args)

    def test_only_explicitly_allowed_app_and_document_arguments(self):
        req=dict(app='word',document='trial.docx',hwnd=17,selectors=[selector('x')])
        runner.parse(req)
        for update in (dict(hwnd=True),dict(hwnd=0),dict(app='unknown'),dict(app='vscode'),
                       dict(app='sumatra'),dict(goals={}),dict(goal=None),dict(approval=True),
                       dict(key='a'),dict(preview=1),dict(document='../task.docx')):
            with self.assertRaises(ValueError):runner.parse(req|update)

    def test_never_click_read_only_label_or_ambiguous_toggle(self):
        for target in ('text','checkbox','radio'):
            with self.assertRaises(ValueError):
                Model([selector('value',target),selector('x')],{'x':'on'},
                      [rule('value',{'x':'off'},{'x':'on'})])

    def test_reports_appearance_motion_and_semantics_separately(self):
        diff=delta(dict(a=control('off'),b=control('on')),dict(a=control('on',17),c=control('off')))
        self.assertEqual(diff,dict(appeared=['c'],gone=['b'],moved=['a'],state_changed=['a']))


class Loop(unittest.TestCase):
    def test_replans_after_extra_effect_and_reads_target_after_motion(self):
        s=Surface()
        def effect(who):
            if who=='a':
                s.screen.update(a=control('on'),b=control('on',50),summary=control('enabled',173,role='button'))
            else:s.screen.update(done=control('shown',192,role='text'))
            return True
        s.side_effect=effect
        result=s.run()
        self.assertTrue(result['verified'])
        self.assertEqual((result['clicks'],result['confirmed'],result['replans']),(2,2,1))
        self.assertEqual(s.clicks,['a','summary'])
        self.assertEqual(s.refreshes[1][0],173)
        self.assertEqual(result['steps'][0]['moved'],['summary'])

    def test_already_done_never_dispatches(self):
        s=Surface()
        s.screen=view('on','on')|dict(done=control('shown',role='text'))
        result=s.run()
        self.assertTrue(result['verified'])
        self.assertFalse(result['steps'] or s.clicks)

    def test_layout_change_before_dispatch_discards_coordinates(self):
        s=Surface()
        s.before=lambda:s.screen.update(a=control('on'),b=control('off',174))
        result=s.run()
        self.assertTrue(result['verified'])
        self.assertEqual(s.clicks,['b','summary'])
        self.assertEqual(result['layout_rechecks'],1)
        self.assertEqual(s.refreshes[0][0],174)

    def test_changed_pixels_are_not_a_semantic_confirmation(self):
        s=Surface()
        s.side_effect=lambda _:True
        result=s.run()
        self.assertEqual(result['reason'],'EFFECT_UNCONFIRMED')
        self.assertEqual(s.clicks,['a'])
        self.assertEqual(result['confirmed'],0)
        self.assertTrue(result['needs_recheck'])
        self.assertFalse(result['automatic_retry'])

    def test_partial_permanent_change_does_not_repeat_the_first_control(self):
        s=Surface()
        def effect(who):
            if who=='a':s.screen['a']=control('on')
            if who=='b':s.screen.update(a=control('off'),b=control('on'))
            return True
        s.side_effect=effect
        result=s.run()
        self.assertEqual(result['reason'],'NO_VERIFIED_ROUTE')
        self.assertEqual(s.clicks,['a','b'])

    def test_preflight_scene_change_only_repeats_observation(self):
        s=Surface()
        real=s.dispatch
        attempts=[]
        def dispatch(data):
            attempts.append(1)
            if len(attempts)==1:
                s.delivery='not_sent'
                raise ValueError('SCENE_CHANGED')
            return real(data)
        s.dispatch=dispatch
        result=s.run()
        self.assertTrue(result['verified'])
        self.assertEqual(result['layout_rechecks'],1)
        self.assertEqual(s.clicks,['a','b','summary'])

    def test_escape_protection_and_unconfirmed_send_never_repeat(self):
        for error in ('ACCESS_DENIED','ESC_STOPPED','USER_ACTIVE','TARGET_CHANGED','CONTROL_PROTECTED',
                      'REQUEST_CANCELLED','SCENE_CHANGED','CONTROL_STATE_CHANGED','FOREGROUND_CHANGED'):
            for state in ('unknown','sent'):
                s=Surface()
                def fail(data):
                    s.delivery=state
                    s.clicks.append(data)
                    raise ValueError(error)
                s.dispatch=fail
                result=s.run()
                self.assertEqual(result['reason'],error)
                self.assertEqual(s.clicks,['a'])
                self.assertTrue(result['needs_recheck'])
                self.assertFalse(result['automatic_retry'])

    def test_unstable_capture_budget_is_finite(self):
        s=Surface()
        s.dispatch=Mock(side_effect=ValueError('SCENE_CHANGED'))
        result=s.run()
        self.assertEqual(result['reason'],'UNSTABLE_LAYOUT')
        self.assertEqual(s.dispatch.call_count,6)
        self.assertFalse(s.clicks or result['steps'])

    def test_lost_dispatch_result_is_private_and_terminal(self):
        s=Surface()
        def fail(who):
            s.delivery='unknown'
            s.clicks.append(who)
            raise RuntimeError('do not reveal a document here')
        s.dispatch=fail
        r=s.run()
        self.assertEqual(r['reason'],'CONTROL_UNAVAILABLE')
        self.assertTrue(r['needs_recheck'])
        self.assertNotIn('document',str(r))
        self.assertEqual(s.clicks,['a'])

    def test_duplicate_after_first_action_cannot_trigger_a_second_click(self):
        s=Surface()
        original=s.read
        def current(*,full=False):
            if full and s.clicks:raise ValueError('AMBIGUOUS_CONTROL')
            return original(full=full)
        s.read=current
        r=s.run()
        self.assertEqual(r['reason'],'AMBIGUOUS_CONTROL')
        self.assertEqual(s.clicks,['a'])

    def test_last_observation_must_still_match(self):
        s=Surface()
        s.screen=view('on','on')|{'done':control('shown',role='text')}
        reads=[s.screen,view()]
        s.read=Mock(side_effect=reads)
        self.assertEqual(s.run()['reason'],'GOAL_CHANGED')
        self.assertFalse(s.clicks)


class Boundary(unittest.TestCase):
    def binding(self):
        return NS(target=NS(pid=11,bounds=(50,60,400,500),hwnd=27,app='word',title_digest='named'),
                  calculator_content=(),client=(50,60,400,500))

    def scan(self,items,targets=None):
        from uia_point import Control
        b=self.binding()
        self.win=w=Mock()
        w.control=None
        w.active.return_value=27
        w.binding.return_value=b
        w.root.return_value=27
        w.hit.return_value=28
        provider=Mock()
        provider.read.side_effect=lambda item,owner:Control(11,item[0],item[1],True,False,28)
        args=dict(provider=lambda:nullcontext(provider),find=lambda *args:nullcontext(items),
                  read_label=lambda c,e:e[2],read_state=lambda c,e,i:e[3])
        return semantic_controls.search(w,b,targets or [selector('a')],**args)

    def test_visibility_and_unique_identity(self):
        row=('checkbox',(72,80,105,128),'A','off')
        r=self.scan([row])
        self.assertEqual(r['a']['box'],[22,20,33,48])
        self.assertNotIn('name_is',str(r))
        self.assertEqual(self.scan([row],[selector('a')|dict(within=[0,0,5,10])]),{})
        with self.assertRaisesRegex(ValueError,'AMBIGUOUS_CONTROL'):self.scan([row,row])
        with self.assertRaisesRegex(ValueError,'CONTROL_CHANGED'):self.scan([(*row[:2],'wrong','off')])

    def test_terminal_evidence_cannot_prepare_or_trigger_any_more_clicks(self):
        target=self.binding()
        target.target.kind='test'
        target.process_start=10
        d=runner.Desktop(self.win if hasattr(self,'win') else Mock(),target,example())
        d.read_only_end=True
        with self.assertRaisesRegex(ValueError,'FINAL_READ_ONLY'):d.prepare(None,{})
        with self.assertRaisesRegex(ValueError,'FINAL_READ_ONLY'):d.dispatch(None)

    def test_old_or_out_of_scope_read_cannot_authorize_input(self):
        b=self.binding()
        with patch('semantic_controls.refresh') as refresh:
            refresh.return_value={'action':control('on')}
            with self.assertRaisesRegex(ValueError,'CONTROL_STATE_CHANGED'):
                semantic_controls.confirm_state(None,b,dict(role='checkbox',name_is='A',box=[10,12,30,24]),'off')
            refresh.return_value=None
            with self.assertRaisesRegex(ValueError,'CONTROL_STATE_CHANGED'):
                semantic_controls.confirm_state(None,b,dict(role='radio',name_is='A',box=[10,12,30,24]),'clear')

    def test_refresh_never_assumes_a_missing_control_is_still_absent(self):
        with patch('semantic_controls.Automation') as provider:
            value=semantic_controls.refresh(None,self.binding(),{'a':selector('a')},{},provider=provider)
            self.assertIsNone(value)
            provider.assert_not_called()

    def test_tool_authority_and_new_plan_invalidation(self):
        spec={item['name']:item for item in TOOLS}
        self.assertTrue(spec['desktop_plan']['annotations']['readOnlyHint'])
        self.assertTrue(spec['desktop_run']['annotations']['destructiveHint'])
        session=Session()
        self.addCleanup(session.close)
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):session.call('desktop_run',{'plan_id':'0'*32})
        self.assertIsNone(session.win)
        with self.assertRaises(ValueError):session.call('desktop_plan',dict(app='word',hwnd=7,selectors=[]))
        self.assertIsNone(session.win)
        session.desktop_pending=(object(),10)
        session.call('health',{})
        self.assertIsNone(session.desktop_pending)

    def test_plan_id_is_session_local_single_use_and_no_action_override(self):
        w=NS(tick64=lambda:10)
        d=NS(win=w,deadline=runner.stamp(w),model=example())
        session=Session(w)
        self.addCleanup(session.close)
        def offer():
            session.desktop_pending=(('c'*32,d,('use_a',)),1)
        with patch('desktop_control.execute',return_value={'status':'verified'}) as execute:
            offer()
            self.assertEqual(session.call('desktop_run',dict(plan_id='c'*32))['status'],'verified')
            with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):session.call('desktop_run',dict(plan_id='c'*32))
            for args in [dict(plan_id='a'*32),dict(plan_id='c'*32,click='x'),dict(plan_id='c'*32,override=True)]:
                offer()
                with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):session.call('desktop_run',args)
                self.assertIsNone(session.desktop_pending)
            execute.assert_called_once()

    def test_expired_plan_fails_before_observation_or_dispatch(self):
        w=NS(tick64=lambda:50000)
        d=NS(win=w,deadline=runner.stamp(w)|dict(tick=1),model=example())
        with patch('desktop_control.execute') as call,self.assertRaisesRegex(ValueError,'EXPIRED'):
            runner.run(w,{'plan_id':'a'*32},('a'*32,d,()))
        call.assert_not_called()


if __name__=='__main__':unittest.main()

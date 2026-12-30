"""Regression tests for typed numeric reads and interrupted file-only jobs."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock,patch
from decimal import Decimal

root=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(root/'scripts'),str(root/'windows/scripts')]
import desktop_goal
import engine
import goal_graph
import percent_labels as pct
import recovery


class PercentageTests(unittest.TestCase):
    def test_strict_format(self):
        for invalid in ['3.7','-2%','1,0%','102%','1% 2%','2+60/0','nan%','00.1%','50 %','x=.5%','24/0']:
            self.assertIsNone(pct.label(invalid))
        self.assertEqual(pct.label('2.5％'),(Decimal('2.5'),True))
        self.assertEqual(pct.label('0.490/0'),(Decimal('0.49'),False))

    def test_votes_do_not_round_or_invent_units(self):
        self.assertEqual(pct.choose(['0.490/0','0.49%'])['status'],'consistent')
        self.assertEqual(pct.choose(['3.00/0','3.00/0'])['status'],'check_unit')
        self.assertEqual(pct.choose(['88.9%','','88.8%'])['status'],'conflict')
        self.assertEqual(pct.choose(['7.1%','','n/a'])['status'],'unreadable')
        self.assertEqual(pct.choose(['0.0%','0%','0.0%'])['votes'],3)

    def test_selected_rows_only_and_retry(self):
        from PIL import Image
        sample=Image.new('RGB',(200,100),'white')
        calls=[]
        def read(img,_,lang,scale):
            calls.append(img.size)
            if len(calls)==4:return [dict(text='3.0%',box=[5,12,20,16])]
            half=img.height//2
            return [dict(text='25%',box=[1,10,20,16]),dict(text='3.00/0',box=[1,half+10,20,16])]
        spec=dict(regions=[dict(id='top',crop=[3,4,55,30]),dict(id='bottom',crop=[60,50,90,40])])
        data=pct.analyze(sample,spec,lambda:None,reader=read)
        self.assertEqual(data['ocr_calls'],4)
        self.assertEqual([r['status'] for r in data['regions']],['consistent','consistent'])
        self.assertEqual(data['regions'][1]['value'],'3.0')
        self.assertEqual(calls[-1][1],184)

    def test_ambiguous_lines(self):
        from PIL import Image
        regions=[dict(id='one',crop=[0,0,18,18]),dict(id='two',crop=[19,0,18,18])]
        results=pct.batch(Image.new('RGB',(40,20)),regions,1,False,lambda:None,
                          lambda *_:[dict(text='4%',box=[1,10,10,10]),dict(text='4%',box=[1,30,10,10]),
                                     dict(text='3%',box=[1,78,10,10])])
        self.assertEqual(results,['',''])

    def test_bounds(self):
        for r in ([],[dict(id='abc',crop=[0,0,8000,25])],[dict(id='abc',crop=[0,0,25,25])]*2,
                  [dict(id='abc',crop=[0,0,25,25],expected='15%')]):
            with self.assertRaises(ValueError):pct.validate(dict(regions=r))
        with self.assertRaises(ValueError):
            goal_graph.compile_goals(dict(schema=1,goals=[dict(id='x',kind='percentages',plan='p',
                                                                image='im',require_literal='yes')]))


class RestartTests(unittest.TestCase):
    def test_verified_checkpoint_and_unexpected_exit_only(self):
        record=dict(status='running',attempt=1,goals={'read':dict(status='verified'),'save':dict(status='running')})
        self.assertTrue(recovery.eligible(record))
        for patch_data in (dict(status='stopped'),dict(attempt=2),dict(goals={}),
                           dict(goals={'save':dict(status='running')}),dict(goals={'x':dict(status='stopped')})):
            self.assertFalse(recovery.eligible(record|patch_data))
        self.assertTrue(recovery.can_restart(1,b'',False))
        for args in ((1,b'{"status":"stopped"}',False),(1,b'',True),(0,b'',False),
                     (-2,b'',False),(130,b'',False),(0xc000013a,b'',False)):
            self.assertFalse(recovery.can_restart(*args))

    def test_no_open_focus_or_input_retry(self):
        for extra in (['--desktop','w','x.json'],['--focus','w'],['--open','w','x.txt'],['--resume']):
            argv=['file.json','--out','new','--recover-once',*extra]
            with self.assertRaisesRegex(ValueError,'RECOVERY_FILES_ONLY'):
                recovery.supervise(engine.parser().parse_args(argv),argv,None)

    def test_transient_activity_then_verified_target(self):
        win=Mock()
        win.active.side_effect=[41,41,41,41,73,73,73]
        win.observation_ready.side_effect=[False,True,False,True]
        start=dict(hwnd=73,foreground=False)
        with patch('native.locate',side_effect=[start,start|dict(foreground=True)]), \
                patch('document_focus.focus',side_effect=ValueError('USER_ACTIVE')) as activate:
            out=desktop_goal.ensure_window(win,dict(app='notepad',document='x.txt'),lambda:None,focus=True)
        self.assertTrue(out['foreground'])
        activate.assert_called_once()

    def test_another_window_during_focus(self):
        win=Mock()
        win.active.side_effect=[5,5,17]
        win.observation_ready.side_effect=[False,True]
        with patch('native.locate',return_value=dict(hwnd=7,foreground=False)), \
                patch('document_focus.focus') as activate,self.assertRaisesRegex(ValueError,'FOREGROUND_CHANGED'):
            desktop_goal.ensure_window(win,dict(app='excel',document='x.xlsx'),lambda:None,focus=True)
        activate.assert_not_called()

    def test_activity_cannot_suppress_cancel(self):
        win=Mock()
        with self.assertRaisesRegex(ValueError,'CANCELLED'):
            desktop_goal.wait_ready(win,Mock(side_effect=ValueError('CANCELLED')))
        win.observation_ready.assert_not_called()

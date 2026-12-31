"""Local-only tests for the disposable sign-in self-test and chart reading."""
from pathlib import Path
import sys
from unittest import TestCase
from types import SimpleNamespace
from PIL import Image

base=Path(__file__).resolve().parents[1]/'skills'/'jarvis-io'
sys.path[:0]=[str(base/'scripts'),str(base/'windows/scripts')]
import chrome_trial as lab
from plot_read import inspect


class LoginTrial(TestCase):
    def test_trial_refuses_a_real_site_operation(self):
        trial=lab.Trial()
        with self.assertRaisesRegex(ValueError,'TRIAL_UNAVAILABLE'):
            trial.page(SimpleNamespace(access=False),'dummy','')
        self.assertEqual(trial.stage,'new')

    def test_trial_is_single_use_and_bound_to_its_own_session(self):
        trial=lab.Trial()
        trial.page(SimpleNamespace(access=True,extension='a'*32),'dummy','')
        packet=dict(account=trial.name,key=trial.secret)
        with self.assertRaises(ValueError):trial.authenticate(packet|dict(key='wrong'))
        with self.assertRaises(ValueError):trial.authenticate(packet|dict(url='https://example.org/'))
        receipt=trial.authenticate(packet)
        self.assertIsNone(trial.secret)
        with self.assertRaises(ValueError):trial.authenticate(packet)
        with self.assertRaises(ValueError):trial.resume(dict(session='wrong'))
        result=trial.resume(receipt)
        self.assertEqual(result,{'marker':'Trial complete'})
        self.assertIsNone(trial.session)
        with self.assertRaises(ValueError):trial.resume(receipt)

    def test_unissued_trial_rejects_session(self):
        with self.assertRaises(ValueError):lab.Trial().resume({'session':'unknown'})


class Bars(TestCase):
    def sample(self,*,cuts=(),dots=False,grid=True,reference=70):
        im=Image.new('RGB',(40,120),'white')
        im.paste((0,100,150),(8,35,30,106))
        for y,h in cuts:im.paste('white',(8,y,30,y+h))
        if dots:im.paste((0,100,150),(14,16,16,17))
        spec=dict(kind='bars',scale='linear',ticks=[[5,100],[105,0]],baseline=105,grid_lines=grid,
                  samples=[dict(id='a',color='#006496',band=[3,37],reference=reference)])
        return inspect(im,spec,0,0,[],lambda:None)['samples'][0]

    def test_grid_mode_is_explicit_and_retains_measurement(self):
        self.assertEqual(self.sample(cuts=[(40,1)],grid=False)['state'],'ambiguous')
        item=self.sample(cuts=[(40,1),(70,2)],dots=True)
        self.assertEqual(item['value'],'70')
        self.assertEqual(item['reference_status'],'inside_interval')

    def test_reference_does_not_determine_value(self):
        item=self.sample(cuts=[(50,2)],reference=33)
        self.assertEqual(item['value'],'70')
        self.assertEqual(item['reference_status'],'outside_interval')

    def test_distant_bars_and_excess_missing_pixels_are_rejected(self):
        for gaps in ([(65,3)],[(45,15)],[(i,2) for i in range(40,100,5)]):
            self.assertEqual(self.sample(cuts=gaps)['state'],'ambiguous')

"""Chart boundaries, calibration and original-pixel coordinates. No private screenshots."""
from __future__ import annotations

import json
from pathlib import Path
import random
import sys
import tempfile
import unittest
import subprocess
from decimal import Decimal

from PIL import Image,ImageDraw

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
import plot_read as plots
import visual
from jarvis_mcp import Session
from test_jarvis_mcp import Doc

COLOR='#155777'


def fixture():
    im=Image.new('RGB',(360,260),'white')
    d=ImageDraw.Draw(im)
    d.rectangle((25,35,54,155),fill=COLOR)
    d.rectangle((94,155,123,208),fill=COLOR)
    samples=[dict(id='plus',color=COLOR,band=[20,65],reference='60.3'),
             dict(id='minus',color=COLOR,band=[80,135],reference='-27.0'),
             dict(id='unknown',color=COLOR,band=[150,180])]
    spec=dict(kind='bars',scale='linear',ticks=[[235,-40],[35,60],[155,0]],baseline=155,
              unit='units',samples=samples)
    return im,spec


def inspect(im,spec,left=0,top=0,masks=()):
    return plots.inspect(im,spec,left,top,masks,lambda:None)


class Plot(unittest.TestCase):
    def test_numeric_bounds_negative_and_missing_not_zero(self):
        im,spec=fixture()
        plot=inspect(im,spec)
        self.assertTrue(plot['estimates_only'])
        self.assertEqual(plot['per_pixel'],'0.5')
        self.assertEqual(plot['baseline_value'],'0')
        a,b,c=plot['samples']
        self.assertEqual(a['value'],'60')
        self.assertEqual(a['interval'],['58.5','61.5'])
        self.assertEqual(b['value'],'-26.5')
        self.assertEqual(b['reference_status'],'inside_interval')
        self.assertEqual(c,dict(id='unknown',state='not_found'))
        spec['samples'][1]['reference']='-271'
        other=inspect(im,spec)['samples'][1]
        self.assertEqual(other['reference_status'],'outside_interval')
        for key in ('value','interval','box'):self.assertEqual(other[key],b[key])

    def test_affine_offset_reversed_horizontal_axis_and_absolute_bounds(self):
        im,spec=fixture()
        spec.update(orientation='horizontal',ticks=[[35,10],[235,110]])
        chart=im.transpose(Image.Transpose.TRANSPOSE)
        first,second,_=inspect(chart,spec,11,24)['samples']
        self.assertEqual(first['box'],[46,49,121,30])
        self.assertEqual(first['value'],'10')
        self.assertEqual(second['value'],'96.5')
        spec['ticks']=[[35,'10.0001'],[235,'10.0002']]
        small=inspect(chart,spec)['samples'][1]
        self.assertTrue(Decimal(small['interval'][0])<Decimal(small['value'])<Decimal(small['interval'][1]))

    def test_single_pixel_mask_suppresses_band_for_entire_item(self):
        im,spec=fixture()
        sheet=Image.new('RGB',(450,350),'#feffff')
        sheet.paste(im,(21,37))
        data=visual.analyze(sheet,{'masks':[[76,43,1,1]],'regions':[
            dict(id='chart',crop=[21,37,360,260],plot=spec)]})
        p=data['regions'][0]['plot']
        self.assertEqual(p['samples'][0],{'id':'plus','state':'masked'})
        self.assertEqual(p['samples'][1]['box'],[115,192,30,54])
        self.assertEqual(data['ocr_calls'],0)

    def test_clipped_pieces_mismatched_bases_and_stacked_or_damaged_bars(self):
        im,spec=fixture()
        d=ImageDraw.Draw(im)
        d.rectangle((25,70,54,70),fill='white')
        self.assertEqual(inspect(im,spec)['samples'][0]['state'],'ambiguous')
        d.rectangle((25,0,54,155),fill=COLOR)
        self.assertEqual(inspect(im,spec)['samples'][0]['state'],'clipped')
        im,spec=fixture()
        self.assertEqual(inspect(im,spec|dict(baseline=205))['samples'][0]['state'],'baseline_mismatch')
        spec['samples'][0]['band']=[32,62]
        self.assertEqual(inspect(im,spec)['samples'][0]['state'],'check_band')
        self.assertEqual(inspect(im,spec|dict(ticks=[[140,0],[160,70]]))['samples'][1]['state'],'outside_ticks')

    def test_incomplete_dashed_and_crossing_lines_have_no_guessed_value(self):
        im=Image.new('RGB',(120,130),'white')
        pen=ImageDraw.Draw(im)
        pen.line((0,75,119,75),fill=COLOR,width=3)
        sample=dict(id='jan',band=[30,35],color=COLOR)
        spec=dict(kind='line',scale='linear',ticks=[[110,0],[10,100]],samples=[sample])
        first=inspect(im,spec)['samples'][0]
        self.assertEqual(first['value'],'35')
        self.assertEqual(first['box'],[30,74,5,3])
        pen.line((34,0,34,129),fill='white')
        self.assertEqual(inspect(im,spec)['samples'][0]['state'],'incomplete')
        pen.line((0,47,119,47),fill=COLOR,width=2)
        self.assertEqual(inspect(im,spec)['samples'][0]['state'],'ambiguous')

    def test_bad_shapes_overbudget_and_tampered_calibration(self):
        im,spec=fixture()
        for bad in (dict(scale='log'),dict(ticks=[[70,0],[92,10],[180,20]]),
                    dict(ticks=[[3,0],[19,100]]),dict(ticks=[[25,2],[25,9]]),
                    dict(ticks=[[130,0],[290,120]]),dict(ticks=[[130,0],[230,0]]),
                    dict(kind='pizza'),dict(orientation='left'),dict(baseline=True),
                    dict(tolerance=49),dict(unit='m\ns'),dict(samples=spec['samples']*2)):
            with self.assertRaises(ValueError):inspect(im,spec|bad)
        for bad in (dict(id=''),dict(color='black'),dict(reference='1,20'),dict(reference=float('nan')),
                    dict(band=[0,4]),dict(band=[4,361])):
            with self.assertRaises(ValueError):inspect(im,spec|dict(samples=[spec['samples'][0]|bad]))
        many=[dict(id='bar'+str(i),color=COLOR,band=[0,800]) for i in range(40)]
        with self.assertRaisesRegex(ValueError,'PLOT_BUDGET_EXCEEDED'):
            plots.validate(spec|dict(samples=many),(800,800))

    def test_random_solid_bars_with_known_calibration(self):
        rng=random.Random(1704)
        for orientation in ['horizontal','vertical']:
            for _ in range(100):
                chart=Image.new('RGB',(80,400),'white')
                goal=rng.choice([rng.randrange(11,165),rng.randrange(235,389)])
                a,b=sorted([goal,200])
                chart.paste(COLOR,(23,a,55,b+1))
                if orientation=='horizontal':chart=chart.transpose(Image.Transpose.TRANSPOSE)
                spec=dict(kind='bars',scale='linear',orientation=orientation,
                          ticks=[[10,'380.0'],[390,'-380']],baseline=200,
                          samples=[dict(id='a',band=[10,70],color=COLOR)])
                row=inspect(chart,spec)['samples'][0]
                self.assertEqual(row['value'],str((200-goal)*2))

    def test_cli_and_mcp_are_non_interactive(self):
        im,spec=fixture()
        plan=dict(regions=[dict(id='graph',plot=spec)])
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/'graph.png'
            im.save(file)
            p=subprocess.run([sys.executable,'-I','-B',HERE.parent/'skills/jarvis-io/scripts/picture.py',file,'-'],
                             input=json.dumps(plan).encode(),capture_output=True,check=True)
            self.assertEqual(json.loads(p.stdout)['regions'][0]['plot']['samples'][0]['value'],'60')
        w=Doc()
        opt=dict(app='notepad',document='bench.txt',regions=[
            dict(id='graph',plot=dict(kind='line',scale='linear',ticks=[[0,0],[99,20]],
                                      samples=[dict(id='a',band=[20,23],color=COLOR)]))])
        session=Session(w)
        data=session.call('observe',opt)
        self.assertNotIn('ticket',data)
        self.assertEqual(w.calls,0)
        with self.assertRaisesRegex(ValueError,'REGIONS_READ_ONLY'):session.call('observe',dict(opt,prepare=True))


if __name__=='__main__':unittest.main()

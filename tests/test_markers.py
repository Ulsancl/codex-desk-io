"""Ground truth for exact and bounded color placements. Generated pixels only."""
from pathlib import Path
import random
import json
import sys
import unittest
from unittest.mock import patch

from PIL import Image,ImageDraw

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'skills/jarvis-io/windows/scripts'),str(ROOT/'tests'),str(ROOT/'bench')]
import marker_board
from jarvis_mcp import Session,REGION
import markers
from test_jarvis_mcp import Doc
import visual


def result(im,spec,*,masks=None,rect=None):
    area=dict(id='main',markers=[spec])
    if rect:area['crop']=rect
    report=visual.analyze(im,dict(regions=[area],masks=masks or []))
    return report['regions'][0]['markers'][0]


def naive(im,ref,within,tol):
    """Brute-force reference, independent of the probe order and lookup tables."""
    sx,sy,w,h=ref
    a,b,c,d=within
    raw=im.load()
    boxes=[]
    for y in range(b,b+d-h+1):
        for x in range(a,a+c-w+1):
            if all(abs(u-v)<=tol for j in range(h) for i in range(w)
                   for u,v in zip(raw[sx+i,sy+j],raw[x+i,y+j])):
                boxes.append([x,y,w,h])
    return boxes


class Markers(unittest.TestCase):
    def setUp(self):
        self.im=Image.new('RGB',(250,100),'white')
        self.icon=marker_board.symbol(20,0)
        for p in [(7,3),(42,10),(86,50),(224,73)]:self.im.paste(self.icon,p)
        self.spec=dict(id='done',sample=[7,3,20,20],within=[32,1,212,92])

    def test_all_pixels_even_in_a_non_anchor_channel(self):
        self.im.putpixel((42,12),(255,254,255))
        self.im.putpixel((224,74),(254,255,255))
        current=result(self.im,self.spec)
        self.assertEqual(current['boxes'],[[86,50,20,20]])
        self.assertFalse(current['sample_counted'])
        self.assertEqual(current['visible_placements'],1)
        self.assertFalse(current['overlapping'])
        accepted=result(self.im,self.spec|dict(tolerance=1))
        self.assertEqual(accepted['boxes'],[[42,10,20,20],[86,50,20,20],[224,73,20,20]])
        self.assertFalse(accepted['masked_area'])
        self.assertEqual(accepted['status'],'complete')

    def test_masks_cannot_be_used_as_a_filled_background(self):
        original=self.im.tobytes()
        self.assertEqual(result(self.im,self.spec,masks=[[8,4,1,1]])['status'],'masked_sample')
        masks=[[61,1,3,99],[201,92,25,8]]
        state=result(self.im,self.spec,masks=masks)
        self.assertEqual(state['boxes'],[[86,50,20,20]])
        self.assertTrue(state['masked_area'])
        self.assertEqual(self.im.tobytes(),original)
        for x,y,w,h in masks:self.im.paste('green',(x,y,x+w,y+h))
        self.assertEqual(result(self.im,self.spec,masks=masks),state)

    def test_crop_offsets_and_sample_in_search(self):
        state=result(self.im,dict(id='test',sample=[10,9,20,20],within=[0,0,212,92]),
                     rect=[32,1,212,92])
        self.assertEqual(state['boxes'],[[42,10,20,20],[86,50,20,20],[224,73,20,20]])
        self.assertEqual(state['sample'],state['boxes'][0])
        self.assertEqual(state['within'],[32,1,212,92])
        self.assertTrue(state['sample_counted'])
        state=result(self.im,self.spec|dict(within=[45,10,40,20]))
        self.assertEqual(state['visible_placements'],0)

    def test_limits_do_not_imply_a_total(self):
        a=Image.new('RGB',(210,4),'white')
        ImageDraw.Draw(a).rectangle((0,2,209,3),fill='navy')
        s=dict(id='a',sample=[0,0,4,4],within=[0,0,210,4])
        out=result(a,s)
        self.assertEqual(out['status'],'incomplete')
        self.assertEqual(out['reason'],'PLACEMENT_LIMIT')
        self.assertNotIn('visible_placements',out)
        self.assertNotIn('boxes',out)
        with patch('markers.MAX_CANDIDATES',2):
            out=result(a,s)
            self.assertEqual(out['reason'],'CANDIDATE_LIMIT')
            self.assertNotIn('visible_placements',out)
        s['within']=[0,0,9,4]
        out=result(a,s)
        self.assertEqual(out['visible_placements'],6)
        self.assertTrue(out['overlapping'])

    def test_low_contrast_and_strict_bounds(self):
        a=self.spec|dict(sample=[100,1,10,10])
        self.assertEqual(result(self.im,a)['status'],'low_contrast')
        for bad in (dict(within=None),dict(tolerance=True),dict(tolerance=25),dict(tolerance=-1),
                    dict(sample=[1,2,3,4]),dict(sample=[0,4,161,16]),dict(within=[229,60,22,22]),
                    dict(sample=[1,None,20,21]),dict(url='file'),dict(id='?')):
            with self.assertRaises(ValueError):result(self.im,self.spec|bad)
        with self.assertRaisesRegex(ValueError,'BAD_MARKER_ID'):
            visual.validate(dict(regions=[dict(id='t',markers=[self.spec,self.spec])]))
        s=self.spec|dict(tolerance=10,within=[0,0,3200,2000])
        with self.assertRaisesRegex(ValueError,'MARKER_BUDGET_EXCEEDED'):
            visual.validate(dict(regions=[dict(id='t',markers=[s])]))

    def test_compare_random_to_full_bruteforce_with_small_bands(self):
        rng=random.Random(21031)
        with patch('markers.BAND_PIXELS',50):
            for n in range(100):
                d=rng.randrange(25) if n%2 else 0
                w,h=rng.randrange(4,9),rng.randrange(4,9)
                im=Image.frombytes('RGB',(32,24),rng.randbytes(32*24*3))
                icon=im.crop((0,0,w,h))
                im.paste(icon,(32-w,24-h))
                im.paste(icon,(18,8))
                im.paste(icon,(11,14))
                im.putpixel((19,9),(0,2,1))
                spec=dict(id='ex',within=[8,2,24,22],sample=[0,0,w,h],tolerance=d)
                out=result(im,spec)
                self.assertEqual(out['boxes'],naive(im,spec['sample'],spec['within'],d))

    def test_aborts_mid_search_and_remains_read_only(self):
        self.assertIn('markers',REGION['properties'])
        w=Doc()
        w.frame=self.im
        s=Session(w)
        self.addCleanup(s.close)
        plan=dict(app='notepad',hwnd=21,document='bench.txt',regions=[dict(id='m',markers=[self.spec])])
        out=s.call('observe',plan)
        self.assertEqual(out['regions'][0]['markers'][0]['visible_placements'],3)
        self.assertEqual(out['ocr_calls'],0)
        self.assertNotIn('previews',out)
        self.assertIsNone(s.pending)
        self.assertIsNone(s.baseline)
        for bad in (dict(prepare=True),dict(compare='start'),dict(prepare=True,preview=True)):
            with self.assertRaises(ValueError):s.call('observe',plan|bad)
        self.assertEqual(w.calls,0)
        def stop():raise ValueError('ESC_STOPPED')
        for t in (0,1):
            with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):
                markers.inspect(self.im,self.spec|dict(tolerance=t),0,0,[],stop)

    def test_three_classes_and_two_color_thresholds(self):
        record=marker_board.run(1)
        self.assertEqual(record['counts'],{0:[90,94,80],5:[112,116,102]})
        self.assertTrue(record['all_boxes_matched'])

    def test_published_grid_and_masked_cell(self):
        import status_fixture
        plan=json.loads((ROOT/'examples/markers.json').read_text(encoding='utf8'))
        with Image.open(ROOT/'examples/markers.png') as im:
            grid=visual.analyze(im,plan)['regions'][0]['marker_grid']
            labels=['checked','revise','pending']
            expected=[[labels[int(c)] for c in r] for r in status_fixture.TABLE]
            self.assertEqual(grid['values'],expected)
            self.assertEqual(grid['status'],'classified')
            out=visual.analyze(im,plan|dict(masks=[[301,183,7,3]]))['regions'][0]['marker_grid']
            expected[0][0]=None
            self.assertEqual(out['values'],expected)
            self.assertEqual(out['review'],[dict(row=1,column=1,reason='masked')])
            out=visual.analyze(im,plan|dict(masks=[[519,58,1,1]]))['regions'][0]['marker_grid']
            self.assertEqual(out['status'],'unavailable')
            self.assertNotIn('values',out)

    def test_empty_ambiguous_and_straddling_are_unresolved(self):
        geometry=dict(x=[0,10,20,30,40],y=[0,10])
        items=[dict(status='complete',id='a',tolerance=2,boxes=[[2,2,4,4],[18,0,5,6]]),
               dict(status='complete',id='b',tolerance=0,boxes=[[1,1,4,4]])]
        out=markers.place(geometry,items,0,0,[],lambda:None)
        self.assertEqual(out['values'],[[None]*4])
        self.assertTrue(out['approximate'])
        self.assertEqual([r['reason'] for r in out['review']],['ambiguous','crossing','crossing','unmatched'])
        for extra in [dict(x=[0,0]),dict(y=[1,4]),dict(z=[0,1]),dict(y=[5,8,9])]:
            with self.assertRaises(ValueError):markers.validate_grid(geometry|extra,[self.spec],self.im.size)
        with self.assertRaisesRegex(ValueError,'MARKER_GRID_SCOPE'):
            markers.validate_grid(geometry,[self.spec],self.im.size)


if __name__=='__main__':unittest.main()

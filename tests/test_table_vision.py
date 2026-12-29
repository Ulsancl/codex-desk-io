"""Table geometry, crop boundaries, recognition failures and independent digit checks."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image,ImageDraw

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
import grid_digits
import table_vision as table
import visual
import jarvis_mcp
from test_jarvis_mcp import Doc


def sample(color='black',background='white'):
    pic=Image.new('RGB',(250,180),background)
    d=ImageDraw.Draw(pic)
    for x in (4,84,164,244):d.line((x,6,x,171),fill=color,width=2)
    for y in (6,61,116,171):d.line((4,y,244,y),fill=color,width=2)
    for j in range(3):
        for i in range(3):
            if j==2 and i==0:continue
            x,y=i*80+24,j*55+22
            d.rectangle((x,y,x+12,y+20),fill=color)
    return pic


def fake(image,*_):
    return [{'text':str(i),'box':[22,72*i+16,27,40]} for i in range(image.height//72)]


def inspect(image,config=None,reader=fake,**params):
    region={'id':'grid','grid':{'shape':[3,3],**(config or {})}}
    region.update(params.pop('area',{}))
    out=visual.analyze(image,{'regions':[region],**params},reader=reader)
    return out['regions'][0]['grid']


class Geometry(unittest.TestCase):
    def test_automatic_ruling_light_and_dark_unambiguous(self):
        for colors in (('black','white'),('white','#101928'),('#c1c6ca','white')):
            x,y=table.geometry(sample(*colors),{'shape':[3,3]})
            self.assertEqual(x,[5,85,165,245]);self.assertEqual(y,[7,62,117,172])
        result=inspect(sample())
        self.assertEqual(result['geometry'],'lines')
        self.assertEqual(result['counts'],{'text':8,'uniform':1})
        self.assertEqual(result['ocr_calls'],1)
        self.assertEqual(result['cells'][0][0]['text'],'0')
        self.assertEqual(result['cells'][2][0]['state'],'uniform')
        self.assertNotIn('text',result['cells'][2][0])

    def test_crop_offsets_and_masks_exclude_entire_cell_before_ocr(self):
        image=Image.new('RGB',(500,420),'white')
        image.paste(sample(),(120,220))
        seen=[]
        def spy(im,*args):
            seen.append(im.height//72)
            return fake(im,*args)
        # One pixel of the cell is masked, far from the lettering.
        masks=[[194,269,1,1],[5,4,6,2]]
        grid=inspect(image,reader=spy,masks=masks,area={'crop':[120,220,250,180]})
        self.assertEqual(grid['x'][0],125)
        self.assertEqual(grid['y'][0],227)
        self.assertEqual(grid['cells'][0][0],{'state':'masked','box':[125,227,80,55]})
        self.assertEqual(sum(seen),7)
        self.assertNotIn('candidate',str(grid['cells'][0][0]))

    def test_no_inference_for_missing_or_merged_boundaries(self):
        for matrix in [Image.new('RGB',(250,180),'white'),sample()]:
            if matrix.getextrema()[0][0]==0:
                matrix.paste('white',(82,9,87,60))
            result=inspect(matrix,reader=lambda *_:self.fail('unexpected OCR'))
            self.assertEqual(result['status'],'needs_geometry')
            self.assertEqual(result['ocr_calls'],0)
            self.assertNotIn('cells',result)
        self.assertEqual(inspect(sample(),{'shape':[3,4]})['status'],'needs_geometry')

    def test_manual_edges_one_based_content_and_uniform_color(self):
        config={'shape':[1,2],'x':[0,120,250],'y':[0,180]}
        image=Image.new('RGB',(250,180),'white')
        image.paste('navy',(0,0,120,180))
        grid=inspect(image,config)
        self.assertEqual(grid['geometry'],'manual')
        self.assertEqual(grid['counts'],{'uniform':2})
        self.assertEqual(grid['ocr_calls'],0)
        self.assertEqual(grid['cells'][0][1]['box'],[120,0,130,180])

    def test_bad_geometry_never_requests_recognition(self):
        for opts in ({'x':[0,2,4,6]},{'x':[0,20,40,245],'y':[0,20,25,140]},
                     {'x':[0,30,90,251],'y':[0,50,110,170]},
                     {'shape':[True,2]},{'shape':[10,20]},{'shape':[3,0]},{'shape':[4]},
                     {'guide':True},{'padding':False},{'padding':17,'shape':[8,8]},
                     {'integer_columns':[2]},{'integer_columns':[0,0],'header_rows':1},
                     {'integer_columns':[3],'header_rows':1},{'header_rows':1},{'method':'all'},
                     {'references':['secret']}):
            with self.assertRaises(ValueError):
                inspect(sample(),opts,reader=lambda *_:self.fail('outside input'))
        with self.assertRaisesRegex(ValueError,'GRID_HAS_OWN_OCR'):
            inspect(sample(),area={'ocr':True})
        with self.assertRaisesRegex(ValueError,'TOO_MANY_GRID_CELLS'):
            visual.validate({'regions':[dict(id='r'+str(i),grid=dict(shape=[8,10])) for i in range(2)]})
        with self.assertRaisesRegex(ValueError,'GRID_BUDGET_EXCEEDED'):
            visual.validate({'regions':[dict(id='r'+str(i),grid=dict(shape=[2,2])) for i in range(9)]},
                            (2048,2048))

    def test_failure_partial_text_withheld_and_cancel_not_swallowed(self):
        def failed(*_):raise RuntimeError('private image path')
        response=inspect(sample(),reader=failed)
        self.assertEqual(response,{'status':'unavailable','reason':'OCR_FAILED','ocr_calls':1})
        def cancel():raise ValueError('ESC_STOPPED')
        with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):
            table.inspect(sample(),{'shape':[3,3]},0,0,[],cancel,failed)

    def test_guide_suppression_and_crossing_atlas_rows(self):
        # Disallow words in the positioning strip and words that bridge rows.
        work=[table.Tile(i,0,Image.new('RGB',(100,72),'white')) for i in range(4)]
        grid=[[{'state':'pending'}] for _ in work]
        atlas=Image.new('RGB',(300,4*72),'white')
        words=[dict(words=[dict(text='not data',box=[20,14,120,40]),dict(text='6',box=[220,17,15,32])]),
               dict(words=[dict(text='ignored',box=[185,91,48,30])]),
               dict(words=[dict(text='cross',box=[220,193,27,52])])]
        table._assign(work,atlas,words,grid,200)
        self.assertEqual(grid[0][0],{'state':'text','text':'6'})
        self.assertTrue(all(r[0]['state']=='overlap' for r in grid[1:]))
        self.assertNotIn('not data',str(grid))
        self.assertNotIn('ignored',str(grid))

    def test_digit_conflict_never_rewrites_a_value(self):
        for raw,glyph,expected in [('O','0','conflict'),('01','1','conflict'),
                                   ('0','0','consistent'),('3',None,'inconclusive')]:
            with patch('grid_digits.candidate',return_value=glyph):
                cell={'text':raw,'state':'text'}
                grid_digits.crosscheck(cell,None)
            self.assertEqual(cell['digit_check'],expected)
            if expected=='conflict':
                self.assertEqual(cell['state'],'review')
                self.assertNotIn('text',cell)
                self.assertEqual(cell['digit_candidate'],glyph)
                self.assertEqual(cell['ocr_candidate'],raw)
            else:self.assertEqual(cell['text'],raw)
        with patch('grid_digits.candidate',return_value='0'):
            cell={'state':'unread'}
            grid_digits.crosscheck(cell,None)
            self.assertNotIn('text',cell)
            self.assertEqual(cell['digit_candidate'],'0')

    def test_mcp_unresolved_geometry_does_not_create_a_baseline_or_ticket(self):
        w=Doc()
        s=jarvis_mcp.Session(w)
        opts=dict(app='notepad',hwnd=21,document='bench.txt',
                  regions=[dict(id='table',grid=dict(shape=[2,3]))],compare='start')
        data=s.call('observe',opts)
        self.assertEqual(data['comparison_stopped'],'GRID_UNAVAILABLE')
        self.assertIsNone(s.baseline)
        self.assertNotIn('ticket',data)
        with self.assertRaisesRegex(ValueError,'REGIONS_READ_ONLY'):s.call('observe',dict(opts,prepare=True))
        self.assertEqual(w.calls,0)


if __name__=='__main__':unittest.main()

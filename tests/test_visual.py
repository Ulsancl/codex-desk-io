"""Synthetic visual and multi-region checks. No live windows, remote files or screen access."""
import base64
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image,ImageDraw

HERE=Path(__file__).resolve().parent
BASE=HERE.parent/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'windows/scripts'),str(BASE/'scripts'),str(HERE)]
from test_jarvis_mcp import Doc,rpc,tool
from jarvis_mcp import Session
import native
import picture
import visual


def canvas():
    image=Image.new('RGB',(500,300),(240,244,249))
    ImageDraw.Draw(image).rectangle((230,120,330,220),fill='#6937CA')
    return image


def unpack(result,index=0):
    data=base64.b64decode(result['previews'][index]['png'],validate=True)
    with Image.open(BytesIO(data)) as src:
        src.load()
        return src.copy()


class RegionSuite(unittest.TestCase):
    def test_windows_subset_matches_complete_frame_with_masks_editor_and_ocr_offsets(self):
        win=Doc()
        win.frame=canvas().resize(win.frame.size)
        req={'app':'notepad','document':'bench.txt','regions':[
            {'id':'left','crop':[80,31,50,40],'preview':True,'palette':True,
             'points':[[0,3],[17,20]],'radius':2,'ocr':True,'scale':1},
            {'id':'right','crop':[123,35,45,42],'preview':True,'points':[[3,9]]}],
            'masks':[[94,38,10,13],[1,1,2,3]]}
        for offset in ((0,0),(7,10)):
            req['editor_only']=offset!=(0,0)
            reader=lambda *args,**kwargs:[{'text':'word','box':[2,1,4,6]}]
            with patch('visual.local_ocr.read',reader):
                _,reference=native.view_plan(win,req)
                boxes=[]
                def pixels(binding,box):
                    boxes.append(box)
                    return native.WindowSlice(win.frame.size,box,win.frame.crop(box))
                with patch.object(win,'pixels_in',side_effect=pixels,create=True):
                    _,actual=native.view_plan(win,req)
                self.assertEqual(actual,reference)
                self.assertEqual(actual['regions'][0]['ocr']['status'],'ok')
                x,y=offset
                self.assertEqual(boxes,[(80+x,31+y,168+x,77+y)])
                self.assertNotIn('ticket',actual)

    def test_partial_decode_for_small_crop_never_for_input_tickets(self):
        win=Doc()
        req={'app':'notepad','document':'bench.txt','preview':True}
        win.frame=canvas().resize(win.frame.size)
        orig=dict(req,crop=[45,4,93,36])
        _,reference=native.view_plan(win,orig)
        def pixels(binding,box):
            self.assertEqual(box,(45,4,138,40))
            return native.WindowSlice(win.frame.size,box,win.frame.crop(box))
        with patch.object(win,'pixels_in',side_effect=pixels,create=True) as partial:
            _,actual=native.view_plan(win,orig)
            self.assertEqual(actual,reference)
            for is_editor in (False,True):
                proof,_=native.view_plan(win,dict(req,prepare=True,editor_only=is_editor))
                self.assertTrue(proof.get('content') if is_editor else proof.get('image'))
        self.assertEqual(partial.call_count,1)

    def test_cursor_can_obscure_color_and_neighborhood_never_crosses_requested_crop(self):
        im=canvas()
        im.putpixel((230,120),(0,0,0))
        area={'id':'swatch','points':[[0,0]],'radius':10,'crop':[230,120,20,20]}
        point=visual.analyze(im,{'regions':[area]})['regions'][0]['points'][0]
        self.assertEqual(point['hex'],'#000000')
        self.assertEqual(point['neighborhood']['majority_hex'],'#6937CA')
        self.assertEqual(point['neighborhood']['samples'],121)
        self.assertTrue(point['neighborhood']['center_differs'])
        masked=visual.analyze(im,{'regions':[area],'masks':[[230,120,11,11]]})['regions'][0]
        self.assertEqual(masked['points'][0]['neighborhood']['majority_hex'],'#000000')
        for v in (0,True,17,'1'):
            with self.assertRaises(ValueError):visual.analyze(im,{'regions':[dict(area,radius=v)]})
        with self.assertRaises(ValueError):visual.analyze(im,{'regions':[dict(id='a',radius=1,palette=True)]})
    def test_mask_precedes_all_operations_and_is_clipped(self):
        source=canvas()
        source.info['comment']='private fixture'
        plan={'regions':[dict(id='sample',crop=[200,100,200,150],preview=True,palette=True,
                              points=[[31,21],[32,22]],ocr=True),
                         dict(id='corner',crop=[220,118,12,10],preview=True)],
              'masks':[[0,0,232,122],[490,285,10,10]]}
        def recognize(im,*args):
            self.assertEqual(im.getpixel((31,21)),(0,0,0))
            self.assertEqual(im.getpixel((32,22)),(105,55,202))
            return [{'text':'선택','box':[3,5,8,4]}]
        out=visual.analyze(source,plan,reader=recognize)
        self.assertEqual(out['regions'][0]['masked'],[[200,100,32,22]])
        self.assertEqual(out['regions'][0]['points'],[{'xy':[231,121],'hex':'#000000'},
                                                      {'xy':[232,122],'hex':'#6937CA'}])
        self.assertEqual(out['regions'][0]['ocr']['lines'][0]['box'],[203,105,8,4])
        self.assertEqual(unpack(out).getpixel((31,21)),(0,0,0))
        self.assertEqual(unpack(out,1).getpixel((11,3)),(0,0,0))
        self.assertEqual(source.getpixel((231,121)),(105,55,202))
        self.assertEqual(source.info['comment'],'private fixture')
        self.assertNotIn('comment',unpack(out).info)
        self.assertFalse('ticket' in out)
        self.assertEqual(out['regions'][0]['palette'][0]['hex'],'#F0F4F9')

    def test_full_mask_never_restores_original_on_overlap_or_downsampling(self):
        source=canvas()
        out=visual.analyze(source,{'regions':[{'id':'all','max_edge':100,'preview':True,'palette':True}],
                                  'masks':[[0,0,270,300],[250,0,250,300]]})
        self.assertEqual(unpack(out).size,(100,60))
        self.assertIsNone(unpack(out).getbbox())
        self.assertEqual(out['regions'][0]['palette'],[{'hex':'#000000','fraction':1.0}])
        self.assertIsNotNone(source.getbbox())

    def test_validate_entire_plan_before_work(self):
        good={'id':'a','ocr':True}
        bad=[None,{},[],{'regions':[]},{'regions':[good,good]},
             {'regions':[{'id':str(i),'preview':True} for i in range(3)]},
             {'regions':[dict(id='p'+str(i),preview=True) for i in range(5)]},
             {'regions':[dict(id='p'+str(i),ocr=True) for i in range(13)]},
             *[{'regions':[good,dict(id='b',preview=True,**invalid)]} for invalid in [
                 {'crop':[10,10,499,2]},{'crop':[0,0,0,20]},{'crop':None},{'lang':'ko'},{'max_edge':95},
                 {'max_edge':True},{'points':[[500,20]]},{'points':[[True,0]]},{'ocr':1},{'color':True},
                 {'ocr':True,'contrast':'arbitrary'},{'ocr':True,'scale':4},{'ocr':True,'find':['\n']},
                 {'ocr':True,'lang':'x#'},{'ocr':True,'find':[12]},{'crop':[0,0,1,1],'points':[[1,0]]}]],
             *[{'regions':[good],'masks':m} for m in [None,[None],[[False,0,2,3]],[[499,0,2,3]],[[0,0,1,1]]*25]]]
        for plan in bad:
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                visual.analyze(canvas(),plan,reader=lambda *_:self.fail('read a partial plan'))

    def test_duplicate_work_is_request_scoped_and_location_preserving(self):
        calls=[]
        def recognize(*args):
            calls.append(args[0].size)
            return [{'text':'업무   메모','box':[0,1,12,7]}, {'text':'중복','box':[5,6,7,5]},
                    {'text':'중복','box':[7,6,7,5]}, {'text':'other content','box':[12,20,30,8]}]
        selected={'crop':[8,12,190,140],'preview':True,'ocr':True}
        plan={'regions':[dict(selected,id='one',find=['업무 메모','중복','없음']),
                         dict(selected,id='two',find=['다른 단어']),
                         dict(selected,id='bigger',scale=2,find=['중복'])]}
        for _ in range(2):
            result=visual.analyze(canvas(),plan,reader=recognize)
            self.assertEqual(result['ocr_calls'],2)
            self.assertEqual(len(result['previews']),1)
            self.assertTrue(all(r['preview']['index']==0 for r in result['regions']))
            self.assertEqual(result['regions'][0]['ocr']['matches'],[
                {'status':'unique','box':[8,13,12,7]}, {'status':'multiple'},{'status':'missing'}])
            self.assertNotIn('other content',json.dumps(result))
        self.assertEqual(len(calls),4)

    def test_ocr_unavailable_is_distinct_from_missing_and_does_not_leak(self):
        def missing(*args):raise RuntimeError('private fixture')
        spec={'regions':[dict(id='box',ocr=True,preview=True,find=['확인'])]}
        out=visual.analyze(canvas(),spec,reader=missing)
        self.assertEqual(out['regions'][0]['ocr'],{'status':'unavailable','reason':'OCR_FAILED'})
        self.assertEqual(len(out['previews']),1)
        self.assertNotIn('private fixture',str(out))

    def test_adaptive_preview_obeys_joint_limit_preserving_ocr_source(self):
        from random import Random
        image=Image.frombytes('RGB',(620,405),Random(42).randbytes(620*405*3))
        req={'regions':[dict(id='left',crop=[0,0,310,405],ocr=True,preview=True,scale=1),
                        dict(id='right',crop=[310,0,310,405],preview=True)]}
        def reader(part,*args):
            self.assertEqual(part.size,(310,405))
            return [{'text':'ok','box':[285,10,17,10]}]
        with patch.object(visual,'MAX_ENCODED',240000):
            result=visual.analyze(image,req,reader=reader)
        self.assertLessEqual(sum(len(frame['png']) for frame in result['previews']),240000)
        for i in (0,1):self.assertLess(unpack(result,i).height,405)
        self.assertEqual(result['regions'][0]['ocr']['lines'][0]['box'],[285,10,17,10])

    def test_scale_does_not_depend_on_search_text_or_exceed_budget(self):
        im=Image.new('RGB',(400,128),'white')
        pen=ImageDraw.Draw(im)
        for y in (8,42,70):pen.rectangle((8,y,112,y+9),fill='black')
        self.assertEqual(visual._scale(im,2*visual.MAX_PIXELS),3)
        self.assertEqual(visual._scale(im,0),1)
        with patch('local_ocr.read',return_value=[{'text':'ok','box':[24,21,9,6]}]):
            result=visual.analyze(im,{'regions':[dict(id='auto',ocr=True,find=['ok'])]})
            self.assertEqual(result['regions'][0]['ocr']['matches'][0]['box'],[8,7,3,2])

    def test_offset_survives_margin_trim_and_fractional_scale(self):
        im=Image.new('RGB',(400,140),'white')
        ImageDraw.Draw(im).rectangle((100,20,160,42),fill='black')
        with patch('local_ocr.read',return_value=[{'text':'ok','box':[18,30,6,9]}]):
            data=visual._read_auto(im,'ko',1.5)
            self.assertEqual(data[0]['box'],[100,20,5,6])

    def test_dark_theme_preprocess_only_affects_ocr(self):
        original=Image.new('RGB',(36,32),'#001122')
        def read(im,*args):
            self.assertEqual(im.getpixel((0,0)),(241,241,241))
            return []
        spec={'regions':[dict(id='night',ocr=True,contrast='auto',preview=True)]}
        out=visual.analyze(original,spec,reader=read)
        self.assertEqual(out['regions'][0]['ocr']['contrast'],'dark')
        self.assertEqual(unpack(out).tobytes(),original.tobytes())

    def test_budget_and_interruption(self):
        spec={'regions':[dict(id='all',ocr=True)]}
        with patch.object(visual,'MAX_TEXT',5), self.assertRaisesRegex(ValueError,'ANALYSIS_TOO_LARGE'):
            visual.analyze(canvas(),spec,reader=lambda *_:[])
        with self.assertRaisesRegex(ValueError,'OCR_BUDGET_EXCEEDED'):
            visual.validate({'regions':[dict(id='x'+str(i),ocr=True,lang=x)
                         for i,x in enumerate(['ko','en','fr'])]},(4000,4000))
        with patch.object(visual,'MAX_ENCODED',50), self.assertRaisesRegex(ValueError,'IMAGE_TOO_LARGE'):
            visual.analyze(canvas(),{'regions':[dict(id='p',preview=True)]})
        def stop():raise ValueError('ESC_STOPPED')
        with self.assertRaisesRegex(ValueError,'ESC_STOPPED'):
            visual.analyze(canvas(),spec,check=stop,reader=lambda *_:self.fail('read after stop'))

    def test_single_mcp_capture_outputs_only_requested_regions_and_no_token(self):
        win=Doc()
        s=Session(win)
        self.addCleanup(s.close)
        s.request(rpc('initialize'))
        s.request(rpc('notifications/initialized',i=None))
        base=dict(app='notepad',document='bench.txt',editor_only=True)
        old=s.call('observe',dict(base,preview=True,prepare=True))['ticket']
        request=dict(base,regions=[dict(id='a',crop=[4,0,96,36],preview=True),
                                   dict(id='b',crop=[104,10,64,36],preview=True),
                                   dict(id='c',crop=[4,0,96,36],preview=True)])
        with patch.object(win,'pixels',wraps=win.pixels) as pixels:
            result=s.request(tool('observe',**request))['result']
            pixels.assert_called_once()
        self.assertFalse(result['isError'])
        self.assertEqual([c['type'] for c in result['content']],['text','image','image'])
        info=json.loads(result['content'][0]['text'])
        self.assertEqual(info['size'],[239,85])
        self.assertTrue(info['read_only'] and info['editor_only'])
        self.assertNotIn('ticket',info)
        self.assertNotIn('png',info)
        for content,dims in zip(result['content'][1:],[(96,36),(64,36)]):
            with Image.open(BytesIO(base64.b64decode(content['data']))) as image:self.assertEqual(image.size,dims)
        self.assertIsNone(s.pending)
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):
            s.call('act',dict(ticket=old,action={'op':'type','text':'x'},preview=True))
        for extra in [{'prepare':True},{'preview':True},{'ocr':True},{'crop':[0,0,5,6]},{'scale':1}]:
            with self.assertRaises(ValueError):s.call('observe',{**request,**extra})
        with self.assertRaises(ValueError):
            native.parse(dict(op='act',action={'op':'type','text':'x'},regions=request['regions'],preview=True),True)
        self.assertEqual(win.calls,0)


class PictureFiles(unittest.TestCase):
    def test_orientation_transparency_and_animation(self):
        with BytesIO() as raw:
            im=Image.new('RGBA',(21,13),(56,132,145,0))
            metadata=Image.Exif()
            metadata[274]=6
            im.save(raw,format='PNG',exif=metadata)
            out=picture.image_from_bytes(raw.getvalue(),'.png')
            self.assertEqual(out.size,(13,21))
            self.assertEqual(out.getpixel((0,0)),(255,255,255))
            self.assertFalse(out.info)
        with BytesIO() as raw:
            im.save(raw,format='PNG',save_all=True,append_images=[Image.new('RGBA',im.size,'blue')])
            with self.assertRaisesRegex(ValueError,'STILL_IMAGE_REQUIRED'):
                picture.image_from_bytes(raw.getvalue(),'.png')

    def test_command_files_and_non_overwrite(self):
        with tempfile.TemporaryDirectory() as name:
            folder=Path(name).resolve()
            source=folder/'테스트.png'
            canvas().save(source)
            out=folder/'previews'
            args=[sys.executable,'-I','-B','-X','utf8',str(BASE/'scripts/picture.py')]
            def run(file,data,*options):
                return subprocess.run([*args,str(file),'-',*map(str,options)],cwd=folder,
                    input=data,capture_output=True,timeout=12)
            spec=json.dumps({'regions':[{'id':'a','preview':True}]}).encode()
            self.assertEqual(run(source,spec).returncode,1)
            result=run(source,spec,'--out-dir',out)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads(result.stdout)['images'],['view-01.png'])
            self.assertTrue((out/'view-01.png').is_file())
            self.assertEqual(run(source,spec,'--out-dir',out).returncode,1)
            self.assertIn(b'DUPLICATE_FIELDS',run(source,b'{"regions":[], "regions":[]}').stderr)
            self.assertIn(b'LOCAL_PATH_REQUIRED',run('//example.invalid/x.png',spec,'--inline').stderr)
            self.assertIn(b'UNEXPECTED_FILE_TYPE',run(_wrong_ext(folder),spec,'--inline').stderr)
            self.assertNotIn(name.encode(),run(source,b'not-json').stderr)


def _wrong_ext(folder):
    file=folder/'not-picture.txt'
    file.write_bytes(b'not an image')
    return file


if __name__=='__main__':
    unittest.main()

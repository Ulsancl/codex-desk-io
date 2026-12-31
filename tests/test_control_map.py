"""Selected-rectangle discovery and visual correlation. No live UI automation calls."""
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock,patch
import unittest

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'windows/scripts'),str(BASE/'scripts')]
from PIL import Image
from uia_point import Control
from control_reference import Scope
from control_model import Model
from jarvis_mcp import Session,TOOLS
import control_map as area,control_ocr as visual


def binding():
    return NS(target=NS(hwnd=72,pid=4,app='word',bounds=(10,20,1010,650),kind='OpusApp',title_digest='name'),
              client=(16,40,1004,640),dpi=96,calculator_content=(),process_start=321)


def row(label='홈',role='tab_item',left=20,width=55):
    return {'id':'c','label':label,'unique_in_area':True,'role':role,'state':'selected',
            'enabled':True,'visual_text':'matched','box':[left,50,width,30]}


class Contract(TestCase):
    def setUp(self):
        self.req=dict(app='word',document='trial.docx',hwnd=72,roles=['tab_item'],band='top')

    def test_is_read_only_and_has_no_input_fields(self):
        spec=next(t for t in TOOLS if t['name']=='desktop_scan')
        self.assertTrue(spec['annotations']['readOnlyHint'])
        self.assertFalse({'press','ticket','goal','actions','text','grant','url'}&
                         spec['inputSchema']['properties'].keys())
        self.assertEqual(area.validate(self.req),dict(app='word',document='trial.docx'))

    def test_explicit_scope_and_opt_in_for_labels_and_pixels(self):
        for edit in [dict(band='all'),dict(within=[5,5,20,10]),dict(roles=['button','edit']),
                     dict(roles=['text']),dict(roles=['window']),dict(roles=['link']),
                     dict(roles=['tab_item','tab_item']),dict(roles=[]),dict(roles='checkbox'),
                     dict(roles=['unknown']),dict(preview=True),dict(ocr=True),dict(labels=1),
                     dict(lang='en'),dict(labels=True,ocr=True,lang='not-a-folder/'),
                     dict(action='click'),dict(plan_id='x'),dict(read_password=True),dict(hwnd=False)]:
            with self.subTest(change=edit),self.assertRaises(ValueError):area.validate(self.req|edit)
        bare=self.req.copy()
        del bare['band']
        with self.assertRaisesRegex(ValueError,'SELECT_CONTROL_AREA'):area.validate(bare)
        with self.assertRaisesRegex(ValueError,'ONLY_OFFICE_RIBBON_TABS'):
            area.validate(bare|dict(within=[10,5,40,80]))
        area.validate(bare|dict(roles=['button'],within=[16,40,10,50]))

    def test_tabs_not_available_for_documents_or_browser_sessions(self):
        with self.assertRaisesRegex(ValueError,'ONLY_OFFICE_RIBBON_TABS'):
            area.validate(self.req|dict(app='notepad',document='sample.txt'))
        for name in ('chrome','edge','vscode'):
            with self.assertRaises(ValueError):area.validate(self.req|dict(app=name))

    def test_no_arbitrary_label_or_identifier_as_an_action(self):
        for s in ['',' private ','test@example.org','C:\\Documents','자금.xlsx','654321',
                  'https://example.org','확인\n','\u202e입력','/'*10,'가'*65]:
            self.assertFalse(area.safe_label(s))
        for s in ('홈','다시 읽기','Run checks','확대 90%'):self.assertTrue(area.safe_label(s))

    def test_inside_client_and_bounded_fraction(self):
        b=binding()
        self.assertEqual(area.area(b,self.req),(16,40,1004,180))
        self.assertEqual(area.area(b,dict(within=[8,24,60,40])),(18,44,78,84))
        for box in ([1,1,50,50],[6,20,988,600],[0,0,0,0]):
            with self.assertRaises(ValueError):area.area(b,dict(within=box))


class FakeUI(TestCase):
    def setUp(self):
        self.w=w=Mock()
        self.b=b=binding()
        w.control=None
        w.active.return_value=b.target.hwnd
        w.binding.return_value=b
        w.root.return_value=b.target.hwnd
        w.tick64.return_value=378
        w.hit.return_value=256
        w.owner.return_value=(4,'winword.exe','LegacySurface')
        w.enabled.return_value=True
        self.info=Control(4,'tab_item',(30,70,85,100),True,False,256)
        self.client=Mock()
        self.client.element.return_value=nullcontext('actual')
        self.client.read.return_value=self.info
        self.name=Mock(return_value='홈')
        self.state=Mock(return_value='selected')
        self.remember=Mock()

    def scan(self,count=1,**kwargs):
        return area.discover(self.w,self.b,dict(roles=['tab_item'],band='top')|kwargs,
              provider=lambda:nullcontext(self.client),find=lambda *a,**kw:nullcontext(range(count)),
              read_label=self.name,read_state=self.state,remember=self.remember)

    def test_nameless_mode_never_reads_labels_or_pixels(self):
        out=self.scan()
        self.assertEqual(out['controls'][0]['state'],'selected')
        self.assertEqual(out['controls'][0]['box'],[20,50,55,30])
        self.assertEqual(out['labels_returned'],0)
        self.assertTrue(out['read_only'] and not out['input_ready'])
        self.name.assert_not_called()
        self.w.pixels.assert_not_called()
        self.remember.assert_not_called()

    def test_privacy_filter_before_a_label_read(self):
        for item in (self.info._replace(bounds=(30,420,79,465)),self.info._replace(enabled=False)):
            self.client.read.return_value=item
            self.assertFalse(self.scan(labels=True)['controls'])
            self.name.assert_not_called()
        self.client.read.return_value=self.info._replace(pid=11)
        with self.assertRaisesRegex(ValueError,'CONTROL_OWNER_CHANGED'):self.scan(labels=True)
        self.name.assert_not_called()

    def test_too_many_hits_fail_before_reading_any_labels(self):
        with self.assertRaisesRegex(ValueError,'REDUCE_CONTROL_AREA'):self.scan(count=19,labels=True)
        self.name.assert_not_called()

    def test_hit_outside_the_authorized_target(self):
        self.w.root.side_effect=lambda h,f:74 if h==23 else 72
        self.w.hit.return_value=23
        with self.assertRaisesRegex(ValueError,'OCCLUDED'):self.scan(labels=True)
        self.name.assert_not_called()

    def test_control_replacement_at_exact_point(self):
        self.client.read.side_effect=[self.info,self.info._replace(role='edit')]
        self.assertFalse(self.scan(labels=True)['controls'])
        self.name.assert_not_called()

    def test_changed_label_or_state_invalidates_the_whole_response(self):
        self.name.side_effect=['홈','삽입']
        with self.assertRaisesRegex(ValueError,'CONTROL_CHANGED'):self.scan(labels=True)
        self.name.side_effect=None
        self.state.side_effect=['selected','clear']
        with self.assertRaisesRegex(ValueError,'CONTROL_STATE_CHANGED'):self.scan(labels=True)
        self.remember.assert_not_called()

    def test_duplicate_label_never_marked_unique(self):
        out=self.scan(count=2,labels=True)
        self.assertFalse(any(r['unique_in_area'] for r in out['controls']))
        self.assertEqual(out['linked'],0)

    def test_ocr_review_only_releases_crops_never_raw_text(self):
        frame=Image.new('RGB',(1000,630),'blue')
        with patch('native.stable_frame',return_value=frame),patch('local_ocr.word_boxes',
                return_value=[dict(words=[dict(box=[17,22,13,8],text='something-else')])]):
            out=self.scan(labels=True,ocr=True,preview=True)
        self.assertEqual(out['controls'][0]['visual_text'],'review')
        self.assertNotIn('something-else',str(out))
        self.assertEqual(len(out['previews']),1)
        self.assertFalse(out['linked'] or self.remember.called or 'plan_id' in out)

    def test_unique_corroborated_label_can_be_a_short_lived_reference(self):
        frame=Image.new('RGB',(1000,630),'blue')
        with patch('native.stable_frame',return_value=frame),patch('local_ocr.word_boxes',
                return_value=[dict(words=[dict(box=[17,22,13,8],text='홈')])]):
            out=self.scan(labels=True,ocr=True)
        self.assertEqual(out['linked'],1)
        self.assertNotIn('ticket',out)
        self.remember.assert_called_once()
        self.assertNotIn('홈',repr(self.remember.call_args.args[0]))

class Pixels(TestCase):
    def test_word_must_belong_to_a_single_tile(self):
        rects=[(0,0,40,25),(40,0,90,25)]
        lines=[dict(words=[dict(box=[4,3,26,16],text='A'),dict(box=[48,3,31,16],text='B')])]
        self.assertEqual(visual.classify(['A','B'],rects,lines),['matched','matched'])
        lines[0]['words'].append(dict(box=[39,7,8,4],text='one'))
        self.assertEqual(visual.classify(['A','B'],rects,lines),['review','review'])

    def test_mismatch_is_retained_and_silence_is_not_confirmation(self):
        rects=[(0,0,50,40),(52,0,104,40)]
        words=[dict(words=[dict(box=[4,3,20,15],text='삭제')])]
        self.assertEqual(visual.classify(['저장','취소'],rects,words),['review','unreadable'])

    def test_ocr_failure_is_reported_without_changing_names(self):
        r=row()
        with patch('local_ocr.word_boxes',side_effect=ValueError('OCR_UNAVAILABLE')):
            visual.compare([r],[Image.new('RGB',(62,45),'grey')],'ko')
        self.assertEqual((r['label'],r['visual_text']),('홈','unavailable'))

    def test_board_preserves_order_and_uses_no_synthetic_label(self):
        source=[Image.new('RGB',(55,42),'red'),Image.new('RGB',(62,41),'green')]
        board,rects=visual.strip(source)
        self.assertEqual(rects,[(16,20,126,104),(126,20,250,102)])
        for r,im in zip(rects,source):self.assertEqual(board.getpixel((r[0]+30,r[1]+15)),im.getpixel((21,15)))
        with self.assertRaises(ValueError):visual.strip(source*10)


class Handoff(TestCase):
    def setUp(self):
        self.b=binding()
        self.win=NS(tick64=lambda:999)
        self.frame=Image.new('RGB',(1000,630),'blue')
        self.sample=self.frame.crop((20,50,75,80))
        self.model=Model([dict(id='home',name_is='홈',role='tab_item')],{'home':'selected'})
        self.scope=Scope.collect(self.win,self.b,[6,20,988,140],[row()],[self.sample])
        self.match={'home':dict(enabled=True,role='tab_item',state='selected',box=[20,50,55,30],point=[47,65])}

    def test_unreadable_duplicate_and_disabled_are_never_anchors(self):
        for extra in (dict(visual_text='unavailable'),dict(visual_text='review'),dict(visual_text='unreadable'),
                      dict(enabled=False),dict(unique_in_area=False),dict(state='unknown')):
            self.assertFalse(Scope.collect(self.win,self.b,[0,0,100,80],[row()|extra],[self.sample]).marks)

    def test_only_confirmed_names_inside_the_original_area(self):
        with self.assertRaisesRegex(ValueError,'NOT_CONFIRMED_IN_SCAN'):
            self.scope.select(Model([dict(id='x',name_is='Other',role='button')]))
        with self.assertRaisesRegex(ValueError,'USE_ORIGINAL_SCAN_AREA'):
            self.scope.select(Model([dict(id='x',name_is='홈',role='tab_item',within=[0,0,999,500])]))
        chosen=self.scope.select(self.model)
        self.assertEqual(self.model.targets['home']['within'],[6,20,988,140])
        self.assertNotIn('홈',repr(chosen))

    def test_pixels_state_and_owner_must_match_before_linking(self):
        selected=self.scope.select(self.model)
        with patch('semantic_controls.refresh',return_value=self.match),patch('native.stable_frame',return_value=self.frame):
            self.assertEqual(self.scope.verify(self.win,self.b,self.model,selected),self.match)
            self.frame.putpixel((22,52),(255,0,0))
            with self.assertRaisesRegex(ValueError,'SCAN_STALE'):self.scope.verify(self.win,self.b,self.model,selected)
            self.frame.putpixel((22,52),(0,0,255))
            self.match['home']['state']='clear'
            with self.assertRaisesRegex(ValueError,'SCAN_STALE'):self.scope.verify(self.win,self.b,self.model,selected)
            other=binding()
            other.process_start+=1
            with self.assertRaisesRegex(ValueError,'SCAN_STALE'):self.scope.verify(self.win,other,self.model,selected)

    def test_expired_hint_and_other_calls_are_terminal(self):
        selected=self.scope.select(self.model)
        self.win.tick64=lambda:90000
        with self.assertRaisesRegex(ValueError,'EXPIRED'):self.scope.verify(self.win,self.b,self.model,selected)
        s=Session()
        self.addCleanup(s.close)
        s.scanned=self.scope
        s.call('health',{})
        self.assertIsNone(s.scanned)
        req=dict(app='word',document='trial.docx',hwnd=72,use_scan=True,
                 selectors=[dict(id='home',role='tab_item',name_is='홈')])
        with self.assertRaisesRegex(ValueError,'FRESH_SCAN_REQUIRED'):s.call('desktop_plan',req)
        self.assertIsNone(s.win)

    def test_scan_never_arms_a_click(self):
        s=Session()
        self.addCleanup(s.close)
        s.scanned=self.scope
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):s.call('desktop_run',dict(plan_id='0'*32))
        self.assertIsNone(s.win)
        self.assertIsNone(s.scanned)


if __name__=='__main__':unittest.main()

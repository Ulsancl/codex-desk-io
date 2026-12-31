"""Office ribbon scope invariants. No UIA client, document, screen or real effects."""
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from contextlib import nullcontext
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_control_map import binding
from test_desktop_control import selector
import desktop_control as ctl
import desktop_progress as checkpoint
import semantic_controls as ui
import ribbon_scope as ribbon
from uia_point import Control


class Host(unittest.TestCase):
    def setUp(self):
        self.b=b=binding()
        w=self.w=Mock()
        w.control=None
        w.active.return_value=72
        w.binding.return_value=b
        w.root.return_value=72
        w.hit.return_value=256
        w.valid.return_value=w.visible.return_value=w.enabled.return_value=True
        w.owner.return_value=(4,'WINWORD.EXE','NetUIHWND')
        self.rect=(16,40,1004,200)
        def bounds(h,ptr):
            self.assertEqual(h,256)
            rect=ptr._obj
            rect.left,rect.top,rect.right,rect.bottom=self.rect
            return True
        w.bounds.side_effect=bounds
        self.item=selector('home','tab_item','Home')
        self.spec=[self.item|dict(within=ribbon.relative(b))]
        self.req=dict(app='word',hwnd=72,document='Example.docx',selectors=[self.item],band='top')

    def selected(self):
        return ribbon.resolve(self.w,self.b,self.spec)

    def test_only_exact_visible_office_band(self):
        for name,kind,exe in [('word','OpusApp','winword.exe'),('excel','XLMAIN','excel.exe')]:
            self.b.target.app,self.b.target.kind=name,kind
            self.w.owner.return_value=(4,exe,'NetUIHWND')
            host=self.selected()
            self.assertEqual((host.hwnd,host.bounds),(256,self.rect))
            self.assertEqual(host.area,(16,40,1004,180))
            host.check(self.w,self.b)
        self.assertIsNone(ribbon.resolve(self.w,self.b,[self.item]))
        self.assertIsNone(ribbon.resolve(self.w,self.b,[self.item|dict(within=[6,20,988,141])]))
        self.assertIsNone(ribbon.resolve(self.w,self.b,[self.spec[0]|dict(role='button')]))
        self.b.target.app='powerpoint'
        self.assertIsNone(self.selected())

    def test_mixed_hit_unknown_provider_or_incomplete_bounds_uses_scoped_window(self):
        self.w.hit.side_effect=[256,257]*10
        self.assertIsNone(self.selected())
        self.w.hit.side_effect=None
        self.w.hit.return_value=72
        self.assertIsNone(self.selected())
        self.w.hit.return_value=256
        self.w.owner.return_value=(4,'winword.exe','OtherPane')
        self.assertIsNone(self.selected())
        self.w.owner.return_value=(4,'winword.exe','NetUIHWND')
        for rect in [(17,40,1004,200),(16,40,1004,179),(16,40,1004,640)]:
            self.rect=rect
            self.assertIsNone(self.selected())

    def test_spoofed_owner_hidden_or_occluded_cannot_change_strategy(self):
        for identity in [(5,'winword.exe','NetUIHWND'),(4,'other.exe','NetUIHWND')]:
            self.w.owner.return_value=identity
            with self.assertRaisesRegex(ValueError,'CONTROL_OWNER_CHANGED'):self.selected()
        self.w.owner.return_value=(4,'winword.exe','NetUIHWND')
        for prop in ('visible','enabled','valid'):
            getattr(self.w,prop).return_value=False
            with self.assertRaisesRegex(ValueError,'CONTROL_OWNER_CHANGED'):self.selected()
            getattr(self.w,prop).return_value=True
        self.w.root.return_value=800
        with self.assertRaisesRegex(ValueError,'OCCLUDED'):self.selected()

    def test_fresh_snapshot_detects_owner_geometry_and_point_change(self):
        host=self.selected()
        with self.assertRaisesRegex(ValueError,'RIBBON_CHANGED'):host.hit(258)
        self.w.hit.return_value=258
        with self.assertRaisesRegex(ValueError,'RIBBON_CHANGED'):host.check(self.w,self.b)
        self.w.hit.return_value=256
        self.rect=(16,40,1004,201)
        with self.assertRaisesRegex(ValueError,'RIBBON_CHANGED'):host.check(self.w,self.b)
        self.w.owner.return_value=(4,'winword.exe','NewWindow')
        with self.assertRaisesRegex(ValueError,'CONTROL_OWNER_CHANGED'):host.check(self.w,self.b)
        self.w.active.return_value=73
        with self.assertRaisesRegex(ValueError,'FOREGROUND_CHANGED'):host.check(self.w,self.b)

    def test_opt_in_does_not_override_selector_or_file_scope(self):
        target,model=ctl.parse(self.req)
        self.assertEqual(model.band,'top')
        driver=ctl.Desktop(self.w,self.b,model)
        self.assertEqual(list(driver.targets.values()),self.spec)
        self.assertNotIn('within',model.targets['home'])
        self.assertEqual(driver.current(),self.b)
        self.b.client=(16,41,1004,640)
        with self.assertRaisesRegex(ValueError,'RIBBON_AREA_CHANGED'):driver.current()
        for change in [dict(band='bottom'),dict(band=None),dict(use_scan=True),dict(selectors=self.spec),
                       dict(app='powerpoint',document='X.pptx'),dict(selectors=[selector('other','button')])]:
            with self.assertRaises(ValueError):ctl.parse(self.req|change)

    def test_receipt_does_not_let_the_caller_drop_the_band(self):
        request=self.req|dict(goal={'home':'selected'})
        target,model=ctl.parse(request)
        scoped=checkpoint.scope(target,model)
        request.pop('band')
        target,model=ctl.parse(request)
        self.assertEqual(scoped,checkpoint.scope(target,model)|dict(band='top'))

    def search(self,controls=None,*,count=1,side=None):
        w,b=self.w,self.b
        info=Control(4,'tab_item',(30,70,85,100),True,False,256)
        api=Mock()
        api.read.return_value=info
        def find(client,handle,owner,targets):
            self.seen=handle
            if side:side()
            return nullcontext(range(count))
        self.stats={}
        return ui.search(w,b,controls or self.spec,provider=lambda:nullcontext(api),find=find,
                         read_label=lambda *_:'Home',read_state=lambda *_:'selected',stats=self.stats)

    def test_ribbon_is_only_a_search_root_and_duplicate_checks_still_run(self):
        area=self.search()
        self.assertEqual(self.seen,256)
        self.assertEqual(self.stats,{'ribbon_searches':1})
        self.assertEqual(area['home']['box'],[20,50,55,30])
        self.assertEqual(area,self.search([self.item]))
        self.assertEqual(self.seen,72)
        with self.assertRaisesRegex(ValueError,'AMBIGUOUS_CONTROL'):self.search(count=2)
        self.w.owner.return_value=(4,'winword.exe','Different')
        self.assertEqual(area,self.search())
        self.assertEqual(self.seen,72)

    def test_no_acceptance_after_the_host_moved_during_search(self):
        def moved():self.rect=(16,40,1004,201)
        with self.assertRaisesRegex(ValueError,'RIBBON_CHANGED'):self.search(side=moved)

    def test_no_acceptance_if_target_point_hits_a_different_child(self):
        def wrong(pt):
            return 257 if (pt.x,pt.y)==(57,85) else 256
        self.w.hit.side_effect=wrong
        with self.assertRaisesRegex(ValueError,'RIBBON_CHANGED'):self.search()


if __name__=='__main__':unittest.main()

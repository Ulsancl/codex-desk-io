"""Exact target discovery, action boundaries and page transitions. Synthetic only."""
import hashlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
from test_jarvis_mcp import Doc
import jarvis_mcp
import native
from window_frame import PROFILES,HANCOM,validate_identity,require


class Candidate(Doc):
    def __init__(self,app='powerpoint'):
        super().__init__()
        self.app=app
        self.profile=PROFILES[app]
        self.kind=(self.profile.classes[0] if self.profile.classes else
            f'HwndWrapper[{self.profile.processes[0]};;184b4288-3090-437b-98a6-28cebf000002]')
        self.folder=r'C:\public\샘플 자료'
        self.name='probe'+self.profile.extensions[0] if app!='calculator' else None
        self.label=('계산기' if app=='calculator' else self.name+' - '+self.profile.suffixes[0])
        if app in HANCOM:self.label=f'{self.name} [{self.folder}] - {self.profile.suffixes[0]}'
        self.titlehash=hashlib.sha256(self.label.encode()).hexdigest()
        target=self.bound.target._replace(app=app,kind=self.kind,title_digest=self.titlehash)
        self.bound=self.bound._replace(target=target,focus_class='canvas')
        self.available=[21]
        self.found=0
        self.active_id=21
        self.reads=0
    def plan(self):
        return {'app':self.app,**({'document':self.name} if self.name else {}),
                **({'folder':self.folder} if self.app in HANCOM else {})}
    def active(self):return self.active_id
    def root(self,h,mode):return h
    def enabled(self,h):return True
    def visible(self,h):return h in self.available
    def visible_root(self,h):require(h in self.available,'Invalid window')
    def owner(self,h):return self.bound.target.pid,self.profile.processes[0],self.kind
    def window_size(self,h):return list(self.frame.size)
    def find_exact(self,parent,after,cls,caption):
        assert caption and (cls or self.app in HANCOM) and parent is None
        if caption!=self.label or (cls is not None and cls!=self.kind):return 0
        which=0 if after is None else self.available.index(after)+1
        self.found+=1
        return self.available[which] if which<len(self.available) else 0
    def caption(self,h):
        assert h in self.available
        self.reads+=1
        return self.label


class Targets(unittest.TestCase):
    def test_static_registry_matches_native_guards(self):
        with patch('jarvis_mcp.capabilities',wraps=jarvis_mcp.capabilities):
            info=jarvis_mcp.Session().call('health',{})
        self.assertFalse(info['window_access'])
        self.assertEqual(set(info['applications']),set(PROFILES))
        for name,spec in PROFILES.items():
            self.assertEqual(info['applications'][name]['actions'],list(spec.actions))
            self.assertTrue((spec.classes or name in HANCOM) and spec.processes)
            self.assertFalse(any(p in ('cmd.exe','powershell.exe','chrome.exe','msedge.exe','explorer.exe')
                                 for p in spec.processes))
            w=Candidate(name)
            for pid in spec.processes:
                for kind in spec.classes or (w.kind,):
                    self.assertEqual(validate_identity(name,pid.upper(),w.label,kind,True,w.titlehash),w.titlehash)
            for pid,kind in [('other.exe',w.kind),(spec.processes[0],'#32770')]:
                with self.assertRaises(ValueError):
                    validate_identity(name,pid,w.label,kind,True,w.titlehash)

    def test_lookup_returns_no_titles_pixels_ticket_or_unrelated_information(self):
        for name in PROFILES:
            w=Candidate(name)
            w.active_id=77
            s=jarvis_mcp.Session(w)
            with patch.object(w,'pixels',side_effect=AssertionError('No pixels for locate')):
                data=s.call('locate',w.plan())
            self.assertFalse(data['foreground'] or data['captured'] or data['input_ready'])
            self.assertNotIn('probe',str(data))
            self.assertNotIn('public',str(data))
            self.assertEqual(data['size'],[250,100])
            self.assertNotIn('ticket',data)
            self.assertEqual(data['hwnd'],21)
            self.assertEqual(w.calls,0)
            self.assertIsNone(s.pending)

    def test_compatibility_and_localized_titles(self):
        for app,caption in [('word','probe.docx  -  호환성 모드 - Word'),
                            ('paint','probe.png - 그림판'),('notepad','*probe.txt - 메모장'),
                            ('excel','probe.xlsx - Microsoft Excel')]:
            w=Candidate(app)
            w.label=caption
            self.assertTrue(jarvis_mcp.Session(w).call('locate',w.plan())['foreground'])

    def test_duplicate_missing_changed_and_protected_targets_stop(self):
        w=Candidate()
        s=jarvis_mcp.Session(w)
        w.available=[21,99]
        with self.assertRaisesRegex(ValueError,'AMBIGUOUS_TARGET'):s.call('locate',w.plan())
        w.available=[]
        with self.assertRaisesRegex(ValueError,'TARGET_NOT_FOUND'):s.call('locate',w.plan())
        self.assertEqual(w.reads,0)
        w.available=[21]
        with patch.object(w,'owner',return_value=(42,'other.exe','PPTFrameClass')):
            with self.assertRaisesRegex(ValueError,'Application mismatch'):s.call('locate',w.plan())
        with patch.object(w,'enabled',return_value=False):
            with self.assertRaisesRegex(ValueError,'MODAL_OR_OWNED_WINDOW'):s.call('locate',w.plan())
        with patch.object(w,'visible_root',side_effect=ValueError('Protected or unavailable')):
            with self.assertRaisesRegex(ValueError,'Protected'):s.call('locate',w.plan())
        with patch.object(w,'caption',side_effect=[w.label,'other.pptx - PowerPoint']):
            with self.assertRaisesRegex(ValueError,'TARGET_CHANGED'):s.call('locate',w.plan())

    def test_invalid_lookup_plan_never_probes(self):
        w=Candidate()
        s=jarvis_mcp.Session(w)
        for args in [{},{'app':'powerpoint'},dict(w.plan(),x=9),dict(w.plan(),prepare=True),
                     dict(w.plan(),resume_after_escape=True),dict(w.plan(),hwnd=21),
                     *[dict(w.plan(),document=n) for n in ['.pptx','slides.pptm','a.pptx - PowerPoint',
                     '*.pptx','C:\\slides.pptx','../a.pptx','name\u200f.pptx','•probe.pptx']]]:
            with self.assertRaises(ValueError):s.call('locate',args)
        self.assertEqual(w.found,0)

    def test_lookup_clears_prior_ticket_and_never_prepares_an_action(self):
        w=Candidate()
        s=jarvis_mcp.Session(w)
        key=s.call('observe',dict(w.plan(),prepare=True,preview=True))['ticket']
        s.call('locate',w.plan())
        with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):
            s.call('act',dict(preview=True,ticket=key,action={'op':'click','point':[30,44]}))
        self.assertEqual(0,w.calls)

    def test_new_viewers_cannot_receive_edit_commands_or_unbound_input(self):
        for app in ('powerpoint','paint','notepadpp','acrobat','sumatra',*HANCOM):
            w=Candidate(app)
            b=w.bound._replace(focus_class='edit')
            for op in [dict(op='type',text='x'),dict(op='digit',digit='1'),
                       dict(op='save',document=w.name),dict(op='commit_cell',document=w.name)]:
                with self.assertRaisesRegex(ValueError,'ACTION_UNAVAILABLE_FOR_APP|UNVERIFIED_EDIT_FIELD|DOCUMENT_FOLDER_REQUIRED'):
                    native.check_action(b,op)
            if app in ('acrobat','sumatra','hpdf'):
                with self.assertRaisesRegex(ValueError,'ACTION_UNAVAILABLE_FOR_APP'):
                    native.check_action(b,{'op':'click','point':[8,11]})
            else:
                native.check_action(b,{'op':'click','point':[8,11]})
            native.check_action(b,{'op':'scroll','point':[8,11],'steps':1})
            scoped=dict(w.plan(),op='view',editor_only=True,preview=True)
            if app in ('hwp','hword','hcell'):
                native.parse(scoped,False)
                if app!='hwp':
                    with self.assertRaisesRegex(ValueError,'HWPX_EDIT_REQUIRED'):
                        native.parse(dict(scoped,prepare=True),False)
            else:
                with self.assertRaisesRegex(ValueError,'EDITOR_UNAVAILABLE'):
                    native.parse(scoped,False)
            with self.assertRaisesRegex(ValueError,'NAMED_ACTION'):
                native.parse(dict(op='view',app=app,title_sha256=w.titlehash,prepare=True,preview=True),False)

    def test_hancom_matches_document_and_folder_then_disallows_swapped_or_untrusted_classes(self):
        for name in HANCOM:
            w=Candidate(name)
            s=jarvis_mcp.Session(w)
            out=s.call('observe',dict(w.plan(),preview=True,prepare=True))
            self.assertIn('ticket',out)
            self.assertNotIn('public',str(out))
            with self.assertRaisesRegex(ValueError,'CHECK_DOCUMENT_TITLE'):
                s.call('observe',dict(w.plan(),folder=r'C:\wrong',preview=True))
            for kind in ('OpusApp','HwndWrapper[Hwp.exe;;z]','HwndWrapper[Other.exe;;184b4288-3090-437b-98a6-28cebf000002]'):
                with patch.object(w,'owner',return_value=(77,w.profile.processes[0],kind)):
                    with self.assertRaisesRegex(ValueError,'CHECK_WINDOW_CLASS'):s.call('locate',w.plan())
            self.assertEqual(w.calls,0)

    def test_hancom_folder_requirement_is_strict_and_specific(self):
        w=Candidate('hwp')
        s=jarvis_mcp.Session(w)
        for bad in (None,'',' /dir','D:relative','relative','//other/share','file:///a',r'C:\abc\..',r'C:\a.b:stream','C:\\bad\nabc'):
            with self.assertRaises(ValueError):s.call('locate',dict(w.plan(),folder=bad))
        with self.assertRaises(ValueError):s.call('observe',dict(app='hwp',document=w.name,preview=True))
        with self.assertRaisesRegex(ValueError,'UNEXPECTED_FOLDER'):
            s.call('observe',dict(app='word',document='probe.docx',folder='C:\\data',preview=True))
        for suffix in (w.folder,w.folder+'\\',w.folder.replace('\\','/')):
            self.assertTrue(native.document_title(w.app,w.name,w.label,suffix))
        self.assertFalse(native.document_title(w.app,w.name,w.label.replace('probe','other'),w.folder))
        self.assertFalse(native.document_title(w.app,w.name,w.label.replace('한글','한셀'),w.folder))

    def test_hwp_keyboard_binds_to_caret_folder_and_hwpx_only(self):
        w=Candidate('hwp')
        w.bound=w.bound._replace(focus_class='hwpmaineditwnd')
        s=jarvis_mcp.Session(w)
        enter={'op':'type','text':'시험'}
        plan=dict(w.plan(),preview=True,prepare=True,editor_only=True)
        def act(plan,action):
            key=s.call('observe',plan)['ticket']
            return s.call('act',dict(ticket=key,action=action,preview=True))
        with self.assertRaisesRegex(ValueError,'HWPX_EDIT_REQUIRED'):
            act(dict(plan,editor_only=False),enter)
        with self.assertRaisesRegex(ValueError,'HWPX_EDIT_REQUIRED'):
            s.call('observe',dict(plan,document='probe.hwp'))
        with self.assertRaisesRegex(ValueError,'CHECK_DOCUMENT_TITLE'):
            act(plan,dict(op='save',document=w.name,folder='C:/elsewhere'))
        with self.assertRaisesRegex(ValueError,'DOCUMENT_FOLDER_REQUIRED'):
            act(plan,dict(op='save',document=w.name))
        for caret in ([],[23,21,0,8],[0,0,1,1],[32,27,5,1],[32,27,1,400]):
            w.scope[1]=caret
            with self.assertRaisesRegex(ValueError,'HWP_CARET_REQUIRED'):act(plan,enter)
        self.assertEqual(w.calls,0)
        w.scope[1]=[30,22,1,1]
        self.assertTrue(act(plan,enter)['dispatched'])
        result=act(plan,dict(op='save',document=w.name,folder=w.folder))
        self.assertEqual(result['status'],'SAVE_SENT_CHECK_FILE')
        self.assertFalse(result['verified'])
        self.assertEqual(2,w.calls)

    def test_editor_capabilities_and_hwpx_moved_caret(self):
        apps=jarvis_mcp.Session().call('health',{})['applications']
        for app in ('hcell','hword','hwp'):
            self.assertTrue(apps[app]['editor_only'])
            self.assertTrue(apps[app]['folder_required'])
            self.assertEqual(apps[app]['text_extensions'],['.hwpx'] if app=='hwp' else [])
        w=Candidate('hwp')
        w.bound=w.bound._replace(focus_class='hwpmaineditwnd')
        w.scope[1]=[40,21,1,1]
        s=jarvis_mcp.Session(w)
        plan=dict(w.plan(),preview=True,prepare=True,editor_only=True)
        preview=s.call('observe',plan)
        self.assertEqual(preview['editor_caret'],[33,11,1,1])
        self.assertIsNone(native.caret_box([w.scope[0],[4,21,1,4]]))
        scoped=s.call('observe',dict(w.plan(),editor_only=True,regions=[
            dict(id='limited',crop=[0,0,12,20],preview=True)]))
        self.assertNotIn('editor_caret',scoped)
        key=s.call('observe',plan)['ticket']
        w.scope[1]=[40,22,1,1]
        with self.assertRaisesRegex(ValueError,'CARET_CHANGED'):
            s.call('act',dict(ticket=key,action={'op':'type','text':'x'},preview=True))
        self.assertEqual(w.calls,0)
        key=s.call('observe',plan)['ticket']
        original=w.frame.getpixel((40,22))
        before=native.editor_hash(w.frame,w.scope,'hwp')
        w.frame.putpixel((40,22),(42,43,44))
        # The one-pixel OS caret never grants an unverified region.
        self.assertNotEqual(native.editor_hash(w.frame,w.scope,'hwp'),before)
        def restore(interval):
            if interval==.03:w.frame.putpixel((40,22),original)
        with patch('native.time.sleep',side_effect=restore):
            result=s.call('act',dict(ticket=key,action={'op':'type','text':'x'},preview=True))
        self.assertTrue(result['dispatched'])
        self.assertEqual(result['editor_caret'],[33,12,1,1])
        self.assertEqual(w.calls,1)

    def test_hwp_click_does_not_grant_text_after_handoff(self):
        w=Candidate('hwp')
        w.bound=w.bound._replace(focus_class='hwpmaineditwnd')
        w.frame.paste('white',(20,20,40,40))
        s=jarvis_mcp.Session(w)
        key=s.call('observe',dict(w.plan(),preview=True,prepare=True))['ticket']
        next_result=s.call('act',dict(ticket=key,action=dict(op='click',point=[31,31]),
                                    preview=True,prepare_next=True))
        with self.assertRaisesRegex(ValueError,'HWPX_EDIT_REQUIRED'):
            s.call('act',dict(ticket=next_result['ticket'],action=dict(op='type',text='test'),preview=True))
        self.assertEqual(w.calls,1)

    def test_blank_hancom_control_never_authorizes_a_click(self):
        w=Candidate('hshow')
        s=jarvis_mcp.Session(w)
        w.frame.putpixel((200,80),(45,16,200))
        req=dict(w.plan(),preview=True,prepare=True)
        out=s.call('observe',req)
        self.assertIn('render_note',out)
        with self.assertRaisesRegex(ValueError,'UNRENDERED_TARGET'):
            s.call('act',dict(ticket=out['ticket'],action=dict(op='click',point=[12,20]),preview=True))
        self.assertEqual(w.calls,0)
        w.frame.paste((255,255,255),(30,25,90,65))
        key=s.call('observe',req)['ticket']
        result=s.call('act',dict(ticket=key,action=dict(op='scroll',steps=-1,point=[42,41]),preview=True))
        self.assertTrue(result['dispatched'])
        self.assertEqual(w.calls,1)

    def test_intermediate_thumbnail_is_not_offered_as_next_page(self):
        w=Candidate()
        p,_=native.observe(w,w.app,w.titlehash,21)
        original=w.frame
        def frame(b):
            if not w.calls:return original
            im=w.frame.copy()
            if len(frames)>0:im.putpixel((28,39),(1,2,3))
            frames.append(im)
            return im
        frames=[]
        w.pixels=frame
        handoff=[]
        out,image=native.apply_once(w,p,dict(op='click',point=[12,32]),handoff=handoff.append)
        self.assertTrue(out['settled'])
        self.assertFalse(out['verified'])
        self.assertEqual(w.calls,1)
        self.assertEqual(len(handoff),1)
        self.assertEqual(handoff[0]['image'],native.framehash(image))
        self.assertEqual(image.getpixel((28,39)),(1,2,3))
        self.assertNotEqual(image.tobytes(),frames[0].tobytes())

    def test_no_handoff_if_frames_do_not_settle(self):
        w=Candidate('sumatra')
        p,_=native.observe(w,w.app,w.titlehash,21)
        handoff=[]
        out,_=native.apply_once(w,p,dict(op='scroll',point=[11,24],steps=-1),
                                timeout=0,handoff=handoff.append)
        self.assertFalse(out['settled'])
        self.assertEqual(out['status'],'CHECK_TRANSITION')
        self.assertEqual(handoff,[])
        self.assertEqual(w.calls,1)

    def test_pointer_position_is_independent_of_changed_pixels(self):
        for xy,expected in [((14,21),True),((15,21),False)]:
            w=Candidate('paint')
            proof,_=native.observe(w,w.app,w.titlehash,21)
            send=w.dispatch
            def move(*args):
                n=send(*args)
                l,t,_,_=w.bound.target.bounds
                w.intervention=(35,l+xy[0],t+xy[1])
                return n
            w.dispatch=move
            result,_=native.apply_once(w,proof,dict(op='move',point=[14,21]))
            self.assertEqual(result['pointer_at_target'],expected)
            self.assertFalse(result['verified'])
            self.assertEqual(w.calls,1)


if __name__=='__main__':unittest.main()

"""One navigation command consumes one editor ticket with no hidden escalation."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'skills/jarvis-io/windows/scripts'),str(HERE)]
from test_targets import Candidate
from jarvis_mcp import Session
import native
from native_api import navigation_keys
from window_frame import NAV_KEYS,PROFILES


def candidate(app):
    win=Candidate(app)
    win.bound=win.bound._replace(focus_class={'notepad':'edit','word':'_wwg','hwp':'hwpmaineditwnd'}[app])
    win.scope=[[7,10,246,95],[49,30,1,17]]
    return win


def command(win,where):
    return dict(op='navigate',to=where,document=win.name,**({'folder':win.folder} if win.app=='hwp' else {}))


class Navigate(unittest.TestCase):
    def test_only_document_edge_gestures_have_control_key_and_all_keys_are_released(self):
        for app in ('hwp','word','notepad'):
            for dst,key in NAV_KEYS.items():
                if app=='hwp' and dst=='document_end':key=0x22
                if app=='hwp' and dst=='document_start':key=0x21
                events=navigation_keys(app,dst)
                self.assertTrue(all(e.kind==1 and e.payload.key.scan==0 for e in events))
                expected=[(key,1),(key,3)]
                if dst.startswith('document_'):expected=[(0x11,0),*expected,(0x11,2)]
                self.assertEqual([(e.payload.key.vk,e.payload.key.flags) for e in events],expected)
        for invalid in ('delete','shift','escape','f1','ctrl+s',42,None,[]):
            with self.assertRaisesRegex(ValueError,'BAD_DESTINATION_KEY'):
                navigation_keys('notepad',invalid)
        for app in set(PROFILES)-{'hwp','word','notepad'}:
            with self.assertRaisesRegex(ValueError,'ACTION_UNAVAILABLE_FOR_APP'):
                navigation_keys(app,'up')
            win=Candidate(app)
            with self.assertRaises(ValueError):native.check_action(win.bound,command(win,'down'))

    def test_move_observed_without_implying_destination_or_handoff(self):
        for app in ('hwp','word','notepad'):
            w=candidate(app)
            s=Session(w)
            plan=dict(w.plan(),hwnd=21,preview=True,editor_only=True,prepare=True)
            key=s.call('observe',plan)['ticket']
            def dispatch(binding,action,activity):
                self.assertEqual(action,command(w,'down'))
                w.scope[1]=[49,45,1,17]
                w.calls+=1
                return 2
            with patch.object(w,'dispatch',side_effect=dispatch):
                result=s.call('act',dict(ticket=key,preview=True,action=command(w,'down')))
            self.assertTrue(result['dispatched'] and result['caret_moved'] and result['editor_only'])
            self.assertEqual(result['editor_caret'],[42,35,1,17])
            self.assertEqual(result['status'],'CHECK_NAVIGATION')
            self.assertFalse(result['verified'])
            self.assertNotIn('ticket',result)
            self.assertIsNone(s.pending)
            with self.assertRaisesRegex(ValueError,'EXPIRED_OR_USED'):
                s.call('act',dict(ticket=key,preview=True,action=command(w,'down')))
            self.assertEqual(w.calls,1)

    def test_no_caret_movement_requires_visual_review(self):
        w=candidate('word')
        proof,frame=native.observe(w,'word',w.titlehash,21,prepare=True,editor=True)
        out,_=native.apply_once(w,proof,command(w,'line_end'),timeout=0)
        self.assertTrue(out['dispatched'])
        self.assertFalse(out['caret_moved'])
        self.assertFalse(out['verified'])
        self.assertEqual(out['status'],'CHECK_NAVIGATION')
        self.assertEqual(w.calls,1)

    def test_no_unbound_editors_replays_or_unchecked_modifiers(self):
        w=candidate('notepad')
        s=Session(w)
        opt=dict(w.plan(),hwnd=21,preview=True,prepare=True,editor_only=True)
        def attempt(action,view=None,**extra):
            key=s.call('observe',dict(opt,**(view or {})))['ticket']
            s.call('act',dict(ticket=key,preview=True,action=action,**extra))
        good=command(w,'left')
        for override in (dict(repeat=4),dict(shift=True),dict(key=37),dict(to='home'),
                         dict(document='other.txt'),dict(folder='C:/folder')):
            with self.assertRaises(ValueError):attempt(good|override)
        with self.assertRaisesRegex(ValueError,'CHECK_POSITION_FIRST'):attempt(good,prepare_next=True)
        with self.assertRaisesRegex(ValueError,'NAVIGATION_CARET_REQUIRED'):attempt(good,dict(editor_only=False))
        for anchor in ([],[1,1,1,22],[9,80,12,10],[9,15,1,0]):
            w.scope[1]=anchor
            with self.assertRaisesRegex(ValueError,'NAVIGATION_CARET_REQUIRED'):attempt(good)
        self.assertEqual(w.calls,0)

    def test_schema_reports_actual_capability(self):
        meta=Session().call('health',{})['applications']
        for app,spec in PROFILES.items():
            self.assertEqual(meta[app]['navigation'],sorted(NAV_KEYS) if 'navigate' in spec.actions else [])


if __name__=='__main__':unittest.main()

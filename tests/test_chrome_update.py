"""Synthetic pairs only. No real installation, browser, Windows profile or live permission check."""
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import patch
import os
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/scripts'))
import chrome_link as link
import connection_check
import chrome_update as ext
from local_files import encode,decode


def snapshot(root):
    return {f.relative_to(root):(f.read_bytes(),f.stat().st_mtime_ns) for f in root.rglob('*') if f.is_file()}


class Upgrade(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name)/'JarvisIO'
        self.folder=self.home/'Chrome'
        self.folder.mkdir(parents=True)
        self.enterContext(patch.object(link,'home',return_value=self.folder))
        self.not_launched=self.enterContext(patch.object(link,'chrome',side_effect=AssertionError('no launch')))
        self.addCleanup(self.not_launched.assert_not_called)
        self.files=ext.release()
        self.prior={name:('test old source '+name).encode() for name in ext.ORDER}
        self.enterContext(patch.object(connection_check,'_PRIOR',{name:ext.mark(b) for name,b in self.prior.items()}))
        for name,b in (self.files|self.prior).items():
            (self.folder/name).write_bytes(b)
        self.settings=dict(id='b'*32,key='a'*64,sites=['https://example.org','https://example.net'])
        self.manifest=decode(self.files[ext.MANIFEST])|dict(version='20.0.0',
            host_permissions=[s+'/*' for s in self.settings['sites']],
            externally_connectable={'matches':['http://127.0.0.1/jarvis-io/*']},
            background={'service_worker':link.AUTO,'type':'module'})
        self.config=self.folder/link.PAIR
        self.version=self.folder/ext.MANIFEST
        self.config.write_bytes(encode(self.settings))
        self.version.write_bytes(encode(self.manifest))
        self.initial=snapshot(self.folder)
        self.ref=self.call()['backup_id']

    def call(self,reviewed=None,restore=None,resume=None):
        return ext.run(self.folder,SimpleNamespace(apply=reviewed is not None,reviewed=reviewed,
                                                  restore=restore,resume=resume))

    def apply(self,**kw):
        review=self.call(**kw)
        self.assertEqual(review['status'],'planned')
        return self.call(reviewed=review['reviewed'],**kw)

    def test_current_release_digests_are_bound(self):
        self.assertEqual(set(self.files),set(ext.PUBLIC))
        self.assertNotIn(link.PAIR,ext.KIT)
        self.assertEqual(set(ext.ORDER),set(connection_check._PRIOR))

    def test_preview_never_changes_or_discloses_configuration(self):
        before=snapshot(self.home)
        plan=self.call()
        self.assertTrue(plan['read_only'])
        self.assertFalse(plan['opens_browser'] or plan['changes_pairing'] or plan['changes_permissions'])
        self.assertIsNone(plan['active_version'])
        self.assertEqual(plan['files'],[*ext.ORDER,ext.MANIFEST])
        for text in (self.settings['key'],self.settings['id'],*self.settings['sites'],str(self.home)):
            self.assertNotIn(text,str(plan))
        self.assertEqual(snapshot(self.home),before)

    def test_all_files_and_grants_match_after_roundtrip(self):
        r=self.apply()
        self.assertTrue(r['requires_chrome_reload'])
        self.assertFalse(r['approved_sites_checked'] or r['opens_browser'])
        self.assertEqual(r['backup_id'],self.ref)
        self.assertEqual(decode(self.version.read_bytes()),self.manifest|dict(version='20.2.0'))
        self.assertEqual(self.initial[Path(link.PAIR)],snapshot(self.folder)[Path(link.PAIR)])
        self.assertEqual(self.call()['status'],'unchanged')
        for name in ext.ORDER:self.assertEqual((self.folder/name).read_bytes(),self.files[name])
        backup=ext.backup(self.folder,self.ref)
        self.assertEqual(set(p.name for p in backup.iterdir()),{*ext.ORDER,ext.RECEIPT,ext.LOCK})
        content=b''.join(f.read_bytes() for f in backup.iterdir())
        for text in [self.settings['key'],self.settings['id'],*self.settings['sites']]:
            self.assertNotIn(text.encode(),content)
        self.apply(restore=self.ref)
        restored=snapshot(self.folder)
        self.assertEqual({k:v[0] for k,v in restored.items()},{k:v[0] for k,v in self.initial.items()})
        self.assertEqual(restored[Path(link.PAIR)],self.initial[Path(link.PAIR)])
        self.assertEqual(self.call(restore=self.ref)['status'],'unchanged')

    def test_invalid_restore_and_approval_do_not_write(self):
        before=snapshot(self.home)
        for ref in ('','../a',r'..\other','0'*31,'A'*32,'0'*33,123):
            with self.assertRaisesRegex(ValueError,'CHECK_BACKUP_ID'):self.call(restore=ref)
        for enabled,claim in [(True,None),(False,'0'*64),(True,'a'*64)]:
            with self.assertRaisesRegex(ValueError,'UPDATE_REVIEW_REQUIRED'):
                ext.run(self.folder,SimpleNamespace(apply=enabled,reviewed=claim,restore=None,resume=None))
        with self.assertRaisesRegex(ValueError,'CHOOSE_UPDATE_MODE'):self.call(restore=self.ref,resume=self.ref)
        self.assertEqual(snapshot(self.home),before)

    def test_changed_pair_after_review_invalidates_plan(self):
        r=self.call()
        self.config.write_bytes(encode(self.settings|dict(key='f'*64)))
        before=snapshot(self.home)
        with self.assertRaisesRegex(ValueError,'UPDATE_REVIEW_REQUIRED'):self.call(r['reviewed'])
        self.assertEqual(before,snapshot(self.home))

    def test_unrecognized_extension_or_host_drift_is_rejected(self):
        for patch_ in [dict(host_permissions=['https://*/*']),dict(permissions=['scripting','tabs']),
                       dict(version='21.0.0'),dict(content_scripts=[{}]),dict(background={}),
                       dict(externally_connectable={'matches':['https://example.org/*']})]:
            self.version.write_bytes(encode(self.manifest|patch_))
            before=snapshot(self.home)
            with self.assertRaises(ValueError):self.call()
            self.assertEqual(before,snapshot(self.home))

    def test_changed_backup_or_pair_prevents_restore(self):
        self.apply()
        result=self.call(restore=self.ref)
        for path in [ext.backup(self.folder,self.ref)/'selection.mjs',self.config]:
            old=path.read_bytes()
            try:
                path.write_bytes(old+b' ')
                before=snapshot(self.home)
                with self.assertRaises(ValueError):self.call(result['reviewed'],restore=self.ref)
                self.assertEqual(before,snapshot(self.home))
            finally:path.write_bytes(old)

    def test_nonmatching_file_and_extra_files_are_not_replaced(self):
        path=self.folder/'popup.mjs'
        for name in [path,self.folder/'foreign.mjs']:
            name.write_bytes(b'unknown')
            before=snapshot(self.home)
            with self.assertRaises(ValueError):self.call()
            self.assertEqual(before,snapshot(self.home))
            path.write_bytes(self.prior['popup.mjs'])

    def interrupt(self,count,restore=None):
        replace=os.replace
        changes=[]
        def stop(src,dest):
            self.assertEqual(dest.parent,self.folder)
            self.assertNotEqual(dest.name,link.PAIR)
            self.assertEqual(src.parent,self.home)
            self.assertEqual(list(self.home.glob('.jarvis-next-*')),[src])
            replace(src,dest)
            self.assertEqual(list(self.home.glob('.jarvis-next-*')),[])
            changes.append(dest.name)
            if len(changes)==count:raise OSError('interrupted')
        with patch('chrome_update.os.replace',side_effect=stop):
            with self.assertRaisesRegex(OSError,'interrupted'):self.apply(restore=restore)
        self.assertEqual(len(changes),count)

    def test_incomplete_update_blocks_browser_and_reuses_untouched_prefix(self):
        old=self.call()
        self.interrupt(2)
        before=snapshot(self.folder)
        with self.assertRaises(ValueError):self.call()
        with self.assertRaisesRegex(ValueError,'EXTENSION_FILES_DIFFER'):
            link.status(self.settings,live=True)
        with self.assertRaisesRegex(ValueError,'EXTENSION_FILES_DIFFER'):
            link.collect(self.settings,[dict(url='https://example.org/report',index=1)],self.home/'collected')
        self.assertFalse((self.home/'collected').exists())
        retry=self.call(resume=self.ref)
        self.assertEqual(retry['files'],['popup.mjs','manifest.json'])
        with self.assertRaisesRegex(ValueError,'UPDATE_REVIEW_REQUIRED'):self.call(old['reviewed'],resume=self.ref)
        self.assertEqual(snapshot(self.folder),before)
        self.apply(resume=self.ref)
        for name in ext.ORDER[:2]:
            self.assertEqual(before[Path(name)],snapshot(self.folder)[Path(name)])

    def test_rollback_of_partial_update(self):
        self.interrupt(2)
        restore=self.call(restore=self.ref)
        self.assertEqual(restore['files'],[link.AUTO,'selection.mjs'])
        self.apply(restore=self.ref)
        self.assertEqual(ext.current(self.folder),{p.name:d[0] for p,d in self.initial.items()})

    def test_backups_for_this_pair_only_can_be_identified_without_a_token(self):
        self.assertEqual(ext.backups(self.folder)['backups'],[])
        self.interrupt(1)
        unselected=self.home/('Chrome-backup-'+'0'*32)
        unselected.mkdir()
        (unselected/'private').write_bytes(b'not selected')
        before=snapshot(self.home)
        result=ext.backups(self.folder)
        self.assertTrue(result['read_only'] and not result['opens_browser'])
        self.assertEqual(result['backups'],[dict(backup_id=self.ref,prior_version='20.0.0',
                                                files_to_update=3,files_to_restore=1)])
        self.assertEqual(before,snapshot(self.home))
        self.config.write_bytes(encode(self.settings|dict(key='1'*64)))
        self.assertEqual(ext.backups(self.folder)['backups'],[])

    def test_backup_inspection_never_accepts_apply(self):
        args=SimpleNamespace(apply=True,reviewed='a'*64,resume=None,restore=None,backups=True)
        with self.assertRaisesRegex(ValueError,'CHOOSE_UPDATE_MODE'):ext.run(self.folder,args)
        self.assertEqual(self.initial,snapshot(self.folder))

    def test_interrupted_restore_keeps_modified_files_blocked(self):
        self.apply()
        self.interrupt(1,restore=self.ref)
        with self.assertRaisesRegex(ValueError,'EXTENSION_FILES_DIFFER'):link.status(self.settings,live=True)
        self.apply(restore=self.ref)
        self.assertEqual(self.version.read_bytes(),self.initial[Path(ext.MANIFEST)][0])
        self.assertEqual(self.config.read_bytes(),self.initial[Path(link.PAIR)][0])

    def test_mixed_files_out_of_order_are_not_silently_repaired(self):
        self.interrupt(1)
        (self.folder/'popup.mjs').write_bytes(self.files['popup.mjs'])
        before=snapshot(self.home)
        for args in ({'resume':self.ref},{'restore':self.ref}):
            with self.assertRaisesRegex(ValueError,'CHECK_EXTENSION_FILES'):self.call(**args)
        self.assertEqual(snapshot(self.home),before)

    def test_unsupported_source_does_not_wake_the_browser(self):
        exchange=link.Exchange(self.settings,dict(op='status',sites=self.settings['sites']))
        self.assertEqual(link.installation(exchange),'20.0.0')
        self.config.write_bytes(encode(self.settings|dict(key='c'*64)))
        with self.assertRaisesRegex(ValueError,'CHROME_CONFIGURATION_CHANGED'):link.installation(exchange)


if __name__=='__main__':unittest.main()

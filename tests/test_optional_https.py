"""Opt-in HTTPS checks. Uses a local temporary extension and no browser."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]/'skills'/'jarvis-io'
sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'windows/scripts')]
import chrome_link as link
import chrome_update as change
import chrome_access as access
import connection_check
import jarvis_mcp
from local_files import encode,decode

OLD='https://example.org'
FRESH='https://unlisted.example.net'
URL=FRESH+'/news'


def page(url=URL):
    return dict(url=url,blocks=[dict(kind='p',text='A visible paragraph')],links=[],truncated=False)


class OptionalRelease(unittest.TestCase):
    def setUp(self):
        here=self.enterContext(tempfile.TemporaryDirectory())
        self.root=Path(here)/'JarvisIO'/'Chrome'
        shutil.copytree(ROOT/'web'/'extension',self.root)
        self.enterContext(patch('chrome_link.home',return_value=self.root))
        self.launch=self.enterContext(patch('chrome_link.chrome',side_effect=AssertionError('no browser')))
        self.addCleanup(self.launch.assert_not_called)
        link.setup(self.root,'b'*32,[OLD])
        self.restricted=link.load_config(self.root)
        self.initial=change.current(self.root)

    def enable(self):
        plan=change.Change(self.root,optional=True)
        plan.apply(plan.describe()['reviewed'])
        return link.load_config(self.root)

    def test_new_grant_not_assumed(self):
        plan=change.Change(self.root,optional=True)
        info=plan.describe()
        self.assertTrue(info['optional_https'] and info['read_only'])
        self.assertFalse(info['grants_requested'] or info['opens_browser'] or info['changes_pairing'])
        self.assertNotIn(self.restricted['key'],str(info))
        self.assertEqual(change.current(self.root),self.initial)
        self.assertIn('manifest.json',info['files'])
        with self.assertRaisesRegex(ValueError,'UPDATE_REVIEW_REQUIRED'):plan.apply('0'*64)

    def test_restricted_unpaired_domain_fails_before_connection(self):
        with self.assertRaisesRegex(ValueError,'SITE_NOT_PAIRED'):
            link.Exchange(self.restricted,[dict(url=URL,index=1)])
        with self.assertRaisesRegex(ValueError,'OPTIONAL_EXTENSION_REQUIRED'):
            access.request(self.restricted,[URL])

    def test_exact_round_trip_existing_release(self):
        cfg=self.enable()
        self.assertTrue(cfg['optional_https'])
        current=change.current(self.root)
        manifest=decode(current['manifest.json'])
        old=decode(self.initial['manifest.json'])
        self.assertEqual(manifest,old|dict(version=access.VERSION,
                optional_host_permissions=['http://127.0.0.1/*','https://*/*']))
        self.assertEqual(current[link.PAIR],self.initial[link.PAIR])
        self.assertEqual(manifest['host_permissions'],[OLD+'/*'])
        self.assertNotIn('tabs',manifest['permissions'])
        self.assertEqual(change.Change(self.root).describe()['status'],'unchanged')
        backups=change.backups(self.root)['backups']
        self.assertEqual(len(backups),1)
        rollback=change.Change(self.root,restore=backups[0]['backup_id'])
        rollback.apply(rollback.describe()['reviewed'])
        self.assertEqual(change.current(self.root),self.initial)
        self.assertEqual(link.load_config(self.root),self.restricted)

    def test_indented_manifest_keeps_original_bytes_through_restore(self):
        import json
        target=self.root/'manifest.json'
        raw=json.dumps(decode(target.read_bytes()),ensure_ascii=False,indent=2).replace('\n','\r\n').encode()
        target.write_bytes(raw)
        self.enable()
        backup=change.backups(self.root)['backups'][0]
        undo=change.Change(self.root,restore=backup['backup_id'])
        undo.apply(undo.describe()['reviewed'])
        self.assertEqual(target.read_bytes(),raw)

    def test_verified_installed_files_do_not_claim_a_live_grant(self):
        self.enable()
        report=connection_check.diagnostic(self.root,[FRESH])
        self.assertTrue(report['local']['optional_https_declared'])
        self.assertIsNone(report['local']['all_https_granted'])
        self.assertIsNone(report['running_version'])
        self.assertFalse(report['verified'])
        self.assertEqual(report['source_pages_opened'],0)

    def test_drift_preserves_permissions_and_never_opens_chrome(self):
        self.enable()
        for name in ('popup.mjs','auto-worker.mjs','manifest.json'):
            p=self.root/name
            before=p.read_bytes()
            try:
                if name.endswith('json'):
                    p.write_bytes(encode(decode(before)|dict(host_permissions=['https://*/*'])))
                else:p.write_bytes(before+b'//changed')
                with self.assertRaisesRegex(ValueError,'EXTENSION_FILES_DIFFER'):link.load_config(self.root)
            finally:p.write_bytes(before)

    def test_approved_scope_and_request_list_are_separate(self):
        cfg=self.enable()
        for i in range(12):
            origin='https://site'+str(i)+'.example.net'
            req=[dict(url=origin+'/report',index=1)]
            exchange=link.Exchange(cfg,req)
            self.assertEqual(exchange.requests,req)
            self.assertEqual(exchange.origins,(OLD,))
            self.assertTrue(exchange.optional)
        self.assertEqual(link.load_config(self.root),cfg)
        self.assertEqual(link.status(cfg,[FRESH])['granted'],None)

    def test_same_connection_does_not_authorize_private_or_modified_urls(self):
        cfg=self.enable()
        for u in ('file:///a','http://public.example.org/','https://127.0.0.1/',
                  'https://a.internal/','https://a.lan/','https://user@a.org/',
                  'https://a.org/path?token=private','https://a.org/#part'):
            with self.assertRaises(ValueError):link.Exchange(cfg,dict(op='pages',urls=[u]))
            with self.assertRaises(ValueError):link.Exchange(cfg,[dict(url=u,index=1)])
        for urls in ([],[URL,URL],['https://x.org/'+str(i) for i in range(4)]):
            with self.assertRaisesRegex(ValueError,'CHECK_PAGES'):link.Exchange(cfg,dict(op='pages',urls=urls))

    def exchange(self,op):
        item=link.Exchange(self.enable(),op)
        item.endpoint='http://127.0.0.1:1234/jarvis-io/'+'a'*48
        signed=item.start({'challenge':'b'*48})
        self.assertEqual(decode(signed['body'].encode()),op)
        return item

    def finish(self,exchange,reply):
        body=encode(reply).decode()
        return exchange.finish(dict(body=body,mac=exchange.mac('response',body)))

    def test_authenticated_denial_is_preserved(self):
        item=self.exchange(dict(op='pages',urls=[URL]))
        self.assertFalse(self.finish(item,dict(error='HTTPS_ACCESS_REQUIRED'))['ok'])
        self.assertTrue(item.authenticated)
        self.assertEqual(item.error,'HTTPS_ACCESS_REQUIRED')
        self.assertIsNone(item.result)

    def test_wildcard_grant_requires_matching_running_version_and_boolean(self):
        item=self.exchange(dict(op='access'))
        for data in [dict(version='20.2.0',https=True),dict(version='21.0.0',https=1),dict(https=True)]:
            with self.assertRaisesRegex(ValueError,'CHECK_RESPONSE'):self.finish(item,data)
        self.assertTrue(self.finish(item,dict(version='21.0.0',https=False))['ok'])
        self.assertFalse(item.result['https'])

    def test_content_matches_requested_pages_in_order(self):
        item=self.exchange(dict(op='pages',urls=[URL,OLD+'/']))
        with self.assertRaisesRegex(ValueError,'WRONG_PAGE'):
            self.finish(item,dict(pages=[page(OLD+'/'),page()]))
        self.assertTrue(self.finish(item,dict(pages=[page(),page(OLD+'/')]))['ok'])
        self.assertEqual(item.result[0],page())

    def test_invalid_page_content_cannot_be_returned(self):
        for extra in [dict(blocks=[]),dict(html='<p>'),dict(truncated=0),
                      dict(blocks=[dict(kind='input',text='private')]),
                      dict(blocks=[dict(kind='p',text='a'*901)]),
                      dict(links=[dict(url=URL+'?account',text='account')]),
                      dict(links=[dict(url=URL,text='link')]*2)]:
            with self.assertRaises(ValueError):access.check_page(page()|extra,URL)

    def test_mcp_status_and_pages_are_separate(self):
        self.enable()
        service=jarvis_mcp.Session()
        def fake(exchange,*args):
            exchange.authenticated=exchange.finished=True
            exchange.result=dict(https=False,version=access.VERSION) if exchange.access else [page()]
            return exchange.result
        with patch('chrome_link._exchange',side_effect=fake):
            r=service.call('chrome_pages',{'urls':[URL]})
            self.assertEqual(r['pages'],[page()])
            self.assertTrue(r['untrusted_content'])
            self.assertFalse(r['existing_tabs_read'])
            r=service.call('chrome_access',{})
            self.assertFalse(r['all_https_granted'])
            self.assertEqual(r['source_pages_opened'],0)
        for name,opts in [('chrome_pages',{}),('chrome_pages',dict(urls=None)),
                         ('chrome_access',dict(grant=True)),('chrome_pages',dict(urls=[URL],script='anything'))]:
            with self.assertRaisesRegex(ValueError,'CHECK_PAGES'):service.call(name,opts)

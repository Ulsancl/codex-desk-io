"""File and boundary checks. These do not open apps or a browser."""
from pathlib import Path
import json
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

BASE=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows/scripts')]
import chrome_link as link
from entry_once import Entry,parse,decision,check_record,scope,disk
from entry_readback import classify
from jarvis_mcp import TOOLS
from local_files import encode

SITE='https://example.org'
URL=SITE+'/report'


class AutoConnect(unittest.TestCase):
    def test_live_grants_are_not_inferred_from_installed_files(self):
        link.setup(self.folder,self.identifier,[SITE])
        config=link.load_config(self.folder)
        self.assertEqual(link.status(config),dict(configured=1,connected=None,granted=None,pages_opened=0))
        with self.assertRaisesRegex(ValueError,'SITE_NOT_PAIRED'):
            link.status(config,['https://different.org'])
        e=link.Exchange(config,{'op':'status','sites':[SITE]})
        with link.receiver(e,2):
            request=e.start({'challenge':'a'*48})
            self.assertEqual(json.loads(request['body'])['op'],'status')
            body=json.dumps(dict(version='20.1.0',granted=[False]))
            with self.assertRaisesRegex(ValueError,'UNVERIFIED_RESPONSE'):
                e.finish(dict(body=body,mac='0'*64))
            for invalid in ([True,False],[1],['yes']):
                invalid_body=json.dumps(dict(version='20.1.0',granted=invalid))
                with self.assertRaisesRegex(ValueError,'CHECK_RESPONSE'):
                    e.finish(dict(body=invalid_body,mac=e.mac('response',invalid_body)))
            self.assertTrue(e.finish(dict(body=body,mac=e.mac('response',body)))['ok'])
            self.assertEqual(e.result,dict(version='20.1.0',granted=[False]))

    def test_layout_notes_are_bound_to_a_real_header(self):
        page=dict(schema=1,url=URL,heading='Report',figures=[],layout=['blank_corner','reference_footer'],
                  table=dict(headers=['[row]','value'],rows=[['item','42']]))
        self.assertEqual(link.page_data(page,URL)['layout'],page['layout'])
        for layout in (['styled_header','blank_corner'],['arbitrary'],['styled_header']*2):
            with self.assertRaises(ValueError):link.page_data(page|dict(layout=layout),URL)
        with self.assertRaises(ValueError):
            link.page_data(page|dict(table=dict(headers=['item','value'],rows=[['a','1']])),URL)

    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder=Path(directory.name)/'Chrome'
        shutil.copytree(BASE/'web/extension',self.folder)
        self.identifier='a'*32

    def test_local_scope_and_pair_rotation(self):
        settings=link.setup(self.folder,self.identifier,[SITE])
        self.assertFalse(settings['connected'])
        config=link.load_config(self.folder)
        data=json.loads((self.folder/'manifest.json').read_bytes())
        self.assertEqual(data['host_permissions'],[SITE+'/*'])
        self.assertEqual(data['externally_connectable']['matches'],['http://127.0.0.1/jarvis-io/*'])
        self.assertNotIn('web_accessible_resources',data)
        self.assertNotIn('tabs',data['permissions'])
        self.assertNotIn(config['key'],json.dumps(settings))
        link.setup(self.folder,self.identifier,[SITE])
        self.assertNotEqual(config['key'],link.load_config(self.folder)['key'])
        with self.assertRaisesRegex(ValueError,'WRONG_EXTENSION_ID'):
            link.setup(self.folder,'b'*32,[SITE])

    def test_rejects_install_drift(self):
        (self.folder/'popup.mjs').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'UPDATE_POPUP_FIRST'):
            link.setup(self.folder,self.identifier,[SITE])
        self.assertFalse((self.folder/link.PAIR).exists())

    def test_local_files_never_claim_active_permissions(self):
        import connection_check
        link.setup(self.folder,self.identifier,[SITE])
        config=link.load_config(self.folder)
        initial={p:p.read_bytes() for p in self.folder.iterdir()}
        with patch.object(link,'_exchange',side_effect=AssertionError('cannot connect')):
            result=connection_check.diagnostic(self.folder)
        self.assertTrue(result['local']['files_verified'])
        for field in ('connected','running_version','granted','ready'):self.assertIsNone(result[field])
        self.assertFalse(result['verified'])
        self.assertEqual(initial,{p:p.read_bytes() for p in initial})
        for secret in (config['id'],config['key'],SITE,str(self.folder)):
            self.assertNotIn(secret,json.dumps(result))

    def test_no_live_check_after_manifest_or_worker_drift(self):
        import connection_check
        link.setup(self.folder,self.identifier,[SITE])
        f=self.folder/'manifest.json'
        data=json.loads(f.read_bytes())
        f.write_bytes(encode(data|dict(host_permissions=['https://*.example.org/*'])))
        with patch.object(link,'_exchange',side_effect=AssertionError('must not connect')) as sender:
            mismatch=connection_check.diagnostic(self.folder,live=True)
            self.assertFalse(mismatch['local']['scope_matches'])
            self.assertEqual(mismatch['error'],'EXTENSION_FILES_DIFFER')
            f.write_bytes(encode(data))
            (self.folder/link.AUTO).write_bytes(b'other')
            self.assertFalse(connection_check.diagnostic(self.folder,live=True)['local']['code_matches'])
            sender.assert_not_called()

    def test_unverified_challenge_is_not_an_active_version(self):
        import connection_check
        link.setup(self.folder,self.identifier,[SITE])
        def drop(exchange,*_):
            with link.receiver(exchange,2):
                exchange.start(dict(challenge='b'*48))
                exchange.error='CHROME_WORKER_DISCONNECTED'
                exchange.finished=True
                raise ValueError(exchange.error)
        with patch.object(link,'_exchange',side_effect=drop):
            result=connection_check.diagnostic(self.folder,live=True)
        self.assertEqual(result['stage'],'challenge_without_verified_reply')
        self.assertIsNone(result['running_version'])
        self.assertFalse(result['verified'])
        self.assertIsNone(result['granted'])
        self.assertEqual(result['source_pages_opened'],0)

    def test_signed_response_can_report_an_older_running_version_and_denial(self):
        import connection_check
        link.setup(self.folder,self.identifier,[SITE])
        def status(exchange,*_):
            with link.receiver(exchange,2):
                exchange.start(dict(challenge='d'*48))
                raw=encode(dict(version='1.2.3',granted=[False])).decode()
                exchange.finish(dict(body=raw,mac=exchange.mac('response',raw)))
                return exchange.result
        with patch.object(link,'_exchange',side_effect=status):
            result=connection_check.diagnostic(self.folder,[SITE],live=True)
        self.assertTrue(result['verified'])
        self.assertTrue(result['connected'])
        self.assertFalse(result['version_matches'])
        self.assertEqual(result['running_version'],'1.2.3')
        self.assertEqual(result['granted'],[False])
        self.assertFalse(result['ready'])

    def test_selected_site_only(self):
        for url in [URL,SITE+'?query','http://127.0.0.1','https://localhost','https://*.example.org']:
            with self.assertRaises(ValueError):link.origin(url)
        for url in ['https://other.example.org/',URL+'?name=abc',URL+'#x','https://example.org@wrong.org/']:
            with self.assertRaises(ValueError):link.validate_requests([dict(url=url,index=1)],[SITE])
        for i in (0,True,31,'1'):
            with self.assertRaises(ValueError):link.validate_requests([dict(url=URL,index=i)],[SITE])
        with self.assertRaises(ValueError):link.validate_requests([dict(url=URL,index=1)]*4,[SITE])

    def test_single_verified_reply(self):
        link.setup(self.folder,self.identifier,[SITE])
        e=link.Exchange(link.load_config(self.folder),[dict(url=URL,index=1)])
        with link.receiver(e,2):
            hello={'challenge':'0'*48}
            request=e.start(hello)
            self.assertEqual(json.loads(request['body']),[dict(url=URL,index=1)])
            with self.assertRaisesRegex(ValueError,'CHECK_CHALLENGE'):e.start(hello)
            page=dict(schema=1,url=URL,heading='Report',table=dict(headers=['항목'],rows=[['표']]),figures=[])
            body=encode(dict(pages=[page])).decode()
            with self.assertRaisesRegex(ValueError,'UNVERIFIED_RESPONSE'):
                e.finish(dict(body=body,mac=request['mac']))
            self.assertTrue(e.finish(dict(body=body,mac=e.mac('response',body)))['ok'])
            self.assertEqual(e.result,[page])
            with self.assertRaisesRegex(ValueError,'UNVERIFIED_RESPONSE'):
                e.finish(dict(body=body,mac=e.mac('response',body)))

    def test_only_chrome_capable_tools_declare_external_access_and_writes(self):
        external=[item['name'] for item in TOOLS if item['annotations']['openWorldHint']]
        self.assertEqual(external,['chrome_tables','research_set','study_workflow','chrome_pages','chrome_access','chrome_explore','chrome_login'])
        for name in external:
            tool=next(t for t in TOOLS if t['name']==name)
            self.assertFalse(tool['annotations']['readOnlyHint'])
            self.assertFalse(tool['annotations']['idempotentHint'])
            self.assertTrue(tool['annotations']['destructiveHint'])
            self.assertFalse(tool['inputSchema']['additionalProperties'])
            self.assertNotIn('grant',tool['inputSchema']['properties'])
            self.assertNotIn('install',tool['inputSchema']['properties'])


class EntryRules(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder=Path(directory.name)
        self.document=self.folder/'controlled.txt'
        self.document.write_bytes(b'\r\nBody\r\n')
        self.plan=self.folder/'plan.json'
        self.plan.write_bytes(encode(dict(text='New title')))
        self.ledger=self.folder/'receipt'

    def test_only_reviewed_empty_can_type(self):
        self.assertEqual(decision('review','blank',True,'blank'),'type')
        for phase in ['type_intent','text_observed','save_intent','verified','blocked']:
            with self.assertRaises(ValueError):decision(phase,'blank',True,'blank')
            with self.assertRaises(ValueError):decision(phase,'blank',True,'blank',recover=True)
        with self.assertRaises(ValueError):decision('review','blank',True,'conflict')

    def test_recovery_never_repeats_delivery(self):
        for phase in ('type_intent','text_observed'):
            self.assertEqual(decision(phase,'blank',True,'match',recover=True),'save')
            with self.assertRaisesRegex(ValueError,'DELIVERY_UNCERTAIN'):
                decision(phase,'blank',True,'conflict',recover=True)
        with self.assertRaises(ValueError):decision('save_intent','blank',True,'match',recover=True)
        with self.assertRaises(ValueError):decision('type_intent','blank',False,'match',recover=True)
        self.assertEqual(decision('save_intent','match',False,None, recover=True),'already_saved')

    def test_exact_only(self):
        self.assertEqual(classify('title','title'),'match')
        for text in ('ti','title title','title\n','TITLE'):
            self.assertEqual(classify(text,'title'),'conflict')

    def test_closed_input_shape(self):
        for text in (' a','x\ny',' '*8,'a'*161):
            with self.assertRaises(ValueError):scope(self.document,dict(text=text))
        book=self.folder/'book.xlsx'
        book.touch()
        with self.assertRaisesRegex(ValueError,'FORMULA_BLOCKED'):
            scope(book,dict(text='=1+1',sheet='data',cell='A1'))
        with self.assertRaisesRegex(ValueError,'CHECK_ENTRY_PLAN'):
            scope(self.document,dict(text='ok',command='run'))

    def test_no_automatic_open_or_retry_from_recovery(self):
        for args in (['recover','p','a.txt','j','--open'],['review','p','a.txt','j','--body'],
                     ['review','p','a.docx','j','--body'],['recover','p','a.docx','j','--recover-once']):
            with self.assertRaises(ValueError):parse(args)
        with self.assertRaises(ValueError):check_record(dict(schema=1,job='a',stage='review'),'b')

    def test_saved_note_short_circuits_without_desktop(self):
        self.document.write_bytes(b'New title\r\nBody\r\n')
        info=self.document.stat()
        for mode in ['review','execute','recover']:
            args=parse([mode,str(self.plan),str(self.document),str(self.ledger)])
            result=Entry(args).execute()
            self.assertEqual(result['action'],'already_saved')
            self.assertEqual(result['type_attempts'],0)
            self.assertEqual(info.st_mtime_ns,self.document.stat().st_mtime_ns)
        self.assertNotIn(b'New title',(self.ledger/'entry.json').read_bytes())

    def test_rejects_unrelated_disk_content(self):
        self.document.write_bytes(b'Old\r\nBody')
        result,_=disk(self.document,'notepad',dict(text='New title'))
        self.assertEqual(result,'conflict')
        with self.assertRaisesRegex(ValueError,'ENTRY_FILE_CHANGED'):
            Entry(parse(['review',str(self.plan),str(self.document),str(self.ledger)])).execute()


if __name__=='__main__':unittest.main()

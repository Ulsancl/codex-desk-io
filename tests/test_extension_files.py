"""Offline extension inventory and duplicate scope tests. No profile or private installation."""
from pathlib import Path
from hashlib import sha256
import sys
import tempfile
import shutil
import json
import unittest
from unittest.mock import patch

BASE=Path(__file__).resolve().parents[1]/'skills/jarvis-io'
sys.path[:0]=[str(BASE/'scripts'),str(BASE/'windows/scripts')]
import chrome_link as link
import connection_check
from local_files import encode


class LocalVersion(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)/'package'
        shutil.copytree(BASE/'web/extension',self.folder)
        self.sites=['https://example.org','https://example.com']
        link.setup(self.folder,'c'*32,self.sites)
        self.config=link.load_config(self.folder)
        self.launch=self.enterContext(patch('chrome_link._exchange',side_effect=AssertionError('no launch')))
        self.addCleanup(self.launch.assert_not_called)

    def version(self,value):
        path=self.folder/'manifest.json'
        m=json.loads(path.read_bytes())
        path.write_bytes(encode(m|dict(version=value)))

    def previous(self):
        fingerprints={}
        for name in connection_check._PRIOR:
            payload=b'prior test fixture '+name.encode()
            (self.folder/name).write_bytes(payload)
            fingerprints[name]=sha256(payload).hexdigest()
        self.enterContext(patch.object(connection_check,'_PRIOR',fingerprints))
        self.version('20.0.0')

    def test_local_report_is_not_a_runtime_claim(self):
        result=connection_check.diagnostic(self.folder)
        self.assertTrue(result['local']['files_verified'])
        self.assertFalse(result['local']['extension_update_available'])
        self.assertFalse(result['local']['previous_release'])
        self.assertIsNone(result['running_version'])
        self.assertIsNone(result['granted'])
        self.assertEqual(result['source_pages_opened'],0)

    def test_previous_release_requires_a_complete_exact_set(self):
        self.previous()
        report=connection_check.diagnostic(self.folder)
        self.assertTrue(report['local']['extension_update_available'])
        self.assertTrue(report['local']['files_verified'])
        self.assertFalse(report['local']['code_matches'] or report['verified'])
        for field in ('running_version','granted','connected','ready'):self.assertIsNone(report[field])
        for asset in [link.AUTO,*link.ASSETS]:
            path=self.folder/asset
            body=path.read_bytes()
            try:
                path.write_bytes(body+b' ')
                self.assertEqual(connection_check.diagnostic(self.folder,live=True)['error'],'EXTENSION_FILES_DIFFER')
            finally:path.write_bytes(body)

    def test_version_string_alone_cannot_select_previous_release(self):
        self.version('20.0.0')
        self.assertEqual(connection_check.diagnostic(self.folder,live=True)['error'],'EXTENSION_FILES_DIFFER')
        self.previous()
        self.version('20.2.0')
        self.assertEqual(connection_check.diagnostic(self.folder,live=True)['error'],'EXTENSION_FILES_DIFFER')
        self.version('99.0')
        self.assertEqual(connection_check.diagnostic(self.folder,live=True)['error'],'EXTENSION_FILES_DIFFER')

    def test_old_code_with_a_new_origin_is_never_ready(self):
        self.previous()
        p=self.folder/'manifest.json'
        data=json.loads(p.read_bytes())
        data['host_permissions'].append('https://example.net/*')
        p.write_bytes(encode(data))
        result=connection_check.diagnostic(self.folder,live=True)
        self.assertFalse(result['local']['scope_matches'] or result['local']['files_verified'])
        self.assertEqual(result['error'],'EXTENSION_FILES_DIFFER')

    def test_duplicate_table_stops_before_creating_a_receiver_or_folder(self):
        page={'url':self.sites[0]+'/public','index':1}
        output=self.folder.parent/'output'
        with self.assertRaisesRegex(ValueError,'DUPLICATE_SELECTION'):
            link.collect(self.config,[page,page],output)
        self.assertFalse(output.exists())
        requests=[page,page|dict(index=2),page|dict(url=self.sites[1]+'/public')]
        self.assertEqual(link.validate_requests(requests,self.sites),requests)


if __name__=='__main__':unittest.main()

"""Exercise only disposable Codex homes. No Windows input, installed apps or real configuration."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]

@unittest.skipUnless(shutil.which('node'),'Node is required for the installer')
class Package(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='jarvis io ')
        self.addCleanup(self.temp.cleanup)
        self.home=Path(self.temp.name).resolve()
        self.env={**os.environ,'CODEX_HOME':str(self.home),'NODE_OPTIONS':''}
        self.skills=self.home/'skills'

    def run_node(self,script,*args):
        return subprocess.run([shutil.which('node'),str(ROOT/script),*args],env=self.env,cwd=self.home,
                              timeout=30,check=True,encoding='utf8',capture_output=True).stdout

    def handshake(self,script,expected):
        requests=[
            {'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-11-25'}},
            {'jsonrpc':'2.0','method':'notifications/initialized'},
            {'jsonrpc':'2.0','id':2,'method':'tools/list'},
            {'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'health','arguments':{}}}]
        result=subprocess.run([sys.executable,'-I','-B','-X','utf8',str(script),'--stdio'],
                              env=self.env,cwd=self.home,capture_output=True,timeout=25,check=True,
                              input=b''.join((json.dumps(r)+'\n').encode() for r in requests))
        hello,tools,health=[json.loads(line)['result'] for line in result.stdout.splitlines()]
        self.assertEqual(hello['serverInfo']['name'],expected)
        self.assertTrue({'health','locate','observe','act'}.issubset({t['name'] for t in tools['tools']}))
        data=json.loads(health['content'][0]['text'])
        self.assertFalse(data['window_access'])
        self.assertEqual(data['server'],expected)
        self.assertEqual(data['version'],hello['serverInfo']['version'])
        return data['version']

    def test_migrated_and_new_profiles_use_the_same_release_without_sharing_trust(self):
        legacy=self.home/'desk-io.config.toml'
        sentinel=b"[projects.'legacy']\ntrust_level = \"untrusted\"\n"
        legacy.write_bytes(sentinel)
        self.run_node('install.mjs','--compat')
        current=self.skills/'jarvis-io/windows/scripts/jarvis_mcp.py'
        old=self.skills/'win-io/scripts/desk_mcp.py'
        self.assertEqual(self.handshake(current,'jarvis_io'),self.handshake(old,'desk_native'))
        py=str(Path(sys.executable).resolve())
        self.run_node('cli-profile.mjs','--python',py,'--install')
        self.run_node('cli-profile.mjs','--python',py,'--check')
        text=(self.home/'jarvis-io.config.toml').read_text('utf-8')
        self.assertIn(json.dumps(str(current),ensure_ascii=False),text)
        self.assertNotIn('trust_level',text)
        self.assertNotIn('approval_policy',text)
        self.assertIn('default_tools_approval_mode = "prompt"',text)
        self.assertEqual(legacy.read_bytes(),sentinel)
        self.assertFalse((self.home/'config.toml').exists())
        self.run_node('install.mjs','--check')

    def test_canonical_documentation_and_scripts_are_standalone(self):
        self.run_node('install.mjs')
        target=self.skills/'jarvis-io'
        self.assertEqual(list(self.skills.iterdir()),[target])
        self.assertEqual(list(target.rglob('SKILL.md')),[target/'SKILL.md'])
        for doc in target.rglob('*.md'):
            import re
            for link in re.findall(r'\]\(([^\s()]+)\)',doc.read_text('utf8')):
                if link.startswith(('http://','https://','#')):continue
                linked=(doc.parent/link.split('#')[0]).resolve()
                self.assertTrue(linked.is_relative_to(target),str(doc))
                self.assertTrue(linked.is_file(),str(linked))

if __name__=='__main__':
    unittest.main()

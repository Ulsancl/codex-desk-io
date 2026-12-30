#!/usr/bin/env node
// Dedicated profile installation and optional default preview. Never edits config.toml.
import {readFileSync,writeFileSync,lstatSync,existsSync} from 'node:fs';
import {homedir} from 'node:os';
import {resolve,isAbsolute,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import {parseArgs} from 'node:util';

const {values:v}=parseArgs({options:{install:{type:'boolean'},check:{type:'boolean'},'default-preview':{type:'boolean'},
  python:{type:'string'},help:{type:'boolean'}}});
if(v.help){
  console.log('node cli-profile.mjs [--python ABSOLUTE_PATH] [--install | --check | --default-preview]');
  process.exit(0);
}
function requireLocal(p) {
  if(!isAbsolute(p)||/^[/\\]{2}/.test(p)||/[\x00-\x1f\x7f]/.test(p)||!lstatSync(p).isFile())
    throw Error('Expected a local file at an absolute path');
}
if([v.install,v.check,v['default-preview']].filter(Boolean).length>1) throw Error('Choose a single mode');
const base=resolve(process.env.CODEX_HOME||resolve(homedir(),'.codex'));
if(/^[/\\]{2}/.test(base)) throw Error('Expected a local CODEX_HOME');
const local=process.env.LOCALAPPDATA||resolve(homedir(),'AppData','Local');
const current=resolve(local,'JarvisIO','python-ocr','Scripts','python.exe');
const prior=resolve(local,'DeskIO','python-ocr-v5','Scripts','python.exe');
const py=v.python||process.env.JARVIS_IO_NATIVE_PYTHON||process.env.DESK_IO_NATIVE_PYTHON||
  (!existsSync(current)&&existsSync(prior)?prior:current);
const dest=resolve(base,'jarvis-io.config.toml');
const scripts='skills/jarvis-io/windows/scripts';
const server=resolve(base,scripts,'jarvis_mcp.py');
const source=resolve(dirname(fileURLToPath(import.meta.url)),scripts);
requireLocal(py);
for(const name of ['jarvis_mcp.py','native.py','native_api.py','drag.py','window_frame.py','local_ocr.py','numerals.py','effects.py','interaction.py','visual.py']){
  const installed=resolve(base,scripts,name);
  requireLocal(installed);
  if(!readFileSync(installed).equals(readFileSync(resolve(source,name))))
    throw Error('First install or upgrade this release with install.mjs.');
}
const serverBlock=[
  '[mcp_servers.jarvis_io]',
  'command = '+JSON.stringify(py),
  'args = ["-I", "-B", "-X", "utf8", '+JSON.stringify(server)+', "--stdio"]',
  'startup_timeout_sec = 15','tool_timeout_sec = 360',
  'default_tools_approval_mode = "prompt"'
];
const doc=[
  '# Dedicated CLI-only profile. Start with codex --profile jarvis-io',
  ...serverBlock,
  '[mcp_servers.jarvis_io.tools.health]',
  'approval_mode = "auto"',
  ''
].join('\n');
const previous=doc.replace('\ntool_timeout_sec = 360\n','\ntool_timeout_sec = 20\n');
function matchesServer(existing,expected){
  const content=existing.replaceAll('\r\n','\n');
  if(!content.startsWith(expected))return false;
  const extra=content.slice(expected.length).trim();
  if(!extra)return true;
  // The interactive CLI may append a project decision. Never make, change or
  // copy that decision. Accept only standalone project entries after our block.
  const tail=extra.split('\n').filter(line=>line.trim());
  return tail.length%2===0 && tail.every((line,i)=>i%2===0 ?
    /^\[projects\.(?:'[^'\n]+'|"(?:[^"\\\n]|\\.)+")\]$/.test(line):
    /^trust_level = "(?:trusted|untrusted)"$/.test(line));
}
if(v['default-preview']){
  console.log(serverBlock.join('\n'));
} else if(existsSync(dest)){
  requireLocal(dest);
  const existing=readFileSync(dest,'utf8');
  if(matchesServer(existing,doc))console.log('Jarvis IO MCP configuration matches. UI and server not tested.');
  else if(matchesServer(existing,previous))
    console.log('Jarvis IO legacy profile has a 20 second timeout. Long tools may be interrupted. Left unchanged. UI and server not tested.');
  else throw Error('Existing profile differs. Left untouched.');
} else if(v.check){
  console.error('Profile not installed.');process.exitCode=1;
} else if(v.install){
  writeFileSync(dest,doc,{flag:'wx',mode:0o600});
  console.log('Created '+dest);
} else console.log(doc);

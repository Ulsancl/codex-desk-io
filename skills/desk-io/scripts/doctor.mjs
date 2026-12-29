#!/usr/bin/env node
// Report capabilities, never environment secrets, document paths or browser data.
import {existsSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
import {dirname, resolve, isAbsolute} from 'node:path';
import {homedir} from 'node:os';
import {fileURLToPath} from 'node:url';
import {scanBytes} from './scan.mjs';
import {loadSheets} from './sheet.mjs';

const here=dirname(fileURLToPath(import.meta.url));
const bundled=resolve(homedir(),'.cache','codex-runtimes','codex-primary-runtime','dependencies');
const python=process.platform==='win32'?'python/python.exe':'python/bin/python3';
const candidates=process.env.DESK_IO_PYTHON ? [process.env.DESK_IO_PYTHON] :
  [resolve(dirname(process.execPath),'..','..',python),resolve(bundled,python)];
const py=candidates.find(p=>isAbsolute(p)&&!/^[/\\]{2}/.test(p)&&existsSync(p));
const capabilities={
  node:process.version,
  skills:Object.fromEntries(['desk-io','win-io','web-io'].map(name=>
    [name,existsSync(resolve(here,'..','..',name,'SKILL.md'))])),
  scan:scanBytes(Buffer.alloc(8192,10)).backend,
  text:existsSync(resolve(here,'text.mjs')),
  svg:existsSync(resolve(here,'draw.mjs')),
  docx:false,imagesInWord:false,xlsx:false,
  windowsUI:'not tested',chrome:'not tested'
};
if(py){
  const p=spawnSync(py,['-I','-B','-c','import sys,docx,lxml,importlib.util; assert sys.version_info >= (3,10);print(int(importlib.util.find_spec("PIL") is not None))'],
    {encoding:'utf8',timeout:15000,windowsHide:true});
  capabilities.docx=p.status===0;
  capabilities.imagesInWord=capabilities.docx&&p.stdout.trim()==='1';
}
try {
  const {Workbook,SpreadsheetFile}=await loadSheets();
  capabilities.xlsx=Boolean(Workbook&&SpreadsheetFile);
} catch { /* The optional package is not installed or cannot load. */ }
capabilities.windowFrame = process.platform==='win32' && capabilities.imagesInWord &&
  existsSync(resolve(here,'../../win-io/scripts/window_frame.py')) ? 'available, permission and live test required' : 'check Windows and Pillow';
const desktop=resolve(here,'../../win-io/scripts');
const suite=process.env.LOCALAPPDATA && resolve(process.env.LOCALAPPDATA,'DeskIO','python-ocr-v5','Scripts','python.exe');
const runner=process.env.DESK_IO_NATIVE_PYTHON || (suite&&existsSync(suite)?suite:py);
capabilities.nativeWindows={files:['native.py','window_frame.py','local_ocr.py','native_api.py','numerals.py'].every(n=>existsSync(resolve(desktop,n))),pillow:false,ocrLanguages:[],input:'not tested'};
if(process.platform==='win32' && runner && isAbsolute(runner) && !/^[/\\]{2}/.test(runner)){
  const test=spawnSync(runner,['-I','-B','-X','utf8','-c',[
    'import json,PIL',
    'from winrt.windows.media.ocr import OcrEngine',
    'print(json.dumps([x.language_tag for x in OcrEngine.available_recognizer_languages]))'
  ].join('\n')],{encoding:'utf8',timeout:10000,windowsHide:true});
  if(test.status===0){
    capabilities.nativeWindows.pillow=true;
    capabilities.nativeWindows.ocrLanguages=JSON.parse(test.stdout);
  }else{
    capabilities.nativeWindows.pillow=spawnSync(runner,['-I','-B','-c','import PIL'],
      {timeout:10000,windowsHide:true}).status===0;
  }
}
console.log(JSON.stringify(capabilities,null,2));

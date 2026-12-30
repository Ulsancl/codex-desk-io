import {test} from 'node:test';
import assert from 'node:assert/strict';
import {fileURLToPath} from 'node:url';
import {spawnSync} from 'node:child_process';
import {checkLocal,describe,summarize} from '../skills/jarvis-io/scripts/readiness.mjs';
import {doctor} from '../skills/jarvis-io/scripts/doctor.mjs';

const cli=fileURLToPath(new URL('../jarvis.mjs',import.meta.url));
const missing={...process.env,JARVIS_IO_PYTHON:'./private/unavailable-python',
  JARVIS_IO_NATIVE_PYTHON:'./private/unavailable-vision'};
const invoke=(args)=>spawnSync(process.execPath,[cli,...args],{env:missing,encoding:'utf8',windowsHide:true,timeout:15000});

test('readable diagnostic never prints private environment paths or claims real input',()=>{
  const r=invoke(['check']);
  assert.equal(r.status,2,r.stderr);
  assert.match(r.stdout,/미실행 8건/);
  assert.match(r.stdout,/JARVIS_IO_PYTHON/);
  assert.match(r.stdout,/JARVIS_IO_NATIVE_PYTHON/);
  assert.match(r.stdout,/시험하지 않았습니다/);
  assert.doesNotMatch(r.stdout,/private|unavailable-python|\/home\/|\\Users\\/i);
});
test('machine-readable output separates untested areas and deduplicates suggestions',()=>{
  const r=invoke(['check','--json']);
  assert.equal(r.status,2);
  const result=JSON.parse(r.stdout);
  assert.equal(result.status,'partial');
  assert.equal(result.serverCommunicated,false);
  assert.equal(result.declaredApplicationProfiles,null);
  assert.equal(result.advice.length,2);
  assert.equal(result.totals.passed,4);
  assert.equal(result.totals.skipped,8);
  assert.equal(result.checks.length,12);
  assert.deepEqual(new Set(Object.values(result.live)),new Set(['untested']));
  assert.doesNotMatch(r.stdout,/private|unavailable-vision/);
  assert.equal(invoke(['check','--execute']).status,1);
});
test('reports missing files and isolation violations without exposing nested errors',async()=>{
  const q=await doctor({quick:true});
  const seed=JSON.parse(invoke(['check','--json']).stdout);
  const proof={scope:'local',version:q.version,screenTested:false,inputTested:false,browserTested:false,
    checks:Object.fromEntries(seed.checks.map(item=>[item.key,{status:'passed'}]))};
  proof.checks.server={status:'passed',communicated:true,applicationProfiles:14};
  const clean=summarize(q,proof);
  assert.equal(clean.status,'passed');
  assert.equal(clean.totals.passed,12);
  assert.match(describe({...clean,ms:12}),/등록된 앱 유형은 14개/);
  q.fileModules.tables=false;
  const broken=summarize(q,proof);
  assert.equal(broken.status,'failed');
  assert.deepEqual(broken.moduleFiles.missing,['tables']);
  assert.ok(broken.advice.length);
  q.fileModules.tables=true;
  proof.checks.documents={status:'failed',error:'private folder'};
  const result=summarize(q,proof);
  assert.doesNotMatch(JSON.stringify(result),/private folder/);
  assert.equal(result.totals.failed,1);
  assert.throws(()=>summarize(q,{...proof,version:'other'}),/CHECK_DIAGNOSTIC_SCOPE/);
  assert.throws(()=>summarize(q,{...proof,inputTested:true}),/CHECK_DIAGNOSTIC_SCOPE/);
  delete proof.checks.server;
  assert.throws(()=>summarize(q,proof),/CHECK_DIAGNOSTIC_RESULT/);
  assert.equal(typeof checkLocal,'function');
});
